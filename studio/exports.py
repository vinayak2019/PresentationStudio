"""Official PDF renderer and instructor-only editable PPTX derivative."""
import base64, io, os
import qrcode
from reportlab.pdfgen import canvas
from reportlab.lib.utils import ImageReader
from reportlab.lib.colors import HexColor
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
import reportlab
from PIL import Image
from .model import PRESETS, footer_h
from .figures import FIGURE_TYPES, figure_png

FONTS=os.path.join(os.path.dirname(reportlab.__file__),"fonts")
pdfmetrics.registerFont(TTFont("StudioSans",os.path.join(FONTS,"Vera.ttf")))
pdfmetrics.registerFont(TTFont("StudioSansBold",os.path.join(FONTS,"VeraBd.ttf")))

def qr_png(url):
    im=qrcode.make(url,box_size=8,border=4).convert("RGB")
    data=io.BytesIO(); im.save(data,format="PNG"); return data.getvalue()

def image_bytes(e): return base64.b64decode(e["src"].split(",",1)[1])
def figure_label(e):
    caption=e.get("caption",""); source=e.get("source","")
    return caption+((" | Source: "+source) if source else "")
def caption_height(e,height,scale):
    return min(height*.30,36*scale) if figure_label(e) else 0

def contain(raw,w,h):
    with Image.open(io.BytesIO(raw)) as im: iw,ih=im.size
    s=min(w/iw,h/ih); return (w-iw*s)/2,(h-ih*s)/2,iw*s,ih*s

def wrap(text,font,size,width):
    lines=[]
    for paragraph in text.split("\n"):
        cur=""
        for word in paragraph.split(" "):
            nxt=(cur+" "+word) if cur else word
            if pdfmetrics.stringWidth(nxt,font,size)<=width: cur=nxt; continue
            if cur: lines.append(cur); cur=""
            for c in word:
                if cur and pdfmetrics.stringWidth(cur+c,font,size)>width: lines.append(cur); cur=""
                cur+=c
        lines.append(cur)
    return lines

def render_pdf(doc,title,name,submitted="",url=None,token=None):
    w,h,iw,ih,_=PRESETS[doc["preset"]]; pw,ph=iw*72,ih*72; sx,sy=pw/w,ph/h
    d=io.BytesIO(); c=canvas.Canvas(d,pagesize=(pw,ph),pageCompression=1)
    c.setTitle(title); c.setAuthor(name); c.setSubject("Certified submission" if url else "Uncertified draft")
    footer=footer_h(h)*sy
    qr=qr_png(url) if url else None
    for i,p in enumerate(doc["pages"]):
        c.setFillColor(HexColor(p["background"])); c.rect(0,0,pw,ph,stroke=0,fill=1)
        for e in p["items"]:
            x=e["x"]*sx; y=ph-(e["y"]+e["h"])*sy; ew=e["w"]*sx; eh=e["h"]*sy
            c.saveState()
            path=c.beginPath(); path.rect(x,y,ew,eh); c.clipPath(path,stroke=0,fill=0)
            if e["type"]=="text":
                if not e["transparent"]:
                    c.setFillColor(HexColor(e["fill"])); c.rect(x,y,ew,eh,stroke=0,fill=1)
                fs=e["size"]*sy; pad=6*sx; font="StudioSansBold" if e["bold"] else "StudioSans"; c.setFont(font,fs)
                c.setFillColor(HexColor(e["color"])); baseline=y+eh-6*sy-fs
                for line in wrap(e["text"],font,fs,max(1,ew-2*pad)):
                    if baseline<y: break
                    if e["align"]=="center": c.drawCentredString(x+ew/2,baseline,line)
                    elif e["align"]=="right": c.drawRightString(x+ew-pad,baseline,line)
                    else: c.drawString(x+pad,baseline,line)
                    baseline-=fs*1.22
            elif e["type"] in ("image",*FIGURE_TYPES):
                raw=image_bytes(e) if e["type"]=="image" else figure_png(e)
                band=caption_height(e,eh,sy)
                dx,dy,rw,rh=contain(raw,ew,max(1,eh-band))
                c.drawImage(ImageReader(io.BytesIO(raw)),x+dx,y+band+dy,rw,rh,mask="auto")
                if band:
                    c.setFillColor(HexColor("#ffffff"));c.rect(x,y,ew,band,stroke=0,fill=1)
                    fs=min(12*sy,band*.37);c.setFont("StudioSans",fs);c.setFillColor(HexColor("#35314b"))
                    baseline=y+band-fs-2*sy
                    for line in wrap(figure_label(e),"StudioSans",fs,max(1,ew-8*sx)):
                        if baseline<y:break
                        c.drawString(x+4*sx,baseline,line);baseline-=fs*1.2
            else:
                c.setFillColor(HexColor(e["fill"])); c.setStrokeColor(HexColor(e["color"])); c.setLineWidth(max(1,sy*2))
                if e["shape"]=="ellipse": c.ellipse(x,y,x+ew,y+eh,stroke=0,fill=1)
                elif e["shape"]=="line": c.line(x,y+eh/2,x+ew,y+eh/2)
                else: c.rect(x,y,ew,eh,stroke=0,fill=1)
            c.restoreState()
        c.setFillColor(HexColor("#f4f2f8")); c.rect(0,0,pw,footer,fill=1,stroke=0)
        c.setFillColor(HexColor("#393255")); c.setFont("StudioSansBold",footer*.18)
        c.drawString(footer*.22,footer*.57,"PRESENTATION STUDIO  •  "+("CERTIFIED SUBMISSION" if url else "DRAFT — NOT CERTIFIED"))
        c.setFont("StudioSans",footer*.145)
        label=(f"Record {token[:12]}  |  {submitted[:10]}  |  Page {i+1}/{len(doc['pages'])}" if token else f"Review only  |  Page {i+1}/{len(doc['pages'])}")
        c.drawString(footer*.22,footer*.27,label)
        if qr:
            qsize=footer*.98; qx=pw-qsize-footer*.10
            c.drawImage(ImageReader(io.BytesIO(qr)),qx,footer*.01,qsize,qsize)
            c.linkURL(url,(qx,0,pw,footer),relative=0)
            c.setFont("StudioSans",footer*.135); c.drawRightString(qx-footer*.10,footer*.41,"Scan to verify")
        c.showPage()
    c.save(); return d.getvalue()

def render_pptx(doc,title,name,submitted="",url=None,token=None):
    from pptx import Presentation
    from pptx.util import Inches, Pt
    from pptx.dml.color import RGBColor
    from pptx.enum.shapes import MSO_SHAPE, MSO_CONNECTOR
    from pptx.enum.text import PP_ALIGN
    w,h,iw,ih,_=PRESETS[doc["preset"]]; sx,sy=iw/w,ih/h; footer=footer_h(h)
    prs=Presentation(); prs.slide_width=Inches(iw); prs.slide_height=Inches(ih)
    prs.core_properties.title=title; prs.core_properties.author=name
    def rgb(s): return RGBColor.from_string(s[1:].upper())
    for i,p in enumerate(doc["pages"]):
        s=prs.slides.add_slide(prs.slide_layouts[6]); s.background.fill.solid(); s.background.fill.fore_color.rgb=rgb(p["background"])
        for e in p["items"]:
            x,y,bw,bh=[Inches(v) for v in (e["x"]*sx,e["y"]*sy,e["w"]*sx,e["h"]*sy)]
            if e["type"]=="text":
                sh=s.shapes.add_textbox(x,y,bw,bh); tf=sh.text_frame; tf.word_wrap=True
                tf.margin_left=tf.margin_right=Inches(6*sx); tf.margin_top=tf.margin_bottom=Inches(6*sy)
                if not e["transparent"]: sh.fill.solid(); sh.fill.fore_color.rgb=rgb(e["fill"])
                for j,line in enumerate(e["text"].split("\n")):
                    par=tf.paragraphs[0] if j==0 else tf.add_paragraph()
                    par.text=line; par.alignment={"left":PP_ALIGN.LEFT,"right":PP_ALIGN.RIGHT,"center":PP_ALIGN.CENTER}[e["align"]]
                    par.font.name="Arial"; par.font.size=Pt(e["size"]*sy*72); par.font.bold=e["bold"]; par.font.color.rgb=rgb(e["color"])
                    par.space_before=Pt(0); par.space_after=Pt(0)
            elif e["type"] in ("image",*FIGURE_TYPES):
                band=int(caption_height(e,bh,Inches(sy))); usable=max(1,bh-band)
                if e["type"]=="table":
                    tbl=s.shapes.add_table(len(e["rows"]),len(e["rows"][0]),x,y,bw,usable).table
                    for r,row in enumerate(e["rows"]):
                        for j,val in enumerate(row):
                            cell=tbl.cell(r,j);cell.text=val;cell.fill.solid();cell.fill.fore_color.rgb=rgb("#51437b" if r==0 else "#f5f3fa");cell.margin_left=cell.margin_right=Pt(3)
                            for p2 in cell.text_frame.paragraphs:
                                p2.font.size=Pt(max(6,min(18,usable/12700/max(1,len(e["rows"]))*0.50)));p2.font.bold=(r==0);p2.font.color.rgb=rgb("#ffffff" if r==0 else "#252137")
                elif e["type"]=="chart":
                    from pptx.enum.chart import XL_CHART_TYPE
                    from pptx.chart.data import CategoryChartData, XyChartData
                    if e["kind"]=="bar":
                        data=CategoryChartData();data.categories=[str(a) for a,b in e["pairs"]];data.add_series(e["ylabel"],[b for a,b in e["pairs"]]);typ=XL_CHART_TYPE.COLUMN_CLUSTERED
                    else:
                        data=XyChartData();series=data.add_series(e["ylabel"])
                        for a,b in e["pairs"]:series.add_data_point(a,b)
                        typ=XL_CHART_TYPE.XY_SCATTER_LINES if e["kind"]=="line" else XL_CHART_TYPE.XY_SCATTER
                    chart=s.shapes.add_chart(typ,x,y,bw,usable,data).chart;chart.has_legend=False
                    if e["title"]:chart.has_title=True;chart.chart_title.text_frame.text=e["title"]
                    chart.category_axis.has_title=True;chart.category_axis.axis_title.text_frame.text=e["xlabel"]
                    chart.value_axis.has_title=True;chart.value_axis.axis_title.text_frame.text=e["ylabel"]
                else:
                    raw=image_bytes(e) if e["type"]=="image" else figure_png(e)
                    dx,dy,rw,rh=contain(raw,bw,usable);s.shapes.add_picture(io.BytesIO(raw),int(x+dx),int(y+dy),int(rw),int(rh))
                if band:
                    cap=s.shapes.add_textbox(x,y+usable,bw,band);cap.fill.solid();cap.fill.fore_color.rgb=rgb("#ffffff")
                    tf=cap.text_frame;tf.margin_top=tf.margin_bottom=Pt(0);tf.margin_left=tf.margin_right=Pt(2);tf.text=figure_label(e);tf.word_wrap=True
                    for p2 in tf.paragraphs:p2.font.size=Pt(max(5,min(12*sy*72,band/12700*.37)));p2.font.color.rgb=rgb("#35314b")
            else:
                if e["shape"]=="line":
                    sh=s.shapes.add_connector(MSO_CONNECTOR.STRAIGHT,x,y+bh//2,x+bw,y+bh//2)
                    sh.line.color.rgb=rgb(e["color"]); sh.line.width=Pt(max(1,sy*144))
                else:
                    sh=s.shapes.add_shape(MSO_SHAPE.OVAL if e["shape"]=="ellipse" else MSO_SHAPE.RECTANGLE,x,y,bw,bh)
                    sh.fill.solid(); sh.fill.fore_color.rgb=rgb(e["fill"]); sh.line.fill.background()
        fy=Inches((h-footer)*sy); fh=Inches(footer*sy)
        sh=s.shapes.add_shape(MSO_SHAPE.RECTANGLE,0,fy,Inches(iw),fh); sh.fill.solid(); sh.fill.fore_color.rgb=rgb("#f4f2f8"); sh.line.fill.background()
        box=s.shapes.add_textbox(Inches(.15),fy,Inches(iw-footer*sy-.2),fh)
        tf=box.text_frame; tf.word_wrap=True; tf.text="EDITABLE COPY — NOT A CERTIFIED PDF"+(f"   |   Record {token[:12]}" if token else "")
        for p2 in tf.paragraphs: p2.font.size=Pt(footer*sy*72*.20); p2.font.bold=True; p2.font.color.rgb=rgb("#393255")
        if url: s.shapes.add_picture(io.BytesIO(qr_png(url)),Inches(iw-footer*sy),fy,fh,fh)
    d=io.BytesIO(); prs.save(d); return d.getvalue()
