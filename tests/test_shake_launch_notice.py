import unittest
from datetime import datetime, timedelta
from unittest.mock import patch

from flask import Flask

from email_service import send_shake_launch_notices
from models import db, User
from questionnaire import QUESTIONS


def _answers():
    filled = {}
    for question in QUESTIONS:
        if question.get("optional") or question["type"] == "text":
            continue
        if question["type"] == "scale":
            filled[question["id"]] = 1
        else:
            filled[question["id"]] = [question["options"][0]]
    return filled


class ShakeLaunchNoticeTests(unittest.TestCase):
    def setUp(self):
        self.app = Flask(__name__)
        self.app.config.update(TESTING=True, SQLALCHEMY_DATABASE_URI="sqlite:///:memory:")
        db.init_app(self.app)
        self.ctx = self.app.app_context()
        self.ctx.push()
        db.create_all()

    def tearDown(self):
        db.session.remove()
        db.drop_all()
        self.ctx.pop()

    def ready(self, email):
        user = User(
            email=email, school="澳大", name="同学", gender="female",
            looking_for="female", email_verified=True, wechat_id="wx-id",
            education_level="bachelor",
        )
        user.answers = _answers()
        user.feature_vector = [0.2]
        db.session.add(user)
        db.session.flush()
        return user

    def test_lists_finished_questionnaires_and_sends_once(self):
        done = self.ready("done@school.test")
        self.ready("other@school.test")
        fresh = User(email="fresh@school.test", school="澳大", name="新", gender="female", email_verified=True)
        express = self.ready("express@school.test")
        express.profile_mode = "express"
        express.bio = "这是一段超过三十个字的自我介绍，用来确认隐私速配不会收到这封摇人上线信。"
        paused = self.ready("paused@school.test")
        paused.suspended_until = datetime.utcnow() + timedelta(days=2)
        db.session.add(fresh)
        db.session.commit()
        self.assertTrue(done.ready_to_match())

        preview = send_shake_launch_notices({"enabled": False}, dry_run=True)
        self.assertEqual(preview["candidates"], 2)
        self.assertEqual(preview["sent"], 0)
        self.assertCountEqual(preview["emails"], ["done@school.test", "other@school.test"])
        self.assertIsNone(db.session.get(User, done.id).shake_launch_notice_at)

        with patch("email_service._dispatch_email", return_value=(True, "sent")):
            sent = send_shake_launch_notices({"enabled": True, "public_url": "https://campusmatch.com.cn"}, dry_run=False)
        self.assertEqual(sent["sent"], 2)
        self.assertIsNotNone(db.session.get(User, done.id).shake_launch_notice_at)

        again = send_shake_launch_notices({"enabled": False}, dry_run=True)
        self.assertEqual(again["candidates"], 0)


if __name__ == "__main__":
    unittest.main()
