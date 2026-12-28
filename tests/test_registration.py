"""Shared class enrollment, self-registration and account/session isolation."""
import tempfile,unittest
from unittest.mock import patch
from studio.store import Store
from studio.model import new_document,PRESETS

class RegistrationTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.s=Store(demo_path=self.tmp.name+"/test.sqlite")
        self.s.init()
        self.code=self.s.create_invite("CHEM 121")
        self.a=self.s.register("Student A","A@COLLEGE.EDU","a private passphrase",self.code)
    def tearDown(self):self.tmp.cleanup()
    def test_shared_code_and_personal_credentials(self):
        other=self.s.register("Student B","b@college.edu","different password",self.code)
        self.assertNotEqual(other["sid"],self.a["sid"])
        self.assertEqual(self.s.authenticate(" a@college.edu ","a private passphrase")["id"],self.a["id"])
        self.assertIsNone(self.s.authenticate("a@college.edu",self.code))
        self.assertIsNone(self.s.authenticate("b@college.edu","a private passphrase"))
        with self.assertRaises(ValueError):self.s.register("Duplicate","A@COLLEGE.EDU","other passphrase",self.code)
        self.assertEqual(self.s.invites()[0]["enrolled"],2)
        with self.s.conn() as c:
            a=c.execute("SELECT password_hash FROM ps_accounts WHERE id=?",(self.a["id"],)).fetchone()
            invite=c.execute("SELECT code_hash FROM ps_course_invites").fetchone()
        self.assertNotIn("a private passphrase",a["password_hash"])
        self.assertNotEqual(invite["code_hash"],self.code)
    def test_closed_rotated_and_invalid_codes(self):
        self.s.set_invite_active("CHEM 121",False)
        with self.assertRaises(ValueError):self.s.register("Student B","b@college.edu","student password",self.code)
        self.assertIsNotNone(self.s.authenticate("a@college.edu","a private passphrase"))
        new=self.s.rotate_invite("CHEM 121")
        with self.assertRaises(ValueError):self.s.register("Student B","b@college.edu","student password",new)
        self.s.set_invite_active("CHEM 121",True)
        with self.assertRaises(ValueError):self.s.register("Student B","b@college.edu","student password",self.code)
        with self.assertRaises(ValueError):self.s.register("Student B","b@college.edu","student password","invalid-code")
        self.assertTrue(self.s.register("Student B","b@college.edu","student password",new)["sid"])
        with self.assertRaises(ValueError):self.s.create_invite("CHEM 121")
    def test_multiple_courses_isolation_and_disable(self):
        c2=self.s.create_invite("CHEM 122")
        sid2=self.s.join_course(self.a["id"],0,c2)
        self.assertEqual(len(self.s.account_students(self.a["id"])),2)
        with self.assertRaises(ValueError):self.s.join_course(self.a["id"],0,c2)
        with self.assertRaises(ValueError):self.s.join_course(self.a["id"],99,c2)
        pid=self.s.new_project(sid2,"Test",new_document(next(iter(PRESETS)),"Test"))
        self.assertIsNone(self.s.project(pid,self.a["sid"]))
        self.s.set_student_active(sid2,False)
        self.assertFalse(self.s.student(sid2)["active"])
        with self.assertRaises(ValueError):self.s.new_project(sid2,"Test",new_document(next(iter(PRESETS)),"Test"))
        with self.assertRaises(ValueError):self.s.join_course(self.a["id"],0,c2)
    def test_lockout_and_reset_expiration(self):
        with patch("studio.store.time.time",return_value=1000):
            for _ in range(8):self.assertIsNone(self.s.authenticate("a@college.edu","wrong password"))
            self.assertIsNone(self.s.authenticate("a@college.edu","a private passphrase"))
            reset=self.s.issue_password_reset(self.a["id"])
        with patch("studio.store.time.time",return_value=1121):
            self.assertIsNotNone(self.s.authenticate("a@college.edu","a private passphrase"))
        with patch("studio.store.time.time",return_value=87401):
            with self.assertRaises(ValueError):self.s.reset_password("a@college.edu",reset,"new passphrase")
