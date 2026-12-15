"""
CampusMatch v2 — 校园恋爱匹配系统
=====================================
参考 SJTU Date / FDU Date / MatchUs 已验证模式：
  深度问卷 → 特征向量 → 余弦相似度 → 匈牙利全局匹配 → 邮件通知
"""

import os
import time, json, threading
from collections import defaultdict, deque
from datetime import datetime, timedelta, date
from functools import wraps

from flask import Flask, flash, request, session, jsonify, render_template, redirect, url_for
from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer
from sqlalchemy import inspect, text

from config import (
    SECRET_KEY, FLASK_DEBUG, SQLALCHEMY_DATABASE_URI, PUBLIC_URL,
    USING_DEFAULT_SECRET_KEY,
    SCHOOL_DOMAINS, MATCH_MODE, MATCH_TOP_N, MATCH_MIN_SCORE,
    MATCH_DELAY_SECONDS, VERIFICATION_EXPIRE_SECONDS,
    REGISTER_RATE_LIMIT, REGISTER_RATE_WINDOW, REGISTER_RESEND_SECONDS,
    MATCH_WEEKLY_NEW_LIMIT, MATCH_COOLDOWN_HOURS,
    BATCH_MATCH_DAY, BATCH_MATCH_HOUR, BATCH_SCHEDULER_ENABLED,
    ADMIN_SECRET, WEEKDAY_LABELS,
    REVEAL_REQUIRE_OPT_IN, INSTANT_MATCH_ENABLED, CROSS_SCHOOL_MATCHING_ENABLED,
    ICEBREAKER_FOLLOWUP_DAYS, MAIL_NO_MATCH_ENABLED, ICEBREAKER_FOLLOWUP_ENABLED,
    MAIL_INCOMPLETE_NUDGE_ENABLED, INCOMPLETE_NUDGE_COOLDOWN_DAYS,
    MAIL_ENABLED, MAIL_PROVIDER, MAIL_SERVER, MAIL_PORT, MAIL_USERNAME, MAIL_PASSWORD, MAIL_FROM,
    CONTACT_EMAIL,
    RESEND_API_KEY,
    LOGIN_ONCE_PER_DAY, SITE_ANNOUNCEMENT, SITE_ANNOUNCEMENT_I18N,
    SESSION_REMEMBER_DAYS, DEVICE_COOKIE_NAME,
    CROSS_DEGREE_LEGACY_BEFORE,
    festival_autumn_active, festival_halloween_active, festival_christmas_active,
)
from models import db, User, UserTag, Match, Blocklist, UserReport, AccountDeletion, EXPRESS_BIO_MIN, EDUCATION_LEVELS, BACHELOR_TIERS, EXIT_REASON_CODES
from models import PoolEvent, WeeklyParticipation
from operations_analytics import set_pool_participation, record_exit_feedback

from age_rules import apply_age_fields
from conduct import ReportError, file_report, macau_stamp, write_is_frozen
from questionnaire import QUESTIONS, build_feature_vector, build_express_vector, get_compatibility_insight, get_open_letter
from personality import build_love_personality
from mbti_report import match_mbti_badge
from matcher import real_time_match, batch_match_school
from i18n_server import api_err, t_api, request_lang
from email_service import (
    send_verification_email, send_match_result_email, send_incomplete_nudges,
)
from batch_job import (
    persist_user_matches, count_new_matches_this_week, weekly_limit_for,
    next_batch_datetime, run_batch_all, schedule_loop, current_week_key,
)
from match_pool import (
    eligible_candidates, previous_partner_ids, previous_pair_keys,
    deactivate_filled_degree_violations, deactivate_bachelor_violations, allocation_compatible,
)

# ---- App Factory ----
# Windows can register JavaScript as text/plain, which blocks service workers.
import mimetypes
mimetypes.add_type("text/javascript", ".js")
mimetypes.add_type("application/manifest+json", ".webmanifest")
mimetypes.add_type("application/vnd.android.package-archive", ".apk")
app = Flask(__name__)
app.config["SECRET_KEY"] = SECRET_KEY
app.config["SQLALCHEMY_DATABASE_URI"] = SQLALCHEMY_DATABASE_URI
app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False
app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
app.config["PERMANENT_SESSION_LIFETIME"] = timedelta(days=SESSION_REMEMBER_DAYS)
if PUBLIC_URL.startswith("https://"):
    app.config["SESSION_COOKIE_SECURE"] = True
db.init_app(app)
from admin_dashboard import bp as admin_dashboard_bp
app.register_blueprint(admin_dashboard_bp)
from community import bp as community_bp, purge_community
app.register_blueprint(community_bp)
from roommates import bp as roommates_bp, purge_roommates
app.register_blueprint(roommates_bp)
from product_analytics import enroll_new_user, observe_response
app.after_request(observe_response)
_DEVICE_SERIALIZER = URLSafeTimedSerializer(SECRET_KEY, salt="cm-device-v1")


@app.context_processor
def inject_globals():
    user = get_current_user()
    incomplete = bool(
        user and user.email_verified and not user.ready_to_match()
    )
    return {
        "contact_email": CONTACT_EMAIL,
        "site_announcement": (SITE_ANNOUNCEMENT or "").strip(),
        "site_announcement_i18n": bool(SITE_ANNOUNCEMENT_I18N and SITE_ANNOUNCEMENT),
        "login_once_per_day": LOGIN_ONCE_PER_DAY,
        "public_url": PUBLIC_URL,
        "current_user": user,
        "questionnaire_incomplete": incomplete,
        "festival_autumn": festival_autumn_active(),
        "festival_halloween": festival_halloween_active(),
        "festival_christmas": festival_christmas_active(),
        "account_suspended": bool(user and user.is_suspended()),
        "account_suspended_until": macau_stamp(user.suspended_until) if user and user.is_suspended() else "",
        "account_suspended_text": (
            t_api("err.suspended", until=macau_stamp(user.suspended_until))
            if user and user.is_suspended() else ""
        ),
    }


@app.before_request
def freeze_suspended_account():
    """停用期间可以看页面、退出和删除账号，不能再改资料、匹配、找搭子或找舍友。"""
    if request.method in ("GET", "HEAD", "OPTIONS") or request.path.startswith("/static/"):
        return None
    user_id = session.get("user_id")
    if not user_id:
        return None
    user = db.session.get(User, user_id)
    if not user or not write_is_frozen(request.method, request.path, user.is_suspended()):
        return None
    until = macau_stamp(user.suspended_until)
    if request.path.startswith("/api/") or request.is_json:
        return api_err("err.suspended", 403, until=until)
    flash(t_api("err.suspended", until=until))
    return redirect(request.referrer or url_for("index"))


# 邮箱 → 近期请求时间戳（进程内限流，MVP 够用）
_register_hits = defaultdict(deque)
_verify_fails = defaultdict(deque)
_email_locks = defaultdict(threading.Lock)
VERIFY_FAIL_LIMIT = 8
VERIFY_FAIL_WINDOW = 900  # 秒


def get_mail_config():
    return {
        "enabled": MAIL_ENABLED,
        "provider": MAIL_PROVIDER,
        "server": MAIL_SERVER,
        "port": MAIL_PORT,
        "username": MAIL_USERNAME,
        "password": MAIL_PASSWORD,
        "mail_from": MAIL_FROM,
        "resend_api_key": RESEND_API_KEY,
        "public_url": PUBLIC_URL,
    }


def notify_no_match(user, reason=None):
    """无结果时发「暂未配对」邮件；额度紧张时可 MAIL_NO_MATCH_ENABLED=false 关闭。"""
    if not MAIL_NO_MATCH_ENABLED:
        return False, "no-match-mail-disabled"
    ok, info = send_match_result_email(
        user.email, [], get_mail_config(), reason=reason,
    )
    return bool(ok), info


def touch_instant_match_cooldown(user):
    """提前揭晓一旦进入匹配尝试（无论成败）都写入冷却时间戳。

    成功路径还会由 persist_user_matches 再次刷新；失败路径靠此处挡住
    12h 内反复点击刷「暂未配对」邮件。不消耗本周新建匹配额度。
    """
    user.last_matched_at = datetime.utcnow()
    db.session.commit()


# ---- Helpers ----

def get_school_from_email(email):
    email = email.strip().lower()
    domain = email.split("@")[-1] if "@" in email else ""
    for school, domains in SCHOOL_DOMAINS.items():
        if domain in domains:
            return school
    return None


def _must_new_student_needs_outlook_domain(email):
    """科大学生 Outlook 登录账号是 学号@student.must.edu.mo；纯学号@must.edu.mo 收不到网页邮箱。"""
    email = (email or "").strip().lower()
    if "@" not in email:
        return False
    local, domain = email.rsplit("@", 1)
    return domain == "must.edu.mo" and local.isdigit() and len(local) >= 6


def _must_should_migrate_to_student_domain(new_email, sibling):
    """旧号 学号@must.edu.mo 改填学生域名时，把账号迁到 Outlook 能打开的邮箱。"""
    if not sibling:
        return False
    new_email = (new_email or "").strip().lower()
    old = (sibling.email or "").strip().lower()
    if "@" not in new_email or "@" not in old:
        return False
    n_local, n_dom = new_email.rsplit("@", 1)
    o_local, o_dom = old.rsplit("@", 1)
    return (
        n_local == o_local
        and n_local.isdigit()
        and len(n_local) >= 6
        and n_dom == "student.must.edu.mo"
        and o_dom == "must.edu.mo"
    )


def _email_local_part(email: str) -> str:
    return (email or "").strip().lower().split("@", 1)[0]


# 旅游大学新旧域名长期并存（utm / iftm / ift），拦截同学报错比一人两号更糟，允许各自成号。
SIBLING_ALIAS_EXEMPT_SCHOOLS = frozenset({"澳门旅游大学"})


def find_sibling_account(email: str, school: str | None = None):
    """同校其他域名、相同本地名的已有账号（一人多号风险）。"""
    email = (email or "").strip().lower()
    if "@" not in email:
        return None
    school = school or get_school_from_email(email)
    if not school or school in SIBLING_ALIAS_EXEMPT_SCHOOLS:
        return None
    local = _email_local_part(email)
    if not local:
        return None
    domains = SCHOOL_DOMAINS.get(school) or []
    others = [f"{local}@{d}" for d in domains if f"{local}@{d}" != email]
    if not others:
        return None
    return User.query.filter(User.email.in_(others)).first()


def sibling_account_error(sibling: User):
    return (
        f"该学号/账号已在本平台使用邮箱 {sibling.email} 注册过。"
        f"请用该邮箱登录，勿用同校其他域名重复注册。"
    )


def login_required(f):
    @wraps(f)
    def decorated(*args, **kwargs):
        if "user_id" not in session:
            if request.is_json or request.path.startswith("/api/"):
                return api_err("err.login", 401)
            return redirect(url_for("index"))
        return f(*args, **kwargs)
    return decorated


def get_current_user():
    user_id = session.get("user_id")
    if not user_id:
        return None
    user = db.session.get(User, user_id)
    if user:
        from invite import ensure_invite_code
        if ensure_invite_code(user):
            db.session.commit()
        if session.get("shake_gift_pending"):
            from shake import apply_pending_gift
            apply_pending_gift(user)
    return user


def check_verify_fail_rate(email):
    """验证码猜错次数限制。返回是否允许再试。"""
    now = time.time()
    key = (email or "").strip().lower()
    q = _verify_fails[key]
    while q and now - q[0] > VERIFY_FAIL_WINDOW:
        q.popleft()
    return len(q) < VERIFY_FAIL_LIMIT


def record_verify_fail(email):
    _verify_fails[(email or "").strip().lower()].append(time.time())


def check_register_rate(email):
    """同一邮箱在窗口内发送验证码次数限制。返回 (ok, error_msg)。"""
    now = time.time()
    key = email.strip().lower()
    q = _register_hits[key]
    while q and now - q[0] > REGISTER_RATE_WINDOW:
        q.popleft()
    if len(q) >= REGISTER_RATE_LIMIT:
        return False, None
    q.append(now)
    return True, None


def _token_unexpired(user):
    if not user or not user.verification_token or not user.verification_sent_at:
        return False
    elapsed = (datetime.utcnow() - user.verification_sent_at).total_seconds()
    return 0 <= elapsed <= VERIFICATION_EXPIRE_SECONDS


def _seconds_since_code(user):
    if not user or not user.verification_sent_at:
        return None
    return (datetime.utcnow() - user.verification_sent_at).total_seconds()


def _code_json(user, email, *, mail_ok=False, already=False, rate_limited=False, wait=False, info=None):
    """Report actual send outcomes; production responses never expose codes."""
    if MAIL_ENABLED and not (mail_ok or already or rate_limited or wait):
        message = t_api('err.mail_quota' if info == 'mail_quota_exhausted' else 'err.mail_unavailable')
        return jsonify(ok=False, mail_sent=False, error=message, message=message), 503
    if rate_limited:
        msg = t_api("err.rate_enter", mins=REGISTER_RATE_WINDOW // 60)
    elif wait:
        msg = t_api("ok.code_wait", secs=REGISTER_RESEND_SECONDS)
    elif already:
        msg = t_api("ok.code_already")
    elif mail_ok:
        msg = t_api("ok.code_sent", email=email)
    else:
        msg = t_api("ok.code_fail", info=info or "")
    show_dev = FLASK_DEBUG and not MAIL_ENABLED
    return jsonify({
        "ok": True,
        "mail_sent": bool(mail_ok),
        "code_already_sent": bool(already or wait or rate_limited),
        "message": msg,
        "dev_token": user.verification_token if show_dev and user.verification_token else None,
    })


def _send_or_reuse_verification(user, email):
    """发验证码：未过期则复用，连点不换码；限额打满仍允许输入已发的码。"""
    if _token_unexpired(user):
        elapsed = _seconds_since_code(user) or 0
        if elapsed < REGISTER_RESEND_SECONDS:
            return _code_json(user, email, already=True, wait=True)
        ok_rate, _ = check_register_rate(email)
        if not ok_rate:
            return _code_json(user, email, already=True, rate_limited=True)
        token = user.verification_token
        previous_sent_at = user.verification_sent_at
        user.verification_sent_at = datetime.utcnow()
        db.session.commit()
        mail_ok, info = send_verification_email(email, token, get_mail_config())
        if not mail_ok:
            user.verification_sent_at = previous_sent_at
            db.session.commit()
        return _code_json(user, email, mail_ok=mail_ok, info=info)

    ok_rate, _ = check_register_rate(email)
    if not ok_rate:
        if user.verification_token:
            return _code_json(user, email, already=True, rate_limited=True)
        return api_err("err.rate", 429, mins=REGISTER_RATE_WINDOW // 60)

    token = user.generate_token()
    db.session.commit()
    mail_ok, info = send_verification_email(email, token, get_mail_config())
    if not mail_ok:
        user.verification_token = None
        user.verification_sent_at = None
        db.session.commit()
    return _code_json(user, email, mail_ok=mail_ok, info=info)


def _macau_date(dt_utc_naive: datetime | None = None) -> date:
    """UTC naive → 澳门/香港日历日（UTC+8）。"""
    utc = dt_utc_naive or datetime.utcnow()
    return (utc + timedelta(hours=8)).date()


def _logged_in_today(user: User) -> bool:
    if not user or not getattr(user, "last_login_at", None):
        return False
    return _macau_date(user.last_login_at) == _macau_date()


def _email_sent_today(user: User) -> bool:
    if not user or not user.verification_sent_at:
        return False
    return _macau_date(user.verification_sent_at) == _macau_date()


def _mark_login(user: User) -> None:
    user.last_login_at = datetime.utcnow()
    user.dormant_notice_at = None


def _cookie_secure() -> bool:
    return bool(app.config.get("SESSION_COOKIE_SECURE")) or (PUBLIC_URL or "").startswith("https://")


def _device_cookie_max_age() -> int:
    return max(1, SESSION_REMEMBER_DAYS) * 86400


def _read_device_user():
    """读本设备 7 天信任 cookie；签名无效或过期则忽略。"""
    raw = request.cookies.get(DEVICE_COOKIE_NAME)
    if not raw:
        return None
    try:
        data = _DEVICE_SERIALIZER.loads(raw, max_age=_device_cookie_max_age())
    except (BadSignature, SignatureExpired, TypeError, ValueError):
        return None
    uid = data.get("uid")
    em = (data.get("em") or "").strip().lower()
    if not uid or not em:
        return None
    user = db.session.get(User, uid)
    if not user or (user.email or "").strip().lower() != em:
        return None
    return user


def _device_trusted(user: User) -> bool:
    remembered = _read_device_user()
    return bool(
        user and remembered
        and remembered.id == user.id
        and (remembered.email or "").strip().lower() == (user.email or "").strip().lower()
    )


def _attach_remember(resp, user: User):
    """写入 7 天会话 + 设备信任 cookie（HttpOnly）。"""
    session.permanent = True
    session["user_id"] = user.id
    token = _DEVICE_SERIALIZER.dumps({"uid": user.id, "em": (user.email or "").strip().lower()})
    resp.set_cookie(
        DEVICE_COOKIE_NAME,
        token,
        max_age=_device_cookie_max_age(),
        httponly=True,
        samesite="Lax",
        secure=_cookie_secure(),
        path="/",
    )
    return resp


def _login_json(user: User, payload: dict, status: int = 200):
    _mark_login(user)
    db.session.commit()
    resp = jsonify(payload)
    resp.status_code = status
    return _attach_remember(resp, user)


LOGIN_ONCE_MSG = (
    "今日已登录过（紧急限流：每人每天仅可登录一次，以澳门时区计日）。"
    "若你仍保持登录可继续使用；退出后请明天再试。给大家带来不便，敬请谅解。"
)
EMAIL_ONCE_MSG = (
    "今日验证码已发送过，请查收学校邮箱（含垃圾箱），勿重复申请。"
    "紧急限流期间每人每天仅发一封登录验证码。"
)


def _deny_login_once_today(user: User):
    """若触发每日登录限制，返回 Flask 响应；否则 None。内测号豁免。"""
    if not LOGIN_ONCE_PER_DAY or not user:
        return None
    if _is_beta_account(user.email):
        return None
    if _logged_in_today(user):
        return api_err("err.login_once", 429)
    return None


LOOKING_FOR_VALUES = {"male", "female", "both"}


def apply_education_fields(user, data, required=False):
    """写入学历，以及愿意匹配的学历列表。required 时必须带合法 education_level。失败返回 api_err。"""
    old_level = (user.education_level or "").strip()
    had_explicit = bool(user.accepted_degrees_json)
    previous = user.accepted_degree_list() if had_explicit else None
    if required or "education_level" in data:
        level = (data.get("education_level") or "").strip()
        if level not in EDUCATION_LEVELS:
            return api_err("err.education")
        user.education_level = level
    if "accepted_degrees" in data:
        raw = data.get("accepted_degrees")
        if not isinstance(raw, list) or not user.set_accepted_degrees(raw):
            return api_err("err.accept_degrees")
    elif "allow_cross_degree" in data:
        if data.get("allow_cross_degree"):
            user.set_accepted_degrees(list(EDUCATION_LEVELS))
        elif (user.education_level or "") in EDUCATION_LEVELS:
            user.set_accepted_degrees([user.education_level])
        else:
            user.allow_cross_degree = False
            user.accepted_degrees_json = None
    else:
        new_level = (user.education_level or "").strip()
        if new_level in EDUCATION_LEVELS:
            if not had_explicit:
                if user.allow_cross_degree:
                    user.set_accepted_degrees(list(EDUCATION_LEVELS))
                else:
                    user.set_accepted_degrees([new_level])
            elif previous == [old_level] and old_level in EDUCATION_LEVELS and old_level != new_level:
                user.set_accepted_degrees([new_level])
    return None


def apply_bachelor_fields(user, data):
    """研究生的本科档次和对对方本科的要求。本科生清掉这两项。失败返回 api_err。"""
    level = (user.education_level or "").strip()
    if "bachelor_tier" not in data and "bachelor_require" not in data:
        if level not in ("master", "doctorate"):
            user.bachelor_tier = None
            user.bachelor_require_json = None
        return None
    if level not in ("master", "doctorate"):
        user.bachelor_tier = None
        user.bachelor_require_json = None
        return None
    if "bachelor_tier" in data:
        tier = (data.get("bachelor_tier") or "").strip()
        if tier and tier not in BACHELOR_TIERS:
            return api_err("err.bachelor_tier")
        user.bachelor_tier = tier or None
    if "bachelor_require" in data:
        raw = data.get("bachelor_require") or []
        if not isinstance(raw, list) or not user.set_bachelor_require(raw):
            return api_err("err.bachelor_require")
    if user.bachelor_require_list() and not (user.bachelor_tier or "").strip():
        return api_err("err.bachelor_self")
    return None


def match_quota_status(user):
    """计算冷却 / 本周额度 / 预约揭晓状态。"""
    from pool_rhythm import apply_ahead_opt_in, next_week_key

    if apply_ahead_opt_in(user):
        db.session.commit()
    used = count_new_matches_this_week(user.id)
    limit = weekly_limit_for(user)
    remaining = max(0, limit - used)
    cooldown_left = 0
    if user.last_matched_at and MATCH_COOLDOWN_HOURS > 0:
        elapsed = (datetime.utcnow() - user.last_matched_at).total_seconds()
        need = MATCH_COOLDOWN_HOURS * 3600
        if elapsed < need:
            cooldown_left = int(need - elapsed)
    nxt = next_batch_datetime()
    mode = MATCH_MODE if MATCH_MODE != "realtime" else "one_to_one"
    week = current_week_key()
    opted_in = (user.opt_in_week == week)
    upcoming = next_week_key()
    next_choice = user.next_availability if user.next_availability_week == upcoming else None
    now = datetime.now()
    # 本周是否已过揭晓时刻（周二 BATCH_MATCH_HOUR 之后）
    reveal_happened_this_week = now.weekday() > BATCH_MATCH_DAY or (
        now.weekday() == BATCH_MATCH_DAY and now.hour >= BATCH_MATCH_HOUR
    )

    active_match = Match.query.filter(
        ((Match.user1_id == user.id) | (Match.user2_id == user.id)),
        Match.active.is_(True),
    ).first()

    return {
        "weekly_limit": limit,
        "weekly_used": used,
        "weekly_remaining": remaining,
        "cooldown_hours": MATCH_COOLDOWN_HOURS,
        "cooldown_seconds_left": cooldown_left,
        "can_match_now": remaining > 0 and cooldown_left <= 0 and INSTANT_MATCH_ENABLED,
        "instant_match_enabled": INSTANT_MATCH_ENABLED,
        "next_batch_at": nxt.isoformat(timespec="minutes"),
        "next_batch_label": f"每{WEEKDAY_LABELS[BATCH_MATCH_DAY]} {BATCH_MATCH_HOUR}:00",
        "match_mode": mode,
        "week_key": week,
        "opted_in": opted_in,
        "next_availability": next_choice,
        "reveal_require_opt_in": REVEAL_REQUIRE_OPT_IN,
        "reveal_happened_this_week": reveal_happened_this_week,
        "has_active_match": bool(active_match),
        "seconds_to_reveal": max(0, int((nxt - now).total_seconds())) if not reveal_happened_this_week else 0,
        "cross_school_enabled": CROSS_SCHOOL_MATCHING_ENABLED,
        "allow_cross_school": bool(user.get_cross_schools()),
        "cross_schools": user.get_cross_schools(),
        "all_schools": list(SCHOOL_DOMAINS.keys()),
        "education_level": user.education_level if (user.education_level or "") in EDUCATION_LEVELS else None,
        "allow_cross_degree": bool(user.allow_cross_degree),
        "accepted_degrees": user.accepted_degree_list(),
        "bachelor_tier": user.bachelor_tier if (user.bachelor_tier or "") in BACHELOR_TIERS else None,
        "bachelor_require": user.bachelor_require_list(),
        "open_to_match": user.is_open_to_match(),
        "want_match_followup": bool(getattr(user, "want_match_followup", False)),
        "explain": _match_explain_text(mode),
    }


def serialize_match_payload(other, score, insight, active=True):
    """统一匹配结果 JSON。不对用户返回匹配度分数；有效配对才互见学校邮箱与附加联系方式。"""
    insight = insight or {}
    letter = get_open_letter(other.answers) if active else None
    return {
        "id": other.id if active else None,
        "name": other.name if active else "（已失效的配对）",
        "gender": other.gender if active else None,
        "age": other.age if active else None,
        "school": getattr(other, "school", None) if active else None,
        "education_level": (
            other.education_level
            if active and (getattr(other, "education_level", None) or "") in EDUCATION_LEVELS
            else None
        ),
        "email": other.email if active else None,
        "mbti": match_mbti_badge(other.answers) if active else None,
        "wechat_id": other.wechat_id if active else None,
        "bio": other.bio if active else None,
        "privacy_user": bool(active and getattr(other, "is_express", lambda: False)()),
        "open_letter": letter,
        "summary": insight.get("summary") if active else None,
        "strengths": insight.get("strengths", [])[:6] if active else [],
        "differences": insight.get("differences", [])[:4] if active else [],
        "icebreakers": insight.get("icebreakers", [])[:3] if active else [],
        "shared_tags": insight.get("shared_tags", [])[:6] if active else [],
        "differences_count": insight.get("total_differences", 0) if active else 0,
    }


def _match_explain_text(mode):
    """给开发者/用户看的通俗说明（不讲公式也能懂）。"""
    school_line = (
        "一对一：在取向互相接受、本周仍有额度的人里排序，"
        "问卷用户优先于隐私用户，同档再看问卷相似度，"
        "只给你优先级最高的 1 人；历史上配过的人双向永不再配；"
        "页面不展示匹配度分数，只给契合点与破冰话题"
        + (
            "；默认同校，跨校需双方互相勾选对方学校（双向白名单）。"
            "学历须填写；不同学历需双方都勾选愿意跨学历。"
            if CROSS_SCHOOL_MATCHING_ENABLED else "（同校）。学历须填写；不同学历需双方都勾选愿意跨学历。"
        )
    )
    return {
        "mode": mode,
        "summary": (
            school_line
            if mode in ("one_to_one", "realtime") else
            "Top-N：按相似度返回多人（调试用）。"
            if mode == "top_n" else
            "批量匈牙利：先按校配对，再跑跨校池；每人每周最多配到 1 人；结果只展示契合点，不展示分数。"
        ),
        "steps": [
            "1. 问卷答案变成双向平衡的特征向量，选左端或右端都不会天然占优势；「对我很重要」的题权重更大。",
            "2. 排序：双方填问卷 > 一方填问卷 > 双方隐私；同档再用余弦相似度（仅内部排序，不展示分数）。",
            "3. 一票否决：婚姻、孩子出现明确相反意愿，或出轨观、吸烟接受度差异过大时直接跳过。",
            "4. 择偶取向：双方都愿意匹配对方的性别才进入候选。",
            "5. 黑名单双向生效；历史上配过的人双向永不再配（含已失效的旧卡，不会复活）。",
            "6. 跨校需双方都勾选且总闸开启。",
            "7. 每人每周最多参与 1 次新匹配（发起或被配都算），不会反复抢走同一人。",
            "8. 揭晓时互见学校邮箱与附加联系方式；破冰话题帮你开口（避开出轨/婚姻等开场雷区）。",
        ],
        "why_not_many": "以前默认 Top-5 会一次出很多人，现已改为默认一对一，且每周双向各限一次。",
        "email_note": "匹配成功会尝试给你和对方发邮件；对方若是演示账号（假学校邮箱）常会失败，你的真实学校邮箱应能收到。",
    }


# ============================================================
# 页面路由
# ============================================================

@app.route("/privacy")
def privacy_page():
    """隐私政策（注册前可阅读）。"""
    return render_template("privacy.html", contact_email=CONTACT_EMAIL)


# 赞助二维码：放 static/support/<name>.<png|jpg|jpeg|webp>；缺哪个就不显示哪个
SUPPORT_QR_CANDIDATES = (
    ("wechat", "sup.wechat", "微信赞赏"),
    ("mpay", "sup.mpay", "MPay 澳门钱包"),
)


@app.route("/support")
def support_page():
    """自愿赞助（全站唯一官方赞助入口，二维码只在此出现）。"""
    qrs = []
    for name, label_key, fallback in SUPPORT_QR_CANDIDATES:
        for ext in ("png", "jpg", "jpeg", "webp"):
            rel = f"support/{name}.{ext}"
            if os.path.exists(os.path.join(app.static_folder, rel)):
                qrs.append({
                    "src": url_for("static", filename=rel),
                    "label_key": label_key,
                    "fallback": fallback,
                })
                break
    return render_template("support.html", qrs=qrs, contact_email=CONTACT_EMAIL)


@app.route("/favicon.ico")
def favicon():
    return app.send_static_file("brand/favicon.ico")


@app.route("/api/festival-gift", methods=["POST"])
def festival_gift():
    if not festival_christmas_active():
        return jsonify(ok=False), 404
    from shake import open_festival_gift
    return jsonify(open_festival_gift())


@app.get("/sw.js")
def mobile_worker():
    response = app.send_static_file("mobile-worker.js")
    response.headers["Cache-Control"] = "no-cache"
    return response


@app.get("/install")
def mobile_install():
    return render_template("mobile-install.html")


@app.get("/download/android")
def android_download():
    return redirect("https://github.com/oyj123321/campus-match/releases/latest/download/CampusMatch.apk", code=302)


@app.route("/")
def index():
    user = get_current_user()
    if user:
        if not user.email_verified:
            return redirect(url_for("verify_page"))
        if user.ready_to_match():
            return redirect(url_for("matches_page"))
        return redirect(url_for("questionnaire_page"))
    return landing_page()


@app.get("/home")
def landing_page():
    stats, total = public_join_counts()
    return render_template(
        "index.html",
        schools=SCHOOL_DOMAINS,
        school_stats=stats,
        total_users=total,
        batch_label=f"每{WEEKDAY_LABELS[BATCH_MATCH_DAY]} {BATCH_MATCH_HOUR}:00",
    )


@app.route("/verify")
def verify_page():
    user = get_current_user()
    if not user:
        return redirect(url_for("index"))
    if user.email_verified:
        if user.ready_to_match():
            return redirect(url_for("matches_page"))
        return redirect(url_for("questionnaire_page"))
    return render_template("verify.html", email=user.email)


@app.route("/questionnaire")
@login_required
def questionnaire_page():
    user = get_current_user()
    if not user.email_verified:
        return redirect(url_for("verify_page"))
    if user.gender_is_set() and user.gender_changed_at is None:
        user.gender_changed_at = datetime.utcnow()
        db.session.commit()
    return render_template(
        "questionnaire.html",
        user=user,
        questions=QUESTIONS,
        schools=list(SCHOOL_DOMAINS.keys()),
        cross_school_enabled=CROSS_SCHOOL_MATCHING_ENABLED,
        gender_locked=user.gender_is_set() and not user.gender_change_open(),
        gender_next=user.gender_next_change_date(),
    )


@app.route("/matches")
@login_required
def matches_page():
    user = get_current_user()
    if not user.email_verified:
        return redirect(url_for("verify_page"))
    # 未完成问卷也可进入：顶部/导航会醒目催填；匹配操作仍由 API 的 ready_to_match 拦截
    return render_template(
        "matches.html",
        user=user,
        quota=match_quota_status(user),
        questionnaire_incomplete=not user.ready_to_match(),
    )


@app.route("/dev/personality-themes")
def personality_themes_gallery():
    """本地预览 16 型卡片主题（仅 Debug）。"""
    if not FLASK_DEBUG:
        return "Not found", 404
    from personality import PERSONALITIES
    return render_template("personality_themes.html", personalities=PERSONALITIES)


@app.route("/dev/personality-copy-compare")
def personality_copy_compare():
    """16 型文案：吸收前（git HEAD）vs 吸收后（工作区）并排对照，仅 Debug。"""
    if not FLASK_DEBUG:
        return "Not found", 404
    import subprocess
    from pathlib import Path
    from personality import PERSONALITIES

    before = {}
    err = None
    try:
        raw = subprocess.check_output(
            ["git", "show", "HEAD:personality.py"],
            cwd=str(Path(__file__).resolve().parent),
            text=True,
            encoding="utf-8",
        )
        ns = {}
        exec(compile(raw, "personality_git_HEAD.py", "exec"), ns)  # noqa: S102
        before = ns.get("PERSONALITIES") or {}
    except Exception as exc:  # noqa: BLE001
        before = {}
        err = str(exc)

    return render_template(
        "personality_copy_compare.html",
        after=PERSONALITIES,
        before=before,
        load_error=err,
    )


@app.route("/dev/personality-compare")
def personality_style_compare():
    """花园隐士型：极简科技 vs 插画 并排对比（仅 Debug）。"""
    if not FLASK_DEBUG:
        return "Not found", 404
    from personality import PERSONALITIES
    return render_template(
        "personality_compare.html",
        p=PERSONALITIES["IFOP"],
    )


@app.route("/dev/personality-spacing")
def personality_spacing_compare():
    """花园隐士型：间距改前 vs 改后（仅 Debug）。"""
    if not FLASK_DEBUG:
        return "Not found", 404
    from personality import PERSONALITIES
    return render_template(
        "personality_spacing_compare.html",
        p=PERSONALITIES["IFOP"],
    )


@app.route("/dev/personality-export")
def personality_export_page():
    """16 型分享卡导出页（宣发截图用，仅 Debug）。?lang=tw 出繁体。"""
    if not FLASK_DEBUG:
        return "Not found", 404
    from copy import deepcopy
    from personality import PERSONALITIES, DIM_META

    lang = (request.args.get("lang") or "zh").lower()
    if lang not in ("zh", "tw"):
        lang = "zh"

    def _t(s: str) -> str:
        if lang != "tw" or not s:
            return s
        try:
            from opencc import OpenCC
            return OpenCC("s2t").convert(s)
        except Exception:
            return s

    personalities = {}
    for code, meta in PERSONALITIES.items():
        personalities[code] = {
            "name": _t(meta["name"]),
            "subtitle": _t(meta["subtitle"]),
            "traits": [_t(x) for x in meta["traits"]],
            "strength": _t(meta["strength"]),
            "match_tip": _t(meta["match_tip"]),
        }

    dim = deepcopy(DIM_META)
    if lang == "tw":
        for key in dim:
            dim[key]["label"] = _t(dim[key]["label"])
            dim[key]["high"] = (dim[key]["high"][0], _t(dim[key]["high"][1]))
            dim[key]["low"] = (dim[key]["low"][0], _t(dim[key]["low"][1]))

    def demo_bars(code: str):
        e, s, c, r = code[0], code[1], code[2], code[3]
        return [
            {
                "label": dim["expression"]["label"],
                "pct": 78 if e == "E" else 32,
                "pole": dim["expression"]["high"][1] if e == "E" else dim["expression"]["low"][1],
            },
            {
                "label": dim["rhythm"]["label"],
                "pct": 72 if s == "S" else 38,
                "pole": dim["rhythm"]["high"][1] if s == "S" else dim["rhythm"]["low"][1],
            },
            {
                "label": dim["boundary"]["label"],
                "pct": 70 if c == "C" else 35,
                "pole": dim["boundary"]["high"][1] if c == "C" else dim["boundary"]["low"][1],
            },
            {
                "label": dim["risk"]["label"],
                "pct": 74 if r == "P" else 36,
                "pole": dim["risk"]["high"][1] if r == "P" else dim["risk"]["low"][1],
            },
        ]

    ui = {
        "zh": {
            "title": "你的恋爱人格",
            "sub": "根据问卷生成，可截图分享 · 仅供娱乐",
            "traits": "核心特质",
            "strength": "关系优势：",
            "match": "你可能适合：",
            "disc": "本结果由恋爱问卷规则生成，仅供娱乐与破冰，不构成心理诊断。",
        },
        "tw": {
            "title": "你的戀愛人格",
            "sub": "根據問卷生成，可截圖分享 · 僅供娛樂",
            "traits": "核心特質",
            "strength": "關係優勢：",
            "match": "你可能適合：",
            "disc": "本結果由戀愛問卷規則生成，僅供娛樂與破冰，不構成心理診斷。",
        },
    }[lang]

    demo = {code: demo_bars(code) for code in personalities}
    return render_template(
        "personality_export.html",
        personalities=personalities,
        demo_bars=demo,
        ui=ui,
        export_lang=lang,
    )


@app.route("/dev/letter-portrait")
def letter_portrait_page():
    """歌词随笔文字侧写分享卡（私人预览，仅 Debug）。"""
    if not FLASK_DEBUG:
        return "Not found", 404
    from personality import DIM_META

    # IFOA 底色：内敛 / 随性 / 独立 / 开放；文案掺花园隐士式守候
    bars = [
        {
            "label": DIM_META["expression"]["label"],
            "pct": 28,
            "pole": DIM_META["expression"]["low"][1],
        },
        {
            "label": DIM_META["rhythm"]["label"],
            "pct": 34,
            "pole": DIM_META["rhythm"]["low"][1],
        },
        {
            "label": DIM_META["boundary"]["label"],
            "pct": 30,
            "pole": DIM_META["boundary"]["low"][1],
        },
        {
            "label": DIM_META["risk"]["label"],
            "pct": 42,
            "pole": DIM_META["risk"]["low"][1],
        },
    ]
    return render_template(
        "letter_portrait.html",
        bars=bars,
        traits=[
            "以沟通为爱的功课——要正视、要触碰，不轻轻带过",
            "羊群外仍渴望并肩：独山上山很自由，翻山后也想有人同享",
            "苦中带甜的余韵：不写非黑即白，记苦是为了来日回甘",
            "敬纯粹，也怕爱的重量——会风险评估，仍向往不计较得失的靠近",
        ],
        strength="能把感受写成可被触碰的文字；独立完整，不靠关系填空；一旦靠近会认真谈。",
        match_tip="愿意互相触碰、接得住深情又不急着入账的人——轻声靠近，不侵入她的氧。",
    )


# ============================================================
# Auth API
# ============================================================

@app.route("/api/register", methods=["POST"])
def api_register():
    data = request.get_json() or {}
    email = (data.get("email") or "").strip().lower()

    if not email or "@" not in email:
        return api_err("err.email_invalid")

    if not data.get("privacy_accepted"):
        return api_err("err.privacy")

    school = get_school_from_email(email)
    if not school:
        sep = ", " if request_lang() in ("en", "pt") else "、"
        return api_err("err.school", schools=sep.join(SCHOOL_DOMAINS.keys()))

    # 同校同本地名只允许一个账号（兼容多域名时防一人多号）
    sibling = find_sibling_account(email, school)
    if sibling:
        if _must_should_migrate_to_student_domain(email, sibling):
            taken = User.query.filter_by(email=email).first()
            if taken:
                return api_err("err.sibling", 409, email=taken.email)
            sibling.email = email
            db.session.commit()
        else:
            return api_err("err.sibling", 409, email=sibling.email)

    # 科大新号：学号必须用 student.must.edu.mo（Outlook 网页邮箱）；已有 @must.edu.mo 账号仍可登录
    if _must_new_student_needs_outlook_domain(email):
        existing = User.query.filter_by(email=email).first()
        if not existing:
            return api_err("err.must_student_mail")

    with _email_locks[email]:
        user = User.query.filter_by(email=email).first()
        if not user:
            user = User(email=email, school=school)
            db.session.add(user)
            db.session.flush()
            enroll_new_user(user)

        from invite import bind_invite, ensure_invite_code
        ensure_invite_code(user)
        bind_invite(user, data.get("invite_code"))

        # 同设备 7 天内已验证过：免验证码、不吃发码限流、也不吃「每天只能登一次」
        if user.email_verified and _device_trusted(user):
            return _login_json(user, {
                "ok": True,
                "mail_sent": False,
                "direct_login": True,
                "remembered": True,
                "message": t_api("ok.device_login"),
            })

        denied = _deny_login_once_today(user)
        if denied:
            return denied

        # 内测号：免邮件，注册后直接登录（验证码随便填也能进）
        if _is_beta_account(email):
            user.verification_token = None
            user.email_verified = True
            return _login_json(user, {
                "ok": True,
                "mail_sent": False,
                "beta_skip_verify": True,
                "message": t_api("ok.beta_login", email=email),
                "dev_token": "任意",
            })

        # 未验证或换设备：当天已发过验证码则不再发信，但仍放行进验证步骤
        if LOGIN_ONCE_PER_DAY and _email_sent_today(user):
            return _code_json(user, email, already=True)

        return _send_or_reuse_verification(user, email)


def _is_beta_account(email: str) -> bool:
    """内测号：本地部分为 beta/cmtest/test + 数字，如 cmtest01@um.edu.mo。免真邮件。"""
    local = (email or "").split("@", 1)[0].lower()
    for prefix in ("cmtest", "beta", "test"):
        if local.startswith(prefix) and local[len(prefix):].isdigit():
            return True
    return False


@app.route("/api/verify", methods=["POST"])
def api_verify():
    data = request.get_json() or {}
    email = (data.get("email") or "").strip().lower()
    token = (data.get("token") or "").strip().upper()

    if not email:
        return api_err("err.email_empty")

    user = User.query.filter_by(email=email).first()
    if not user:
        return api_err("err.user_missing", 404)

    if user.email_verified and _device_trusted(user):
        return _login_json(user, {
            "ok": True,
            "direct_login": True,
            "remembered": True,
            "message": t_api("ok.device_login"),
        })

    denied = _deny_login_once_today(user)
    if denied:
        return denied

    beta = _is_beta_account(email)
    # 内测号：任意验证码（可空）直接登录
    if beta:
        sibling = find_sibling_account(email, user.school)
        if sibling and sibling.email_verified and sibling.id != user.id:
            return api_err("err.sibling", 409, email=sibling.email)
        user.email_verified = True
        user.verification_token = None
        return _login_json(user, {"ok": True, "message": t_api("ok.beta_in")})

    if not token:
        return api_err("err.email_token_empty")

    if not check_verify_fail_rate(email):
        return api_err("err.rate_verify", 429, mins=VERIFY_FAIL_WINDOW // 60)

    if not user.verification_token or user.verification_token != token:
        record_verify_fail(email)
        return api_err("err.token_bad")

    if user.verification_sent_at:
        elapsed = (datetime.utcnow() - user.verification_sent_at).total_seconds()
        if elapsed > VERIFICATION_EXPIRE_SECONDS:
            return api_err("err.token_expired")

    # 验证落库前再拦一次，防止并发双号同时过验证
    sibling = find_sibling_account(email, user.school)
    if sibling and sibling.email_verified and sibling.id != user.id:
        return api_err("err.sibling", 409, email=sibling.email)

    user.email_verified = True
    user.verification_token = None
    from invite import try_redeem_invite
    try_redeem_invite(user)
    return _login_json(user, {"ok": True, "message": t_api("ok.verified")})


@app.route("/api/resend-verification", methods=["POST"])
def api_resend_verification():
    data = request.get_json() or {}
    email = (data.get("email") or "").strip().lower()

    if not email:
        return api_err("err.email_empty")

    with _email_locks[email]:
        user = User.query.filter_by(email=email).first()
        if not user:
            return api_err("err.user_missing", 404)

        if user.email_verified and _device_trusted(user):
            return _login_json(user, {
                "ok": True,
                "direct_login": True,
                "remembered": True,
                "message": t_api("ok.device_login"),
            })

        denied = _deny_login_once_today(user)
        if denied:
            return denied

        if user.email_verified and not _is_beta_account(email):
            return jsonify({"ok": True, "message": t_api("ok.already_verified")})

        if _is_beta_account(email):
            user.verification_token = None
            user.email_verified = True
            return _login_json(user, {
                "ok": True,
                "beta_skip_verify": True,
                "dev_token": "任意",
                "message": t_api("ok.beta_any_code"),
            })

        if LOGIN_ONCE_PER_DAY and _email_sent_today(user):
            return _code_json(user, email, already=True)

        return _send_or_reuse_verification(user, email)


# ============================================================
# 问卷 API
# ============================================================


@app.route("/api/express-profile", methods=["POST"])
@login_required
def api_express_profile():
    """隐私模式：昵称 + 性别/取向 + 一段话进池；微信可选。"""
    user = get_current_user()
    if not user.email_verified:
        return api_err("err.need_verify")
    data = request.get_json() or {}
    name = (data.get("name") or "").strip()
    gender = (data.get("gender") or "").strip()
    looking_for = (data.get("looking_for") or "").strip()
    bio = (data.get("bio") or "").strip()
    if not name:
        return api_err("err.express_name")
    if gender not in ("male", "female") or looking_for not in LOOKING_FOR_VALUES:
        return api_err("err.need_gender")
    gender_error = user.apply_gender(gender)
    if gender_error:
        db.session.commit()
        return api_err(gender_error, date=user.gender_next_change_date() or "")
    if len(bio) < EXPRESS_BIO_MIN:
        return api_err("err.express_bio", n=EXPRESS_BIO_MIN)
    age_error = apply_age_fields(user, data)
    if age_error:
        return api_err(age_error)
    edu_err = apply_education_fields(user, data, required=True)
    if edu_err:
        return edu_err
    bach_err = apply_bachelor_fields(user, data)
    if bach_err:
        return bach_err
    if "education_level" in data or "accepted_degrees" in data or "allow_cross_degree" in data:
        deactivate_filled_degree_violations(user)
    if "bachelor_tier" in data or "bachelor_require" in data or "education_level" in data:
        deactivate_bachelor_violations(user)
    user.name = name[:32]
    user.looking_for = looking_for
    user.bio = bio[:800]
    contact = (data.get("wechat_id") or "").strip()
    user.wechat_id = contact[:120] if contact else user.wechat_id
    if "cross_schools" in data:
        raw = data.get("cross_schools") or []
        if not isinstance(raw, list):
            return api_err("err.cross_list")
        if CROSS_SCHOOL_MATCHING_ENABLED:
            user.set_cross_schools(raw)
        else:
            user.set_cross_schools([])
    if "open_to_match" in data:
        set_pool_participation(user, bool(data.get("open_to_match")))
    vec, _ = build_express_vector(user.bio)
    user.feature_vector = vec
    user.profile_mode = "privacy"
    from invite import try_redeem_invite
    from pool_rhythm import grant_debut_week
    try_redeem_invite(user)
    grant_debut_week(user)
    db.session.commit()
    return jsonify({"ok": True, "message": t_api("ok.express_saved"), "user": user.to_dict()})


@app.route("/api/questionnaire", methods=["GET", "POST"])
@login_required
def api_questionnaire():
    """获取问卷题目 / 提交答案"""
    user = get_current_user()

    if request.method == "GET":
        return jsonify({
            "ok": True,
            "questions": QUESTIONS,
            "answers": user.answers,
            "important_qids": list(user.important_qids),
            "completed": user.questionnaire_completed(),
            "profile_mode": "privacy" if user.is_express() else "full",
        })

    # POST: 提交答案 + 生成特征向量
    data = request.get_json() or {}
    age_error = apply_age_fields(user, data, required=True)
    if age_error:
        return api_err(age_error)
    answers_raw = data.get("answers", {})
    if not isinstance(answers_raw, dict):
        return api_err("err.answers_format")
    valid_qids = {q["id"] for q in QUESTIONS}
    important_qids = set()
    for raw_qid in data.get("important_qids", []):
        try:
            qid = int(raw_qid)
        except (TypeError, ValueError):
            continue
        if qid in valid_qids:
            # 自由留言题不参与「很重要」加权
            qmeta = next((x for x in QUESTIONS if x["id"] == qid), None)
            if qmeta and qmeta.get("type") == "text":
                continue
            important_qids.add(qid)

    # 转换：前端传来的都是字符串键，统一成 int 键
    answers = {}
    for q in QUESTIONS:
        qid_str = str(q["id"])
        val = answers_raw.get(qid_str, answers_raw.get(q["id"]))
        if val is None:
            continue
        if q["type"] == "scale":
            try:
                answers[q["id"]] = max(1, min(5, int(val)))
            except (ValueError, TypeError):
                pass
        elif q["type"] == "multi":
            if isinstance(val, list):
                # 只保留合法选项，避免脏数据进入特征向量
                allowed = set(q.get("options") or [])
                clean = list(dict.fromkeys(x for x in val if x in allowed))
            elif isinstance(val, str):
                allowed = set(q.get("options") or [])
                parts = [x.strip() for x in val.replace("，", ",").split(",") if x.strip()]
                clean = list(dict.fromkeys(x for x in parts if x in allowed))
            else:
                clean = []

            # “不玩/不运动/暂不确定”等选项与其它选项互斥。
            exclusive = set(q.get("exclusive_options") or [])
            chosen_exclusive = next((x for x in clean if x in exclusive), None)
            answers[q["id"]] = [chosen_exclusive] if chosen_exclusive else clean
        elif q["type"] == "text":
            text = val if isinstance(val, str) else ("" if val is None else str(val))
            text = text.strip()
            max_len = int(q.get("max_length") or 2000)
            if text:
                answers[q["id"]] = text[:max_len]

    missing = []
    for q in QUESTIONS:
        if q.get("optional") or q["type"] == "text":
            continue
        val = answers.get(q["id"])
        if q["type"] == "scale" and val is None:
            missing.append(q["id"])
        elif q["type"] == "multi" and not val:
            missing.append(q["id"])
    if missing:
        required_n = sum(1 for q in QUESTIONS if not q.get("optional") and q["type"] != "text")
        return api_err(
            "err.answers_missing",
            n=required_n,
            ids=", ".join("Q" + str(x) for x in missing),
        )

    # 构建特征向量
    vec, dim_names = build_feature_vector(answers, important_qids)

    # 保存
    user.answers = answers
    user.feature_vector = vec
    user.important_qids = important_qids

    # 同时更新兴趣标签（从 multi 题中提取，去重）
    UserTag.query.filter_by(user_id=user.id).delete()
    seen_tags = set()
    for q in QUESTIONS:
        if q["type"] == "multi" and q["id"] in answers:
            for opt in answers[q["id"]]:
                if opt not in seen_tags:
                    seen_tags.add(opt)
                    db.session.add(UserTag(user_id=user.id, tag=opt))

    personality = build_love_personality(answers)
    user.mbti_report = personality
    user.profile_mode = "full"

    from invite import try_redeem_invite
    from pool_rhythm import grant_debut_week
    try_redeem_invite(user)
    grant_debut_week(user)
    db.session.commit()

    return jsonify({
        "ok": True,
        "message": t_api("ok.survey_saved"),
        "vector_dim": len(vec),
        "completed": user.questionnaire_completed(),
        "personality": personality,
        "mbti": personality,  # 兼容旧前端字段名
    })


# ============================================================
# 匹配 API
# ============================================================

@app.route("/api/match/status", methods=["GET"])
@login_required
def api_match_status():
    user = get_current_user()
    return jsonify({"ok": True, "quota": match_quota_status(user)})


@app.route("/api/me/mbti", methods=["GET"])
@login_required
def api_me_mbti():
    """恋爱人格报告（存 mbti_json）；旧 MBTI 缓存会按答案重算覆盖。"""
    user = get_current_user()
    if not user.answers:
        return api_err("err.need_questionnaire")
    report = user.mbti_report
    if not report or report.get("kind") != "love_personality":
        report = build_love_personality(user.answers)
        user.mbti_report = report
        db.session.commit()
    return jsonify({"ok": True, "mbti": report, "personality": report})


@app.route("/api/match", methods=["POST"])
@login_required
def api_match():
    """触发匹配（实时模式或批量模式）"""
    user = get_current_user()

    if not user.ready_to_match():
        if not user.email_verified:
            return api_err("err.need_verify")
        if not user.gender or user.looking_for not in LOOKING_FOR_VALUES:
            return api_err("err.need_gender")
        if not user.education_known() and not user.is_legacy_degree_user():
            return api_err("err.education")
        if user.is_express():
            return api_err("err.profile_incomplete")
        if not user.questionnaire_completed() or not user.feature_vector:
            return api_err("err.need_survey_submit")
        if not user.wechat_id:
            return api_err("err.need_wechat")
        return api_err("err.profile_incomplete")

    if not user.is_open_to_match():
        body, status = api_err("err.match_closed", 403)
        payload = body.get_json()
        payload["quota"] = match_quota_status(user)
        return jsonify(payload), status

    if not INSTANT_MATCH_ENABLED:
        body, status = api_err("err.weekly_only", 403)
        payload = body.get_json()
        payload["quota"] = match_quota_status(user)
        return jsonify(payload), status

    quota = match_quota_status(user)
    if quota["cooldown_seconds_left"] > 0:
        mins = max(1, quota["cooldown_seconds_left"] // 60)
        body, status = api_err("err.cooldown", 429, mins=mins, hours=MATCH_COOLDOWN_HOURS)
        payload = body.get_json()
        payload["quota"] = quota
        return jsonify(payload), status
    if quota["weekly_remaining"] <= 0:
        body, status = api_err(
            "err.weekly_cap", 429,
            n=quota["weekly_limit"], when=quota["next_batch_label"],
        )
        payload = body.get_json()
        payload["quota"] = quota
        return jsonify(payload), status

    # 通过冷却/周额度检查后立即落库冷却：失败也算一次尝试，防刷「暂未配对」邮件
    touch_instant_match_cooldown(user)

    if MATCH_DELAY_SECONDS > 0:
        time.sleep(MATCH_DELAY_SECONDS)

    mode = MATCH_MODE
    # 兼容旧配置名 realtime → one_to_one
    if mode == "realtime":
        mode = "one_to_one"

    pool_q_size_hint = User.query.filter(
        User.email_verified == True,
        User.feature_vector_json.isnot(None),
        User.gender.isnot(None),
    )
    if not (CROSS_SCHOOL_MATCHING_ENABLED and user.get_cross_schools()):
        pool_q_size_hint = pool_q_size_hint.filter(User.school == user.school)
    pool_size = pool_q_size_hint.count()
    candidates = eligible_candidates(user)

    if not candidates:
        msg = t_api("match.none_orient")
        if CROSS_SCHOOL_MATCHING_ENABLED and not user.get_cross_schools():
            msg += t_api("match.none_orient_cross")
        mail_ok, mail_info = notify_no_match(user, reason=msg)
        return jsonify({
            "ok": True,
            "matches": [],
            "message": msg,
            "total_candidates": 0,
            "pool_size": pool_size,
            "mail_sent": mail_ok,
            "mail_info": str(mail_info)[:120] if mail_info else None,
            "quota": match_quota_status(user),
            "explain": _match_explain_text(mode),
            "note": t_api("match.note"),
        })

    if mode == "batch":
        all_users = candidates + [user]
        results = batch_match_school(
            all_users,
            filter_same_gender=True,
            previous_pairs=previous_pair_keys([u.id for u in all_users]),
            pair_filter=allocation_compatible, min_score=MATCH_MIN_SCORE,
        )
        my_matches = [
            (a if b.id == user.id else b, s)
            for a, b, s in results
            if (a.id == user.id or b.id == user.id) and s >= MATCH_MIN_SCORE
        ]
        max_save = 1
    else:
        # 过门槛的候选按优先级交给 persist；硬性底线冲突时跳过并试下一个。
        # one_to_one：最终只落库 1 人；top_n：可多人（调试）。
        if mode == "top_n":
            top_n = max(1, MATCH_TOP_N)
            max_save = top_n
        else:
            top_n = max(len(candidates), 1)
            max_save = 1
        my_matches = real_time_match(
            user, candidates, top_n=top_n, min_score=MATCH_MIN_SCORE,
            previous_partner_ids=previous_partner_ids(user.id),
        )

    if not my_matches:
        msg = t_api("match.none_fit")
        mail_ok, mail_info = notify_no_match(user, reason=msg)
        return jsonify({
            "ok": True,
            "matches": [],
            "message": msg,
            "total_candidates": len(candidates),
            "pool_size": pool_size,
            "mail_sent": mail_ok,
            "mail_info": str(mail_info)[:120] if mail_info else None,
            "quota": match_quota_status(user),
            "explain": _match_explain_text(mode),
            "note": t_api("match.note"),
        })

    summary = persist_user_matches(
        user, my_matches, mode, get_mail_config(),
        weekly_new_limit=MATCH_WEEKLY_NEW_LIMIT,
        max_save=max_save,
    )
    saved = summary["saved"]

    if not saved:
        db_only = (
            summary.get("dealbreaker_skipped")
            and not summary.get("partner_quota_skipped")
            and not summary.get("low_score_skipped")
            and not summary.get("quota_skipped")
        )
        if db_only:
            msg = t_api("match.fail_db")
        else:
            parts = []
            if summary.get("partner_quota_skipped"):
                parts.append(t_api("match.rs.partner"))
            if summary.get("low_score_skipped"):
                parts.append(t_api("match.rs.score"))
            if summary.get("dealbreaker_skipped"):
                parts.append(t_api("match.rs.db"))
            if summary.get("quota_skipped"):
                parts.append(t_api("match.rs.quota"))
            reason = "；".join(parts) if parts else t_api("match.rs.none")
            if request_lang() in ("en", "pt"):
                reason = "; ".join(parts) if parts else t_api("match.rs.none")
            msg = t_api("match.fail", reason=reason)
        mail_ok, mail_info = notify_no_match(user, reason=msg)
        return jsonify({
            "ok": True,
            "matches": [],
            "message": msg,
            "total_candidates": len(candidates),
            "dealbreaker_skipped": summary["dealbreaker_skipped"],
            "quota_skipped": summary["quota_skipped"],
            "partner_quota_skipped": summary.get("partner_quota_skipped", 0),
            "low_score_skipped": summary.get("low_score_skipped", 0),
            "mail_sent": mail_ok,
            "mail_info": str(mail_info)[:120] if mail_info else None,
            "quota": match_quota_status(user),
            "explain": _match_explain_text(mode),
            "note": t_api("match.note"),
        })

    return jsonify({
        "ok": True,
        "mode": mode,
        "matches": [
            serialize_match_payload(u, s, insight, active=True)
            for u, s, insight in saved
        ],
        "total_candidates": len(candidates),
        "dealbreaker_skipped": summary["dealbreaker_skipped"],
        "updated_existing": summary["updated_existing"],
        "newly_notified": summary["newly_notified"],
        "quota_skipped": summary["quota_skipped"],
        "partner_quota_skipped": summary.get("partner_quota_skipped", 0),
        "low_score_skipped": summary.get("low_score_skipped", 0),
        "mail_ok_count": summary["mail_ok_count"],
        "mail_fail_count": summary["mail_fail_count"],
        "mail_details": summary.get("mail_details", []),
        "quota": match_quota_status(user),
        "explain": _match_explain_text(mode),
        "note": t_api("match.note"),
    })


@app.route("/api/match/opt-in", methods=["POST", "DELETE"])
@login_required
def api_match_opt_in():
    """预约 / 取消本周批量匹配。"""
    user = get_current_user()
    if not user.ready_to_match():
        return api_err("err.need_ready_optin")
    if not user.is_open_to_match():
        body, status = api_err("err.need_open_optin", 403)
        payload = body.get_json()
        payload["quota"] = match_quota_status(user)
        return jsonify(payload), status

    week = current_week_key()
    if request.method == "DELETE":
        if user.opt_in_week == week:
            user.opt_in_week = None
            db.session.commit()
        return jsonify({"ok": True, "opted_in": False, "quota": match_quota_status(user)})

    user.opt_in_week = week
    user.dormant_notice_at = None
    db.session.commit()
    return jsonify({
        "ok": True,
        "opted_in": True,
        "week_key": week,
        "message": t_api("ok.optin", when=match_quota_status(user)["next_batch_label"]),
        "quota": match_quota_status(user),
    })


@app.route("/api/match/next-availability", methods=["POST"])
@login_required
def api_match_next_availability():
    """下周有空吗：有则预先预约，无则下周不进，再说则下周仍要自己点。"""
    from pool_rhythm import set_next_availability

    user = get_current_user()
    if not user.ready_to_match():
        return api_err("err.need_ready_optin")
    if not user.is_open_to_match():
        body, status = api_err("err.need_open_optin", 403)
        payload = body.get_json()
        payload["quota"] = match_quota_status(user)
        return jsonify(payload), status

    choice = (request.get_json(silent=True) or {}).get("choice") or request.form.get("choice")
    if choice not in ("yes", "no", "later"):
        return api_err("err.bad_request", 400)
    set_next_availability(user, choice)
    db.session.commit()
    return jsonify({"ok": True, "next_availability": choice, "quota": match_quota_status(user)})


@app.route("/api/matches", methods=["GET"])
@login_required
def api_get_matches():
    """默认只返回当前有效配对（一对一）；?all=1 可看已失效历史（不含微信号）。"""
    user = get_current_user()
    show_all = request.args.get("all") in ("1", "true", "yes")

    n_deg = deactivate_filled_degree_violations(user)
    n_bach = deactivate_bachelor_violations(user)
    if n_deg or n_bach:
        db.session.commit()

    q = Match.query.filter(
        (Match.user1_id == user.id) | (Match.user2_id == user.id)
    )
    if not show_all:
        q = q.filter(Match.active.is_(True))
    records = q.order_by(Match.created_at.desc(), Match.score.desc()).all()

    results = []
    for m in records:
        other = m.user2 if m.user1_id == user.id else m.user1
        insight = json.loads(m.insight_json) if m.insight_json else {}
        # 空破冰或旧人机模板：重算一次并回写（仅 stale 时写，避免每请求都写）
        from icebreakers import is_stale_icebreaker_list
        ice = insight.get("icebreakers") or []
        needs_regen = is_stale_icebreaker_list(ice)
        if m.active and needs_regen:
            insight = get_compatibility_insight(
                user.feature_vector, other.feature_vector,
                user.answers, other.answers,
                score=m.score,
                seed=(m.user1_id, m.user2_id),
                my_school=user.school, their_school=other.school,
            )
            m.insight_json = json.dumps(insight, ensure_ascii=False)
            db.session.commit()
        item = serialize_match_payload(other, m.score, insight, active=bool(m.active))
        item["matched_at"] = m.created_at.isoformat() if m.created_at else None
        item["mode"] = m.mode
        item["notified"] = bool(m.notified)
        item["active"] = bool(m.active)
        results.append(item)

    return jsonify({
        "ok": True,
        "matches": results,
        "quota": match_quota_status(user),
        "note": t_api("match.list_note"),
    })


# ============================================================
# 用户信息 API
# ============================================================

@app.route("/api/me", methods=["GET", "PUT", "DELETE"])
@login_required
def api_me():
    user = get_current_user()

    if request.method == "GET":
        return jsonify({"ok": True, "user": user.to_dict()})

    if request.method == "DELETE":
        data = request.get_json(silent=True) or {}
        confirm = (data.get("confirm_email") or "").strip().lower()
        if not confirm or confirm != (user.email or "").lower():
            return api_err("err.delete_confirm")
        email = user.email
        db.session.add(AccountDeletion(
            school=user.school if user.email_verified else None,
            verified=bool(user.email_verified),
        ))
        _purge_user_account(user)
        db.session.commit()
        session.clear()
        print(f"[CampusMatch] self-delete account: {email}")
        return jsonify({"ok": True, "message": t_api("ok.deleted")})

    # PUT: 更新基本信息（不含问卷）
    data = request.get_json() or {}
    gender = (data.get("gender") or "").strip()
    if gender in ("male", "female"):
        gender_error = user.apply_gender(gender)
        if gender_error:
            db.session.commit()
            return api_err(gender_error, date=user.gender_next_change_date() or "")
    age_error = apply_age_fields(user, data, required=("age" in data and not user.is_express()))
    if age_error:
        return api_err(age_error)
    user.name = (data.get("name") or "").strip() or user.name
    looking_for = (data.get("looking_for") or "").strip()
    if looking_for in LOOKING_FOR_VALUES:
        user.looking_for = looking_for
    edu_err = apply_education_fields(user, data, required=False)
    if edu_err:
        return edu_err
    bach_err = apply_bachelor_fields(user, data)
    if bach_err:
        return bach_err
    if "education_level" in data or "allow_cross_degree" in data or "accepted_degrees" in data:
        deactivate_filled_degree_violations(user)
    if "bachelor_tier" in data or "bachelor_require" in data or "education_level" in data:
        deactivate_bachelor_violations(user)
    contact = (data.get("wechat_id") or "").strip()
    if "wechat_id" in data:
        if not contact and not user.is_express():
            return api_err("err.wechat_required")
        user.wechat_id = contact[:120] if contact else None
    if "bio" in data:
        bio = (data.get("bio") or "").strip()
        if user.is_express() and len(bio) < EXPRESS_BIO_MIN:
            return api_err("err.express_bio", n=EXPRESS_BIO_MIN)
        if bio:
            user.bio = bio[:800]
    if "cross_schools" in data:
        raw = data.get("cross_schools")
        if raw is None:
            raw = []
        if not isinstance(raw, list):
            return api_err("err.cross_list")
        if not CROSS_SCHOOL_MATCHING_ENABLED:
            user.set_cross_schools([])
        else:
            user.set_cross_schools(raw)
    elif "allow_cross_school" in data:
        # 兼容旧前端：true = 勾选除本校外全部学校
        if data.get("allow_cross_school") and CROSS_SCHOOL_MATCHING_ENABLED:
            user.set_cross_schools([s for s in SCHOOL_DOMAINS.keys() if s != user.school])
        else:
            user.set_cross_schools([])
    if "open_to_match" in data:
        set_pool_participation(user, bool(data.get("open_to_match")))
    if "want_match_followup" in data:
        user.want_match_followup = bool(data.get("want_match_followup"))
    from invite import try_redeem_invite
    from pool_rhythm import grant_debut_week
    try_redeem_invite(user)
    grant_debut_week(user)
    db.session.commit()
    return jsonify({"ok": True, "user": user.to_dict()})


def _purge_user_account(user):
    """删除用户及其配对、拉黑、标签。调用方负责 commit / 清 session。"""
    uid = user.id
    purge_community(uid)
    purge_roommates(uid)
    PoolEvent.query.filter_by(user_id=uid).delete(synchronize_session=False)
    WeeklyParticipation.query.filter_by(user_id=uid).delete(synchronize_session=False)

    from models import ProductJourney
    ProductJourney.query.filter_by(user_id=uid).delete(synchronize_session=False)
    Match.query.filter((Match.user1_id == uid) | (Match.user2_id == uid)).delete(synchronize_session=False)
    Blocklist.query.filter(
        (Blocklist.user_id == uid) | (Blocklist.blocked_user_id == uid)
    ).delete(synchronize_session=False)
    UserReport.query.filter(
        (UserReport.reporter_id == uid) | (UserReport.target_id == uid)
    ).delete(synchronize_session=False)
    UserTag.query.filter_by(user_id=uid).delete(synchronize_session=False)
    db.session.delete(user)


@app.route("/api/me/pause", methods=["POST"])
@login_required
def api_me_pause():
    """关闭参与匹配（先暂停）。可选附带退出原因。"""
    user = get_current_user()
    data = request.get_json(silent=True) or {}
    code = (data.get("reason_code") or "").strip()
    note = (data.get("reason_note") or "").strip()[:280]
    if code and code not in EXIT_REASON_CODES:
        return api_err("err.exit_reason")
    set_pool_participation(user, False)
    if code:
        user.exit_reason_code = code
        user.exit_reason_note = note or None
        user.exit_reason_at = datetime.utcnow()
        record_exit_feedback(user, code, note)
    db.session.commit()
    return jsonify({
        "ok": True,
        "open_to_match": False,
        "message": t_api("ok.paused"),
        "quota": match_quota_status(user),
    })


@app.route("/api/me/exit-feedback", methods=["POST"])
@login_required
def api_me_exit_feedback():
    """暂停后可选提交退出原因（可跳过）。"""
    user = get_current_user()
    data = request.get_json(silent=True) or {}
    code = (data.get("reason_code") or "").strip()
    note = (data.get("reason_note") or "").strip()[:280]
    if not code:
        return api_err("err.exit_reason")
    if code not in EXIT_REASON_CODES:
        return api_err("err.exit_reason")
    user.exit_reason_code = code
    user.exit_reason_note = note or None
    user.exit_reason_at = datetime.utcnow()
    record_exit_feedback(user, code, note)
    db.session.commit()
    return jsonify({"ok": True, "message": t_api("ok.exit_feedback")})


@app.route("/api/users/search", methods=["GET"])
@login_required
def api_users_search():
    """按昵称或邮箱精确搜索可拉黑对象（不返回联系方式）。"""
    user = get_current_user()
    if not user.ready_to_match():
        return api_err("err.need_ready_optin")
    q = (request.args.get("q") or "").strip()
    if "@" in q:
        if len(q) < 5:
            return api_err("err.search_q")
    elif len(q) < 2:
        return api_err("err.search_q")

    query = User.query.filter(
        User.id != user.id,
        User.email_verified == True,
        User.name.isnot(None),
    )
    if "@" in q:
        query = query.filter(User.email == q.lower())
    else:
        query = query.filter(User.name.ilike(f"%{q}%"))
        # 默认同校；开了跨校总闸则全库可搜（仍需点选确认）
        if not CROSS_SCHOOL_MATCHING_ENABLED:
            query = query.filter(User.school == user.school)

    rows = query.order_by(User.school, User.name).limit(20).all()
    blocked = {r.blocked_user_id for r in Blocklist.query.filter_by(user_id=user.id).all()}
    reported = {
        r.target_id for r in UserReport.query.filter(
            UserReport.reporter_id == user.id,
            UserReport.status != "dismissed",
        ).all()
    }
    return jsonify({
        "ok": True,
        "results": [
            {
                "id": u.id,
                "name": u.name,
                "school": u.school,
                "gender": u.gender,
                "already_blocked": u.id in blocked,
                "already_reported": u.id in reported,
            }
            for u in rows
        ],
    })


@app.route("/api/blocklist", methods=["GET", "POST", "DELETE"])
@login_required
def api_blocklist():
    """黑名单：GET 列表；POST 添加；DELETE 移除。"""
    user = get_current_user()

    if request.method == "GET":
        rows = Blocklist.query.filter_by(user_id=user.id).order_by(Blocklist.created_at.desc()).all()
        items = []
        for r in rows:
            other = r.blocked
            items.append({
                "id": other.id if other else r.blocked_user_id,
                "name": other.name if other else "（已注销）",
                "school": other.school if other else None,
                "gender": other.gender if other else None,
                "blocked_at": r.created_at.isoformat() if r.created_at else None,
            })
        return jsonify({"ok": True, "blocklist": items})

    data = request.get_json(silent=True) or {}
    target_id = data.get("user_id") or request.args.get("user_id")
    try:
        target_id = int(target_id)
    except (TypeError, ValueError):
        return api_err("err.block_pick")

    if target_id == user.id:
        return api_err("err.block_self")

    target = User.query.get(target_id)
    if not target or not target.email_verified:
        return api_err("err.user_missing", 404)

    if request.method == "DELETE":
        Blocklist.query.filter_by(user_id=user.id, blocked_user_id=target_id).delete()
        db.session.commit()
        return jsonify({"ok": True, "blocked": False})

    existing = Blocklist.query.filter_by(user_id=user.id, blocked_user_id=target_id).first()
    if not existing:
        db.session.add(Blocklist(user_id=user.id, blocked_user_id=target_id))

    # 若有有效配对，降为 inactive（不再展示对方微信）
    active = Match.query.filter(
        ((Match.user1_id == user.id) & (Match.user2_id == target_id)) |
        ((Match.user1_id == target_id) & (Match.user2_id == user.id)),
        Match.active.is_(True),
    ).all()
    for m in active:
        m.active = False

    db.session.commit()
    return jsonify({
        "ok": True,
        "blocked": True,
        "message": t_api("ok.blocked", name=target.name or target.email),
        "deactivated_matches": len(active),
    })


@app.route("/api/reports", methods=["POST"])
@login_required
def api_reports():
    """举报一位同学。每次都会出现在管理后台；超过 3 位不同同学的未驳回举报会停用 7 天。"""
    user = get_current_user()
    if not user.email_verified:
        return api_err("err.login", 403)
    data = request.get_json(silent=True) or {}
    try:
        target_id = int(data.get("user_id"))
    except (TypeError, ValueError):
        return api_err("err.report_pick")
    target = User.query.get(target_id)
    if not target:
        return api_err("err.user_missing", 404)
    try:
        file_report(user, target, data.get("reason"))
    except ReportError as exc:
        status = 404 if exc.key == "err.user_missing" else 400
        return api_err(exc.key, status)
    db.session.commit()
    return jsonify({"ok": True, "message": t_api("ok.reported")})


@app.route("/api/logout", methods=["POST"])
def api_logout():
    """退出当前会话。设备信任 cookie 保留 7 天，再输入同一邮箱可免验证码。"""
    session.clear()
    return jsonify({"ok": True})


@app.route("/api/health", methods=["GET"])
def api_health():
    """运维探活"""
    try:
        db.session.execute(text("SELECT 1"))
        db_ok = True
    except Exception:
        db_ok = False
    return jsonify({
        "ok": db_ok,
        "service": "campus-match",
        "mail_enabled": MAIL_ENABLED,
        "match_mode": MATCH_MODE,
        "debug": FLASK_DEBUG,
        "next_batch_at": next_batch_datetime().isoformat(timespec="minutes"),
        "batch_scheduler": BATCH_SCHEDULER_ENABLED,
    }), (200 if db_ok else 503)


@app.route("/api/admin/batch-run", methods=["POST"])
def api_admin_batch_run():
    """手动触发全校批量匹配。需要 Header: X-Admin-Secret"""
    if not ADMIN_SECRET:
        return api_err("err.admin_secret_missing", 403)
    secret = request.headers.get("X-Admin-Secret") or (request.get_json(silent=True) or {}).get("secret")
    if secret != ADMIN_SECRET:
        return api_err("err.admin_secret_bad", 403)
    results = run_batch_all(get_mail_config())
    return jsonify({"ok": True, "results": results})


@app.route("/api/admin/nudge-incomplete", methods=["POST"])
def api_admin_nudge_incomplete():
    """催填未完成问卷。需要 Header: X-Admin-Secret；默认 dry_run，send=true 才发信。"""
    if not ADMIN_SECRET:
        return api_err("err.admin_secret_missing", 403)
    body = request.get_json(silent=True) or {}
    secret = request.headers.get("X-Admin-Secret") or body.get("secret")
    if secret != ADMIN_SECRET:
        return api_err("err.admin_secret_bad", 403)
    if not MAIL_INCOMPLETE_NUDGE_ENABLED:
        return jsonify({
            "ok": False,
            "error": "MAIL_INCOMPLETE_NUDGE_ENABLED=false",
        }), 403
    dry_run = not bool(body.get("send"))
    try:
        days = int(body.get("days") or INCOMPLETE_NUDGE_COOLDOWN_DAYS)
    except (TypeError, ValueError):
        days = INCOMPLETE_NUDGE_COOLDOWN_DAYS
    try:
        limit = int(body.get("limit") or 200)
    except (TypeError, ValueError):
        limit = 200
    result = send_incomplete_nudges(
        get_mail_config(),
        cooldown_days=days,
        limit=limit,
        dry_run=dry_run,
    )
    return jsonify({"ok": True, "result": result})


# ============================================================
# 学校信息 API
# ============================================================

def public_join_counts():
    """累计完成验证的人数。删号后仍算，首页数字不会因此下降。"""
    from sqlalchemy import func, or_

    stats = dict(
        db.session.query(User.school, func.count(User.id))
        .filter(User.email_verified == True)
        .group_by(User.school)
        .all()
    )
    deleted = (
        db.session.query(AccountDeletion.school, func.count(AccountDeletion.id))
        .filter(or_(AccountDeletion.verified.is_(True), AccountDeletion.verified.is_(None)))
        .group_by(AccountDeletion.school)
        .all()
    )
    for school, count in deleted:
        if school:
            stats[school] = stats.get(school, 0) + int(count)
    unassigned = sum(int(count) for school, count in deleted if not school)
    return stats, sum(stats.values()) + unassigned


@app.route("/api/school/stats", methods=["GET"])
def api_school_stats():
    """获取各学校累计注册人数。删号后数字不减。"""
    stats, total = public_join_counts()
    return jsonify({"ok": True, "schools": stats, "total": total})


@app.route("/api/school/tags/<school_name>", methods=["GET"])
def api_school_tags(school_name):
    """获取某学校的流行标签（冷启动推荐）"""
    from crawler import get_school_tags
    tags = get_school_tags(school_name)
    return jsonify({"ok": True, "school": school_name, "tags": tags})


# ============================================================
# 初始化
# ============================================================

def ensure_schema():
    """create_all + 轻量迁移（looking_for / active）并清理旧 Top-N 多配对。"""
    db.create_all()
    from community import ensure_community_columns
    from roommates import ensure_roommate_columns
    from shake import ensure_shake_columns
    ensure_community_columns()
    ensure_roommate_columns()
    ensure_shake_columns()
    try:
        deletion_cols = {c["name"] for c in inspect(db.engine).get_columns("account_deletions")}
    except Exception:
        deletion_cols = set()
    if deletion_cols and "school" not in deletion_cols:
        db.session.execute(text("ALTER TABLE account_deletions ADD COLUMN school VARCHAR(64)"))
        db.session.commit()
        print("[CampusMatch] migrated: account_deletions.school")
    if deletion_cols and "verified" not in deletion_cols:
        db.session.execute(text("ALTER TABLE account_deletions ADD COLUMN verified BOOLEAN"))
        db.session.commit()
        print("[CampusMatch] migrated: account_deletions.verified")
    try:
        user_cols = {c["name"] for c in inspect(db.engine).get_columns("users")}
        match_cols = {c["name"] for c in inspect(db.engine).get_columns("matches")}
    except Exception:
        return

    for column, sql_type in (("age", "INTEGER"), ("preferred_age_min", "INTEGER"), ("preferred_age_max", "INTEGER"), ("age_confirmed_at", "DATETIME")):
        if column not in user_cols:
            db.session.execute(text(f"ALTER TABLE users ADD COLUMN {column} {sql_type}"))
    db.session.commit()

    if "looking_for" not in user_cols:
        db.session.execute(text("ALTER TABLE users ADD COLUMN looking_for VARCHAR(16)"))
        db.session.commit()
        print("[CampusMatch] migrated: users.looking_for")

    if "opt_in_week" not in user_cols:
        db.session.execute(text("ALTER TABLE users ADD COLUMN opt_in_week VARCHAR(16)"))
        db.session.commit()
        print("[CampusMatch] migrated: users.opt_in_week")
        user_cols.add("opt_in_week")

    if "debut_opted_at" not in user_cols:
        db.session.execute(text("ALTER TABLE users ADD COLUMN debut_opted_at DATETIME"))
        db.session.commit()
        print("[CampusMatch] migrated: users.debut_opted_at")

    if "dormant_notice_at" not in user_cols:
        db.session.execute(text("ALTER TABLE users ADD COLUMN dormant_notice_at DATETIME"))
        db.session.commit()
        print("[CampusMatch] migrated: users.dormant_notice_at")

    if "weekly_rule_notice_at" not in user_cols:
        db.session.execute(text("ALTER TABLE users ADD COLUMN weekly_rule_notice_at DATETIME"))
        db.session.commit()
        print("[CampusMatch] migrated: users.weekly_rule_notice_at")

    if "rhythm_grace_week" not in user_cols:
        db.session.execute(text("ALTER TABLE users ADD COLUMN rhythm_grace_week VARCHAR(16)"))
        db.session.commit()
        print("[CampusMatch] migrated: users.rhythm_grace_week")

    if "next_availability" not in user_cols:
        db.session.execute(text("ALTER TABLE users ADD COLUMN next_availability VARCHAR(8)"))
        db.session.commit()
        print("[CampusMatch] migrated: users.next_availability")
        user_cols.add("next_availability")

    if "next_availability_week" not in user_cols:
        db.session.execute(text("ALTER TABLE users ADD COLUMN next_availability_week VARCHAR(16)"))
        db.session.commit()
        print("[CampusMatch] migrated: users.next_availability_week")

    if "quota_bonus" not in user_cols:
        db.session.execute(text("ALTER TABLE users ADD COLUMN quota_bonus INTEGER DEFAULT 0"))
        db.session.commit()
        print("[CampusMatch] migrated: users.quota_bonus")

    if "quota_bonus_week" not in user_cols:
        db.session.execute(text("ALTER TABLE users ADD COLUMN quota_bonus_week VARCHAR(16)"))
        db.session.commit()
        print("[CampusMatch] migrated: users.quota_bonus_week")

    if "invite_code" not in user_cols:
        db.session.execute(text("ALTER TABLE users ADD COLUMN invite_code VARCHAR(16)"))
        db.session.commit()
        print("[CampusMatch] migrated: users.invite_code")
    try:
        db.session.execute(text("CREATE UNIQUE INDEX IF NOT EXISTS ix_users_invite_code ON users (invite_code)"))
        db.session.commit()
    except Exception:
        db.session.rollback()
    if "invited_by_id" not in user_cols:
        db.session.execute(text("ALTER TABLE users ADD COLUMN invited_by_id INTEGER"))
        db.session.commit()
        print("[CampusMatch] migrated: users.invited_by_id")
    if "invite_bound_at" not in user_cols:
        db.session.execute(text("ALTER TABLE users ADD COLUMN invite_bound_at DATETIME"))
        db.session.commit()
        print("[CampusMatch] migrated: users.invite_bound_at")
    if "invite_redeemed_at" not in user_cols:
        db.session.execute(text("ALTER TABLE users ADD COLUMN invite_redeemed_at DATETIME"))
        db.session.commit()
        print("[CampusMatch] migrated: users.invite_redeemed_at")
    if "invite_quota_week" not in user_cols:
        db.session.execute(text("ALTER TABLE users ADD COLUMN invite_quota_week VARCHAR(16)"))
        db.session.commit()
        print("[CampusMatch] migrated: users.invite_quota_week")

    if "allow_cross_school" not in user_cols:
        db.session.execute(text("ALTER TABLE users ADD COLUMN allow_cross_school BOOLEAN DEFAULT 0"))
        db.session.commit()
        print("[CampusMatch] migrated: users.allow_cross_school")

    if "cross_schools_json" not in user_cols:
        db.session.execute(text("ALTER TABLE users ADD COLUMN cross_schools_json TEXT"))
        db.session.commit()
        print("[CampusMatch] migrated: users.cross_schools_json")

    if "open_to_match" not in user_cols:
        db.session.execute(text("ALTER TABLE users ADD COLUMN open_to_match BOOLEAN DEFAULT 1"))
        db.session.execute(text("UPDATE users SET open_to_match = 1 WHERE open_to_match IS NULL"))
        db.session.commit()
        print("[CampusMatch] migrated: users.open_to_match")

    if "mbti_json" not in user_cols:
        db.session.execute(text("ALTER TABLE users ADD COLUMN mbti_json TEXT"))
        db.session.commit()
        print("[CampusMatch] migrated: users.mbti_json")

    if "last_login_at" not in user_cols:
        db.session.execute(text("ALTER TABLE users ADD COLUMN last_login_at DATETIME"))
        db.session.commit()
        print("[CampusMatch] migrated: users.last_login_at")

    if "incomplete_nudge_at" not in user_cols:
        db.session.execute(text("ALTER TABLE users ADD COLUMN incomplete_nudge_at DATETIME"))
        db.session.commit()
        print("[CampusMatch] migrated: users.incomplete_nudge_at")

    if "shake_launch_notice_at" not in user_cols:
        db.session.execute(text("ALTER TABLE users ADD COLUMN shake_launch_notice_at DATETIME"))
        db.session.commit()
        print("[CampusMatch] migrated: users.shake_launch_notice_at")

    if "shake_gift_at" not in user_cols:
        db.session.execute(text("ALTER TABLE users ADD COLUMN shake_gift_at DATETIME"))
        db.session.commit()
        print("[CampusMatch] migrated: users.shake_gift_at")

    if "shake_gift_left" not in user_cols:
        db.session.execute(text("ALTER TABLE users ADD COLUMN shake_gift_left INTEGER DEFAULT 0"))
        db.session.commit()
        print("[CampusMatch] migrated: users.shake_gift_left")

    if "profile_mode" not in user_cols:
        db.session.execute(text("ALTER TABLE users ADD COLUMN profile_mode VARCHAR(16) DEFAULT 'full'"))
        db.session.execute(text("UPDATE users SET profile_mode = 'full' WHERE profile_mode IS NULL"))
        db.session.commit()
        print("[CampusMatch] migrated: users.profile_mode")

    if "education_level" not in user_cols:
        db.session.execute(text("ALTER TABLE users ADD COLUMN education_level VARCHAR(16)"))
        db.session.commit()
        print("[CampusMatch] migrated: users.education_level")

    if "allow_cross_degree" not in user_cols:
        db.session.execute(text("ALTER TABLE users ADD COLUMN allow_cross_degree BOOLEAN DEFAULT 0"))
        db.session.commit()
        print("[CampusMatch] migrated: users.allow_cross_degree")
        user_cols.add("allow_cross_degree")

    if "accepted_degrees_json" not in user_cols:
        db.session.execute(text("ALTER TABLE users ADD COLUMN accepted_degrees_json TEXT"))
        db.session.commit()
        print("[CampusMatch] migrated: users.accepted_degrees_json")

    if "bachelor_tier" not in user_cols:
        db.session.execute(text("ALTER TABLE users ADD COLUMN bachelor_tier VARCHAR(16)"))
        db.session.commit()
        print("[CampusMatch] migrated: users.bachelor_tier")
        user_cols.add("bachelor_tier")

    if "bachelor_require_json" not in user_cols:
        db.session.execute(text("ALTER TABLE users ADD COLUMN bachelor_require_json TEXT"))
        db.session.commit()
        print("[CampusMatch] migrated: users.bachelor_require_json")
        user_cols.add("bachelor_require_json")

    if "want_match_followup" not in user_cols:
        db.session.execute(text("ALTER TABLE users ADD COLUMN want_match_followup BOOLEAN DEFAULT 0"))
        db.session.execute(text("UPDATE users SET want_match_followup = 0 WHERE want_match_followup IS NULL"))
        db.session.commit()
        print("[CampusMatch] migrated: users.want_match_followup")

    if "exit_reason_code" not in user_cols:
        db.session.execute(text("ALTER TABLE users ADD COLUMN exit_reason_code VARCHAR(32)"))
        db.session.commit()
        print("[CampusMatch] migrated: users.exit_reason_code")

    if "exit_reason_note" not in user_cols:
        db.session.execute(text("ALTER TABLE users ADD COLUMN exit_reason_note VARCHAR(280)"))
        db.session.commit()
        print("[CampusMatch] migrated: users.exit_reason_note")

    if "exit_reason_at" not in user_cols:
        db.session.execute(text("ALTER TABLE users ADD COLUMN exit_reason_at DATETIME"))
        db.session.commit()
        print("[CampusMatch] migrated: users.exit_reason_at")

    if "suspended_until" not in user_cols:
        db.session.execute(text("ALTER TABLE users ADD COLUMN suspended_until DATETIME"))
        db.session.commit()
        print("[CampusMatch] migrated: users.suspended_until")

    if "gender_changed_at" not in user_cols:
        db.session.execute(text("ALTER TABLE users ADD COLUMN gender_changed_at DATETIME"))
        db.session.execute(text(
            "UPDATE users SET gender_changed_at = CURRENT_TIMESTAMP "
            "WHERE gender IN ('male', 'female') AND gender_changed_at IS NULL"
        ))
        db.session.commit()
        print("[CampusMatch] migrated: users.gender_changed_at")

    if "icebreaker_followup_sent" not in match_cols:
        db.session.execute(text("ALTER TABLE matches ADD COLUMN icebreaker_followup_sent BOOLEAN DEFAULT 0"))
        db.session.execute(text(
            "UPDATE matches SET icebreaker_followup_sent = 0 WHERE icebreaker_followup_sent IS NULL"
        ))
        db.session.commit()
        print("[CampusMatch] migrated: matches.icebreaker_followup_sent")

    if "active" not in match_cols:
        db.session.execute(text("ALTER TABLE matches ADD COLUMN active BOOLEAN DEFAULT 1"))
        db.session.execute(text("UPDATE matches SET active = 1 WHERE active IS NULL"))
        db.session.commit()
        print("[CampusMatch] migrated: matches.active")

    _backfill_legacy_cross_degree()
    _backfill_accepted_degrees()
    _backfill_debut_opted()
    _grant_rhythm_grace_week()
    _cleanup_one_to_one_matches()
    n_deg = deactivate_filled_degree_violations()
    if n_deg:
        db.session.commit()
        print(f"[CampusMatch] deactivated {n_deg} degree-incompatible active matches")


def _backfill_legacy_cross_degree():
    """2026-09-04 前注册且尚未填学历：默认愿意跨学历。已走新表单填过学历的不改。"""
    from sqlalchemy import or_

    q = User.query.filter(
        User.created_at < CROSS_DEGREE_LEGACY_BEFORE,
        or_(
            User.education_level.is_(None),
            User.education_level.notin_(list(EDUCATION_LEVELS)),
        ),
        or_(
            User.allow_cross_degree.is_(None),
            User.allow_cross_degree.is_(False),
        ),
    )
    n = 0
    for u in q.all():
        u.allow_cross_degree = True
        n += 1
    if n:
        db.session.commit()
        print(f"[CampusMatch] legacy allow_cross_degree=1: {n} users")


def _backfill_debut_opted():
    """已有特征向量的人视为过了首周，避免上线后改问卷又被自动预约。"""
    q = User.query.filter(
        User.debut_opted_at.is_(None),
        User.feature_vector_json.isnot(None),
    )
    n = 0
    now = datetime.utcnow()
    for u in q.all():
        u.debut_opted_at = u.created_at or now
        n += 1
    if n:
        db.session.commit()
        print(f"[CampusMatch] backfill debut_opted_at: {n} users")


def _grant_rhythm_grace_week():
    """还在等配对的老用户：自动预约当周一次。已有有效配对的不推进新一轮。"""
    from pool_rhythm import grant_transition_week, current_week_key

    week = current_week_key()
    n = 0
    for u in User.query.filter(
        User.email_verified.is_(True),
        User.rhythm_grace_week.is_(None),
    ).all():
        active = Match.query.filter(
            ((Match.user1_id == u.id) | (Match.user2_id == u.id)),
            Match.active.is_(True),
        ).first()
        if grant_transition_week(u, week=week, has_active_match=bool(active)):
            n += 1
        elif u.rhythm_grace_week == week:
            pass
    db.session.commit()
    if n:
        print(f"[CampusMatch] rhythm grace opt-in: {n} users")


def _backfill_accepted_degrees():
    """旧的跨学历开关迁成学历列表：开=三种都接受，关=只接受本人学历。已有列表不改。"""
    q = User.query.filter(
        (User.accepted_degrees_json.is_(None)) | (User.accepted_degrees_json == "")
    )
    n = 0
    for u in q.all():
        if u.allow_cross_degree:
            u.set_accepted_degrees(list(EDUCATION_LEVELS))
        elif (u.education_level or "") in EDUCATION_LEVELS:
            u.set_accepted_degrees([u.education_level])
        else:
            continue
        n += 1
    if n:
        db.session.commit()
        print(f"[CampusMatch] backfill accepted_degrees: {n} users")


def _cleanup_one_to_one_matches():
    """每个用户只保留 1 条有效配对（优先最近、分数高），其余 active=False。"""
    from sqlalchemy import or_

    user_ids = [r[0] for r in db.session.query(User.id).all()]
    changed = 0
    for uid in user_ids:
        rows = (
            Match.query.filter(
                or_(Match.user1_id == uid, Match.user2_id == uid),
                Match.active.is_(True),
            )
            .order_by(Match.created_at.desc(), Match.score.desc())
            .all()
        )
        if len(rows) <= 1:
            continue
        keep = rows[0]
        keep.active = True
        for m in rows[1:]:
            if m.active:
                m.active = False
                changed += 1
    if changed:
        db.session.commit()
        print(f"[CampusMatch] one-to-one cleanup: deactivated {changed} old matches")


def init_db():
    with app.app_context():
        ensure_schema()
        print("[CampusMatch v2] DB initialized")


def start_batch_scheduler():
    """后台线程：破冰随访（按小时，可关）；可选每周批量匹配。"""
    # Flask debug 重载会起两个进程，只在主进程开调度
    if FLASK_DEBUG and not os_environ_is_reloader_main():
        return

    def _mail_queue_loop():
        from mail_operations import drain
        from email_service import _send_resend, _send_smtp
        while True:
            try:
                with app.app_context():
                    sender = _send_resend if MAIL_PROVIDER == 'resend' else _send_smtp
                    if MAIL_PROVIDER == 'hybrid':
                        from hybrid_mail import send
                        sender = send
                    drain(get_mail_config(), sender)
            except Exception as exc:
                print(f'[mail-queue] worker failed: {type(exc).__name__}')
            time.sleep(60)

    if MAIL_ENABLED and MAIL_PROVIDER in ('resend', 'aliyun', 'hybrid'):
        threading.Thread(target=_mail_queue_loop, name='mail-queue', daemon=True).start()

    if ICEBREAKER_FOLLOWUP_ENABLED:
        from email_service import send_due_icebreaker_followups

        def _followup_loop():
            while True:
                try:
                    with app.app_context():
                        n = send_due_icebreaker_followups(get_mail_config())
                        if n:
                            print(f"[followup] 破冰随访已处理 {n} 对")
                except Exception as e:
                    print(f"[followup] 失败: {e}")
                time.sleep(3600)

        ft = threading.Thread(target=_followup_loop, name="icebreaker-followup", daemon=True)
        ft.start()
        print(f"  破冰随访线程已启动（配对后第 {ICEBREAKER_FOLLOWUP_DAYS} 天）")
    else:
        print("  破冰随访已关闭（ICEBREAKER_FOLLOWUP_ENABLED=false）")

    if not BATCH_SCHEDULER_ENABLED:
        return

    def _run():
        with app.app_context():
            schedule_loop(get_mail_config)

    t = threading.Thread(target=_run, name="batch-scheduler", daemon=True)
    t.start()
    print(f"  批量调度线程已启动 → {WEEKDAY_LABELS[BATCH_MATCH_DAY]} {BATCH_MATCH_HOUR}:00")


def os_environ_is_reloader_main():
    import os
    return os.environ.get("WERKZEUG_RUN_MAIN") == "true"


if __name__ == "__main__":
    init_db()
    print("  CampusMatch v2 启动!")
    print(f"  模式: {MATCH_MODE} · {WEEKDAY_LABELS[BATCH_MATCH_DAY]} {BATCH_MATCH_HOUR}:00 批量")
    print(f"  额度: 每周双向 ≤{MATCH_WEEKLY_NEW_LIMIT} · 门槛 {int(round(MATCH_MIN_SCORE*100))}% · 冷却 {MATCH_COOLDOWN_HOURS}h")
    print(f"  Debug: {FLASK_DEBUG}")
    print(f"  支持学校: {', '.join(SCHOOL_DOMAINS.keys())}")
    print(f"  邮件: {'真实发送' if MAIL_ENABLED else '开发模式'}")
    if USING_DEFAULT_SECRET_KEY:
        print("  警告: 正在使用仓库默认 SECRET_KEY，会话 cookie 可被伪造。请在 .env 设置随机 SECRET_KEY。")
        if not FLASK_DEBUG:
            raise SystemExit("Refusing to start: SECRET_KEY is the repository default")
    start_batch_scheduler()
    app.run(debug=FLASK_DEBUG, host=os.environ.get("FLASK_HOST", "0.0.0.0"), port=int(os.environ.get("FLASK_PORT", "5000")))
