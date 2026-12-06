"""Private, read-only operations dashboard and anonymous traffic counters."""

import hashlib
import hmac
import json
import re
import secrets
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter, defaultdict, deque
from datetime import date, datetime, time as dt_time, timedelta
from functools import wraps

from flask import Blueprint, flash, g, redirect, render_template, request, session, url_for
from sqlalchemy import update
from sqlalchemy.exc import IntegrityError

from batch_job import current_week_key, next_batch_datetime, week_window_start
from config import (
    ADMIN_SECRET,
    BATCH_SCHEDULER_ENABLED,
    MAIL_ENABLED,
    MAIL_PROVIDER,
    PUBLIC_URL,
    RESEND_API_KEY,
    RESEND_DAILY_LIMIT,
    SECRET_KEY,
)
from conduct import lift_suspension, macau_stamp, review_report
from models import AccountDeletion, Match, PoolEvent, TrafficDay, TrafficVisitor, User, UserReport, db
from operations_analytics import operations_data


bp = Blueprint("admin_dashboard", __name__)
_login_attempts = defaultdict(deque)
_TRACKED_ENDPOINTS = {
    "index", "privacy", "support", "verify_page", "questionnaire_page", "matches_page",
}
_BOT_MARKERS = ("bot", "spider", "crawler", "preview", "uptime", "monitor")
_MAIL_STATUS_LABELS = {
    "delivered": "已送达",
    "sent": "发送中",
    "queued": "排队中",
    "scheduled": "已安排",
    "delivery_delayed": "延迟",
    "bounced": "退信",
    "suppressed": "已拦截",
    "failed": "失败",
    "complained": "垃圾邮件投诉",
    "canceled": "已取消",
}


def _macau_today():
    return (datetime.utcnow() + timedelta(hours=8)).date()


def _admin_fingerprint():
    return hmac.new(SECRET_KEY.encode("utf-8"), (ADMIN_SECRET or "").encode("utf-8"), hashlib.sha256).hexdigest()


def _admin_signed_in():
    saved = session.get("admin_fingerprint")
    signed_at = session.get("admin_signed_at", 0)
    if not ADMIN_SECRET or not saved:
        return False
    try:
        age = time.time() - float(signed_at or 0)
    except (TypeError, ValueError):
        return False
    if not 0 <= age <= 8 * 3600 or not isinstance(saved, str) or not saved.isascii():
        return False
    return secrets.compare_digest(saved, _admin_fingerprint())


def _csrf_token():
    token = session.get("admin_csrf")
    if not token:
        token = secrets.token_urlsafe(24)
        session["admin_csrf"] = token
    return token


def _valid_csrf(value):
    expected = session.get("admin_csrf") or ""
    return bool(expected and value and secrets.compare_digest(expected.encode("utf-8"), value.encode("utf-8")))


def admin_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if not _admin_signed_in():
            return redirect(url_for("admin_dashboard.login", next=request.path))
        return view(*args, **kwargs)
    return wrapped


@bp.before_app_request
def record_public_traffic():
    if request.method != "GET" or request.endpoint not in _TRACKED_ENDPOINTS:
        return
    agent = (request.headers.get("User-Agent") or "").lower()
    if any(marker in agent for marker in _BOT_MARKERS):
        return

    visitor_id = request.cookies.get("cm_visitor")
    if not visitor_id or not re.fullmatch(r"[A-Za-z0-9_-]{20,80}", visitor_id):
        visitor_id = secrets.token_urlsafe(24)
        g.cm_new_visitor = visitor_id
    today = _macau_today()
    digest = hashlib.sha256(f"{SECRET_KEY}|{today.isoformat()}|{visitor_id}".encode("utf-8")).hexdigest()
    try:
        # Savepoints tolerate simultaneous inserts; SQL increments avoid lost updates.
        try:
            with db.session.begin_nested():
                db.session.add(TrafficDay(day=today, page_views=0, unique_visitors=0))
                db.session.flush()
        except IntegrityError:
            pass
        new_visitor = 0
        try:
            with db.session.begin_nested():
                db.session.add(TrafficVisitor(day=today, visitor_hash=digest))
                db.session.flush()
            new_visitor = 1
        except IntegrityError:
            pass
        db.session.execute(update(TrafficDay).where(TrafficDay.day == today).values(
            page_views=TrafficDay.page_views + 1,
            unique_visitors=TrafficDay.unique_visitors + new_visitor,
        ))
        db.session.commit()
    except Exception as exc:
        db.session.rollback()
        print(f"[analytics] traffic counter skipped: {exc}")


@bp.after_app_request
def admin_response_headers(response):
    if getattr(g, "cm_new_visitor", None):
        response.set_cookie(
            "cm_visitor",
            g.cm_new_visitor,
            max_age=365 * 24 * 3600,
            secure=PUBLIC_URL.startswith("https://"),
            httponly=True,
            samesite="Lax",
        )
    if request.path.startswith("/admin"):
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["X-Robots-Tag"] = "noindex, nofollow"
    return response


def _login_allowed():
    key = request.remote_addr or "unknown"
    now = time.time()
    attempts = _login_attempts[key]
    while attempts and now - attempts[0] > 900:
        attempts.popleft()
    if len(attempts) >= 6:
        return False
    attempts.append(now)
    return True


@bp.route("/admin/login", methods=["GET", "POST"])
def login():
    if _admin_signed_in():
        return redirect(url_for("admin_dashboard.dashboard"))
    error = None
    status = 200
    if not ADMIN_SECRET:
        error = "服务器尚未配置 ADMIN_SECRET，管理员后台已锁定。"
        status = 503
    elif request.method == "POST":
        if not _valid_csrf(request.form.get("csrf")):
            error, status = "页面已过期，请刷新后重试。", 400
        elif not _login_allowed():
            error, status = "尝试次数过多，请 15 分钟后再试。", 429
        elif not secrets.compare_digest((request.form.get("password") or "").strip().encode("utf-8"), ADMIN_SECRET.encode("utf-8")):
            error, status = "管理员密码不正确。", 401
        else:
            session["admin_fingerprint"] = _admin_fingerprint()
            session["admin_signed_at"] = time.time()
            session.permanent = True
            return redirect(url_for("admin_dashboard.dashboard"))
    return render_template("admin_login.html", error=error, admin_csrf=_csrf_token()), status


@bp.route("/admin/reports")
@admin_required
def reports():
    state = request.args.get("state", "open")
    if state not in ("open", "all"):
        state = "open"
    query = UserReport.query.order_by(UserReport.created_at.desc(), UserReport.id.desc())
    if state == "open":
        query = query.filter_by(status="open")
    rows = query.limit(100).all()
    target_ids = {row.target_id for row in rows}
    counts = {}
    suspended = {}
    for target_id in target_ids:
        counts[target_id] = UserReport.query.filter(
            UserReport.target_id == target_id,
            UserReport.status != "dismissed",
        ).count()
        person = db.session.get(User, target_id)
        suspended[target_id] = macau_stamp(person.suspended_until) if person and person.is_suspended() else ""
    open_count = UserReport.query.filter_by(status="open").count()
    return render_template(
        "admin_reports.html",
        rows=rows,
        state=state,
        counts=counts,
        suspended=suspended,
        open_count=open_count,
        admin_csrf=_csrf_token(),
        macau_stamp=macau_stamp,
    )


@bp.route("/admin/reports/<int:report_id>", methods=["POST"])
@admin_required
def review_user_report(report_id):
    if not _valid_csrf(request.form.get("csrf")):
        flash("页面已过期，请刷新后重试。")
        return redirect(url_for("admin_dashboard.reports"))
    report = db.session.get(UserReport, report_id)
    if not report:
        flash("这条举报已经不在了。")
        return redirect(url_for("admin_dashboard.reports"))
    action = request.form.get("action")
    if action == "lift":
        if report.target:
            lift_suspension(report.target)
        db.session.commit()
        flash("已解除停用。举报记录还在。")
        return redirect(url_for("admin_dashboard.reports", state=request.args.get("state", "open")))
    if action not in ("upheld", "dismissed"):
        flash("无效的审核操作。")
        return redirect(url_for("admin_dashboard.reports"))
    review_report(report, action, request.form.get("note"))
    db.session.commit()
    flash("已认定这条举报。" if action == "upheld" else "已驳回。驳回不计入自动停用；已经开始的 7 天要另外点解除。")
    return redirect(url_for("admin_dashboard.reports", state=request.args.get("state", "open")))


@bp.route("/admin/logout", methods=["POST"])
def logout():
    if _valid_csrf(request.form.get("csrf")):
        session.pop("admin_fingerprint", None)
        session.pop("admin_signed_at", None)
        session["admin_csrf"] = secrets.token_urlsafe(24)
    return redirect(url_for("admin_dashboard.login"))


def _resend_summary():
    result = {
        "available": False,
        "error": None,
        "used_today": 0,
        "daily_limit": RESEND_DAILY_LIMIT,
        "remaining": RESEND_DAILY_LIMIT,
        "statuses": {},
        "recent": [],
    }
    if not MAIL_ENABLED or MAIL_PROVIDER != "resend" or not RESEND_API_KEY:
        result["error"] = "Resend 未启用或未配置 API Key"
        return result
    req = urllib.request.Request(
        "https://api.resend.com/emails?" + urllib.parse.urlencode({"limit": 100}),
        headers={"Authorization": f"Bearer {RESEND_API_KEY}", "User-Agent": "CampusMatch-Admin/1.0"},
    )
    try:
        with urllib.request.urlopen(req, timeout=8) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except (urllib.error.URLError, urllib.error.HTTPError, ValueError) as exc:
        result["error"] = f"暂时无法读取 Resend：{str(exc)[:120]}"
        return result

    today = _macau_today()
    statuses = Counter()
    recent = []
    used_today = 0
    for item in payload.get("data") or []:
        created_raw = item.get("created_at") or ""
        try:
            created = datetime.fromisoformat(created_raw.replace("Z", "+00:00"))
            macau_day = (created.replace(tzinfo=None) + timedelta(hours=8)).date()
            time_label = (created.replace(tzinfo=None) + timedelta(hours=8)).strftime("%m-%d %H:%M")
        except (TypeError, ValueError):
            macau_day, time_label = None, "-"
        if macau_day == today:
            used_today += 1
        raw_status = (item.get("last_event") or "sent").lower()
        grouped = "delivered" if raw_status in ("opened", "clicked") else raw_status
        statuses[grouped] += 1
        recipients = item.get("to") or []
        address = recipients[0] if recipients else ""
        domain = address.rsplit("@", 1)[-1] if "@" in address else "-"
        subject = item.get("subject") or ""
        if "验证码" in subject or "verification" in subject.lower() or "code" in subject.lower():
            category = "验证码"
        elif "暂未配对" in subject or "本轮匹配" in subject:
            category = "未匹配通知"
        elif "匹配" in subject or "match" in subject.lower():
            category = "匹配通知"
        elif "问卷" in subject:
            category = "问卷提醒"
        elif "招呼" in subject or "交流" in subject:
            category = "配对回访"
        else:
            category = "其他邮件"
        if len(recent) < 12:
            recent.append({
                "time": time_label,
                "domain": domain,
                "category": category,
                "status": grouped,
                "status_label": _MAIL_STATUS_LABELS.get(grouped, grouped),
            })

    result.update({
        "available": True,
        "used_today": used_today,
        "remaining": max(0, RESEND_DAILY_LIMIT - used_today),
        "statuses": dict(statuses),
        "recent": recent,
    })
    return result


EXIT_REASON_LABELS = {
    "busy": "最近太忙 / 学业压力", "found_someone": "已经有对象了",
    "need_break": "暂时不想认识新人", "match_quality": "配对体验一般",
    "privacy": "隐私顾虑", "other": "其他",
}


def _gender_summary(label, users):
    counts = Counter(user.gender for user in users)
    total = len(users)
    male, female = counts["male"], counts["female"]
    return dict(label=label, total=total, male=male, female=female,
                unknown=total - male - female,
                male_pct=round(male * 100 / total, 1) if total else 0,
                female_pct=round(female * 100 / total, 1) if total else 0)


def _retention_data(users, today_start, week_start):
    paused = [u for u in users if not u.is_open_to_match()]
    feedback = sorted([u for u in users if u.exit_reason_code],
                      key=lambda u: u.exit_reason_at or datetime.min, reverse=True)
    reasons = Counter(u.exit_reason_code for u in feedback)
    return {
        "paused": len(paused),
        "paused_ready": sum(u.ready_to_match() for u in paused),
        "feedback_total": len(feedback),
        "reasons": [{"label": EXIT_REASON_LABELS.get(code, "其他 / 历史原因"), "count": count}
                    for code, count in reasons.most_common()],
        "recent": [{"time": (u.exit_reason_at + timedelta(hours=8)).strftime("%Y-%m-%d %H:%M")
                    if u.exit_reason_at else "时间未知",
                    "reason": EXIT_REASON_LABELS.get(u.exit_reason_code, "其他 / 历史原因"),
                    "note": u.exit_reason_note or "—", "paused": not u.is_open_to_match()}
                   for u in feedback[:50]],
        "deleted_total": AccountDeletion.query.count(),
        "deleted_today": AccountDeletion.query.filter(AccountDeletion.created_at >= today_start).count(),
        "deleted_week": AccountDeletion.query.filter(AccountDeletion.created_at >= week_start).count(),
    }


def _dashboard_data():
    from matching_analytics import dashboard_reports
    from product_analytics import cohort_summary
    from mail_operations import summary
    try:
        mail_budget = summary()
        mail_budget['enabled'] = MAIL_ENABLED and MAIL_PROVIDER in ('resend', 'aliyun', 'hybrid')
        mail_budget['provider'] = MAIL_PROVIDER
        if MAIL_PROVIDER == 'hybrid':
            from hybrid_mail import usage
            mail_budget['providers'] = usage()
    except Exception:
        mail_budget = None
    now = datetime.utcnow()
    today = _macau_today()
    today_start = datetime.combine(today, dt_time.min) - timedelta(hours=8)
    week_start = week_window_start(now)
    week_key = current_week_key(now)
    users = User.query.order_by(User.id).all()
    school_options = sorted({u.school for u in users})
    selected_school = request.args.get("ops_school", "")
    selected_gender = request.args.get("ops_gender", "")
    scoped_users = [u for u in users if (not selected_school or u.school == selected_school)
                    and (not selected_gender or (u.gender == selected_gender if selected_gender != "unknown"
                                                else u.gender not in ("male", "female")))]
    verified = [user for user in users if user.email_verified]
    ready = [user for user in verified if user.ready_to_match()]
    pool = [user for user in ready if user.is_open_to_match()]

    school_rows = []
    grouped = defaultdict(list)
    for user in verified:
        grouped[user.school].append(user)
    for school, members in sorted(grouped.items(), key=lambda row: (-len(row[1]), row[0])):
        school_rows.append({
            "school": school,
            "verified": len(members),
            "ready": sum(1 for user in members if user in ready),
            "opted": sum(1 for user in members if user.opt_in_week == week_key),
        })

    traffic_rows = []
    traffic_by_day = {
        row.day: row for row in TrafficDay.query.filter(TrafficDay.day >= today - timedelta(days=6)).all()
    }
    for offset in range(6, -1, -1):
        day = today - timedelta(days=offset)
        row = traffic_by_day.get(day)
        traffic_rows.append({
            "day": day.strftime("%m-%d"),
            "page_views": int(row.page_views or 0) if row else 0,
            "visitors": int(row.unique_visitors or 0) if row else 0,
        })

    return {
        "generated_at": (now + timedelta(hours=8)).strftime("%Y-%m-%d %H:%M"),
        "metrics": {
            "verified_total": len(verified),
            "verified_today": sum(1 for user in verified if user.created_at and user.created_at >= today_start),
            "questionnaire_ready": len(ready),
            "open_pool": len(pool),
            "opted_week": sum(1 for user in pool if user.opt_in_week == week_key),
            "matches_week": Match.query.filter(Match.created_at >= week_start).count(),
            "active_matches": Match.query.filter(Match.active.is_(True)).count(),
            "notified_week": Match.query.filter(Match.created_at >= week_start, Match.notified.is_(True)).count(),
        },
        "traffic": traffic_rows,
        "traffic_max": max([row["page_views"] for row in traffic_rows] + [1]),
        "schools": school_rows,
        "genders": [_gender_summary("全部现存账号", users),
                    _gender_summary("已验证用户", verified),
                    _gender_summary("当前匹配池", pool)],
        "retention": _retention_data(users, today_start, week_start),
        "operations": operations_data(scoped_users, week_key, now),
        "operations_filters": dict(schools=school_options, school=selected_school, gender=selected_gender),
        "exit_reason_labels": EXIT_REASON_LABELS,

        "matching_analysis": dashboard_reports(
            days=request.args.get('days', 90, type=int),
            school=request.args.get('school', ''),
            round_id=request.args.get('round', type=int)),
        "cohort": cohort_summary(request.args.get('days', 90, type=int), request.args.get('school', '')),
        "email": _resend_summary(),
        "mail_budget": mail_budget,
        "system": {
            "database": "正常",
            "mail": "已启用" if MAIL_ENABLED else "未启用",
            "mail_provider": MAIL_PROVIDER,
            "scheduler": "已启用" if BATCH_SCHEDULER_ENABLED else "未启用",
            "next_batch": next_batch_datetime().strftime("%Y-%m-%d %H:%M"),
        },
    }


@bp.route("/admin")
@admin_required
def dashboard():
    return render_template("admin_dashboard.html", data=_dashboard_data(), admin_csrf=_csrf_token())


EVENT_KIND_LABELS = {"pause": "退出参与", "resume": "恢复参与", "feedback": "退出反馈"}


def _live_snapshot():
    """轻量快照：给实时屏轮询，不拉匹配分析、不打 Resend。不含邮箱和备注。"""
    from mail_operations import summary

    now = datetime.utcnow()
    today = _macau_today()
    today_start = datetime.combine(today, dt_time.min) - timedelta(hours=8)
    week_start = week_window_start(now)
    week_key = current_week_key(now)
    nxt = next_batch_datetime()
    users = User.query.order_by(User.id).all()
    verified = [u for u in users if u.email_verified]
    ready = [u for u in verified if u.ready_to_match()]
    pool = [u for u in ready if u.is_open_to_match()]
    gender = _gender_summary("当前匹配池", pool)
    waiting = operations_data(users, week_key, now).get("waiting_total") or 0

    try:
        mail_budget = summary()
        mail_budget["enabled"] = MAIL_ENABLED and MAIL_PROVIDER in ("resend", "aliyun", "hybrid")
        mail_budget["provider"] = MAIL_PROVIDER
    except Exception:
        mail_budget = None

    events = PoolEvent.query.order_by(PoolEvent.created_at.desc()).limit(16).all()
    matches = Match.query.order_by(Match.created_at.desc()).limit(8).all()
    needed = {e.user_id for e in events}
    for m in matches:
        needed.update((m.user1_id, m.user2_id))
    by_id = {}
    if needed:
        by_id = {u.id: u for u in User.query.filter(User.id.in_(needed)).all()}

    feed = []
    for e in events:
        owner = by_id.get(e.user_id)
        feed.append((e.created_at or datetime.min, {
            "time": (e.created_at + timedelta(hours=8)).strftime("%m-%d %H:%M") if e.created_at else "—",
            "title": EVENT_KIND_LABELS.get(e.kind, e.kind),
            "meta": (owner.school if owner else "账号已注销"),
            "tone": "warn" if e.kind == "pause" else "ok",
        }))
    for m in matches:
        a, b = by_id.get(m.user1_id), by_id.get(m.user2_id)
        feed.append((m.created_at or datetime.min, {
            "time": (m.created_at + timedelta(hours=8)).strftime("%m-%d %H:%M") if m.created_at else "—",
            "title": "新配对" if m.active else "配对已失效",
            "meta": f"{(a.school if a else '—')} × {(b.school if b else '—')}",
            "tone": "ok" if m.active else "muted",
        }))
    feed.sort(key=lambda row: row[0], reverse=True)
    feed = [row[1] for row in feed[:18]]

    traffic_rows = []
    traffic_by_day = {
        row.day: row for row in TrafficDay.query.filter(TrafficDay.day >= today - timedelta(days=6)).all()
    }
    for offset in range(6, -1, -1):
        day = today - timedelta(days=offset)
        row = traffic_by_day.get(day)
        traffic_rows.append({
            "day": day.strftime("%m-%d"),
            "page_views": int(row.page_views or 0) if row else 0,
            "visitors": int(row.unique_visitors or 0) if row else 0,
        })

    school_rows = []
    grouped = defaultdict(list)
    for user in verified:
        grouped[user.school].append(user)
    for school, members in sorted(grouped.items(), key=lambda row: (-len(row[1]), row[0])):
        school_rows.append({
            "school": school,
            "verified": len(members),
            "pool": sum(1 for user in members if user in ready and user.is_open_to_match()),
            "opted": sum(1 for user in members if user.opt_in_week == week_key),
        })

    alerts = []
    if not BATCH_SCHEDULER_ENABLED:
        alerts.append({"level": "warn", "text": "自动批次未开启，揭晓要靠手动跑。"})
    if mail_budget and mail_budget.get("warning"):
        alerts.append({"level": "warn", "text": "邮件用量接近上限。"})
    if mail_budget and (mail_budget.get("failed") or mail_budget.get("stalled")):
        alerts.append({"level": "warn", "text": "有发送失败或结果不明的邮件。"})
    if waiting:
        alerts.append({"level": "info", "text": f"连续至少两周未配上 {waiting} 人。"})
    if not alerts:
        alerts.append({"level": "ok", "text": "当前没有需要立刻处理的告警。"})

    opted = sum(1 for user in pool if user.opt_in_week == week_key)
    return {
        "now": (now + timedelta(hours=8)).strftime("%Y-%m-%d %H:%M:%S"),
        "week_key": week_key,
        "next_batch": nxt.strftime("%Y-%m-%d %H:%M"),
        "seconds_to_batch": max(0, int((nxt - datetime.now()).total_seconds())),
        "metrics": {
            "verified_total": len(verified),
            "verified_today": sum(1 for u in verified if u.created_at and u.created_at >= today_start),
            "open_pool": len(pool),
            "opted_week": opted,
            "matches_week": Match.query.filter(Match.created_at >= week_start).count(),
            "active_matches": Match.query.filter(Match.active.is_(True)).count(),
            "mail_used": (mail_budget or {}).get("used"),
            "mail_limit": (mail_budget or {}).get("limit"),
            "paused": sum(1 for u in users if not u.is_open_to_match()),
        },
        "gender": {"male": gender["male"], "female": gender["female"], "unknown": gender["unknown"]},
        "traffic": traffic_rows,
        "traffic_max": max([row["page_views"] for row in traffic_rows] + [1]),
        "schools": school_rows,
        "feed": feed,
        "alerts": alerts,
        "system": {
            "mail": "开" if MAIL_ENABLED else "关",
            "provider": MAIL_PROVIDER,
            "scheduler": "开" if BATCH_SCHEDULER_ENABLED else "关",
        },
    }


@bp.route("/admin/live")
@admin_required
def live_deck():
    return render_template("admin_live.html", snapshot=_live_snapshot(), admin_csrf=_csrf_token())


@bp.route("/admin/live.json")
@admin_required
def live_deck_json():
    return {"ok": True, "data": _live_snapshot()}


def _short_stamp(moment):
    if not moment:
        return "—"
    return (moment + timedelta(hours=8)).strftime("%m-%d %H:%M")


def _gather_snapshot():
    """找搭子和找舍友的当前数量与最新动作。不含邮箱、学号和补充说明。"""
    from community import (
        PLAN_CATEGORIES, active_clause, plan_when, public_name,
    )
    from roommates import DEGREES, OFF_CAMPUS, current_season, housing, sleep_text
    from sqlalchemy import distinct as sa_distinct

    from models import (
        CommunityEntry, CommunityMember, CommunityReport,
        RoommatePair, RoommateProfile, RoommateWish,
        ShakeCard, ShakeNod, User,
    )

    now = datetime.utcnow()
    today = _macau_today()
    today_start = datetime.combine(today, dt_time.min) - timedelta(hours=8)
    season = current_season()
    plan_filter = (
        CommunityEntry.parent_id.is_(None),
        CommunityEntry.category.in_(tuple(PLAN_CATEGORIES)),
    )
    open_plans = CommunityEntry.query.filter(
        *plan_filter,
        CommunityEntry.status == "published",
        CommunityEntry.cancelled.is_(False),
        active_clause(now),
    ).order_by(CommunityEntry.created_at.desc()).all()
    open_ids = [plan.id for plan in open_plans]
    going = {}
    if open_ids:
        for plan_id, count in db.session.query(
            CommunityMember.plan_id, db.func.count(CommunityMember.user_id)
        ).filter(
            CommunityMember.plan_id.in_(open_ids), CommunityMember.state == "going",
        ).group_by(CommunityMember.plan_id):
            going[plan_id] = int(count)
    hosts = {
        row[0] for row in db.session.query(CommunityEntry.author_id).filter(*plan_filter)
    }
    goers = {
        row[0] for row in db.session.query(CommunityMember.user_id).filter(
            CommunityMember.state == "going")
    }
    reports_open = CommunityReport.query.filter_by(resolved=False).count()
    profiles = RoommateProfile.query.filter_by(season=season).order_by(
        RoommateProfile.updated_at.desc()).all()
    school_counts = Counter()
    off_campus = 0
    for profile in profiles:
        school_counts[profile.user.school if profile.user else "账号已注销"] += 1
        if profile.college == OFF_CAMPUS:
            off_campus += 1

    plans = []
    for plan in open_plans[:16]:
        filled = going.get(plan.id, 0) + 1
        room = f"{filled}/{plan.capacity}" if plan.capacity else str(filled)
        plans.append({
            "title": plan.title or "未写标题",
            "meta": " · ".join(part for part in (
                PLAN_CATEGORIES.get(plan.category, plan.category),
                plan.school,
                plan_when(plan),
                plan.place,
                f"{room} 人",
                public_name(plan.author),
            ) if part),
        })
    name_cards = []
    shake_rows = ShakeCard.query.order_by(ShakeCard.updated_at.desc()).all()
    gender_label = {"male": "男", "female": "女"}
    for card in shake_rows[:16]:
        user = card.user or db.session.get(User, card.user_id)
        about = " ".join((card.about or "").split())
        if len(about) > 24:
            about = about[:23] + "…"
        name_cards.append({
            "title": public_name(user) if user else "账号已注销",
            "meta": " · ".join(part for part in (
                user.school if user else "",
                gender_label.get(user.gender, "未填性别") if user else "",
                "展示中" if card.looking else "已收起",
                about or "还没写介绍",
            ) if part),
        })

    cards = []
    for profile in profiles[:16]:
        user = profile.user
        cards.append({
            "title": public_name(user) if user else "账号已注销",
            "meta": " · ".join(part for part in (
                user.school if user else "",
                DEGREES.get(profile.degree, profile.degree),
                housing(profile) or profile.college,
                sleep_text(profile.sleep),
            ) if part),
        })

    feed = []
    for plan in CommunityEntry.query.filter(*plan_filter).order_by(
            CommunityEntry.created_at.desc()).limit(10):
        feed.append((plan.created_at or datetime.min, {
            "time": _short_stamp(plan.created_at),
            "title": "新的局" if not plan.cancelled else "已取消的局",
            "meta": f"{plan.school} · {plan.title or PLAN_CATEGORIES.get(plan.category, '找搭子')}",
            "tone": "warn" if plan.cancelled else "ok",
        }))
    recent_members = CommunityMember.query.filter(
        CommunityMember.state == "going").order_by(
        CommunityMember.created_at.desc()).limit(10).all()
    member_plans = {}
    if recent_members:
        member_plans = {
            row.id: row for row in CommunityEntry.query.filter(
                CommunityEntry.id.in_({row.plan_id for row in recent_members})).all()
        }
    for member in recent_members:
        plan = member_plans.get(member.plan_id)
        feed.append((member.created_at or datetime.min, {
            "time": _short_stamp(member.created_at),
            "title": "有人加入",
            "meta": f"{public_name(member.user)} · {(plan.title if plan else '一个局')}",
            "tone": "ok",
        }))
    for card in shake_rows[:8]:
        user = card.user or db.session.get(User, card.user_id)
        feed.append((card.updated_at or datetime.min, {
            "time": _short_stamp(card.updated_at),
            "title": "保存了名片",
            "meta": f"{public_name(user) if user else '账号已注销'} · {'展示中' if card.looking else '已收起'}",
            "tone": "ok",
        }))
    for nod in ShakeNod.query.order_by(ShakeNod.created_at.desc()).limit(8):
        sender = db.session.get(User, nod.from_id)
        receiver = db.session.get(User, nod.to_id)
        feed.append((nod.created_at or datetime.min, {
            "time": _short_stamp(nod.created_at),
            "title": "两边都点头了" if nod.status == "accepted" else "点了头",
            "meta": f"{public_name(sender) if sender else '同学'} → {public_name(receiver) if receiver else '同学'}",
            "tone": "ok",
        }))
    for profile in profiles[:8]:
        user = profile.user
        feed.append((profile.updated_at or datetime.min, {
            "time": _short_stamp(profile.updated_at),
            "title": "舍友卡片",
            "meta": f"{(user.school if user else '—')} · {housing(profile) or profile.college}",
            "tone": "ok",
        }))
    for wish in RoommateWish.query.filter_by(season=season).order_by(
            RoommateWish.created_at.desc()).limit(8):
        feed.append((wish.created_at or datetime.min, {
            "time": _short_stamp(wish.created_at),
            "title": "想住一起",
            "meta": "本学年有一位同学点了想住一起",
            "tone": "ok",
        }))
    for pair in RoommatePair.query.filter_by(season=season).order_by(
            RoommatePair.created_at.desc()).limit(8):
        feed.append((pair.created_at or datetime.min, {
            "time": _short_stamp(pair.created_at),
            "title": "舍友已确认",
            "meta": f"{season} 确认了一对",
            "tone": "ok",
        }))
    feed.sort(key=lambda row: row[0], reverse=True)

    alerts = []
    if reports_open:
        alerts.append({"level": "warn", "text": f"找搭子还有 {reports_open} 条未处理举报。"})
    if not open_plans and not profiles and not shake_rows:
        alerts.append({"level": "info", "text": "找搭子和找舍友目前都还没有人。"})
    if not alerts:
        alerts.append({"level": "ok", "text": "数字每 8 秒更新。这里不显示邮箱。"})
    return {
        "now": (now + timedelta(hours=8)).strftime("%Y-%m-%d %H:%M:%S"),
        "season": season,
        "metrics": {
            "buddy_open": len(open_plans),
            "buddy_people": len(hosts | goers),
            "buddy_today": CommunityEntry.query.filter(
                *plan_filter, CommunityEntry.created_at >= today_start).count(),
            "buddy_joined_today": CommunityMember.query.filter(
                CommunityMember.state == "going",
                CommunityMember.created_at >= today_start,
            ).count(),
            "buddy_reports": reports_open,
            "shake_cards": len(shake_rows),
            "shake_looking": sum(1 for card in shake_rows if card.looking),
            "shake_today": sum(
                1 for card in shake_rows if card.updated_at and card.updated_at >= today_start),
            "shake_nods_today": ShakeNod.query.filter(ShakeNod.created_at >= today_start).count(),
            "roommate_people": len(profiles),
            "roommate_offcampus": off_campus,
            "roommate_today": sum(
                1 for profile in profiles if profile.updated_at and profile.updated_at >= today_start),
            "roommate_wished": db.session.query(
                db.func.count(sa_distinct(RoommateWish.from_id))
            ).filter(RoommateWish.season == season).scalar() or 0,
            "roommate_pairs": RoommatePair.query.filter_by(season=season).count(),
        },
        "schools": [
            {"school": school, "people": count}
            for school, count in school_counts.most_common()
        ],
        "plans": plans,
        "name_cards": name_cards,
        "cards": cards,
        "feed": [row[1] for row in feed[:18]],
        "alerts": alerts,
    }


@bp.route("/admin/gather")
@admin_required
def gather_deck():
    return render_template("admin_gather.html", snapshot=_gather_snapshot(), admin_csrf=_csrf_token())


@bp.route("/admin/gather.json")
@admin_required
def gather_deck_json():
    return {"ok": True, "data": _gather_snapshot()}
