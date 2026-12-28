"""Server round-trip tests for the in-canvas editor's plain-text formatting."""
import io, unittest
import fitz
from pptx import Presentation
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from studio.model import PRESETS, new_document, validate, text_box, shape
from studio.exports import render_pdf, render_pptx
from studio.integrity import visible_words

class CanvasStyleTests(unittest.TestCase):
    def test_native_text_in_shape_roundtrip_and_export(self):
        doc=new_document(next(iter(PRESETS)),"Text and shape")
        e=shape(25,20,500,170,fill="#eae7f4")
        e.update(text="Measured concentration supports the proposed mechanism.",font="Times New Roman",size=24,bold=True,italic=True,
                 underline=True,align="center",valign="middle",text_color="#20183a",outline="#6650a4",outline_width=2)
        doc["pages"][0]["items"]=[e]
        validated=validate(doc);saved=validated["pages"][0]["items"][0]
        self.assertEqual(saved["text"],e["text"]);self.assertEqual(saved["font"],"Times New Roman")
        self.assertTrue(saved["italic"]);self.assertTrue(saved["underline"])
        self.assertEqual(visible_words(validated["pages"][0],"slides"),6)
        pdf=render_pdf(validated,"Test","Student")
        with fitz.open(stream=pdf,filetype="pdf") as f:self.assertIn(e["text"]," ".join(f[0].get_text().split()))
        ppt=Presentation(io.BytesIO(render_pptx(validated,"Test","Student")))
        sh=ppt.slides[0].shapes[0]
        self.assertEqual(sh.text,e["text"]);self.assertTrue(sh.has_text_frame)
        self.assertEqual(sh.text_frame.vertical_anchor,MSO_ANCHOR.MIDDLE)
        par=sh.text_frame.paragraphs[0]
        self.assertEqual(par.font.name,"Times New Roman");self.assertTrue(par.font.bold);self.assertTrue(par.font.italic);self.assertTrue(par.font.underline)
        self.assertEqual(par.alignment,PP_ALIGN.CENTER)
    def test_invisible_shape_text_not_counted(self):
        doc=new_document(next(iter(PRESETS)),"Invisible")
        e=shape(25,20,500,170,fill="#eae7f4")
        e.update(text="Measured concentration supports the proposed mechanism.",size=24,text_color="#eae7f4")
        doc["pages"][0]["items"]=[e]
        self.assertEqual(visible_words(validate(doc)["pages"][0],"slides"),0)
        e["text_color"]="#20183a";e["size"]=8
        self.assertEqual(visible_words(validate(doc)["pages"][0],"slides"),0)
    def test_text_style_sanitized_and_old_documents_supported(self):
        doc=new_document(next(iter(PRESETS)),"Style")
        text=text_box(30,20,800,150,"Six words preserve the typed content.",28)
        text.update(font="not allowed",italic=True,underline=True,valign="bottom",outline="#112233",outline_width=100,auto_grow=False)
        doc["pages"][0]["items"]=[text,shape(20,190,300,100)]
        normalized=validate(doc);saved=normalized["pages"][0]["items"][0]
        self.assertEqual(saved["font"],"Arial");self.assertEqual(saved["outline_width"],12)
        self.assertFalse(saved["auto_grow"]);self.assertEqual(saved["valign"],"bottom")
        self.assertTrue(render_pdf(normalized,"Test","Student").startswith(b"%PDF"))
        legacy=new_document(next(iter(PRESETS)),"Legacy",template="Research layout")
        self.assertTrue(render_pdf(legacy,"Legacy","Student").startswith(b"%PDF"))
        self.assertTrue(render_pptx(legacy,"Legacy","Student").startswith(b"PK"))
if __name__=="__main__":unittest.main()
