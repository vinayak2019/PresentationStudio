"""Server-side rules. OCR detects text content, never AI authorship."""
import base64, io, re, subprocess, threading, math, time, os
from collections import OrderedDict
from PIL import Image, ImageOps
from .model import PRESETS, footer_h, canonical, digest

DEFAULT_POLICY = {
    "max_image_pct":45, "max_total_image_pct":55, "min_slide_words":6, "min_poster_words":60,
    "min_native_share":50, "require_source":True, "require_caption":True,
    "ocr_enabled":True, "ocr_word_limit":45, "ocr_page_word_limit":75,
    "require_review":True, "max_images":30,
}
SOURCE_TYPES=("Original experimental photo","Own data / instrument export","Published figure / external source","AI-assisted figure (declared)","Other")
LOCK=threading.Lock(); CACHE=OrderedDict()
def policy(raw=None):
    raw=raw or {}; out=dict(DEFAULT_POLICY)
    for key in ("require_source","require_caption","ocr_enabled","require_review"):
        if key in raw: out[key]=bool(raw[key])
    limits={"max_image_pct":(5,90),"max_total_image_pct":(5,95),"min_slide_words":(0,150),"min_poster_words":(0,500),
            "min_native_share":(0,100),"ocr_word_limit":(5,300),"ocr_page_word_limit":(5,1000),"max_images":(1,40)}
    for key,(lo,hi) in limits.items():
        try: out[key]=max(lo,min(hi,int(raw.get(key,out[key]))))
        except (ValueError,TypeError): pass
    return out

def policy_sha(p): return digest(canonical(policy(p)).encode())
def words(text): return len(re.findall(r"\b[\w]+(?:[-'][\w]+)*\b",text,flags=re.UNICODE))
def rect(e): return (e["x"],e["y"],e["x"]+e["w"],e["y"]+e["h"])
def area(r): return max(0,r[2]-r[0])*max(0,r[3]-r[1])
def intersection(a,b): return (max(a[0],b[0]),max(a[1],b[1]),min(a[2],b[2]),min(a[3],b[3]))
def union_area(rs):
    rs=[r for r in rs if area(r)>0]
    xs=sorted({x for r in rs for x in (r[0],r[2])}); total=0
    for a,b in zip(xs,xs[1:]):
        ys=sorted((r[1],r[3]) for r in rs if r[0]<b and r[2]>a)
        end=None; run=0
        for y,z in ys:
            if end is None or y>end:run+=z-y;end=z
            elif z>end:run+=z-end;end=z
        total+=(b-a)*run
    return total

def luminance(s):
    vals=[int(s[i:i+2],16)/255 for i in (1,3,5)]
    return sum(w*(v/12.92 if v<=.04045 else ((v+.055)/1.055)**2.4) for w,v in zip((.2126,.7152,.0722),vals))
def contrast(a,b):
    a,b=sorted((luminance(a),luminance(b))); return (b+.05)/(a+.05)
def visible_words(page,kind):
    """Conservative box-based estimate of readable exported text, not keystrokes."""
    from .exports import wrap
    count=0; elements=page["items"]; seen=set()
    for i,e in enumerate(elements):
        if e["type"]!="text" or e["size"] < (16 if kind=="poster" else 14): continue
        normalized=" ".join(e["text"].lower().split())
        if normalized in seen or normalized in ("type your text","author(s) • institution","author(s) • course • date","background and research question","describe your experimental or computational approach","add figures, observations, and interpretation"):continue
        r=rect(e); cov=[]
        for above in elements[i+1:]:
            if above["type"] in ("image","table","chart","molecule") or (above["type"]=="shape" and above["shape"]!="line") or above["type"]=="text":cov.append(intersection(r,rect(above)))
        if union_area(cov)>area(r)*.25: continue
        bg=e["fill"] if not e["transparent"] else page["background"]
        if e["transparent"]:
            for under in elements[:i]:
                if area(intersection(r,rect(under)))>=area(r)*.75:
                    if under["type"]=="shape" and under["shape"]=="rectangle":bg=under["fill"]
                    elif under["type"]=="text" and not under["transparent"]:bg=under["fill"]
        if contrast(e["color"],bg)<3: continue
        font="StudioSansBold" if e["bold"] else "StudioSans"
        lines=wrap(e["text"],font,e["size"],max(1,e["w"]-12))
        max_lines=max(0,1+math.floor((e["h"]-6-e["size"])/(e["size"]*1.22)))
        visible=" ".join(lines[:max_lines])
        if visible:seen.add(normalized);count+=words(visible)
    return count

def ocr(src):
    raw=base64.b64decode(src.split(",",1)[1]); key=digest(raw)
    with LOCK:
        if key in CACHE: CACHE.move_to_end(key);return dict(CACHE[key])
    try:
        with Image.open(io.BytesIO(raw)) as im:
            im=ImageOps.exif_transpose(im).convert("RGBA")
            im.thumbnail((2200,2200))
            bg=Image.new("RGBA",im.size,"white"); bg.alpha_composite(im)
            out=io.BytesIO(); bg.convert("RGB").save(out,format="PNG")
        p=subprocess.run(["tesseract","stdin","stdout","-l","eng","--psm","11","tsv"],input=out.getvalue(),capture_output=True,timeout=10,check=True,env={**os.environ,"OMP_THREAD_LIMIT":"1"})
        tokens=[]; lines=set()
        for line in p.stdout.decode(errors="replace").splitlines()[1:]:
            cols=line.split("\t",11)
            if len(cols)!=12 or cols[0]!="5": continue
            try: confidence=float(cols[10])
            except ValueError:continue
            t=cols[11].strip()
            if confidence>=25 and re.search(r"[\w]",t): tokens.append(t);lines.add(tuple(cols[1:5]))
        result={"status":"ok","words":words(" ".join(tokens)),"characters":sum(len(x) for x in tokens),"lines":len(lines)}
        with LOCK:
            CACHE[key]=result
            while len(CACHE)>256:CACHE.popitem(last=False)
        return dict(result)
    except (OSError,subprocess.SubprocessError,ValueError):
        return {"status":"unavailable","words":0,"characters":0,"lines":0}

def evaluate(doc,rules=None,scan=ocr,approved=False):
    p=policy(rules); w,h,_,_,kind=PRESETS[doc["preset"]]; available=w*(h-footer_h(h))
    hard=[];flags=[];pages=[];images=[];all_words=all_ocr=0;unavailable=False
    deadline=time.monotonic()+45
    n=sum(e["type"]=="image" for pg in doc["pages"] for e in pg["items"])
    if n>p["max_images"]:hard.append(f"Project has {n} external images; maximum is {p['max_images']}. Remove or replace images with Studio data figures.")
    for i,pg in enumerate(doc["pages"],1):
        native=visible_words(pg,kind); all_words+=native
        minimum=p["min_poster_words"] if kind=="poster" else p["min_slide_words"]
        if native<minimum: hard.append(f"Page {i}: {native} readable native words; at least {minimum} required. Use visible editable text.")
        for j,e in enumerate((e for e in pg["items"] if e["type"] in ("chart","table","molecule")),1):
            if p["require_caption"] and len(e.get("caption","").strip())<5:hard.append(f"Page {i}, Studio figure {j}: enter a descriptive caption.")
            if p["require_source"] and len(e.get("source","").strip())<5:hard.append(f"Page {i}, Studio figure {j}: provide data or structure source details.")
        ext=[e for e in pg["items"] if e["type"]=="image"];coverage=100*union_area([rect(e) for e in ext])/available
        if coverage>p["max_total_image_pct"]+.0001:hard.append(f"Page {i}: external images cover {coverage:.1f}% of the usable area; limit {p['max_total_image_pct']}%.")
        ocr_words=0
        for j,e in enumerate(ext,1):
            label=f"Page {i}, image {j}"
            pct=100*area(rect(e))/available
            detail={"page":i,"image":j,"id":e["id"],"coverage":round(pct,1),"caption":e.get("caption",""),"source":e.get("source",""),"source_kind":e.get("source_kind",""),"flags":[]}
            if pct>p["max_image_pct"]+.0001:hard.append(f"{label}: occupies {pct:.1f}%; individual limit {p['max_image_pct']}%.")
            if p["require_caption"] and len(e.get("caption","").strip())<5: hard.append(f"{label}: enter a descriptive figure caption.")
            if p["require_source"] and (e.get("source_kind") not in SOURCE_TYPES or len(e.get("source","").strip())<5):hard.append(f"{label}: declare the image source and provide specific details.")
            if detail["source_kind"]=="AI-assisted figure (declared)":detail["flags"].append("AI-assisted source declared")
            # Do not launch unbounded OCR processes when the hard project limit fails.
            if p["ocr_enabled"] and n<=p["max_images"]:
                r=scan(e["src"]) if time.monotonic()<deadline else {"status":"unavailable","words":0,"characters":0,"lines":0};detail["ocr"]=r
                if r["status"]!="ok": unavailable=True;detail["flags"].append("OCR unavailable — manual inspection needed")
                else:
                    ocr_words+=r["words"]
                    if r["words"]>=p["ocr_word_limit"] or r["characters"]>=max(150,p["ocr_word_limit"]*5) or r["lines"]>=7 and r["words"]>=max(15,p["ocr_word_limit"]//2):
                        detail["flags"].append(f"Text-heavy image ({r['words']} OCR words)")
            if detail["flags"]:flags.extend(f"{label}: {x}" for x in detail["flags"])
            images.append(detail)
        all_ocr+=ocr_words
        if p["ocr_enabled"] and ocr_words>=p["ocr_page_word_limit"]:
            flags.append(f"Page {i}: {ocr_words} OCR words across images (possible imported slide or poster).")
        share=round(100*native/(native+ocr_words),1) if p["ocr_enabled"] and native+ocr_words else None
        if share is not None and share<p["min_native_share"] and ext:
            flags.append(f"Page {i}: estimated native word share {share:.1f}% is below {p['min_native_share']}%.")
        pages.append({"page":i,"native_words":native,"external_images":len(ext),"coverage_pct":round(coverage,1),"ocr_words":ocr_words if p["ocr_enabled"] else None,"native_share_pct":share})
    needs_review=bool(flags and p["require_review"] or unavailable)
    return {"schema":1,"policy":p,"policy_sha":policy_sha(p),"doc_sha":digest(canonical(doc).encode()),"hard":hard,"flags":flags,"pages":pages,"images":images,"native_words":all_words,"ocr_words":all_ocr if p["ocr_enabled"] else None,"needs_review":needs_review,"approved":bool(approved),"passed":not hard and (not needs_review or approved),
            "status":"blocked" if hard else "review_required" if needs_review and not approved else "passed"}

