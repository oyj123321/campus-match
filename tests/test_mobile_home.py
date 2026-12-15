import os
os.environ['DATABASE_URL']='sqlite:///:memory:'
import unittest
from app import app, init_db
from models import db,User

class HomeTests(unittest.TestCase):
    def test_home(self):
        with app.app_context():
            init_db()
            user=User(email="test@example.invalid",school="澳门大学",email_verified=True)
            db.session.add(user)
            db.session.commit()
            client=app.test_client()
            with client.session_transaction() as s:
                s.permanent=True
                s['user_id']=user.id
            home=client.get('/home')
            self.assertEqual(home.status_code,200)
            self.assertIn(b'home.signOut',home.data)
            self.assertNotIn(b'id="email"',home.data)
            self.assertEqual(client.get('/').location,'/questionnaire')
            self.assertTrue(client.post('/api/logout').json['ok'])
            for path in ['/','/home']:
                self.assertIn(b'id="email"',client.get(path).data)
