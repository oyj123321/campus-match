import json
import unittest
from datetime import datetime, timedelta
from pathlib import Path

from flask import Flask

from community import bp, purge_community
from models import (db, User, CommunityEntry as Entry, CommunityMember as Member,
                    ShakeCard, ShakeNod, ShakeAsk, ShakeDay)
from shake import seed_for


class ShakeTests(unittest.TestCase):
    def setUp(self):
        self.app = Flask(__name__, template_folder=str(Path(__file__).resolve().parents[1] / "templates"))
        self.app.config.update(TESTING=True, SECRET_KEY="shake-tests", SQLALCHEMY_DATABASE_URI="sqlite:///:memory:")
        db.init_app(self.app)
        self.app.register_blueprint(bp)
        self.ctx = self.app.app_context()
        self.ctx.push()
        db.create_all()
        self.me = self.make("me@school.test", "我", "female", school="澳大")
        self.her = self.make("her@school.test", "小夏", "female", school="澳大")
        self.him = self.make("him@school.test", "小冬", "male", school="澳大")
        db.session.commit()
        self.client = self.app.test_client()
        self.login(self.me)

    def tearDown(self):
        db.session.remove()
        db.drop_all()
        self.ctx.pop()

    def make(self, email, name, gender, school="澳大", **extra):
        user = User(email=email, school=school, name=name, gender=gender, email_verified=True, **extra)
        db.session.add(user)
        db.session.flush()
        return user

    def login(self, user):
        with self.client.session_transaction() as session:
            session.clear()
            session["user_id"] = user.id
            session["community_csrf"] = "test-csrf"

    def post(self, url, **data):
        return self.client.post(url, data={"csrf": "test-csrf", **data})

    def card(self, user, topics=None, note="周末想自习", **flags):
        db.session.add(ShakeCard(user_id=user.id, looking=True,
                                 topics_json=json.dumps(topics or ["学习"], ensure_ascii=False),
                                 note=note, **flags))
        db.session.commit()

    def test_seed_uses_interests_and_squads_not_romance(self):
        self.me.bio = "喜欢安静的图书馆"
        self.me.answers = {"5": 1, "25": ["喜剧"], "28": ["不玩游戏"], "30": ["跑步/健身"]}
        self.me.wechat_id = "secret-wx"
        db.session.add(Entry(author_id=self.me.id, school=self.me.school, category="study",
                             title="自习", body="一起", place="图书馆", capacity=4, fee="free",
                             starts_at=datetime.utcnow() + timedelta(days=1)))
        db.session.commit()
        about, note = seed_for(self.me)
        self.assertIn("看电影", about)
        self.assertIn("跑步/健身", about)
        self.assertIn("学习", about)
        self.assertIn("喜欢安静的图书馆", about)
        self.assertNotIn("打游戏", about)
        self.assertEqual(note, "")
        self.assertNotIn("secret-wx", about)
        english, _ = seed_for(self.me, "en")
        self.assertIn("Running/Gym", english)
        self.assertIn("films", english)
        self.assertIn("studying", english)

    def test_same_gender_only_and_email_after_both_nod(self):
        self.card(self.me)
        self.card(self.her)
        self.him.wechat_id = "hidden-wechat"
        self.card(self.him, note="男生的话")
        page = self.client.get("/community/shake")
        self.assertIn("小夏", page.get_data(as_text=True))
        self.assertNotIn("小冬", page.get_data(as_text=True))
        self.assertNotIn("hidden-wechat", page.get_data(as_text=True))
        self.assertNotIn(self.her.email, page.get_data(as_text=True))
        self.post("/community/shake/nod", to_id=self.her.id, message="一起自习？")
        still = self.client.get("/community/shake").get_data(as_text=True)
        self.assertNotIn(self.her.email, still)
        self.login(self.her)
        self.post("/community/shake/nod", to_id=self.me.id)
        opened = self.client.get("/community/shake").get_data(as_text=True)
        self.assertIn(self.me.email, opened)
        self.assertNotIn("hidden-wechat", opened)

    def test_other_gender_stays_hidden_until_both_opt_in(self):
        self.card(self.me, see_cross=True)
        self.card(self.him, note="男生的话")
        page = self.client.get("/community/shake").get_data(as_text=True)
        self.assertNotIn("小冬", page)
        blocked = self.post("/community/shake/nod", to_id=self.him.id)
        self.assertEqual(blocked.status_code, 400)

    def test_other_gender_shows_when_each_side_opts_in(self):
        self.card(self.me, see_cross=True, open_cross=True)
        self.him.wechat_id = "hidden-wechat"
        self.card(self.him, open_cross=True, see_cross=True, note="男生的话")
        page = self.client.get("/community/shake").get_data(as_text=True)
        self.assertIn("小冬", page)
        self.assertNotIn(self.him.email, page)
        self.post("/community/shake/nod", to_id=self.him.id)
        self.login(self.him)
        back = self.client.get("/community/shake").get_data(as_text=True)
        self.assertIn("周末想自习", back)
        self.post("/community/shake/nod", to_id=self.me.id)
        opened = self.client.get("/community/shake/inbox").get_data(as_text=True)
        self.assertIn(self.me.email, opened)
        self.assertNotIn("hidden-wechat", opened)

    def test_someone_without_a_card_is_not_listed(self):
        self.card(self.me)
        page = self.client.get("/community/shake").get_data(as_text=True)
        self.assertNotIn("小夏", page)

    def test_daily_greeting_cap(self):
        self.card(self.me)
        for index in range(9):
            other = self.make(f"p{index}@school.test", f"同学{index}", "female")
            self.card(other)
        db.session.commit()
        ids = [row.user_id for row in ShakeCard.query.filter(ShakeCard.user_id != self.me.id)]
        for other_id in ids[:5]:
            response = self.post("/community/shake/nod", to_id=other_id)
            self.assertEqual(response.status_code, 302)
        blocked = self.post("/community/shake/nod", to_id=ids[5])
        self.assertEqual(blocked.status_code, 429)
        page = self.client.get("/community/shake").get_data(as_text=True)
        self.assertIn("每天最多点头 5 次", page)
        other = db.session.get(User, ids[5])
        self.login(other)
        self.post("/community/shake/nod", to_id=self.me.id)
        self.login(self.me)
        answered = self.post("/community/shake/nod", to_id=other.id)
        self.assertEqual(answered.status_code, 302)

    def test_one_refresh_shows_three_then_stops(self):
        self.card(self.me)
        for index in range(8):
            other = self.make(f"b{index}@school.test", f"批次{index}", "female")
            self.card(other)
        self.client.get("/community/shake")
        self.post("/community/shake/draw", kind="person")
        self.post("/community/shake/draw", kind="person")
        row = ShakeDay.query.filter_by(user_id=self.me.id, kind="person").one()
        pages = json.loads(row.pages_json)
        self.assertEqual(len(pages), 2)
        self.assertEqual(len(pages[0]["ids"]), 3)
        self.assertEqual(len(pages[1]["ids"]), 3)

    def test_festival_gift_allows_one_more_refresh(self):
        self.card(self.me)
        for index in range(9):
            other = self.make(f"g{index}@school.test", f"礼物{index}", "female")
            self.card(other)
        self.me.shake_gift_left = 1
        self.me.shake_gift_at = datetime.utcnow()
        db.session.commit()
        self.client.get("/community/shake")
        self.post("/community/shake/draw", kind="person")
        self.post("/community/shake/draw", kind="person")
        row = ShakeDay.query.filter_by(user_id=self.me.id, kind="person").one()
        pages = json.loads(row.pages_json)
        self.assertEqual(len(pages), 3)
        self.assertEqual(db.session.get(type(self.me), self.me.id).shake_gift_left, 0)
        self.post("/community/shake/draw", kind="person")
        again = json.loads(ShakeDay.query.filter_by(user_id=self.me.id, kind="person").one().pages_json)
        self.assertEqual(len(again), 3)

    def test_pending_gift_is_kept_once(self):
        from unittest.mock import patch
        from flask import session
        from shake import apply_pending_gift

        with self.app.test_request_context("/"):
            session["shake_gift_pending"] = True
            with patch("shake.festival_christmas_active", return_value=True):
                self.assertTrue(apply_pending_gift(self.me))
            self.assertEqual(self.me.shake_gift_left, 1)
            session["shake_gift_pending"] = True
            with patch("shake.festival_christmas_active", return_value=True):
                self.assertFalse(apply_pending_gift(self.me))
            self.assertEqual(self.me.shake_gift_left, 1)

    def test_shake_squads_returns_to_the_open_board(self):
        self.card(self.me)
        gone = self.client.get("/community/shake/squads")
        self.assertEqual(gone.status_code, 302)
        self.assertTrue(gone.location.endswith("/community"))
        page = self.client.get("/community/shake").get_data(as_text=True)
        self.assertNotIn("摇小队", page)
        self.assertEqual(self.client.post("/community/shake/apply").status_code, 404)

    def test_invite_then_accept(self):
        self.card(self.me)
        self.card(self.her)
        plan = Entry(author_id=self.me.id, school="澳大", category="meal", title="晚饭",
                     body="食堂", place="食堂", capacity=3, fee="aa",
                     starts_at=datetime.utcnow() + timedelta(days=1))
        db.session.add(plan)
        db.session.commit()
        self.post("/community/shake/invite", plan_id=plan.id, to_id=self.her.id)
        self.login(self.her)
        ask = ShakeAsk.query.filter_by(kind="invite").one()
        self.post(f"/community/shake/asks/{ask.id}", decision="accept")
        self.assertIsNotNone(Member.query.filter_by(plan_id=plan.id, user_id=self.her.id).first())

    def test_both_pending_nods_open_when_either_accepts(self):
        self.card(self.me)
        self.card(self.her)
        db.session.add(ShakeNod(from_id=self.me.id, to_id=self.her.id, status="pending", message="一起自习？"))
        db.session.add(ShakeNod(from_id=self.her.id, to_id=self.me.id, status="pending"))
        db.session.commit()
        self.login(self.her)
        self.post(f"/community/shake/nods/{ShakeNod.query.filter_by(from_id=self.me.id).one().id}", decision="accept")
        self.assertEqual(ShakeNod.query.filter_by(status="accepted").count(), 2)
        opened = self.client.get("/community/shake").get_data(as_text=True)
        self.assertIn(self.me.email, opened)

    def test_questionnaire_fills_a_blank_or_numeric_card(self):
        self.card(self.me, topics=[], note="111")
        card = db.session.get(ShakeCard, self.me.id)
        card.about = "11111"
        self.me.answers = {"9": 1, "11": 1, "29": 1, "30": ["游泳/水上"], "31": ["音乐会/Livehouse"]}
        self.me.bio = "111"
        db.session.commit()
        page = self.client.get("/community/shake/prefs").get_data(as_text=True)
        self.assertIn("睡得比较早", page)
        self.assertIn("游泳/水上", page)
        self.assertIn("音乐会/Livehouse", page)
        self.assertNotIn(">11111<", page)

    def test_clearing_about_does_not_restore_old_topics(self):
        self.card(self.me, topics=["学习", "看书"], note="想找人自习")
        self.post("/community/shake/prefs", about="", note="想找人自习", looking="1")
        page = self.client.get("/community/shake/prefs").get_data(as_text=True)
        self.assertNotIn("平时喜欢学习", page)

    def test_saved_card_can_be_shared_without_contact(self):
        self.me.name = "bc123456"
        self.me.email = "bc123456@um.edu.mo"
        self.me.education_level = "master"
        self.card(self.me, topics=[], note="想找人一起自习")
        card = db.session.get(ShakeCard, self.me.id)
        card.about = "喜欢安静地看书"
        card.topics_json = "[]"
        db.session.commit()
        page = self.client.get("/community/shake/prefs").get_data(as_text=True)
        self.assertIn("cm-share", page)
        payload = json.loads(page.split('id="cm-share-data">', 1)[1].split("</script>", 1)[0])
        self.assertEqual(payload["path"], "/community/shake")
        self.assertEqual(payload["mode"], "person")
        self.assertEqual(payload["title"], "同学")
        self.assertEqual(payload["about"], "喜欢安静地看书")
        self.assertEqual(payload["note"], "想找人一起自习")
        card.about = "第一句很短。后面还有很多字，一直写到卡片放不下为止，再写一点。"
        card.note = "想认识作息接近、也愿意周末出门走走的同学"
        db.session.commit()
        long_page = self.client.get("/community/shake/prefs").get_data(as_text=True)
        long_payload = json.loads(long_page.split('id="cm-share-data">', 1)[1].split("</script>", 1)[0])
        self.assertEqual(long_payload["about"], "第一句很短")
        self.assertLessEqual(len(long_payload["note"]), 16)
        self.assertEqual(payload["degree"], "master")
        self.assertNotIn("bc123456", page)
        fresh = self.make("new@school.test", "新人", "female")
        db.session.commit()
        self.login(fresh)
        bare = self.client.get("/community/shake/prefs").get_data(as_text=True)
        self.assertNotIn("cm-share", bare)
        with self.client.session_transaction() as session:
            session.clear()
        door = self.client.get("/community/shake")
        self.assertEqual(door.status_code, 302)
        self.assertIn("next=/community/shake", door.headers["Location"])

    def test_note_rejects_contact_and_purge_clears_rows(self):
        saved =         self.post("/community/shake/prefs", about="喜欢看书", note="加我 wechat abc", looking="1")
        self.assertEqual(saved.status_code, 400)
        self.post("/community/shake/prefs", about="喜欢安静地看书", note="想找人一起自习", looking="1")
        self.assertIsNotNone(db.session.get(ShakeCard, self.me.id))
        self.post("/community/shake/nod", to_id=self.her.id)
        purge_community(self.me.id)
        db.session.commit()
        self.assertIsNone(db.session.get(ShakeCard, self.me.id))
        self.assertEqual(ShakeNod.query.filter_by(from_id=self.me.id).count(), 0)


if __name__ == "__main__":
    unittest.main()
