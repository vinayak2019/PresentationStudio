import tempfile, unittest, io, base64, textwrap, shutil
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont
from studio.model import PRESETS,new_document,validate,text_box,uid,canonical,digest
from studio.store import Store
from studio.integrity import evaluate,ocr,policy,union_area
from studio.exports import render_pdf,render_pptx
from studio.figures import sanitize,figure_png,editor_doc,read_data
from unittest.mock import patch
from pptx import Presentation

def img_src(text=""):
    im=Image.new("RGB",(1300,800),"white")
    if text:
        d=ImageDraw.Draw(im)
        try:f=ImageFont.truetype("DejaVuSans.ttf",30)
        except OSError:f=ImageFont.load_default(size=30)
        d.multiline_text((15,15),"\n".join(textwrap.wrap(text,70)),font=f,fill="black",spacing=8)
    out=io.BytesIO();im.save(out,format="PNG")
    return "data:image/png;base64,"+base64.b64encode(out.getvalue()).decode()

def document():
    doc=new_document(next(iter(PRESETS)),"Chemistry")
    doc["pages"][0]["items"]=[text_box(20,20,900,90,"These observations reveal a systematic relationship between the samples and their measured properties.",27)]
    return doc

def image(src=None,**kw):
    return dict({"id":uid(),"type":"image","x":100,"y":120,"w":350,"h":250,"src":src or img_src(),"caption":"Figure one", "source":"Experimental laboratory photograph","source_kind":"Original experimental photo"},**kw)

class IntegrityTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.s=Store(demo_path=self.tmp.name+"/db.sqlite");self.s.init()
        self.sid=self.s.register("Student","student@example.edu","Student passphrase",self.s.create_invite("CHEM 121"))["sid"]
    def tearDown(self):self.tmp.cleanup()
    def scan(self,src):return {"status":"ok","words":90,"characters":600,"lines":10}
    def test_full_page_and_tiling_blocked(self):
        doc=document();doc["pages"][0]["items"].append(image(x=0,y=0,w=960,h=494))
        self.assertFalse(evaluate(validate(doc),scan=self.scan)["passed"])
        doc=document();doc["pages"][0]["items"] += [image(x=x,y=y,w=310,h=180) for x in (0,310,620) for y in (110,290)]
        r=evaluate(validate(doc),scan=self.scan);self.assertTrue(any("cover" in e for e in r["hard"]))
        self.assertAlmostEqual(union_area([(0,0,2,2),(1,0,3,2)]),6)
    def test_caption_source_and_hidden_text(self):
        doc=document();doc["pages"][0]["items"][0]["color"]="#ffffff"
        doc["pages"][0]["items"].append(image(caption="",source="",source_kind=""))
        r=evaluate(validate(doc),scan=self.scan)
        self.assertTrue(any("readable native words" in x for x in r["hard"]))
        self.assertTrue(any("caption" in x for x in r["hard"]))
        self.assertTrue(any("source" in x for x in r["hard"]))
    def test_legitimate_figure_allowed(self):
        doc=document();doc["pages"][0]["items"].append(image())
        r=evaluate(validate(doc),scan=lambda _:{"status":"ok","words":5,"characters":18,"lines":2})
        self.assertTrue(r["passed"]);self.assertFalse(r["flags"])
    def test_ocr_unavailable_requires_review(self):
        doc=document();doc["pages"][0]["items"].append(image())
        r=evaluate(validate(doc),policy({"require_review":False}),scan=lambda _:{"status":"unavailable","words":0,"characters":0,"lines":0})
        self.assertTrue(r["needs_review"]);self.assertFalse(r["passed"])
    def test_assignment_policy_and_review_lifecycle(self):
        aid=self.s.create_assignment("Poster project","CHEM 121",policy())
        self.assertEqual([a["id"] for a in self.s.assignments("CHEM 121")],[aid])
        with self.assertRaises(ValueError):self.s.new_project(self.sid,"Wrong assignment",document())
        doc=document();doc["pages"][0]["items"].append(image())
        pid=self.s.new_project(self.sid,"Project",doc,aid)
        fake=lambda doc,rules,approved=False,**kw:evaluate(doc,rules,scan=self.scan,approved=approved)
        with patch("studio.store.evaluate",side_effect=fake):
            report=self.s.check_integrity(pid,self.sid)
            self.assertEqual(report["status"],"review_required")
            with self.assertRaises(ValueError):self.s.submit(pid,self.sid,0,"https://studio.example",render_pdf)
            self.s.request_review(pid,self.sid,0)
            rid=self.s.review_queue()[0]["id"]
            self.s.decide_review(rid,"approved","Reviewed the actual image and source declaration.")
            self.assertTrue(self.s.check_integrity(pid)["passed"])
            doc["pages"][0]["items"][0]["text"]+=" Additional measurements were collected."
            ver=self.s.save(pid,self.sid,0,doc)
            self.assertFalse(self.s.check_integrity(pid)["passed"])
            self.s.request_review(pid,self.sid,ver)
            rid=next(r["id"] for r in self.s.review_queue() if r["status"]=="pending")
            self.s.decide_review(rid,"approved","Rechecked.")
            self.s.update_assignment(aid,policy({"ocr_word_limit":50}))
            self.assertFalse(self.s.check_integrity(pid)["passed"])
            with self.assertRaises(ValueError):self.s.submit(pid,self.sid,ver,"https://studio.example",render_pdf)
            self.s.request_review(pid,self.sid,ver)
            rid=next(r["id"] for r in self.s.review_queue() if r["status"]=="pending")
            self.s.decide_review(rid,"approved","Checked under updated policy.")
            tok=self.s.submit(pid,self.sid,ver,"https://studio.example",render_pdf)
            public=self.s.submission(token=tok);full=self.s.submission(token=tok,include_pdf=True)
            self.assertTrue(public["integrity"]["approved"])
            self.assertNotIn("images",public["integrity"])
            self.assertEqual(full["integrity"]["doc_sha"],full["doc_sha"])
            self.assertEqual(full["integrity"]["review"]["status"],"approved")
            self.assertEqual(full["pdf_sha"],digest(full["pdf"]))
            self.s.update_assignment(aid,policy({"min_slide_words":100}))
            self.assertEqual(self.s.submission(token=tok)["integrity"],public["integrity"])
    @unittest.skipUnless(shutil.which("tesseract"),"OCR binary unavailable")
    def test_real_ocr_text_heavy(self):
        src=img_src(("The experimental results support a relationship between the chemical properties and the molecular structure. The measurements demonstrate reproducible differences between the selected samples. ")*4)
        r=ocr(src);self.assertEqual(r["status"],"ok");self.assertGreater(r["words"],45)
    def test_generated_data_figures_and_exports(self):
        doc=document()
        elements=[
            {"type":"table","rows":[["A","B"],["1","2"]]},
            {"type":"chart","kind":"line","pairs":[[1,4],[2,8]],"xlabel":"Temperature","ylabel":"Response","title":"Data"},
            {"type":"molecule","smiles":"CCO"},
            {"type":"molecule","smiles":"CC=O>>CCO"},
        ]
        for e in elements:
            e.update(id=uid(),x=30,y=120,w=380,h=250,caption="Studio generated figure",source="Own supplied data",preview="untrusted")
            doc["pages"][0]["items"]=[doc["pages"][0]["items"][0],e]
            cleaned=validate(doc);self.assertNotIn("preview",cleaned["pages"][0]["items"][1])
            self.assertTrue(editor_doc(cleaned)["pages"][0]["items"][1]["preview"].startswith("data:image/png;"))
            self.assertTrue(render_pdf(cleaned,"Test","Student").startswith(b"%PDF"))
            ppt=Presentation(io.BytesIO(render_pptx(cleaned,"Test","Student")))
            if e["type"]=="table":self.assertTrue(any(s.has_table for s in ppt.slides[0].shapes))
            if e["type"]=="chart":self.assertTrue(any(s.has_chart for s in ppt.slides[0].shapes))
        self.assertEqual(read_data(b"x,y\n1,2\n","data.csv"),[["x","y"],["1","2"]])
        from openpyxl import Workbook
        wb=Workbook();wb.active.append(["x","y"]);wb.active.append([1,2]);b=io.BytesIO();wb.save(b)
        self.assertEqual(read_data(b.getvalue(),"data.xlsx"),[["x","y"],["1","2"]])

if __name__=="__main__":unittest.main()
