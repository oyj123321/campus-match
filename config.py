"""CampusMatch 配置 — 澳门大学为基础，逐步扩展香港"""

import os
from datetime import datetime, date, timedelta, timezone

# 项目根目录
BASE_DIR = os.path.dirname(os.path.abspath(__file__))

# 加载 .env 文件（不依赖第三方库；.env 优先于残留环境变量，避免旧 serveo URL 污染）
_ENV_FILE = os.path.join(BASE_DIR, ".env")
if os.path.exists(_ENV_FILE):
    with open(_ENV_FILE, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                key, _, val = line.partition("=")
                key, val = key.strip(), val.strip().strip('"').strip("'")
                if key:
                    os.environ[key] = val

# Flask
_DEFAULT_SECRET_KEY = "campus-match-dev-secret-key-change-in-production"
SECRET_KEY = os.environ.get("SECRET_KEY", _DEFAULT_SECRET_KEY)
USING_DEFAULT_SECRET_KEY = SECRET_KEY == _DEFAULT_SECRET_KEY
FLASK_DEBUG = os.environ.get("FLASK_DEBUG", "true").lower() == "true"
SQLALCHEMY_DATABASE_URI = os.environ.get(
    "DATABASE_URL",
    f"sqlite:///{os.path.join(BASE_DIR, 'instance', 'campus_match.db')}"
)

# 公网地址（serveo 隧道自动设置，也可手动指定）
PUBLIC_URL = os.environ.get("PUBLIC_URL", "http://127.0.0.1:5000")

# 邮件配置 — MAIL_PROVIDER=smtp（QQ）、resend 或 aliyun
MAIL_ENABLED = os.environ.get("MAIL_ENABLED", "false").lower() == "true"
MAIL_PROVIDER = os.environ.get("MAIL_PROVIDER", "smtp").strip().lower()  # smtp | resend | aliyun
MAIL_SERVER = os.environ.get("MAIL_SERVER", "smtp.qq.com")
MAIL_PORT = int(os.environ.get("MAIL_PORT", "587"))
MAIL_USERNAME = os.environ.get("MAIL_USERNAME", "")       # 你的 QQ 邮箱地址
MAIL_PASSWORD = os.environ.get("MAIL_PASSWORD", "")       # QQ 邮箱 SMTP 授权码（不是 QQ 密码！）
# 发件人：勿用 noreply（Resend/邮箱服务商会降送达率）；用 hello@ 等可回复地址
MAIL_FROM = os.environ.get(
    "MAIL_FROM",
    MAIL_USERNAME or "CampusMatch <hello@campusmatch.com.cn>",
)
# Resend：https://resend.com → API Keys；发信域名需先在 Resend 验证
RESEND_API_KEY = os.environ.get("RESEND_API_KEY", "")
RESEND_DAILY_LIMIT = int(os.environ.get("RESEND_DAILY_LIMIT", "100"))
RESEND_FROM = os.environ.get("RESEND_FROM", MAIL_FROM)
ALIYUN_FROM = os.environ.get("ALIYUN_FROM", MAIL_USERNAME)
ALIYUN_DAILY_LIMIT = int(os.environ.get("ALIYUN_DAILY_LIMIT", "2000"))
MAIL_DAILY_LIMIT = int(os.environ.get(
    "MAIL_DAILY_LIMIT",
    "2000" if MAIL_PROVIDER == "aliyun" else str(RESEND_DAILY_LIMIT),
))
if MAIL_PROVIDER == "hybrid":
    MAIL_DAILY_LIMIT = max(0, RESEND_DAILY_LIMIT) + max(0, ALIYUN_DAILY_LIMIT)


def _extract_email(raw: str) -> str:
    """从 `Name <a@b.com>` 或纯地址中取出邮箱。"""
    import re

    s = (raw or "").strip()
    m = re.search(r"<([^>]+)>", s)
    if m:
        return m.group(1).strip()
    if "@" in s and " " not in s:
        return s
    m2 = re.search(r"[\w.+\-]+@[\w.\-]+\.\w+", s)
    return m2.group(0) if m2 else s


# 运营联系 / 删号申请（可写在 .env；与发信 MAIL_FROM 分开）
CONTACT_EMAIL = (
    os.environ.get("CONTACT_EMAIL")
    or "y283664393@gmail.com"
)


# ============================================================
# 高校邮箱域名 — 扩展路径：
#   澳门大学 → 澳门科技/理工/旅游 → 香港 → 深圳/珠海
# ============================================================
SCHOOL_DOMAINS = {
    # ---- 澳门 ----
    # 澳大：主域 @um.edu.mo；兼容学生 Connect @connect.um.edu.mo、旧域 @umac.mo
    "澳门大学":       ["um.edu.mo", "connect.um.edu.mo", "umac.mo"],
    # 科大：学生 Outlook 为 学号@student.must.edu.mo；教职员/旧号仍用 @must.edu.mo
    "澳门科技大学":   ["student.must.edu.mo", "must.edu.mo"],
    "澳门理工大学":   ["mpu.edu.mo"],
    # 旅游大学：现行 @utm.edu.mo，旧域 @iftm.edu.mo / @ift.edu.mo 均可注册，不互拦
    "澳门旅游大学":   ["utm.edu.mo", "iftm.edu.mo", "ift.edu.mo"],
    "澳门城市大学":   ["cityu.edu.mo"],

    # ---- 珠海 ----
    # 学生邮箱是 @mail.bnu.edu.cn，教职员是 @bnu.edu.cn。北京、珠海共用，邮箱分不出校区。
    "北京师范大学": ["mail.bnu.edu.cn", "bnu.edu.cn"],
    # 部门信箱用 @bitzh.edu.cn，就业网仍用 @zhbit.com，两边今天都能收信。网页登录是 mail.zhbit.com，不是邮箱域名。不收北京校本部 @bit.edu.cn。
    "北京理工大学（珠海）": ["bitzh.edu.cn", "zhbit.com", "mail.bitzh.edu.cn"],
    # 学生邮箱是 @mail.bnbu.edu.cn。学校公告 2026-09-01 停用 @uic.edu.cn，但 2026-12-07 旧域名仍能收信，先留下。
    "北师香港浸会大学": ["mail.bnbu.edu.cn", "bnbu.edu.cn", "mail.uic.edu.cn", "uic.edu.cn"],
    # 在读学生打开的是 NetID@mail2.sysu.edu.cn。公务邮箱 @mail.sysu.edu.cn 另收。
    # 广州、珠海、深圳共用这套邮箱，分不出校区。不收毕业生 @alumni.sysu.edu.cn / @mail3.sysu.edu.cn。
    "中山大学": ["mail2.sysu.edu.cn", "mail.sysu.edu.cn"],

    # ---- 香港八大 ----
    # 每校先写学生网页邮箱，再写教职员域名。同一本地名跨域名仍视为同一人，不能各开一号。
    "香港大学": ["connect.hku.hk", "hku.hk"],
    "香港中文大学": ["link.cuhk.edu.hk", "cuhk.edu.hk"],
    "香港科技大学": ["connect.ust.hk", "ust.hk"],
    "香港理工大学": ["connect.polyu.hk", "polyu.edu.hk"],
    "香港城市大学": ["my.cityu.edu.hk", "cityu.edu.hk"],
    "香港浸会大学": ["life.hkbu.edu.hk", "hkbu.edu.hk"],
    "岭南大学": ["ln.hk", "ln.edu.hk"],
    "香港教育大学": ["s.eduhk.hk", "eduhk.hk"],
}

# 匹配配置
# one_to_one（默认）：按分降序试候选，跳过硬性底线后只落库 1 人
# top_n：旧行为，一次返回多人（调试用，设 MATCH_MODE=top_n）
MATCH_MODE = os.environ.get("MATCH_MODE", "one_to_one")  # one_to_one | top_n | batch
MATCH_TOP_N = int(os.environ.get("MATCH_TOP_N", "1"))  # top_n 模式返回人数；one_to_one 最终仍只配 1 人
MATCH_MIN_SCORE = float(os.environ.get("MATCH_MIN_SCORE", "0.15"))  # 契合度门槛，默认 15%（不对用户展示分数）
BATCH_MATCH_DAY = int(os.environ.get("BATCH_MATCH_DAY", "1"))   # 0=周一 … 1=周二
BATCH_MATCH_HOUR = int(os.environ.get("BATCH_MATCH_HOUR", "21"))  # 晚 9 点
MATCH_DELAY_SECONDS = 0
# 运营额度：每人每周最多参与 1 次新匹配（发起或被配都算）
MATCH_WEEKLY_NEW_LIMIT = int(os.environ.get("MATCH_WEEKLY_NEW_LIMIT", "1"))
MATCH_COOLDOWN_HOURS = int(os.environ.get("MATCH_COOLDOWN_HOURS", "12"))
BATCH_SCHEDULER_ENABLED = os.environ.get("BATCH_SCHEDULER_ENABLED", "false").lower() == "true"
ADMIN_SECRET = os.environ.get("ADMIN_SECRET", "")
# 揭晓仪式：需本周 opt-in 才进批量池；冷启动仍可开即时匹配
REVEAL_REQUIRE_OPT_IN = os.environ.get("REVEAL_REQUIRE_OPT_IN", "true").lower() == "true"
# 提前揭晓已关闭。每周预约后统一揭晓。环境变量不能再打开。
INSTANT_MATCH_ENABLED = False
# 跨校总闸：true 时，允许按「双方互相勾选对方学校」做跨校配对
CROSS_SCHOOL_MATCHING_ENABLED = os.environ.get("CROSS_SCHOOL_MATCHING_ENABLED", "true").lower() == "true"
# 配对成功后第 N 天发破冰随访（催打招呼；避开整周揭晓日）
ICEBREAKER_FOLLOWUP_DAYS = int(os.environ.get("ICEBREAKER_FOLLOWUP_DAYS", "3"))
# 「暂未配对」提醒 + 破冰随访（匹配成功始终发信）
MAIL_NO_MATCH_ENABLED = os.environ.get("MAIL_NO_MATCH_ENABLED", "true").lower() == "true"
ICEBREAKER_FOLLOWUP_ENABLED = os.environ.get("ICEBREAKER_FOLLOWUP_ENABLED", "true").lower() == "true"
# 未完成问卷催填邮件（脚本/管理 API；脚本需显式 --send 才会发）
MAIL_INCOMPLETE_NUDGE_ENABLED = os.environ.get("MAIL_INCOMPLETE_NUDGE_ENABLED", "true").lower() == "true"
INCOMPLETE_NUDGE_COOLDOWN_DAYS = int(os.environ.get("INCOMPLETE_NUDGE_COOLDOWN_DAYS", "3"))

# 验证码
VERIFICATION_EXPIRE_SECONDS = 600  # 10 分钟
# 注册/重发验证码限流（同一邮箱）
REGISTER_RATE_LIMIT = int(os.environ.get("REGISTER_RATE_LIMIT", "5"))  # 窗口内最多次数
REGISTER_RATE_WINDOW = int(os.environ.get("REGISTER_RATE_WINDOW", "3600"))  # 秒
# 未过期验证码的最短重发间隔；期内连点不换码、不占用小时额度
REGISTER_RESEND_SECONDS = int(os.environ.get("REGISTER_RESEND_SECONDS", "60"))

# 每人每天仅可登录一次（澳门时区日界）；额度紧张时可 true
LOGIN_ONCE_PER_DAY = os.environ.get("LOGIN_ONCE_PER_DAY", "false").lower() == "true"
# 同设备登录保留天数：会话 cookie + 设备信任 cookie；期内再登录不发验证码
SESSION_REMEMBER_DAYS = int(os.environ.get("SESSION_REMEMBER_DAYS", "7"))
DEVICE_COOKIE_NAME = "cm_device"
# 学历功能上线日（UTC）：此前注册且尚未填学历的用户，默认愿意跨学历
CROSS_DEGREE_LEGACY_BEFORE = datetime(2026, 9, 4, 0, 0, 0)
# 全站公告：.env 设 SITE_ANNOUNCEMENT= 可强制清空；未设置则用默认运营文案
_DEFAULT_SITE_ANNOUNCEMENT = (
    "现在可以把 CampusMatch 添加到手机主屏幕了。找搭子、找舍友、看匹配，点图标就能打开。「返回首页」也会保留登录状态。"
)
if "SITE_ANNOUNCEMENT" in os.environ:
    SITE_ANNOUNCEMENT = os.environ.get("SITE_ANNOUNCEMENT", "").strip()
    SITE_ANNOUNCEMENT_I18N = False
else:
    SITE_ANNOUNCEMENT = _DEFAULT_SITE_ANNOUNCEMENT
    SITE_ANNOUNCEMENT_I18N = True

# 中秋（2026-09-25）到国庆假期：澳门时区。FESTIVAL_AUTUMN=on/off 可强制开关。
FESTIVAL_AUTUMN_START = date(2026, 9, 22)
FESTIVAL_AUTUMN_END = date(2026, 10, 8)


def festival_autumn_active():
    flag = (os.environ.get("FESTIVAL_AUTUMN") or "").strip().lower()
    if flag in ("1", "true", "on", "yes"):
        return True
    if flag in ("0", "false", "off", "no"):
        return False
    today = datetime.now(timezone(timedelta(hours=8))).date()
    return FESTIVAL_AUTUMN_START <= today <= FESTIVAL_AUTUMN_END


# 万圣节当周到次日：澳门时区。FESTIVAL_HALLOWEEN=on/off 可强制开关。
FESTIVAL_HALLOWEEN_START = date(2026, 10, 22)
FESTIVAL_HALLOWEEN_END = date(2026, 11, 1)


def festival_halloween_active():
    flag = (os.environ.get("FESTIVAL_HALLOWEEN") or "").strip().lower()
    if flag in ("1", "true", "on", "yes"):
        return True
    if flag in ("0", "false", "off", "no"):
        return False
    today = datetime.now(timezone(timedelta(hours=8))).date()
    return FESTIVAL_HALLOWEEN_START <= today <= FESTIVAL_HALLOWEEN_END


# 圣诞冰雪季（11 月底到元旦）：澳门时区。FESTIVAL_CHRISTMAS=on/off 可强制开关。
FESTIVAL_CHRISTMAS_START = date(2026, 11, 25)
FESTIVAL_CHRISTMAS_END = date(2027, 1, 1)


def festival_christmas_active():
    flag = (os.environ.get("FESTIVAL_CHRISTMAS") or "").strip().lower()
    if flag in ("1", "true", "on", "yes"):
        return True
    if flag in ("0", "false", "off", "no"):
        return False
    today = datetime.now(timezone(timedelta(hours=8))).date()
    return FESTIVAL_CHRISTMAS_START <= today <= FESTIVAL_CHRISTMAS_END


# weekday 显示名（供前端）
WEEKDAY_LABELS = ["周一", "周二", "周三", "周四", "周五", "周六", "周日"]
