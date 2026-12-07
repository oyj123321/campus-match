import unittest

from app import get_school_from_email
from config import SCHOOL_DOMAINS


class SchoolDomainTests(unittest.TestCase):
    def test_domains_are_not_shared_between_schools(self):
        seen = {}
        for school, domains in SCHOOL_DOMAINS.items():
            for domain in domains:
                self.assertNotIn(domain, seen, domain)
                seen[domain] = school
                self.assertEqual(domain, domain.lower())
                self.assertNotIn("@", domain)

    def test_student_mailboxes_map_to_the_school_students_open(self):
        expected = {
            "3030123456@connect.hku.hk": "香港大学",
            "1155000001@link.cuhk.edu.hk": "香港中文大学",
            "jdoe@connect.ust.hk": "香港科技大学",
            "19012345x@connect.polyu.hk": "香港理工大学",
            "eid@my.cityu.edu.hk": "香港城市大学",
            "21234567@life.hkbu.edu.hk": "香港浸会大学",
            "s123456@ln.hk": "岭南大学",
            "s1234567@s.eduhk.hk": "香港教育大学",
            "2021001001@mail.bnu.edu.cn": "北京师范大学",
            "zhangsan@mail.bnu.edu.cn": "北京师范大学",
            "1900001@bitzh.edu.cn": "北京理工大学（珠海）",
            "1900001@zhbit.com": "北京理工大学（珠海）",
            "1900001@mail.bitzh.edu.cn": "北京理工大学（珠海）",
            "w612345678@mail.bnbu.edu.cn": "北师香港浸会大学",
            "t300000000@mail.uic.edu.cn": "北师香港浸会大学",
            "name@uic.edu.cn": "北师香港浸会大学",
            "zhangsan@mail2.sysu.edu.cn": "中山大学",
            "teacher@cityu.edu.hk": "香港城市大学",
            "teacher@cityu.edu.mo": "澳门城市大学",
        }
        for email, school in expected.items():
            self.assertEqual(get_school_from_email(email), school, email)

    def test_closed_or_other_campus_domains_are_rejected(self):
        rejected = [
            "1120200000@bit.edu.cn",
            "student@mail.zhbit.com",
            "netid@alumni.sysu.edu.cn",
            "netid@mail3.sysu.edu.cn",
            "netid@stu.sysu.edu.cn",
            "s1234567@friends.eduhk.hk",
            "retiree@associate.hkbu.edu.hk",
            "name@cs.hku.hk",
        ]
        for email in rejected:
            self.assertIsNone(get_school_from_email(email), email)
