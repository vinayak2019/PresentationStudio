"""Canonical document schema and untrusted editor validation."""
import base64, hashlib, io, json, math, re, uuid
from PIL import Image
from .figures import FIGURE_TYPES, sanitize

PRESETS = {
    "Widescreen slides (16:9)": (960, 540, 13.333333, 7.5, "slides"),
    "Standard slides (4:3)": (960, 720, 10, 7.5, "slides"),
    "Research poster (48 × 36 in)": (1200, 900, 48, 36, "poster"),
    "Research poster (36 × 48 in)": (900, 1200, 36, 48, "poster"),
    "Research poster (36 × 24 in)": (1080, 720, 36, 24, "poster"),
}
FONT_FAMILIES=("Arial","Times New Roman","Courier New")
MAX_JSON = 16 * 1024 * 1024
COLORS = re.compile(r"^#[0-9a-fA-F]{6}$")
ID = re.compile(r"^[A-Za-z0-9_-]{1,100}$")
Image.MAX_IMAGE_PIXELS = 16_000_000

def uid(): return uuid.uuid4().hex
def color(v, fallback="#ffffff"): return v.lower() if isinstance(v,str) and COLORS.match(v) else fallback
def number(v, a, b, default):
    try:
        n=float(v)
        if not math.isfinite(n): return default
        return max(a,min(b,n))
    except (ValueError,TypeError): return default
def ident(v): return v if isinstance(v,str) and ID.fullmatch(v) else uid()
def footer_h(height): return max(46, height * .075)
def canonical(doc):
    return json.dumps(doc,sort_keys=True,separators=(",",":"),ensure_ascii=False)
def digest(data): return hashlib.sha256(data).hexdigest()

def text_style(el,shape=False):
    """Normalize only supported text attributes. Old document fields stay compatible."""
    txt=el.get("text","")
    if not isinstance(txt,str) or len(txt)>20000:raise ValueError("Text element exceeds 20,000 characters")
    return {"text":txt,"size":number(el.get("size"),8,160,28),
            "bold":bool(el.get("bold",False)),"italic":bool(el.get("italic",False)),
            "underline":bool(el.get("underline",False)),
            "font":el.get("font") if el.get("font") in FONT_FAMILIES else "Arial",
            "align":el.get("align") if el.get("align") in ("left","center","right") else ("center" if shape else "left"),
            "valign":el.get("valign") if el.get("valign") in ("top","middle","bottom") else ("middle" if shape else "top")}

def has_text(e):
    return e["type"]=="text" or e["type"]=="shape" and e.get("shape")!="line"

def text_color(e):
    return e.get("text_color","#29273a") if e["type"]=="shape" else e.get("color","#222640")

def text_padding(e):
    # Ellipse text fits inside a smaller rectangle inscribed in the oval.
    return (max(6,e["w"]*.15),max(6,e["h"]*.15)) if e["type"]=="shape" and e.get("shape")=="ellipse" else (6,6)

def text_box(x,y,w,h,text,size=32,bold=False,fg="#222640",align="left"):
    return {"id":uid(),"type":"text","x":x,"y":y,"w":w,"h":h,"text":text,"size":size,"bold":bold,"color":fg,"fill":"#ffffff","transparent":True,"align":align}

def shape(x,y,w,h,fill="#eae7f4",kind="rectangle"):
    return {"id":uid(),"type":"shape","shape":kind,"x":x,"y":y,"w":w,"h":h,"fill":fill,"color":"#393255"}

def new_document(preset, title, template="Blank"):
    w,h,iw,ih,kind = PRESETS[preset]
    items=[]
    if template=="Research layout" and kind=="poster":
        items += [shape(0,0,w,145,"#352e60"),text_box(30,20,w-60,80,title,42,True,"#ffffff","center"),
                 text_box(30,97,w-60,42,"Author(s) • Institution",22,False,"#ffffff","center")]
        cw=(w-80)/3
        for i,(head,sub) in enumerate([("Introduction","Background and research question"),("Methods","Describe your experimental or computational approach"),("Results & discussion","Add figures, observations, and interpretation")]):
            x=20+i*(cw+20)
            items += [shape(x,170,cw,h-footer_h(h)-195,"#f2eff8"),text_box(x+14,186,cw-28,45,head,27,True,"#393255"),text_box(x+14,242,cw-28,100,sub,21)]
    elif template=="Research layout":
        items=[shape(0,0,w,18,"#6c57b5"),text_box(64,122,w-128,135,title,56,True),text_box(68,282,w-136,65,"Author(s) • Course • Date",25,False,"#625c72")]
    return {"preset":preset,"pages":[{"id":uid(),"background":"#ffffff","items":items}]}

def image_data(src):
    if not isinstance(src,str) or not src.startswith(("data:image/png;base64,","data:image/jpeg;base64,")): raise ValueError("Invalid image format")
    raw=base64.b64decode(src.split(",",1)[1],validate=True)
    if len(raw)>4_000_000: raise ValueError("Individual image exceeds 4 MB")
    # Verify actual pixels, not browser-declared MIME type.
    with Image.open(io.BytesIO(raw)) as im:
        if im.format not in ("PNG","JPEG") or im.width*im.height>16_000_000: raise ValueError("Invalid image")
        im.verify()
    return src

def validate(doc):
    if not isinstance(doc,dict) or doc.get("preset") not in PRESETS: raise ValueError("Unsupported page size")
    if len(canonical(doc).encode())>MAX_JSON: raise ValueError("Project exceeds 16 MB")
    w,h,_,_,kind=PRESETS[doc["preset"]]; usable=h-footer_h(h)
    pages=doc.get("pages")
    if not isinstance(pages,list) or not 1<=len(pages)<=30 or kind=="poster" and len(pages)!=1: raise ValueError("Invalid page count")
    out={"preset":doc["preset"],"pages":[]}; seen=set()
    def unique(v):
        v=ident(v)
        if v in seen: v=uid()
        seen.add(v); return v
    for p in pages:
        if not isinstance(p,dict) or not isinstance(p.get("items"),list) or len(p["items"])>150: raise ValueError("Invalid slide elements")
        q={"id":unique(p.get("id")),"background":color(p.get("background")),"items":[]}
        for el in p["items"]:
            if not isinstance(el,dict) or el.get("type") not in ("text","image","shape",*FIGURE_TYPES): raise ValueError("Unsupported element")
            t=el["type"]
            ew=number(el.get("w"),8,w,240); eh=number(el.get("h"),8,usable,100)
            e={"id":unique(el.get("id")),"type":t,"w":ew,"h":eh,
                "x":number(el.get("x"),0,w-ew,0),"y":number(el.get("y"),0,usable-eh,0)}
            if t=="text":
                e.update(text_style(el))
                e.update(color=color(el.get("color"),"#222640"),fill=color(el.get("fill")),transparent=bool(el.get("transparent",True)),
                         outline=color(el.get("outline"),"#6650a4"),outline_width=number(el.get("outline_width"),0,12,0),auto_grow=bool(el.get("auto_grow",True)))
            elif t=="image":
                e["src"]=image_data(el.get("src"))
                for k,limit in (("caption",220),("source",240),("source_kind",80)):
                    v=el.get(k,"");e[k]=v.strip()[:limit] if isinstance(v,str) else ""
            elif t in FIGURE_TYPES: e.update(sanitize(el))
            else:
                e.update(shape=el.get("shape") if el.get("shape") in ("rectangle","ellipse","line") else "rectangle",
                         fill=color(el.get("fill"),"#dcd6ed"),color=color(el.get("color"),"#393255"),
                         transparent=bool(el.get("transparent",False)),outline=color(el.get("outline"),"#6650a4"),outline_width=number(el.get("outline_width"),0,12,0))
                if e["shape"]=="line":
                    e["line_width"]=number(el.get("line_width"),1,20,2)
                else:
                    e.update(text_style(el,True));e["text_color"]=color(el.get("text_color"),"#29273a")
            q["items"].append(e)
        out["pages"].append(q)
    return out

def stats(doc):
    pages=doc["pages"]
    return {"slides":len(pages),"elements":sum(len(p["items"]) for p in pages),
            "characters":sum(len(e.get("text","")) for p in pages for e in p["items"]),
            "images":sum(e["type"]=="image" for p in pages for e in p["items"])}
