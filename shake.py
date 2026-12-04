"""找搭子里的摇人。发起小队仍走原来的局。这里只认识同学，不公开联系方式。"""
import json
import re
from datetime import datetime, timedelta

from flask import abort, flash, g, redirect, render_template, request, url_for
from sqlalchemy.exc import IntegrityError

from models import (db, User, CommunityEntry as Entry, CommunityMember as Member,
                    ShakeCard, ShakeSeen, ShakeDay, ShakeNod, ShakeAsk)

BATCH = 4
MAX_PAGES = 3
ASK_CAP = 8
TOPICS = (
    "学习", "运动", "吃饭", "出行", "看演出", "开黑",
    "看电影", "听歌", "看书", "打游戏", "户外", "宅家",
    "跑步/健身", "球类运动", "游泳/水上", "瑜伽/普拉提", "徒步/登山",
    "看展/博物馆", "音乐会/Livehouse", "话剧/音乐剧", "咖啡馆/美食探店", "和朋友聊天",
)
PLAN_TOPIC = {
    "study": "学习", "sport": "运动", "meal": "吃饭",
    "outing": "出行", "show": "看演出", "game": "开黑",
}
DEGREE = {"bachelor": "本科", "master": "硕士", "doctorate": "博士"}
_CONTACT = re.compile(r"(@|微信|weixin|wechat|vx|\d{6,})", re.I)
_SKIP = {"不玩游戏", "不太看书", "不太参加", "不运动", "什么都听"}


def waiting_count(user_id):
    nods = ShakeNod.query.filter_by(to_id=user_id, status="pending").count()
    asks = ShakeAsk.query.filter_by(to_id=user_id, status="pending").count()
    return nods + asks


def purge_shake(user_id):
    ShakeCard.query.filter_by(user_id=user_id).delete(synchronize_session=False)
    ShakeDay.query.filter_by(user_id=user_id).delete(synchronize_session=False)
    for model, column in (
        (ShakeSeen, ShakeSeen.user_id),
        (ShakeNod, ShakeNod.from_id), (ShakeNod, ShakeNod.to_id),
        (ShakeAsk, ShakeAsk.from_id), (ShakeAsk, ShakeAsk.to_id),
    ):
        model.query.filter(column == user_id).delete(synchronize_session=False)
    ShakeSeen.query.filter_by(kind="person", target_id=user_id).delete(synchronize_session=False)


def _card(user_id):
    return db.session.get(ShakeCard, user_id)


def _topics(card):
    try:
        raw = json.loads(card.topics_json or "[]")
    except (TypeError, ValueError):
        raw = []
    return [item for item in raw if item in TOPICS]


def _answers(user):
    raw = user.answers or {}
    return {str(key): value for key, value in raw.items()}


def _add(bag, *names):
    for name in names:
        if name in TOPICS:
            bag.add(name)


def seed_for(user):
    """Bring over interests and buddy plans. Romantic answers stay out."""
    answers = _answers(user)
    bag = set()

    def listed(qid):
        value = answers.get(str(qid))
        if not isinstance(value, list):
            return []
        return [item for item in value if item not in _SKIP]

    if listed(25):
        _add(bag, "看电影")
    if listed(26):
        _add(bag, "听歌")
    if listed(27):
        _add(bag, "看书")
    if listed(28):
        _add(bag, "打游戏")
    try:
        outdoors = int(answers.get("29"))
    except (TypeError, ValueError):
        outdoors = None
    if outdoors is not None and outdoors <= 2:
        _add(bag, "户外")
    if outdoors is not None and outdoors >= 4:
        _add(bag, "宅家")
    for item in listed(30) + listed(31):
        _add(bag, item)
    relax = {
        "追剧/看电影": "看电影", "打游戏": "打游戏", "运动出汗": "运动",
        "看书/写作": "看书", "和朋友聊天": "和朋友聊天",
    }
    for item in listed(32):
        _add(bag, relax.get(item, ""))
    categories = set()
    authored = db.session.query(Entry.category).filter(
        Entry.author_id == user.id, Entry.parent_id.is_(None),
        Entry.status == "published", Entry.category.in_(PLAN_CATEGORIES))
    joined = db.session.query(Entry.category).join(
        Member, Member.plan_id == Entry.id).filter(
            Member.user_id == user.id, Member.state == "going",
            Entry.category.in_(PLAN_CATEGORIES))
    for (category,) in authored.union(joined):
        categories.add(PLAN_TOPIC.get(category, ""))
    _add(bag, *categories)
    note = (user.bio or "").strip()
    if _CONTACT.search(note):
        note = ""
    return [topic for topic in TOPICS if topic in bag], note[:300]


def _clean(value, maximum, empty_ok=True):
    text = (value or "").strip()
    if not text and empty_ok:
        return ""
    if not text or len(text) > maximum or _CONTACT.search(text):
        abort(400, "这句话里不要留邮箱、微信或学号，并且写在字数以内。")
    return text


def _day_key():
    return macau_now().strftime("%Y-%m-%d")


def _day_start_utc():
    local = macau_now().replace(hour=0, minute=0, second=0, microsecond=0)
    return local - timedelta(hours=8)


def _asks_today(user_id):
    start = _day_start_utc()
    nods = ShakeNod.query.filter(ShakeNod.from_id == user_id, ShakeNod.created_at >= start).count()
    asks = ShakeAsk.query.filter(ShakeAsk.from_id == user_id, ShakeAsk.created_at >= start).count()
    return nods + asks


def _need_card(user, kind):
    g.shake = "people" if kind == "person" else "squads"
    if user.gender not in ("male", "female") or not _card(user.id):
        return render_template("shake_prefs.html", seed_topics=seed_for(user)[0],
                               seed_note=seed_for(user)[1], topics=TOPICS, next_kind=kind)
    return None


def _score_person(me, mine, other, theirs):
    shared = [topic for topic in TOPICS if topic in mine and topic in theirs]
    reasons, score = [], 0
    if me.school and me.school == other.school:
        score += 3
        reasons.append("同校")
    if shared:
        score += 2 * len(shared)
        reasons.append("都想聊" + "、".join(shared[:2]))
    if me.education_level and me.education_level == other.education_level and me.education_level in DEGREE:
        score += 1
        reasons.append("都是" + DEGREE[me.education_level])
    return score, reasons


def _ranked_people(user):
    mine = set(_topics(_card(user.id)))
    rows = []
    cards = ShakeCard.query.filter(
        ShakeCard.looking.is_(True), ShakeCard.user_id != user.id).all()
    for card in cards:
        other = card.user
        if not other or other.gender != user.gender or not other.email_verified or other.is_suspended():
            continue
        score, reasons = _score_person(user, mine, other, set(_topics(card)))
        rows.append((score, other.id, other, card, reasons))
    rows.sort(key=lambda row: (-row[0], row[1]))
    return rows


def _open_seat(plan):
    if not plan.capacity:
        return True
    seated = 1 + Member.query.filter_by(plan_id=plan.id, state="going").count()
    return seated < plan.capacity


def _audience_ok(plan, user):
    return plan.audience not in ("male", "female") or plan.audience == user.gender


def _ranked_squads(user):
    mine = set(_topics(_card(user.id)))
    joined = {plan_id for plan_id, in db.session.query(Member.plan_id).filter_by(user_id=user.id)}
    plans = Entry.query.filter(
        Entry.parent_id.is_(None), Entry.status == "published", Entry.cancelled.is_(False),
        Entry.category.in_(PLAN_CATEGORIES), Entry.author_id != user.id, active_clause()).all()
    rows = []
    for plan in plans:
        if plan.id in joined or not _audience_ok(plan, user) or not plan_active(plan) or not _open_seat(plan):
            continue
        reasons, score = [], 0
        if plan.school == user.school:
            score += 3
            reasons.append("同校的局")
        topic = PLAN_TOPIC.get(plan.category, "")
        if topic and topic in mine:
            score += 2
            reasons.append("和你都想" + topic)
        if plan.capacity:
            seated = 1 + Member.query.filter_by(plan_id=plan.id, state="going").count()
            reasons.append(f"还差 {plan.capacity - seated} 人")
        rows.append((score, plan.id, plan, reasons))
    rows.sort(key=lambda row: (-row[0], row[1]))
    return rows


def _seen_ids(user_id, kind):
    return {row.target_id for row in ShakeSeen.query.filter_by(user_id=user_id, kind=kind)}


def _mark_seen(user_id, kind, ids):
    now = datetime.utcnow()
    for target_id in ids:
        row = db.session.get(ShakeSeen, (user_id, kind, target_id))
        if row:
            row.seen_at = now
        else:
            db.session.add(ShakeSeen(user_id=user_id, kind=kind, target_id=target_id, seen_at=now))


def _load_pages(user, kind, want_new):
    day = _day_key()
    row = db.session.get(ShakeDay, (user.id, kind, day))
    pages = json.loads(row.pages_json) if row else []
    if not want_new and pages:
        return pages
    if len(pages) >= MAX_PAGES:
        return pages
    used = {item for page in pages for item in page["ids"]}
    seen = _seen_ids(user.id, kind)
    ranked = _ranked_people(user) if kind == "person" else _ranked_squads(user)
    fresh = [item for item in ranked if item[1] not in used]
    fresh.sort(key=lambda item: (item[1] in seen, -item[0], item[1]))
    pick = fresh[:BATCH]
    if not pick:
        return pages
    page = {"ids": [item[1] for item in pick], "again": [item[1] for item in pick if item[1] in seen]}
    pages.append(page)
    if row:
        row.pages_json = json.dumps(pages)
    else:
        db.session.add(ShakeDay(user_id=user.id, kind=kind, day=day, pages_json=json.dumps(pages)))
    _mark_seen(user.id, kind, page["ids"])
    db.session.commit()
    return pages


def _person_cards(user, page):
    again = set(page.get("again") or [])
    nods = {row.to_id: row for row in ShakeNod.query.filter_by(from_id=user.id)}
    incoming = {row.from_id: row for row in ShakeNod.query.filter_by(to_id=user.id)}
    plans = _my_plans(user)
    cards = []
    for target_id in page["ids"]:
        other = db.session.get(User, target_id)
        card = _card(target_id)
        if not other or not card or not card.looking or other.gender != user.gender:
            continue
        mine = ShakeNod.query.filter_by(from_id=user.id, to_id=target_id).first()
        theirs = incoming.get(target_id)
        opened = (mine and mine.status == "accepted") or (theirs and theirs.status == "accepted")
        _, reasons = _score_person(user, set(_topics(_card(user.id))), other, set(_topics(card)))
        cards.append(dict(
            id=other.id, name=public_name(other), school=other.school,
            degree=DEGREE.get(other.education_level, ""), note=card.note,
            topics=_topics(card), reasons=reasons, again=target_id in again,
            email=other.email if opened else "", opened=bool(opened),
            pending=bool(mine and mine.status == "pending" and not opened),
            declined=bool((mine and mine.status == "declined") or (theirs and theirs.status == "declined")),
            plans=plans, nodded=nods.get(target_id)))
    return cards


def _my_plans(user):
    plans = Entry.query.filter(
        Entry.author_id == user.id, Entry.parent_id.is_(None), Entry.status == "published",
        Entry.cancelled.is_(False), Entry.category.in_(PLAN_CATEGORIES), active_clause()).all()
    return [plan for plan in plans if plan_active(plan) and _open_seat(plan)]


def _squad_cards(user, page):
    again = set(page.get("again") or [])
    asked = {(row.plan_id, row.kind): row for row in ShakeAsk.query.filter_by(from_id=user.id)}
    cards = []
    mine = set(_topics(_card(user.id)))
    for target_id in page["ids"]:
        plan = db.session.get(Entry, target_id)
        if not plan or plan.status != "published" or plan.cancelled or not plan_active(plan):
            continue
        reasons, score = [], 0
        if plan.school == user.school:
            reasons.append("同校的局")
        topic = PLAN_TOPIC.get(plan.category, "")
        if topic and topic in mine:
            reasons.append("和你都想" + topic)
        seated = 1 + Member.query.filter_by(plan_id=plan.id, state="going").count()
        if plan.capacity:
            reasons.append(f"还差 {max(plan.capacity - seated, 0)} 人")
        ask = asked.get((plan.id, "apply"))
        cards.append(dict(
            id=plan.id, title=plan.title, category=plan.category, place=plan.place,
            when=plan_when(plan), school=plan.school, reasons=reasons,
            host=public_name(plan.author), again=target_id in again,
            asked=bool(ask and ask.status == "pending"),
            declined=bool(ask and ask.status == "declined"),
            full=not _open_seat(plan), score=score))
    return cards


def _render_board(user, kind, seen_only=False):
    gate = _need_card(user, kind)
    if gate:
        return gate
    g.shake = "people" if kind == "person" else "squads"
    if seen_only:
        rows = ShakeSeen.query.filter_by(user_id=user.id, kind=kind).order_by(ShakeSeen.seen_at.desc()).all()
        page = {"ids": [row.target_id for row in rows], "again": [row.target_id for row in rows]}
        items = _person_cards(user, page) if kind == "person" else _squad_cards(user, page)
        return render_template("shake_board.html", kind=kind, seen_only=True, items=items,
                               page_no=0, pages=1, can_draw=False, seen_count=len(rows))
    pages = _load_pages(user, kind, want_new=False)
    try:
        page_no = int(request.args.get("page", max(len(pages) - 1, 0)))
    except ValueError:
        page_no = 0
    page_no = min(max(page_no, 0), max(len(pages) - 1, 0))
    items = _person_cards(user, pages[page_no]) if pages and kind == "person" else (
        _squad_cards(user, pages[page_no]) if pages else [])
    used = {item for page in pages for item in page["ids"]}
    ranked = _ranked_people(user) if kind == "person" else _ranked_squads(user)
    remaining = any(row[1] not in used for row in ranked)
    return render_template(
        "shake_board.html", kind=kind, seen_only=False, items=items, page_no=page_no,
        pages=max(len(pages), 1), can_draw=remaining and len(pages) < MAX_PAGES,
        capped=bool(remaining and len(pages) >= MAX_PAGES),
        seen_count=ShakeSeen.query.filter_by(user_id=user.id, kind=kind).count())


def people():
    return _render_board(g.community_user, "person")


def seen_people():
    return _render_board(g.community_user, "person", seen_only=True)


def squads():
    return _render_board(g.community_user, "squad")


def seen_squads():
    return _render_board(g.community_user, "squad", seen_only=True)


def prefs():
    user = g.community_user
    kind = request.args.get("next") or request.form.get("next") or "person"
    if kind not in ("person", "squad"):
        kind = "person"
    g.shake = "squads" if kind == "squad" else "people"
    if request.method == "GET":
        card = _card(user.id)
        topics, note = (_topics(card), card.note) if card else seed_for(user)
        return render_template("shake_prefs.html", seed_topics=topics, seed_note=note,
                               topics=TOPICS, next_kind=kind, saved=bool(card), looking=card.looking if card else True)
    guard_muted()
    if user.gender not in ("male", "female"):
        chosen = request.form.get("gender", "")
        if chosen not in ("male", "female"):
            abort(400, "先选男或女。摇人只和同性互相看见。")
        user.gender = chosen
    chosen_topics = [topic for topic in TOPICS if topic in request.form.getlist("topics")]
    note = _clean(request.form.get("note", ""), 300)
    card = _card(user.id) or ShakeCard(user_id=user.id)
    card.looking = request.form.get("looking") == "1"
    card.topics_json = json.dumps(chosen_topics, ensure_ascii=False)
    card.note = note
    card.updated_at = datetime.utcnow()
    db.session.add(card)
    db.session.commit()
    flash("摇人卡片已保存。")
    return redirect(url_for("community.squads" if kind == "squad" else "community.people"))


def draw():
    user = g.community_user
    if not _card(user.id):
        return redirect(url_for("community.prefs"))
    guard_muted()
    kind = request.form.get("kind", "")
    if kind not in ("person", "squad"):
        abort(400, "页面已过期，请刷新后重试。")
    before = len(json.loads(db.session.get(ShakeDay, (user.id, kind, _day_key())).pages_json)) if db.session.get(
        ShakeDay, (user.id, kind, _day_key())) else 0
    pages = _load_pages(user, kind, want_new=True)
    if len(pages) == before:
        flash("今天的新推荐先到这里。看过的还在。")
    return redirect(url_for("community.squads" if kind == "squad" else "community.people",
                            page=max(len(pages) - 1, 0)))


def _spend_ask(user):
    if _asks_today(user.id) >= ASK_CAP:
        abort(429, f"今天的招呼已经用完 {ASK_CAP} 个，明天再摇。")


def _open_nod(user, other, message):
    mine = ShakeNod.query.filter_by(from_id=user.id, to_id=other.id).first()
    if mine and mine.status != "declined":
        flash("你已经向这位同学点过头了。")
        return False
    theirs = ShakeNod.query.filter_by(from_id=other.id, to_id=user.id, status="pending").first()
    if not theirs:
        _spend_ask(user)
    status = "accepted" if theirs else "pending"
    if theirs:
        theirs.status = "accepted"
    if mine:
        mine.status = status
        mine.message = message
        mine.created_at = datetime.utcnow()
    else:
        db.session.add(ShakeNod(from_id=user.id, to_id=other.id, message=message, status=status))
    try:
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        flash("你已经向这位同学点过头了。")
        return False
    flash("两边都点头了，可以看见学校邮箱。" if status == "accepted" else "已点头。对方也点头后，才能看见学校邮箱。")
    return True


def nod():
    user = g.community_user
    if not _card(user.id):
        return redirect(url_for("community.prefs"))
    guard_muted()
    try:
        other_id = int(request.form.get("to_id", "0"))
    except ValueError:
        abort(400, "没有找到这位同学。")
    other = db.session.get(User, other_id)
    other_card = _card(other_id)
    if not other or not other_card or not other_card.looking or other.gender != user.gender or other.id == user.id:
        abort(400, "这位同学现在不在摇人里。")
    _open_nod(user, other, _clean(request.form.get("message", ""), 200))
    return redirect(request.referrer or url_for("community.inbox"))


def answer_nod(nod_id):
    user = g.community_user
    guard_muted()
    row = db.session.get(ShakeNod, nod_id)
    if not row or row.to_id != user.id or row.status != "pending":
        abort(404, "这条招呼已经处理过了。")
    if request.form.get("decision") == "decline":
        row.status = "declined"
        db.session.commit()
        flash("已回绝。")
        return redirect(url_for("community.inbox"))
    other = db.session.get(User, row.from_id)
    if request.form.get("decision") != "accept" or not other:
        abort(400, "页面已过期，请刷新后重试。")
    _open_nod(user, other, "")
    return redirect(url_for("community.inbox"))


def inbox():
    user = g.community_user
    g.shake = "inbox"
    incoming_nods = ShakeNod.query.filter_by(to_id=user.id).order_by(ShakeNod.created_at.desc()).all()
    outgoing_nods = ShakeNod.query.filter_by(from_id=user.id).order_by(ShakeNod.created_at.desc()).all()
    incoming_asks = ShakeAsk.query.filter_by(to_id=user.id, status="pending").order_by(ShakeAsk.created_at.desc()).all()
    sent_asks = ShakeAsk.query.filter_by(from_id=user.id).order_by(ShakeAsk.created_at.desc()).limit(20).all()

    def person(user_id):
        other = db.session.get(User, user_id)
        return public_name(other) if other else "同学"

    def plan_title(plan_id):
        plan = db.session.get(Entry, plan_id)
        return plan.title if plan else "这场局"

    opened = []
    for row in outgoing_nods + incoming_nods:
        if row.status != "accepted":
            continue
        other_id = row.to_id if row.from_id == user.id else row.from_id
        other = db.session.get(User, other_id)
        if other and other.email not in [item["email"] for item in opened]:
            opened.append(dict(name=public_name(other), email=other.email, message=row.message))
    return render_template(
        "shake_inbox.html", opened=opened, incoming_nods=incoming_nods, outgoing_nods=outgoing_nods,
        incoming_asks=incoming_asks, sent_asks=sent_asks, person=person, plan_title=plan_title)


def _seat(plan, user):
    if not plan_active(plan) or not _audience_ok(plan, user) or not _open_seat(plan):
        abort(400, "这场局现在进不去。")
    if Member.query.filter_by(plan_id=plan.id, user_id=user.id).first():
        return
    db.session.add(Member(plan_id=plan.id, user_id=user.id, state="going"))


def answer_ask(ask_id):
    user = g.community_user
    guard_muted()
    ask = db.session.get(ShakeAsk, ask_id)
    if not ask or ask.to_id != user.id or ask.status != "pending":
        abort(404, "这条招呼已经处理过了。")
    decision = request.form.get("decision", "")
    if decision == "decline":
        ask.status = "declined"
        db.session.commit()
        flash("已回绝。")
        return redirect(url_for("community.inbox"))
    if decision != "accept":
        abort(400, "页面已过期，请刷新后重试。")
    plan = db.session.get(Entry, ask.plan_id)
    if not plan or plan.status != "published":
        abort(400, "这场局已经不在了。")
    if ask.kind == "apply":
        if plan.author_id != user.id:
            abort(400, "这场局已经不在了。")
        joiner = db.session.get(User, ask.from_id)
    elif ask.kind == "invite" and plan.author_id == ask.from_id:
        joiner = user
    else:
        abort(400, "这场局已经不在了。")
    if not joiner:
        abort(400, "没有找到这位同学。")
    _seat(plan, joiner)
    ask.status = "accepted"
    try:
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        flash("你已经在这场局里了。")
        return redirect(url_for("community.inbox"))
    flash("已加入这场局。")
    return redirect(url_for("community.detail", post_id=plan.id))


def _send_ask(kind):
    user = g.community_user
    if not _card(user.id) and kind == "invite":
        return redirect(url_for("community.prefs"))
    guard_muted()
    try:
        plan_id = int(request.form.get("plan_id", "0"))
    except ValueError:
        abort(400, "没有找到这场局。")
    plan = db.session.get(Entry, plan_id)
    if not plan or not plan_active(plan) or plan.status != "published":
        abort(400, "这场局现在不在了。")
    message = _clean(request.form.get("message", ""), 200)
    if kind == "invite":
        try:
            other_id = int(request.form.get("to_id", "0"))
        except ValueError:
            abort(400, "没有找到这位同学。")
        other = db.session.get(User, other_id)
        other_card = _card(other_id) if other else None
        if plan.author_id != user.id or not other_card or not other_card.looking or other.gender != user.gender:
            abort(400, "这位同学现在不在摇人里。")
    else:
        if plan.author_id == user.id or not _audience_ok(plan, user) or not _open_seat(plan):
            abort(400, "这场局现在进不去。")
        other_id = plan.author_id
    existing = ShakeAsk.query.filter_by(from_id=user.id, to_id=other_id, plan_id=plan.id, kind=kind).first()
    if existing and existing.status == "pending":
        flash("已经发过了，等对方回复。")
        return redirect(request.referrer or url_for("community.people"))
    if existing and existing.status == "accepted":
        flash("已经在这场局里了。")
        return redirect(request.referrer or url_for("community.detail", post_id=plan.id))
    _spend_ask(user)
    if existing:
        existing.status = "pending"
        existing.message = message
        existing.created_at = datetime.utcnow()
    else:
        db.session.add(ShakeAsk(from_id=user.id, to_id=other_id, plan_id=plan.id, kind=kind, message=message))
    db.session.commit()
    flash("邀请已发给对方。" if kind == "invite" else "已向发起人申请加入。")
    return redirect(request.referrer or url_for("community.inbox"))


def invite():
    return _send_ask("invite")


def apply_plan():
    return _send_ask("apply")


from community import (PLAN_CATEGORIES, active_clause, guard_muted, macau_now,
                       plan_active, plan_when, public_name)


def attach(bp):
    bp.get("/community/shake")(people)
    bp.get("/community/shake/seen")(seen_people)
    bp.get("/community/shake/squads")(squads)
    bp.get("/community/shake/squads/seen")(seen_squads)
    bp.route("/community/shake/prefs", methods=["GET", "POST"])(prefs)
    bp.post("/community/shake/draw")(draw)
    bp.post("/community/shake/nod")(nod)
    bp.post("/community/shake/nods/<int:nod_id>")(answer_nod)
    bp.post("/community/shake/invite")(invite)
    bp.post("/community/shake/apply")(apply_plan)
    bp.get("/community/shake/inbox")(inbox)
    bp.post("/community/shake/asks/<int:ask_id>")(answer_ask)
