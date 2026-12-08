"""CampusMatch 数据库模型 v2"""

from flask_sqlalchemy import SQLAlchemy
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo
import secrets, json

db = SQLAlchemy()
EXPRESS_BIO_MIN = 30
EDUCATION_LEVELS = ("bachelor", "master", "doctorate")
# 研究生自报的本科档次，以及「卡本科」时可接受的档次。211 含 985 和 C9，985 含 C9。海外本科含澳门高校。
BACHELOR_TIERS = ("macau", "c9", "p985", "p211", "overseas", "other")
# 关闭参与匹配时的可选原因码（前端选择题）
EXIT_REASON_CODES = (
    "busy",           # 最近太忙 / 学业压力
    "found_someone",  # 已经有对象了
    "need_break",     # 暂时不想认识新人
    "match_quality",  # 配对体验一般
    "privacy",        # 隐私顾虑
    "other",          # 其他（可填备注）
)


class AccountDeletion(db.Model):
    """Anonymous deletion receipts; no identity, contact or free-text data."""
    __tablename__ = "account_deletions"
    id = db.Column(db.Integer, primary_key=True)
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow, index=True)
    school = db.Column(db.String(64))
    verified = db.Column(db.Boolean)


class PoolEvent(db.Model):
    """User-owned participation history, removed on account deletion."""
    __tablename__ = "pool_events"
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False, index=True)
    kind = db.Column(db.String(24), nullable=False)
    reason_code = db.Column(db.String(32))
    reason_note = db.Column(db.String(280))
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow, index=True)


class ParticipationWeek(db.Model):
    __tablename__ = "participation_weeks"
    week_start = db.Column(db.Date, primary_key=True)
    completed_at = db.Column(db.DateTime, nullable=False)


class WeeklyParticipation(db.Model):
    __tablename__ = "weekly_participation"
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False, index=True)
    week_start = db.Column(db.Date, nullable=False, index=True)
    matched = db.Column(db.Boolean, nullable=False, default=False)
    __table_args__ = (db.UniqueConstraint("user_id", "week_start"),)


class User(db.Model):
    __tablename__ = "users"

    id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    school = db.Column(db.String(64), nullable=False, index=True)
    email = db.Column(db.String(128), unique=True, nullable=False, index=True)
    email_verified = db.Column(db.Boolean, default=False)
    verification_token = db.Column(db.String(64), unique=True)
    verification_sent_at = db.Column(db.DateTime, nullable=True)

    age = db.Column(db.Integer, nullable=True)
    preferred_age_min = db.Column(db.Integer, nullable=True)
    preferred_age_max = db.Column(db.Integer, nullable=True)
    age_confirmed_at = db.Column(db.DateTime, nullable=True)

    # 基本信息
    name = db.Column(db.String(32))
    gender = db.Column(db.String(16))       # male / female
    # 最近一次把性别改成男或女的时间（UTC）。改成另一个性别要满 90 天。
    gender_changed_at = db.Column(db.DateTime, nullable=True)
    # 择偶取向：想匹配的性别 male / female / both（男女不限）
    looking_for = db.Column(db.String(16))
    # bachelor / master / doctorate（本 / 硕 / 博）
    education_level = db.Column(db.String(16))
    # 愿意跨学历：不同学历需双方都勾选；未勾 = 只同学历。新用户默认 False；
    # 功能上线前且未填学历的老用户启动时回填 True。
    allow_cross_degree = db.Column(db.Boolean, default=False)
    # 愿意匹配的学历 JSON 列表。空则按 allow_cross_degree / 本人学历回退。
    accepted_degrees_json = db.Column(db.Text)
    # 硕士/博士自报的本科档次。本科生不填，匹配时按澳门高校本科。
    bachelor_tier = db.Column(db.String(16))
    # 研究生愿意接受的对方本科档次 JSON。空 = 不卡本科。
    bachelor_require_json = db.Column(db.Text)
    wechat_id = db.Column(db.String(128))  # 附加联系方式（必填，如微信）；学校邮箱配对成功后也会互见
    bio = db.Column(db.Text)

    # 问卷答案 (JSON)
    # 格式: {"1": 3, "2": 5, "25": ["科幻/奇幻", "悬疑/犯罪"], ...}
    answers_json = db.Column(db.Text)

    # 特征向量 (JSON array of floats)
    feature_vector_json = db.Column(db.Text)

    # 用户标记为"对我很重要"的问题 ID
    important_qids_json = db.Column(db.Text)

    # 时间戳
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    last_login_at = db.Column(db.DateTime, nullable=True)  # 最近成功登录（用于每日登录限制）
    last_matched_at = db.Column(db.DateTime, nullable=True)
    # 本周预约匹配：ISO 周键，如 "2026-W31"；与当前周相同表示已 opt-in
    opt_in_week = db.Column(db.String(16))
    # 对「下一周」的回答：yes 有 / no 无 / later 再说。只作用于 next_availability_week。
    next_availability = db.Column(db.String(8))
    next_availability_week = db.Column(db.String(16))
    # 第一次进池时自动预约过的时间；有值后不再自动续周
    debut_opted_at = db.Column(db.DateTime, nullable=True)
    # 连续三周未出现、提醒信已发出的时间。登录或再次预约后清空，才会再提醒。
    dormant_notice_at = db.Column(db.DateTime, nullable=True)
    # 每周预约规则变更说明信发出的时间。只发一次。
    weekly_rule_notice_at = db.Column(db.DateTime, nullable=True)
    # 上线时给老用户保留的过渡周（ISO 周键）。有值后不再自动续。
    rhythm_grace_week = db.Column(db.String(16))
    # 运营补偿：仅在 quota_bonus_week 等于当前 ISO 周时，加在每周上限上
    quota_bonus = db.Column(db.Integer, default=0)
    quota_bonus_week = db.Column(db.String(16))
    invite_code = db.Column(db.String(16), unique=True, index=True)
    invited_by_id = db.Column(db.Integer, index=True)
    invite_bound_at = db.Column(db.DateTime, nullable=True)
    invite_redeemed_at = db.Column(db.DateTime, nullable=True)
    invite_quota_week = db.Column(db.String(16))
    # 是否愿意参与跨校（兼容旧字段；与 cross_schools_json 同步：非空列表则为 True）
    allow_cross_school = db.Column(db.Boolean, default=False)
    # 愿意跨配的学校名列表 JSON，如 ["澳门科技大学"]；双向白名单；空=只同校
    cross_schools_json = db.Column(db.Text)
    # 总开关：关则不进匹配池、不能预约/提前揭晓；历史配对仍可看
    open_to_match = db.Column(db.Boolean, default=True)
    # 配对成功后是否愿意收「双方都同意才发」的回访邮件；默认关
    want_match_followup = db.Column(db.Boolean, default=False)
    # 关闭参与匹配时的可选退出原因（code + 备注）
    exit_reason_code = db.Column(db.String(32))
    exit_reason_note = db.Column(db.String(280))
    # 被超过 3 位不同同学拉黑后停用到这个时间（UTC）。到期自动恢复，中途解除拉黑也不提前结束。
    suspended_until = db.Column(db.DateTime, nullable=True)
    exit_reason_at = db.Column(db.DateTime, nullable=True)
    # 问卷推演 MBTI 报告 JSON（娱乐向，不参与匹配）
    mbti_json = db.Column(db.Text)
    # 上次「未完成问卷」催填邮件时间（UTC）
    incomplete_nudge_at = db.Column(db.DateTime, nullable=True)
    # 「找搭子可以摇人」上线说明信发出的时间。只发一次。
    shake_launch_notice_at = db.Column(db.DateTime, nullable=True)
    # 冰雪节礼盒：点开后记下时间，并送一次还没用的摇人刷新。
    shake_gift_at = db.Column(db.DateTime, nullable=True)
    shake_gift_left = db.Column(db.Integer, nullable=False, default=0)
    # full = 39 题问卷；privacy/express = 隐私模式（昵称/性别/取向 + 一段话，微信可选）
    profile_mode = db.Column(db.String(16), default="full")

    tags = db.relationship("UserTag", backref="user", lazy="joined", cascade="all, delete-orphan")

    @property
    def mbti_report(self):
        if not self.mbti_json:
            return None
        try:
            return json.loads(self.mbti_json)
        except (TypeError, ValueError, json.JSONDecodeError):
            return None

    @mbti_report.setter
    def mbti_report(self, value):
        if value is None:
            self.mbti_json = None
        else:
            self.mbti_json = json.dumps(value, ensure_ascii=False)

    @property
    def answers(self):
        """返回 {int_qid: value}；JSON 键一律规范为 int，避免匹配时 get(1) 读不到 '1'。"""
        if not self.answers_json:
            return {}
        raw = json.loads(self.answers_json)
        normalized = {}
        for k, v in raw.items():
            try:
                normalized[int(k)] = v
            except (TypeError, ValueError):
                continue
        return normalized

    @answers.setter
    def answers(self, value):
        payload = {}
        for k, v in (value or {}).items():
            try:
                payload[str(int(k))] = v
            except (TypeError, ValueError):
                payload[str(k)] = v
        self.answers_json = json.dumps(payload, ensure_ascii=False)

    @property
    def feature_vector(self):
        if self.feature_vector_json:
            return json.loads(self.feature_vector_json)
        return None

    @feature_vector.setter
    def feature_vector(self, value):
        if value is not None:
            self.feature_vector_json = json.dumps(value)
        else:
            self.feature_vector_json = None

    @property
    def important_qids(self):
        if not self.important_qids_json:
            return set()
        raw = json.loads(self.important_qids_json)
        out = set()
        for x in raw:
            try:
                out.add(int(x))
            except (TypeError, ValueError):
                continue
        return out

    @important_qids.setter
    def important_qids(self, value):
        ids = []
        for x in (value or []):
            try:
                ids.append(int(x))
            except (TypeError, ValueError):
                continue
        self.important_qids_json = json.dumps(ids)

    def generate_token(self):
        self.verification_token = secrets.token_hex(3).upper()
        self.verification_sent_at = datetime.utcnow()
        return self.verification_token

    def effective_looking_for(self):
        """未设置时按异性默认，兼容旧数据。"""
        if self.looking_for in ("male", "female", "both"):
            return self.looking_for
        if self.gender == "male":
            return "female"
        if self.gender == "female":
            return "male"
        return "both"

    def accepts_gender(self, other_gender):
        pref = self.effective_looking_for()
        if pref == "both":
            return other_gender in ("male", "female")
        return pref == other_gender

    def is_express(self):
        return (self.profile_mode or "full") in ("express", "privacy")

    def questionnaire_completed(self):
        """检查是否完成了问卷"""
        from questionnaire import QUESTIONS

        answers = self.answers
        if not answers:
            return False
        for q in QUESTIONS:
            value = answers.get(q["id"])
            if q.get("optional") or q["type"] == "text":
                continue
            if q["type"] == "scale":
                if value is None:
                    return False
            elif not isinstance(value, list) or not value:
                return False
        return True

    def is_legacy_degree_user(self):
        """学历功能上线前注册：未填学历也可进池，不按本硕博过滤。"""
        from config import CROSS_DEGREE_LEGACY_BEFORE

        created = self.created_at
        if created is None:
            return True
        return created < CROSS_DEGREE_LEGACY_BEFORE

    def education_known(self):
        return (self.education_level or "") in EDUCATION_LEVELS

    def accepted_degree_list(self):
        """愿意匹配的学历。未单独保存时：开过跨学历=三种都要，否则只含本人学历。"""
        if self.accepted_degrees_json:
            try:
                raw = json.loads(self.accepted_degrees_json)
            except (TypeError, ValueError, json.JSONDecodeError):
                raw = []
            out = []
            for x in raw or []:
                name = str(x).strip()
                if name in EDUCATION_LEVELS and name not in out:
                    out.append(name)
            return [x for x in EDUCATION_LEVELS if x in out]
        if self.allow_cross_degree:
            return list(EDUCATION_LEVELS)
        level = (self.education_level or "").strip()
        if level in EDUCATION_LEVELS:
            return [level]
        return []

    def set_accepted_degrees(self, levels):
        """至少一种。返回是否写入成功。同步旧的 allow_cross_degree，供尚未迁移的脚本读取。"""
        picked = []
        for x in levels or []:
            name = str(x).strip()
            if name in EDUCATION_LEVELS and name not in picked:
                picked.append(name)
        out = [x for x in EDUCATION_LEVELS if x in picked]
        if not out:
            return False
        self.accepted_degrees_json = json.dumps(out)
        own = (self.education_level or "").strip()
        self.allow_cross_degree = out != [own]
        return True

    def known_bachelor_tier(self):
        """本科生按当前澳门高校。研究生用自报档次，没填则未知。"""
        level = (self.education_level or "").strip()
        if level == "bachelor":
            return "macau"
        if level in ("master", "doctorate"):
            tier = (self.bachelor_tier or "").strip()
            return tier if tier in BACHELOR_TIERS else ""
        return ""

    def bachelor_require_list(self):
        """只有硕士和博士的名单会卡对方。空名单表示不卡。"""
        if (self.education_level or "").strip() not in ("master", "doctorate"):
            return []
        if not self.bachelor_require_json:
            return []
        try:
            raw = json.loads(self.bachelor_require_json)
        except (TypeError, ValueError, json.JSONDecodeError):
            return []
        out = []
        for item in raw or []:
            name = str(item).strip()
            if name in BACHELOR_TIERS and name not in out:
                out.append(name)
        return [x for x in BACHELOR_TIERS if x in out]

    def set_bachelor_require(self, tiers):
        """空列表表示不卡。出现未知档次则不写入。"""
        picked = []
        for item in tiers or []:
            name = str(item).strip()
            if name not in BACHELOR_TIERS:
                return False
            if name not in picked:
                picked.append(name)
        self.bachelor_require_json = json.dumps(picked) if picked else None
        return True

    def ready_to_match(self):
        """资料是否齐全（不含是否愿意进池）。老用户未填学历仍可进池。"""
        if not (
            self.email_verified
            and self.gender in ("male", "female")
            and self.looking_for in ("male", "female", "both")
            and self.feature_vector
        ):
            return False
        if not self.education_known() and not self.is_legacy_degree_user():
            return False
        if self.is_express():
            bio = (self.bio or "").strip()
            return bool((self.name or "").strip() and len(bio) >= EXPRESS_BIO_MIN)
        return bool(self.questionnaire_completed() and self.wechat_id)

    def is_open_to_match(self):
        """是否愿意进入匹配池；NULL/缺省视为 True（兼容旧数据）。"""
        return self.open_to_match is not False

    def is_suspended(self, now=None):
        until = self.suspended_until
        if not until:
            return False
        return until > (now or datetime.utcnow())

    def in_match_pool(self):
        return self.ready_to_match() and self.is_open_to_match() and not self.is_suspended()

    def get_cross_schools(self):
        """愿意跨配的学校列表（不含本校）。旧数据仅 allow_cross_school=True 时视为「其它全部学校」。"""
        from config import SCHOOL_DOMAINS

        if self.cross_schools_json:
            try:
                raw = json.loads(self.cross_schools_json)
            except (TypeError, ValueError, json.JSONDecodeError):
                raw = []
            out = []
            for s in raw or []:
                name = str(s).strip()
                if name in SCHOOL_DOMAINS and name != self.school and name not in out:
                    out.append(name)
            return out
        if self.allow_cross_school:
            return [s for s in SCHOOL_DOMAINS.keys() if s != self.school]
        return []

    def set_cross_schools(self, schools):
        from config import SCHOOL_DOMAINS

        out = []
        for s in schools or []:
            name = str(s).strip()
            if name in SCHOOL_DOMAINS and name != self.school and name not in out:
                out.append(name)
        self.cross_schools_json = json.dumps(out, ensure_ascii=False)
        self.allow_cross_school = bool(out)

    def gender_is_set(self):
        return self.gender in ("male", "female")

    def gender_change_open(self, now=None):
        """还没填过可以马上选。已填过的，满 90 天才可以换成另一个。"""
        if not self.gender_is_set():
            return True
        if self.gender_changed_at is None:
            return False
        now = now or datetime.utcnow()
        return now >= self.gender_changed_at + timedelta(days=90)

    def gender_next_change_date(self, now=None):
        """锁定期内返回上海时区的下次可改日期；可以改或还没填过则返回 None。"""
        if not self.gender_is_set() or self.gender_change_open(now):
            return None
        now = now or datetime.utcnow()
        start = self.gender_changed_at or now
        unlock = (start + timedelta(days=90)).replace(tzinfo=timezone.utc)
        return unlock.astimezone(ZoneInfo("Asia/Shanghai")).strftime("%Y-%m-%d")

    def apply_gender(self, gender, now=None):
        """写入性别。相同值直接通过。返回错误码，或 None。"""
        now = now or datetime.utcnow()
        if gender not in ("male", "female"):
            return "err.need_gender"
        current = self.gender if self.gender_is_set() else None
        if current == gender:
            if self.gender_changed_at is None:
                self.gender_changed_at = now
            return None
        if current is None:
            self.gender = gender
            self.gender_changed_at = now
            return None
        if not self.gender_change_open(now):
            if self.gender_changed_at is None:
                self.gender_changed_at = now
            return "err.gender_locked"
        self.gender = gender
        self.gender_changed_at = now
        return None

    def to_dict(self):
        return {
            "id": self.id,
            "school": self.school,
            "email": self.email,
            "email_verified": self.email_verified,
            "name": self.name,
            "gender": self.gender,
            "age": self.age,
            "preferred_age_min": self.preferred_age_min,
            "preferred_age_max": self.preferred_age_max,
            "looking_for": self.effective_looking_for(),
            "education_level": self.education_level if (self.education_level or "") in EDUCATION_LEVELS else None,
            "allow_cross_degree": bool(self.allow_cross_degree),
            "accepted_degrees": self.accepted_degree_list(),
            "bachelor_tier": self.bachelor_tier if (self.bachelor_tier or "") in BACHELOR_TIERS else None,
            "bachelor_require": self.bachelor_require_list(),
            "wechat_id": self.wechat_id,
            "bio": self.bio,
            "tags": [t.tag for t in self.tags],
            "questionnaire_completed": self.questionnaire_completed(),
            "answers": self.answers,
            "important_qids": list(self.important_qids),
            "opt_in_week": self.opt_in_week,
            "allow_cross_school": bool(self.get_cross_schools()),
            "cross_schools": self.get_cross_schools(),
            "open_to_match": self.is_open_to_match(),
            "want_match_followup": bool(self.want_match_followup),
            "mbti": self.mbti_report,
            "profile_mode": "privacy" if self.is_express() else "full",
            "invite_code": self.invite_code,
            "invited_by_id": self.invited_by_id,
        }


class UserTag(db.Model):
    __tablename__ = "user_tags"

    id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)
    tag = db.Column(db.String(32), nullable=False)

    __table_args__ = (
        db.UniqueConstraint("user_id", "tag", name="uq_user_tag"),
    )


class Match(db.Model):
    __tablename__ = "matches"

    id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    user1_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)
    user2_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)
    score = db.Column(db.Float, default=0.0)
    mode = db.Column(db.String(16), default="realtime")  # "realtime" | "batch" | "one_to_one"
    insight_json = db.Column(db.Text)  # 匹配理由
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    notified = db.Column(db.Boolean, default=False)
    # 配对约 3 天后破冰随访是否已发（每对只发一次）
    icebreaker_followup_sent = db.Column(db.Boolean, default=False)
    # 一对一：同一用户同时只应有 1 条 active=True 的配对；旧 Top-N 多条会被降为 False
    active = db.Column(db.Boolean, default=True, index=True)

    user1 = db.relationship("User", foreign_keys=[user1_id])
    user2 = db.relationship("User", foreign_keys=[user2_id])


class Blocklist(db.Model):
    """不想再匹配的人（双向生效：任一方拉黑则不再配对）。
    历史上配过的人由匹配算法硬排除，不必再进黑名单；拉黑主要用于尚未配过的人，或立刻失效当前配对。"""
    __tablename__ = "blocklist"

    id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False, index=True)
    blocked_user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False, index=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    blocked = db.relationship("User", foreign_keys=[blocked_user_id])

    __table_args__ = (
        db.UniqueConstraint("user_id", "blocked_user_id", name="uq_block_pair"),
    )


class UserReport(db.Model):
    """同学之间的举报。拉黑只表示不想匹配；超过 3 位不同同学的未驳回举报才会停用账号。"""
    __tablename__ = "user_reports"

    id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    reporter_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False, index=True)
    target_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False, index=True)
    reason = db.Column(db.String(280), nullable=False)
    # open 待审，upheld 认定，dismissed 驳回。驳回的不计入自动停用。
    status = db.Column(db.String(16), nullable=False, default="open", index=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    reviewed_at = db.Column(db.DateTime, nullable=True)
    review_note = db.Column(db.String(280), nullable=True)

    reporter = db.relationship("User", foreign_keys=[reporter_id])
    target = db.relationship("User", foreign_keys=[target_id])

    __table_args__ = (
        db.UniqueConstraint("reporter_id", "target_id", name="uq_user_report_pair"),
    )


class ProductJourney(db.Model):
    """First observed milestones for new registrations; no answers/contact data."""
    __tablename__ = "product_journeys"
    user_id = db.Column(db.Integer, db.ForeignKey('users.id'), primary_key=True)
    school = db.Column(db.String(64), nullable=False)
    registered_at = db.Column(db.DateTime, nullable=False, index=True)
    verified_at = db.Column(db.DateTime)
    profile_at = db.Column(db.DateTime)
    participated_at = db.Column(db.DateTime)
    viewed_at = db.Column(db.DateTime)


class MatchingRound(db.Model):
    """Aggregate-only batch diagnostics; no participant IDs or profile snapshots."""
    __tablename__ = "matching_rounds"
    id = db.Column(db.Integer, primary_key=True)
    started_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    finished_at = db.Column(db.DateTime)
    status = db.Column(db.String(16), default="running", nullable=False)
    report_json = db.Column(db.Text, default="{}", nullable=False)


class CommunityEntry(db.Model):
    __tablename__ = "community_entries"
    __table_args__ = {"sqlite_autoincrement": True}
    id = db.Column(db.Integer, primary_key=True)
    author_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False, index=True)
    parent_id = db.Column(db.Integer, db.ForeignKey("community_entries.id"), index=True)
    category = db.Column(db.String(16), nullable=False)
    school = db.Column(db.String(64), nullable=False)
    title = db.Column(db.String(80), nullable=False, default="")
    body = db.Column(db.Text, nullable=False)
    anonymous = db.Column(db.Boolean, nullable=False, default=False)
    status = db.Column(db.String(16), nullable=False, default="published", index=True)
    pinned = db.Column(db.Boolean, nullable=False, default=False)
    place = db.Column(db.String(80), nullable=False, default="")
    capacity = db.Column(db.Integer)
    fee = db.Column(db.String(16), nullable=False, default="")
    audience = db.Column(db.String(16), nullable=False, default="any")  # any / male / female
    starts_at = db.Column(db.DateTime)
    flexible = db.Column(db.Boolean, nullable=False, default=False)
    ongoing = db.Column(db.Boolean, nullable=False, default=False)
    cancelled = db.Column(db.Boolean, nullable=False, default=False)
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow, index=True)
    author = db.relationship("User", foreign_keys=[author_id], lazy="joined")


class CommunityMember(db.Model):
    """A seat or waitlist place on a buddy plan. The host is not a row; they count as one."""
    __tablename__ = "community_members"
    plan_id = db.Column(db.Integer, db.ForeignKey("community_entries.id"), primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), primary_key=True)
    state = db.Column(db.String(16), nullable=False)
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)
    user = db.relationship("User", lazy="joined")


class CommunityReaction(db.Model):
    __tablename__ = "community_reactions"
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), primary_key=True)
    entry_id = db.Column(db.Integer, db.ForeignKey("community_entries.id"), primary_key=True)
    kind = db.Column(db.String(16), primary_key=True)


class CommunityReport(db.Model):
    __tablename__ = "community_reports"
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False, index=True)
    entry_id = db.Column(db.Integer, db.ForeignKey("community_entries.id"), nullable=False, index=True)
    reason = db.Column(db.String(280), nullable=False)
    resolved = db.Column(db.Boolean, nullable=False, default=False, index=True)
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)
    __table_args__ = (db.UniqueConstraint("user_id", "entry_id"),)


class CommunityBan(db.Model):
    __tablename__ = "community_bans"
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), primary_key=True)
    until = db.Column(db.DateTime, nullable=False)
    reason = db.Column(db.String(280), nullable=False)


class CommunityLimit(db.Model):
    __tablename__ = "community_limits"
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), primary_key=True)
    action = db.Column(db.String(16), primary_key=True)
    last_at = db.Column(db.DateTime, nullable=False)


class CommunityAudit(db.Model):
    __tablename__ = "community_audits"
    id = db.Column(db.Integer, primary_key=True)
    entry_id = db.Column(db.Integer, db.ForeignKey("community_entries.id"), index=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), index=True)
    action = db.Column(db.String(24), nullable=False)
    reason = db.Column(db.String(280), nullable=False)
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)


class RoommateProfile(db.Model):
    """One living card per user per academic year. Not used by romantic matching."""
    __tablename__ = "roommate_profiles"
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), primary_key=True)
    season = db.Column(db.String(16), primary_key=True)
    college = db.Column(db.String(32), nullable=False)
    area = db.Column(db.String(32), nullable=False, default="")
    degree = db.Column(db.String(16), nullable=False)
    sleep = db.Column(db.String(24), nullable=False)
    tidy = db.Column(db.String(16), nullable=False)
    social = db.Column(db.String(16), nullable=False)
    smoke = db.Column(db.String(16), nullable=False)
    guests = db.Column(db.String(16), nullable=False)
    note = db.Column(db.String(200), nullable=False, default="")
    updated_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)
    user = db.relationship("User", lazy="joined")


class RoommateWish(db.Model):
    __tablename__ = "roommate_wishes"
    season = db.Column(db.String(16), primary_key=True)
    from_id = db.Column(db.Integer, db.ForeignKey("users.id"), primary_key=True)
    to_id = db.Column(db.Integer, db.ForeignKey("users.id"), primary_key=True)
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)


class RoommatePair(db.Model):
    """One confirmed roommate per user per academic year. low_id < high_id."""
    __tablename__ = "roommate_pairs"
    __table_args__ = (db.UniqueConstraint("season", "low_id", "high_id"),)
    id = db.Column(db.Integer, primary_key=True)
    season = db.Column(db.String(16), nullable=False, index=True)
    low_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False, index=True)
    high_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False, index=True)
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)


class RoommateSeat(db.Model):
    """One seat per user per academic year, so two confirms cannot both succeed."""
    __tablename__ = "roommate_seats"
    season = db.Column(db.String(16), primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), primary_key=True)
    pair_id = db.Column(db.Integer, db.ForeignKey("roommate_pairs.id"), nullable=False)


class ShakeCard(db.Model):
    """One friend card inside 找搭子. Seeded from the account, shown only after the person saves it."""
    __tablename__ = "shake_cards"
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), primary_key=True)
    looking = db.Column(db.Boolean, nullable=False, default=True)
    # 愿意被异性刷到。对方还要自己打开「刷到异性」，才会在对方的摇人里出现。
    open_cross = db.Column(db.Boolean, nullable=False, default=False)
    # 自己的摇人里也出现愿意被异性刷到的异性。
    see_cross = db.Column(db.Boolean, nullable=False, default=False)
    topics_json = db.Column(db.Text, nullable=False, default="[]")
    about = db.Column(db.String(300), nullable=False, default="")
    note = db.Column(db.String(300), nullable=False, default="")
    updated_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)
    user = db.relationship("User", lazy="joined")


class ShakeSeen(db.Model):
    __tablename__ = "shake_seen"
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), primary_key=True)
    kind = db.Column(db.String(16), primary_key=True)
    target_id = db.Column(db.Integer, primary_key=True)
    seen_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)


class ShakeDay(db.Model):
    """Pages already drawn today, so 上一页 stays put. day is the Macau calendar date."""
    __tablename__ = "shake_days"
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), primary_key=True)
    kind = db.Column(db.String(16), primary_key=True)
    day = db.Column(db.String(10), primary_key=True)
    pages_json = db.Column(db.Text, nullable=False, default="[]")


class ShakeNod(db.Model):
    """A greeting. School email appears only after the two nods are both accepted."""
    __tablename__ = "shake_nods"
    __table_args__ = (db.UniqueConstraint("from_id", "to_id"),)
    id = db.Column(db.Integer, primary_key=True)
    from_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False, index=True)
    to_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False, index=True)
    message = db.Column(db.String(200), nullable=False, default="")
    status = db.Column(db.String(16), nullable=False, default="pending")
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)


class ShakeAsk(db.Model):
    """Invite into my squad, or apply to someone else's. plan_id is the squad."""
    __tablename__ = "shake_asks"
    __table_args__ = (db.UniqueConstraint("from_id", "to_id", "plan_id", "kind"),)
    id = db.Column(db.Integer, primary_key=True)
    from_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False, index=True)
    to_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False, index=True)
    plan_id = db.Column(db.Integer, db.ForeignKey("community_entries.id"), nullable=False, index=True)
    kind = db.Column(db.String(16), nullable=False)
    message = db.Column(db.String(200), nullable=False, default="")
    status = db.Column(db.String(16), nullable=False, default="pending")
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)


class TrafficDay(db.Model):
    """Anonymous daily page and visitor totals for the private admin dashboard."""
    __tablename__ = "traffic_days"

    day = db.Column(db.Date, primary_key=True)
    page_views = db.Column(db.Integer, nullable=False, default=0)
    unique_visitors = db.Column(db.Integer, nullable=False, default=0)


class TrafficVisitor(db.Model):
    """One irreversible browser identifier hash per Macau calendar day."""
    __tablename__ = "traffic_visitors"

    id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    day = db.Column(db.Date, nullable=False, index=True)
    visitor_hash = db.Column(db.String(64), nullable=False)

    __table_args__ = (
        db.UniqueConstraint("day", "visitor_hash", name="uq_traffic_day_visitor"),
    )
