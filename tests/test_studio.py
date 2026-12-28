"""Run: python -m unittest discover -s tests -v"""
import tempfile, unittest, io
from pathlib import Path
import fitz
from pptx import Presentation
from studio.model import PRESETS, new_document, validate, digest, text_box
from studio.store import Store
from studio.exports import render_pdf, render_pptx

class StudioTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.store=Store(demo_path=str(Path(self.tmp.name)/"test.sqlite"))
        self.store.init(); self.code=self.store.create_invite("CHEM 121")
        self.account=self.store.register("Student A","a@example.edu","A student passphrase",self.code)
        self.sid=self.account["sid"]
        self.other=self.store.register("Student B","b@example.edu","B student passphrase",self.code)["sid"]
    def tearDown(self): self.tmp.cleanup()
    def test_student_isolation(self):
        pid=self.store.new_project(self.sid,"Poster",new_document(next(iter(PRESETS)),"Poster"))
        self.assertIsNone(self.store.project(pid,self.other))
        with self.assertRaises(ValueError): self.store.save(pid,self.other,0,new_document(next(iter(PRESETS)),"Poster"))
        with self.assertRaises(ValueError): self.store.submit(pid,self.other,0,"https://studio.example",render_pdf)
        self.assertFalse(self.store.projects(self.other))
    def test_password_reset(self):
        reset=self.store.issue_password_reset(self.account["id"])
        self.store.reset_password("a@example.edu",reset,"New student passphrase")
        self.assertIsNone(self.store.authenticate("a@example.edu","A student passphrase"))
        self.assertEqual(self.store.authenticate("a@example.edu","New student passphrase")["id"],self.account["id"])
        self.assertIsNone(self.store.account_session(self.account["id"],0))
        with self.assertRaises(ValueError):self.store.reset_password("a@example.edu",reset,"Second new passphrase")
    def test_all_sizes_and_certification(self):
        for preset,(w,h,iw,ih,kind) in PRESETS.items():
            with self.subTest(preset=preset):
                doc=new_document(preset,"Chemistry","Blank")
                doc["pages"][0]["items"]=[text_box(25,25,w-50,h-130,("The experimental method measures the relationship between observed physical properties and molecular structure. The results reveal systematic differences between samples and suggest further investigation. ")*4,20)]
                doc=validate(doc)
                pid=self.store.new_project(self.sid,"Chemistry",doc)
                version=self.store.save(pid,self.sid,0,doc,3)
                self.assertEqual(version,1)
                with self.assertRaises(ValueError):self.store.save(pid,self.sid,0,doc)
                token=self.store.submit(pid,self.sid,version,"https://studio.example",render_pdf)
                rec=self.store.submission(token=token,include_pdf=True)
                public=self.store.submission(token=token);self.assertNotIn("pdf",public);self.assertEqual(public["integrity"]["status"],"passed")
                self.assertEqual(rec["pdf_sha"],digest(rec["pdf"]))
                self.assertNotEqual(rec["pdf_sha"],digest(rec["pdf"]+b"tampering"))
                with fitz.open(stream=rec["pdf"],filetype="pdf") as pdf:
                    self.assertAlmostEqual(pdf[0].rect.width,iw*72,places=2)
                    self.assertAlmostEqual(pdf[0].rect.height,ih*72,places=2)
                    self.assertIn("CERTIFIED SUBMISSION",pdf[0].get_text())
                    self.assertTrue(any(link.get("uri","").endswith(token) for link in pdf[0].get_links()))
                pptx=render_pptx(rec["doc"],rec["title"],rec["name"],rec["submitted"],"https://studio.example/?verify="+token,token)
                self.assertEqual(len(Presentation(io.BytesIO(pptx)).slides),1)
                self.assertIn("EDITABLE COPY", "\n".join(sh.text for sh in Presentation(io.BytesIO(pptx)).slides[0].shapes if sh.has_text_frame))
                with self.assertRaises(ValueError):self.store.save(pid,self.sid,version,doc)
                with self.assertRaises(ValueError):self.store.submit(pid,self.sid,version,"https://studio.example",render_pdf)
    def test_invalid_payload(self):
        with self.assertRaises(ValueError):validate({"preset":"nonexistent","pages":[]})
        doc=new_document(next(iter(PRESETS)),"Test");doc["pages"][0]["items"]=[{"type":"script"}]
        with self.assertRaises(ValueError):validate(doc)

if __name__=="__main__":unittest.main()
