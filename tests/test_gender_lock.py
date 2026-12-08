import os
os.environ["DATABASE_URL"] = "sqlite:///:memory:"
os.environ["MAIL_ENABLED"] = "false"

import unittest
from datetime import datetime, timedelta

from app import app, ensure_schema
from models import db, User


class GenderLockTests(unittest.TestCase):
    def setUp(self):
        uri = str(app.config.get("SQLALCHEMY_DATABASE_URI") or "")
        if ":memory:" not in uri:
            self.skipTest("只在内存库里跑，避免清掉预览数据库")
        self.ctx = app.app_context()
        self.ctx.push()
        db.create_all()
        self.user = User(
            email="a@um.edu.mo", school="澳门大学", email_verified=True,
            name="甲", gender="male", looking_for="female",
            education_level="bachelor", wechat_id="wx",
            gender_changed_at=datetime.utcnow(),
        )
        db.session.add(self.user)
        db.session.commit()
        self.client = app.test_client()
        with self.client.session_transaction() as sess:
            sess["user_id"] = self.user.id

    def tearDown(self):
        db.session.remove()
        db.drop_all()
        self.ctx.pop()

    def test_same_gender_can_be_saved(self):
        response = self.client.put("/api/me", json={"name": "乙", "gender": "male"})
        self.assertTrue(response.json["ok"], response.json)
        self.assertEqual(db.session.get(User, self.user.id).gender, "male")
        self.assertEqual(db.session.get(User, self.user.id).name, "乙")

    def test_switch_is_rejected_for_ninety_days(self):
        response = self.client.put("/api/me", json={"gender": "female"})
        self.assertFalse(response.json["ok"])
        self.assertEqual(response.json["error_key"], "err.gender_locked")
        self.assertIn("三个月", response.json["error"])
        self.assertEqual(db.session.get(User, self.user.id).gender, "male")

    def test_switch_is_allowed_after_ninety_days(self):
        self.user.gender_changed_at = datetime.utcnow() - timedelta(days=90)
        db.session.commit()
        response = self.client.put("/api/me", json={"gender": "female"})
        self.assertTrue(response.json["ok"], response.json)
        saved = db.session.get(User, self.user.id)
        self.assertEqual(saved.gender, "female")
        self.assertGreater(saved.gender_changed_at, datetime.utcnow() - timedelta(minutes=1))

    def test_first_choice_is_free_and_then_locked(self):
        self.user.gender = None
        self.user.gender_changed_at = None
        db.session.commit()
        first = self.client.put("/api/me", json={"gender": "female"})
        self.assertTrue(first.json["ok"], first.json)
        second = self.client.put("/api/me", json={"gender": "male"})
        self.assertEqual(second.json["error_key"], "err.gender_locked")
        self.assertEqual(db.session.get(User, self.user.id).gender, "female")

    def test_express_profile_cannot_bypass(self):
        response = self.client.post("/api/express-profile", json={
            "name": "甲", "gender": "female", "looking_for": "both",
            "education_level": "bachelor", "bio": "想认真认识一个人，周末可以一起走走。",
        })
        self.assertEqual(response.json["error_key"], "err.gender_locked")
        self.assertEqual(db.session.get(User, self.user.id).gender, "male")

    def test_questionnaire_disables_the_select_and_shows_the_date(self):
        page = self.client.get("/questionnaire")
        html = page.get_data(as_text=True)
        self.assertIn("disabled", html)
        self.assertIn(self.user.gender_next_change_date(), html)
        self.assertIn("三个月内不能再改", html)

    def test_existing_accounts_are_locked_when_the_column_is_added(self):
        self.user.gender_changed_at = None
        db.session.commit()
        db.session.execute(db.text("ALTER TABLE users DROP COLUMN gender_changed_at"))
        db.session.commit()
        ensure_schema()
        saved = db.session.get(User, self.user.id)
        self.assertIsNotNone(saved.gender_changed_at)
        response = self.client.put("/api/me", json={"gender": "female"})
        self.assertEqual(response.json["error_key"], "err.gender_locked")
        self.assertEqual(db.session.get(User, self.user.id).gender, "male")


if __name__ == "__main__":
    unittest.main()
