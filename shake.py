"""找搭子里的摇人。发起小队仍走原来的局。这里只认识同学，不公开联系方式。"""
import json
import re
from datetime import datetime, timedelta

from flask import abort, flash, g, redirect, render_template, request, url_for
from config import festival_christmas_active
from sqlalchemy.exc import IntegrityError

from models import (db, User, CommunityEntry as Entry, CommunityMember as Member,
                    ShakeCard, ShakeSeen, ShakeDay, ShakeNod, ShakeAsk)

BATCH = 3
MAX_PAGES = 2
NOD_CAP = 5
ASK_CAP = 8
PLAN_TOPIC = {
    "study": "学习", "sport": "运动", "meal": "吃饭",
    "outing": "出行", "show": "看演出", "game": "开黑",
}
DEGREE = {"bachelor": "本科", "master": "硕士", "doctorate": "博士"}
_CONTACT = re.compile(r"(@|微信|weixin|wechat|vx|\d{6,})", re.I)
_SKIP = {"不玩游戏", "不太看书", "不太参加", "不运动", "什么都听"}
_RELAX = {
    "追剧/看电影": "看电影", "打游戏": "打游戏", "运动出汗": "运动",
    "看书/写作": "看书", "和朋友聊天": "和朋友聊天", "做饭/烘焙": "做饭",
}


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


def _answers(user):
    raw = user.answers or {}
    return {str(key): value for key, value in raw.items()}


def _scale(answers, qid):
    try:
        return int(answers.get(str(qid)))
    except (TypeError, ValueError):
        return None


def _listed(answers, qid):
    value = answers.get(str(qid))
    if not isinstance(value, list):
        return []
    return [item for item in value if item not in _SKIP]


_COPY = {
    "zh": {"early": "睡得比较早", "late": "作息偏晚", "sport": "经常运动", "out": "爱出门", "home": "更喜欢宅着",
           "likes": "平时喜欢{items}", "with": "也常找人一起{items}", "sep": "、", "join": "，", "stop": "。"},
    "tw": {"early": "睡得比較早", "late": "作息偏晚", "sport": "經常運動", "out": "愛出門", "home": "更喜歡宅著",
           "likes": "平時喜歡{items}", "with": "也常找人一起{items}", "sep": "、", "join": "，", "stop": "。"},
    "en": {"early": "usually sleeps early", "late": "usually stays up late", "sport": "exercises often", "out": "likes being outside", "home": "prefers staying in",
           "likes": "usually into {items}", "with": "often looks for company for {items}", "sep": ", ", "join": ", ", "stop": "."},
    "pt": {"early": "costuma dormir cedo", "late": "costuma deitar-se tarde", "sport": "faz exercício com frequência", "out": "gosta de sair", "home": "prefere ficar em casa",
           "likes": "no dia a dia gosta de {items}", "with": "também procura companhia para {items}", "sep": ", ", "join": ", ", "stop": "."},
}
_FIXED = {
    "看电影": {"tw": "看電影", "en": "films", "pt": "filmes"},
    "听音乐": {"tw": "聽音樂", "en": "music", "pt": "música"},
    "看书": {"tw": "看書", "en": "reading", "pt": "leitura"},
    "打游戏": {"tw": "打遊戲", "en": "games", "pt": "jogos"},
    "运动": {"tw": "運動", "en": "sport", "pt": "desporto"},
    "做饭": {"tw": "做飯", "en": "cooking", "pt": "cozinha"},
    "和朋友聊天": {"tw": "和朋友聊天", "en": "talking with friends", "pt": "conversar com amigos"},
    "学习": {"tw": "學習", "en": "studying", "pt": "estudar"},
    "吃饭": {"tw": "吃飯", "en": "meals", "pt": "refeições"},
    "出行": {"tw": "出行", "en": "outings", "pt": "passeios"},
    "看演出": {"tw": "看演出", "en": "shows", "pt": "espetáculos"},
    "开黑": {"tw": "開黑", "en": "gaming together", "pt": "jogar em grupo"},
}


def _tr_interest(name, lang):
    if lang == "zh" or not name:
        return name
    fixed = (_FIXED.get(name) or {}).get(lang)
    if fixed:
        return fixed
    from questionnaire import QUESTIONS
    for question in QUESTIONS:
        options = question.get("options") or []
        if name not in options:
            continue
        translated = ((question.get("i18n") or {}).get(lang) or {}).get("options") or []
        index = options.index(name)
        if index < len(translated):
            return translated[index]
    return name


def _legacy_about(card, lang="zh"):
    try:
        raw = json.loads(card.topics_json or "[]")
    except (TypeError, ValueError):
        raw = []
    names = [_tr_interest(item, lang) for item in raw if isinstance(item, str) and item.strip()]
    if not names:
        return ""
    text = _COPY[lang]["likes"].format(items=_COPY[lang]["sep"].join(names[:4]))
    return text + _COPY[lang]["stop"]


def card_about(card, lang="zh"):
    text = (getattr(card, "about", None) or "").strip()
    return text or _legacy_about(card, lang)


def seed_pack(user):
    return {lang: seed_for(user, lang)[0] for lang in _COPY}


def seed_for(user, lang="zh"):
    """One plain sentence from the dating questionnaire. Romance stays out."""
    answers = _answers(user)
    if lang not in _COPY:
        lang = "zh"
    copy = _COPY[lang]
    bits = []
    schedule = _scale(answers, 9)
    if schedule is not None and schedule <= 2:
        bits.append(copy["early"])
    elif schedule is not None and schedule >= 4:
        bits.append(copy["late"])
    if (_scale(answers, 11) or 3) <= 2:
        bits.append(copy["sport"])
    outdoors = _scale(answers, 29)
    if outdoors is not None and outdoors <= 2:
        bits.append(copy["out"])
    elif outdoors is not None and outdoors >= 4:
        bits.append(copy["home"])
    likes = []
    for item in _listed(answers, 30) + _listed(answers, 31):
        if item not in likes:
            likes.append(item)
    for item in _listed(answers, 32):
        name = _RELAX.get(item, "")
        if name == "运动" and copy["sport"] in bits:
            continue
        if name and name not in likes:
            likes.append(name)
    generic = []
    if _listed(answers, 25):
        generic.append("看电影")
    if _listed(answers, 26):
        generic.append("听音乐")
    if _listed(answers, 27):
        generic.append("看书")
    if _listed(answers, 28):
        generic.append("打游戏")
    for name in generic:
        if name not in likes:
            likes.append(name)
    categories = []
    authored = db.session.query(Entry.category).filter(
        Entry.author_id == user.id, Entry.parent_id.is_(None),
        Entry.status == "published", Entry.cancelled.is_(False),
        Entry.category.in_(PLAN_CATEGORIES))
    joined = db.session.query(Entry.category).join(
        Member, Member.plan_id == Entry.id).filter(
            Member.user_id == user.id, Member.state == "going",
            Entry.status == "published", Entry.cancelled.is_(False),
            Entry.category.in_(PLAN_CATEGORIES))
    for (category,) in authored.union(joined):
        label = PLAN_TOPIC.get(category, "")
        if label and label not in categories:
            categories.append(label)
    if likes:
        bits.append(copy["likes"].format(items=copy["sep"].join(_tr_interest(item, lang) for item in likes[:3])))
    if categories:
        bits.append(copy["with"].format(items=copy["sep"].join(_tr_interest(item, lang) for item in categories[:2])))
    about = copy["join"].join(bits)
    if about:
        about += copy["stop"]
    bio = (user.bio or "").strip()
    if bio and _has_words(bio) and not _CONTACT.search(bio):
        about = (bio if bio.endswith("。") else bio + "。") + about
    return about[:300], ""


def _has_words(text):
    return bool(re.search(r"[A-Za-z\u4e00-\u9fff]", text or ""))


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


def _nods_today(user_id):
    """Nods this person started today. Answering someone else's nod does not count."""
    start = _day_start_utc()
    rows = ShakeNod.query.filter(ShakeNod.from_id == user_id, ShakeNod.created_at >= start).all()
    total = 0
    for row in rows:
        earlier = ShakeNod.query.filter(
            ShakeNod.from_id == row.to_id,
            ShakeNod.to_id == user_id,
            ShakeNod.created_at < row.created_at,
        ).first()
        if earlier:
            continue
        total += 1
    return total


def _asks_today(user_id):
    start = _day_start_utc()
    return ShakeAsk.query.filter(ShakeAsk.from_id == user_id, ShakeAsk.created_at >= start).count()


def _need_card(user, kind):
    g.shake = "card"
    if user.gender not in ("male", "female") or not _card(user.id):
        about, note = seed_for(user)
        return render_template("shake_prefs.html", seed_about=about, seed_note=note, next_kind=kind)
    return None


def _shake_visible(viewer, other, viewer_card, other_card):
    """同性默认同池。异性要两边都点头才出现：自己打开刷到异性，对方愿意被异性刷到。"""
    if not other or not other_card or not other_card.looking or viewer.id == other.id:
        return False
    if not other.email_verified or other.is_suspended():
        return False
    if viewer.gender not in ("male", "female") or other.gender not in ("male", "female"):
        return False
    if viewer.gender == other.gender:
        return True
    return bool(viewer_card and viewer_card.see_cross and other_card.open_cross)


def _score_person(me, other):
    score = 0
    if me.school and me.school == other.school:
        score += 3
    if me.education_level and me.education_level == other.education_level and me.education_level in DEGREE:
        score += 1
    return score


def _ranked_people(user):
    rows = []
    mine = _card(user.id)
    cards = ShakeCard.query.filter(
        ShakeCard.looking.is_(True), ShakeCard.user_id != user.id).all()
    for card in cards:
        other = card.user
        if not _shake_visible(user, other, mine, card):
            continue
        rows.append((_score_person(user, other), other.id, other, card))
    rows.sort(key=lambda row: (-row[0], row[1]))
    return rows


def _open_seat(plan):
    if not plan.capacity:
        return True
    seated = 1 + Member.query.filter_by(plan_id=plan.id, state="going").count()
    return seated < plan.capacity


def _audience_ok(plan, user):
    return plan.audience not in ("male", "female") or plan.audience == user.gender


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


def _refresh_cap(user):
    extra = 1 if user and (getattr(user, "shake_gift_left", 0) or 0) > 0 else 0
    return MAX_PAGES + extra


def _load_pages(user, kind, want_new):
    day = _day_key()
    row = db.session.get(ShakeDay, (user.id, kind, day))
    pages = json.loads(row.pages_json) if row else []
    if not want_new and pages:
        return pages
    if len(pages) >= _refresh_cap(user):
        return pages
    used = {item for page in pages for item in page["ids"]}
    seen = _seen_ids(user.id, kind)
    if kind != "person":
        return pages
    ranked = _ranked_people(user)
    fresh = [item for item in ranked if item[1] not in used]
    fresh.sort(key=lambda item: (item[1] in seen, -item[0], item[1]))
    pick = fresh[:BATCH]
    if not pick:
        return pages
    page = {"ids": [item[1] for item in pick], "again": [item[1] for item in pick if item[1] in seen]}
    pages.append(page)
    if len(pages) > MAX_PAGES and (user.shake_gift_left or 0) > 0:
        user.shake_gift_left -= 1
    if row:
        row.pages_json = json.dumps(pages)
    else:
        db.session.add(ShakeDay(user_id=user.id, kind=kind, day=day, pages_json=json.dumps(pages)))
    _mark_seen(user.id, kind, page["ids"])
    db.session.commit()
    return pages


def _person_cards(user, page):
    again = set(page.get("again") or [])
    incoming = {row.from_id: row for row in ShakeNod.query.filter_by(to_id=user.id)}
    invited = {row.to_id for row in ShakeAsk.query.filter_by(from_id=user.id, kind="invite", status="pending")}
    plans = _my_plans(user)
    mine = _card(user.id)
    cards = []
    for target_id in page["ids"]:
        other = db.session.get(User, target_id)
        card = _card(target_id)
        if not _shake_visible(user, other, mine, card):
            continue
        mine = ShakeNod.query.filter_by(from_id=user.id, to_id=target_id).first()
        theirs = incoming.get(target_id)
        opened = (mine and mine.status == "accepted") or (theirs and theirs.status == "accepted")
        cards.append(dict(
            id=other.id, name=public_name(other), school=other.school,
            degree=DEGREE.get(other.education_level, ""), degree_key=other.education_level or "",
            about=card_about(card),
            about_pack=None if (card.about or "").strip() else {lang: card_about(card, lang) for lang in _COPY if card_about(card, lang)},
            note=card.note,
            again=target_id in again,
            email=other.email if opened else "", opened=bool(opened),
            pending=bool(mine and mine.status == "pending" and not opened),
            declined=bool((mine and mine.status == "declined") or (theirs and theirs.status == "declined")),
            plans=plans, invited=target_id in invited))
    return cards


def _my_plans(user):
    plans = Entry.query.filter(
        Entry.author_id == user.id, Entry.parent_id.is_(None), Entry.status == "published",
        Entry.cancelled.is_(False), Entry.category.in_(PLAN_CATEGORIES), active_clause()).all()
    return [plan for plan in plans if plan_active(plan) and _open_seat(plan)]


def _render_board(user, seen_only=False):
    kind = "person"
    gate = _need_card(user, kind)
    if gate:
        return gate
    g.shake = "people"
    if seen_only:
        rows = ShakeSeen.query.filter_by(user_id=user.id, kind=kind).order_by(ShakeSeen.seen_at.desc()).all()
        page = {"ids": [row.target_id for row in rows], "again": [row.target_id for row in rows]}
        return render_template("shake_board.html", seen_only=True, items=_person_cards(user, page),
                               page_no=0, pages=1, can_draw=False, seen_count=len(rows),
                               nod_capped=_nods_today(user.id) >= NOD_CAP)
    pages = _load_pages(user, kind, want_new=False)
    try:
        page_no = int(request.args.get("page", max(len(pages) - 1, 0)))
    except ValueError:
        page_no = 0
    page_no = min(max(page_no, 0), max(len(pages) - 1, 0))
    items = _person_cards(user, pages[page_no]) if pages else []
    used = {item for page in pages for item in page["ids"]}
    remaining = any(row[1] not in used for row in _ranked_people(user))
    return render_template(
        "shake_board.html", seen_only=False, items=items, page_no=page_no,
        pages=max(len(pages), 1), can_draw=remaining and len(pages) < _refresh_cap(user),
        capped=bool(remaining and len(pages) >= _refresh_cap(user)),
        seen_count=ShakeSeen.query.filter_by(user_id=user.id, kind=kind).count(),
        nod_capped=_nods_today(user.id) >= NOD_CAP)


def people():
    return _render_board(g.community_user)


def seen_people():
    return _render_board(g.community_user, seen_only=True)


def squads_retired():
    return redirect(url_for("community.feed"))


def _excerpt(text, limit):
    """One short line for the share poster. The saved card keeps the full text."""
    raw = re.sub(r"\s+", " ", (text or "")).strip()
    if not raw:
        return ""
    sentence = re.split(r"[。！？!?\n]", raw, maxsplit=1)[0].strip(" ，,、")
    if sentence:
        raw = sentence
    if len(raw) <= limit:
        return raw
    chunk = raw[:limit]
    for mark in ("，", "、", ",", "；", ";", " "):
        at = chunk.rfind(mark)
        if at >= 6:
            return chunk[:at].rstrip(" ，,、")
    return chunk[:limit - 1] + "…"


def _share_card(user, about, note):
    """Same poster as a squad. About and note are shortened so a long card cannot stretch it."""
    return {
        "mode": "person",
        "title": public_name(user),
        "school": user.school or "",
        "degree": user.education_level or "",
        "about": _excerpt(about, 28),
        "note": _excerpt(note, 16),
        "path": "/community/shake",
        "festival": festival_christmas_active(),
    }


def open_festival_gift():
    """Ice-festival gift box. Guests keep it in the session until they sign in."""
    from flask import session

    user = db.session.get(User, session.get("user_id")) if session.get("user_id") else None
    if user and user.shake_gift_at:
        session.pop("shake_gift_pending", None)
        return {"ok": True, "already": True}
    if user:
        user.shake_gift_at = datetime.utcnow()
        user.shake_gift_left = 1
        db.session.commit()
        return {"ok": True, "already": False}
    session["shake_gift_pending"] = True
    return {"ok": True, "already": False}


def apply_pending_gift(user):
    """Attach a gift opened before login. One per account."""
    from flask import session

    if not user or not session.get("shake_gift_pending"):
        return False
    session.pop("shake_gift_pending", None)
    if not festival_christmas_active() or user.shake_gift_at:
        return False
    user.shake_gift_at = datetime.utcnow()
    user.shake_gift_left = 1
    db.session.commit()
    return True


def ensure_shake_columns():
    from sqlalchemy import inspect, text
    try:
        cols = {column["name"] for column in inspect(db.engine).get_columns("shake_cards")}
    except Exception:
        return
    if cols and "about" not in cols:
        db.session.execute(text("ALTER TABLE shake_cards ADD COLUMN about VARCHAR(300) DEFAULT ''"))
        db.session.commit()
    for column in ("open_cross", "see_cross"):
        if cols and column not in cols:
            db.session.execute(text(f"ALTER TABLE shake_cards ADD COLUMN {column} BOOLEAN DEFAULT 0"))
            db.session.commit()


def prefs():
    user = g.community_user
    g.shake = "card"
    if request.method == "GET":
        card = _card(user.id)
        pack = seed_pack(user)
        suggested = pack.get("zh") or ""
        if card:
            about, note = (card.about or "").strip(), card.note
            if not _has_words(about):
                about = suggested or card_about(card)
        else:
            about, note = suggested, ""
        return render_template("shake_prefs.html", seed_about=about, seed_note=note,
                               seeds=pack, auto=bool(suggested and about == suggested),
                               suggested=suggested if suggested and suggested != about else "",
                               next_kind="person", saved=bool(card), looking=card.looking if card else True,
                               open_cross=bool(card and card.open_cross),
                               see_cross=bool(card and card.see_cross),
                               share=_share_card(user, about, note) if card else None)
    guard_muted()
    if user.gender not in ("male", "female"):
        chosen = request.form.get("gender", "")
        if chosen not in ("male", "female"):
            abort(400, "先选男或女。摇人只和同性互相看见。")
        if user.apply_gender(chosen):
            abort(400, "先选男或女。摇人只和同性互相看见。")
    about = _clean(request.form.get("about", ""), 300)
    note = _clean(request.form.get("note", ""), 300)
    card = _card(user.id) or ShakeCard(user_id=user.id)
    card.looking = request.form.get("looking") == "1"
    card.open_cross = request.form.get("open_cross") == "1"
    card.see_cross = request.form.get("see_cross") == "1"
    card.about = about
    card.note = note
    card.topics_json = "[]"
    card.updated_at = datetime.utcnow()
    db.session.add(card)
    db.session.commit()
    flash("名片已保存。", "cm.shake.saved")
    return redirect(url_for("community.people"))


def draw():
    user = g.community_user
    if not _card(user.id):
        return redirect(url_for("community.prefs"))
    guard_muted()
    if request.form.get("kind") == "squad":
        return redirect(url_for("community.feed"))
    kind = "person"
    before = len(json.loads(db.session.get(ShakeDay, (user.id, kind, _day_key())).pages_json)) if db.session.get(
        ShakeDay, (user.id, kind, _day_key())) else 0
    cap = _refresh_cap(user)
    pages = _load_pages(user, kind, want_new=True)
    if before >= cap:
        flash("今天的刷新用过了。看过的可以翻回去。", "cm.shake.refreshUsed")
    elif len(pages) == before:
        flash("今天没有更多新人了。看过的还在。", "cm.shake.noMore")
    return redirect(url_for("community.people", page=max(len(pages) - 1, 0)))


def _spend_nod(user):
    if _nods_today(user.id) >= NOD_CAP:
        abort(429, f"今天已经点头 {NOD_CAP} 次了，明天再摇。")


def _spend_ask(user):
    if _asks_today(user.id) >= ASK_CAP:
        abort(429, f"今天的邀请已经用完 {ASK_CAP} 个，明天再摇。")


def _open_nod(user, other, message):
    mine = ShakeNod.query.filter_by(from_id=user.id, to_id=other.id).first()
    theirs = ShakeNod.query.filter_by(from_id=other.id, to_id=user.id).first()
    completing = bool(theirs and theirs.status == "pending")
    if mine and mine.status == "accepted":
        flash("两边都点头了，可以看见学校邮箱。", "cm.shake.alreadyOpen")
        return False
    if mine and mine.status == "pending" and not completing:
        flash("你已经向这位同学点过头了。", "cm.shake.alreadyNod")
        return False
    if not completing:
        _spend_nod(user)
    status = "accepted" if completing else "pending"
    if completing:
        theirs.status = "accepted"
    if mine:
        mine.status = status
        if message:
            mine.message = message
        mine.created_at = datetime.utcnow()
    else:
        db.session.add(ShakeNod(from_id=user.id, to_id=other.id, message=message, status=status))
    try:
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        flash("你已经向这位同学点过头了。", "cm.shake.alreadyNod")
        return False
    flash("两边都点头了，可以看见学校邮箱。" if status == "accepted" else "已点头。对方也点头后，才能看见学校邮箱。",
          "cm.shake.alreadyOpen" if status == "accepted" else "cm.shake.nodSent")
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
    if not _shake_visible(user, other, _card(user.id), other_card):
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
        flash("已回绝。", "cm.shake.declinedFlash")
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
        flash("已回绝。", "cm.shake.declinedFlash")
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
        flash("你已经在这场局里了。", "cm.shake.alreadyIn")
        return redirect(url_for("community.inbox"))
    flash("已加入这场局。", "cm.shake.joined")
    return redirect(url_for("community.detail", post_id=plan.id))


def _send_ask():
    user = g.community_user
    if not _card(user.id):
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
    try:
        other_id = int(request.form.get("to_id", "0"))
    except ValueError:
        abort(400, "没有找到这位同学。")
    other = db.session.get(User, other_id)
    other_card = _card(other_id) if other else None
    if plan.author_id != user.id or not _shake_visible(user, other, _card(user.id), other_card):
        abort(400, "这位同学现在不在摇人里。")
    if not _audience_ok(plan, other) or not _open_seat(plan):
        abort(400, "这场局现在进不去。")
    if Member.query.filter_by(plan_id=plan.id, user_id=other.id, state="going").first():
        flash("这位同学已经在这场局里了。", "cm.shake.alreadyThere")
        return redirect(request.referrer or url_for("community.detail", post_id=plan.id))
    kind = "invite"
    existing = ShakeAsk.query.filter_by(from_id=user.id, to_id=other_id, plan_id=plan.id, kind=kind).first()
    if existing and existing.status == "pending":
        flash("已经发过了，等对方回复。", "cm.shake.alreadyAsked")
        return redirect(request.referrer or url_for("community.people"))
    if existing and existing.status == "accepted":
        flash("已经在这场局里了。", "cm.shake.alreadyIn")
        return redirect(request.referrer or url_for("community.detail", post_id=plan.id))
    _spend_ask(user)
    if existing:
        existing.status = "pending"
        existing.message = message
        existing.created_at = datetime.utcnow()
    else:
        db.session.add(ShakeAsk(from_id=user.id, to_id=other_id, plan_id=plan.id, kind=kind, message=message))
    db.session.commit()
    flash("邀请已发给对方。", "cm.shake.invitedSent")
    return redirect(request.referrer or url_for("community.inbox"))


def invite():
    return _send_ask()


from community import (PLAN_CATEGORIES, active_clause, guard_muted, macau_now,
                       plan_active, public_name)


def attach(bp):
    bp.get("/community/shake")(people)
    bp.get("/community/shake/seen")(seen_people)
    bp.get("/community/shake/squads")(squads_retired)
    bp.get("/community/shake/squads/seen")(squads_retired)
    bp.route("/community/shake/prefs", methods=["GET", "POST"])(prefs)
    bp.post("/community/shake/draw")(draw)
    bp.post("/community/shake/nod")(nod)
    bp.post("/community/shake/nods/<int:nod_id>")(answer_nod)
    bp.post("/community/shake/invite")(invite)
    bp.get("/community/shake/inbox")(inbox)
    bp.post("/community/shake/asks/<int:ask_id>")(answer_ask)
