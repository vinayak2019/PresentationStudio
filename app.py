import os, hmac, json, time, re
from pathlib import Path
from urllib.parse import urlsplit
import streamlit as st
import streamlit.components.v1 as components
from studio.model import PRESETS, new_document, stats, digest, uid
from studio.store import Store
from studio.exports import render_pdf, render_pptx

st.set_page_config(page_title="Presentation Studio",page_icon="✦",layout="wide",initial_sidebar_state="collapsed")
st.markdown("""<style>
.block-container{padding-top:2rem;padding-bottom:2rem;max-width:1500px}
[data-testid="stMetric"]{background:#f6f4fa;border:1px solid #e8e4ef;padding:14px;border-radius:12px}
h1,h2,h3{letter-spacing:-.025em}
</style>""",unsafe_allow_html=True)
editor=components.declare_component("presentation_editor",path=str(Path(__file__).parent/"studio"/"editor"))

def setting(key,default=""):
    if key in os.environ: return os.environ[key]
    try: return st.secrets.get(key,default)
    except Exception: return default

demo=str(setting("LOCAL_DEMO",False)).lower() in ("true","1","yes")
database_url=str(setting("DATABASE_URL","")).strip()
password=str(setting("INSTRUCTOR_PASSWORD","")).strip()
base_url=str(setting("PUBLIC_BASE_URL","")).rstrip("/")
if demo:
    password=password or "demo-instructor-only"
    base_url=base_url or "http://localhost:8501"
url=urlsplit(base_url)
valid_url=bool(url.netloc and url.scheme in ("https","http") and not url.query and not url.fragment and not url.username)
if (not demo and (not database_url or len(password)<16 or url.scheme!="https")) or not valid_url:
    st.error("The app needs DATABASE_URL, an INSTRUCTOR_PASSWORD of at least 16 characters, and an HTTPS PUBLIC_BASE_URL. For local testing only, explicitly set LOCAL_DEMO=true.")
    st.stop()
@st.cache_resource
def connect(url,demo_mode):
    s=Store(url,demo_path=str(Path(__file__).parent/"presentation_demo.sqlite3") if demo_mode else None)
    s.init(); return s
try: db=connect(database_url,demo)
except Exception:
    st.error("Could not connect to the configured database. Check DATABASE_URL, SSL mode, credentials and permissions.")
    st.stop()

def clean_filename(title): return re.sub(r"[^A-Za-z0-9._-]+","_",title).strip("_")[:100] or "presentation"
def verification_url(token): return base_url+"/?verify="+token
def reroute(route,pid=None):
    st.session_state.route=route
    if pid: st.session_state.project_id=pid
    if route=="edit": st.session_state.editor_instance=uid()
    st.session_state.pop("ack",None)
    st.rerun()
def logout():
    st.session_state.clear()
    st.rerun()
def header(title,subtitle=None):
    a,b=st.columns([8,1])
    with a:
        st.title(title)
        if subtitle: st.caption(subtitle)
    with b:
        if st.session_state.get("role") and st.button("Sign out",use_container_width=True): logout()

def verify_page(token):
    st.title("Verify a submission")
    st.caption("Presentation Studio • Certified submission registry")
    if not isinstance(token,str) or not re.fullmatch(r"[A-Za-z0-9_-]{20,100}",token):
        st.error("Invalid verification link.")
    else:
        rec=db.submission(token=token)
        if not rec: st.error("No verified submission matches this QR code.")
        else:
            st.success("A certified submission record exists.")
            st.subheader(rec["title"])
            st.write("**Submitted by:**",rec["name"])
            if rec["course"]: st.write("**Course:**",rec["course"])
            st.write("**Submitted at (UTC):**",rec["submitted"])
            st.write("**Record:**",rec["token"][:12])
            st.caption(f"Saved project version {rec['version']} · SHA-256 fingerprint")
            st.code(rec["pdf_sha"],language=None)
            st.divider()
            st.subheader("Check a PDF against this record")
            st.write("Upload the exact PDF you received. This checks its bytes against the stored certified PDF; a QR code alone cannot prove that a printed or edited document is unchanged.")
            f=st.file_uploader("Certified PDF",type=["pdf"],accept_multiple_files=False)
            if f:
                if f.size>100*1024*1024: st.error("The PDF exceeds the 100 MB limit.")
                elif hmac.compare_digest(digest(f.getvalue()),rec["pdf_sha"]):
                    st.success("Exact match — this PDF is identical to the certified submission.")
                else: st.error("Does not match — this file is not identical to the certified PDF. Even re-saving an otherwise identical PDF changes its fingerprint.")
            st.caption("The public registry shows submission metadata, not student work or edit history. Submitted work is visible to the student and instructor only. File uploads for matching are not stored by this app.")
    if st.button("Go to Studio"): st.query_params.clear();st.rerun()

if "verify" in st.query_params:
    verify_page(st.query_params.get("verify")); st.stop()
if demo: st.warning("Local demo mode · SQLite storage. QR links will only work from a device that can reach the configured demo URL.")

if not st.session_state.get("role"):
    header("Presentation Studio","Create slides and research posters in a monitored authoring workspace.")
    a,b=st.columns([1.2,1])
    with a:
        st.subheader("Student workspace")
        st.write("Use the private access code from your instructor to open your projects.")
        with st.form("student_login"):
            code=st.text_input("Access code",type="password",placeholder="PS-…")
            login=st.form_submit_button("Open workspace",type="primary",use_container_width=True)
        if login:
            student=db.student_by_code(code)
            if student:
                st.session_state.role="student";st.session_state.sid=student["id"];st.session_state.route="home";st.rerun()
            else: st.error("Access code not recognized. Ask your instructor for a current code.")
    with b:
        st.subheader("Instructor access")
        st.write("Manage student codes, review work and retrieve certified submissions.")
        with st.form("instructor_login"):
            pw=st.text_input("Instructor password",type="password")
            entered=st.form_submit_button("Sign in",use_container_width=True)
        if entered:
            if hmac.compare_digest(pw.encode(),password.encode()):
                st.session_state.role="instructor";st.rerun()
            else: time.sleep(.8);st.error("Incorrect password.")
        if demo: st.caption("Default local demo password: demo-instructor-only (unless overridden).")
    st.divider()
    st.caption("Copy, cut, paste, and text drop are blocked inside the editor. Images may be added as files. Only a submitted PDF is certified; the activity record is not proof of authorship.")
    st.stop()

def pdf_preview(pdf, key):
    try:
        import fitz
        with fitz.open(stream=pdf,filetype="pdf") as f:
            n=st.number_input("Preview page",min_value=1,max_value=len(f),value=1,key=key) if len(f)>1 else 1
            p=f[int(n)-1]; scale=min(2,1250/max(p.rect.width,p.rect.height))
            pix=p.get_pixmap(matrix=fitz.Matrix(scale,scale),alpha=False)
            st.image(pix.tobytes("png"),use_container_width=True)
    except Exception:
        st.info("Use the PDF download to inspect all pages.")
def show_submission(rec,instructor=False):
    st.success("Certified submission • "+rec["submitted"])
    st.write(f"**{rec['title']}** · {rec['name']}")
    col1,col2=st.columns([3,1])
    with col1:
        st.download_button("Download certified PDF",rec["pdf"],file_name=clean_filename(rec["title"])+"_certified.pdf",mime="application/pdf",type="primary",use_container_width=True)
        st.markdown("[Open verification page]("+verification_url(rec["token"])+")")
        st.caption("SHA-256")
        st.code(rec["pdf_sha"],language=None)
        if instructor:
            if st.button("Prepare editable PowerPoint copy"):
                pptx=render_pptx(rec["doc"],rec["title"],rec["name"],rec["submitted"],verification_url(rec["token"]),rec["token"])
                st.session_state["pptx_"+rec["token"]]=pptx
            if "pptx_"+rec["token"] in st.session_state:
                st.download_button("Download editable PowerPoint (.pptx)",st.session_state["pptx_"+rec["token"]],file_name=clean_filename(rec["title"])+"_editable.pptx",mime="application/vnd.openxmlformats-officedocument.presentationml.presentation")
                st.caption("Editable derivative; certification applies only to the exact submitted PDF.")
    with col2:
        from studio.exports import qr_png
        st.image(qr_png(verification_url(rec["token"])),width=160)
        st.caption("Scan to verify")
    pdf_preview(rec["pdf"],"cert_preview_"+rec["token"])

def instructor():
    header("Instructor dashboard","Manage student access and review projects.")
    p=db.projects(); students=db.students()
    a,b,c,d=st.columns(4)
    a.metric("Students",len(students));b.metric("Projects",len(p));c.metric("Drafts",sum(x["status"]=="draft" for x in p));d.metric("Certified",sum(x["status"]=="submitted" for x in p))
    tabs=st.tabs(["Projects","Student access"])
    with tabs[1]:
        st.subheader("Create student access")
        with st.form("add_student",clear_on_submit=True):
            c1,c2=st.columns(2)
            name=c1.text_input("Student display name",max_chars=120)
            course=c2.text_input("Course / section",max_chars=120)
            create=st.form_submit_button("Create access code",type="primary")
        if create:
            if not name.strip(): st.error("Enter a name.")
            else:
                st.session_state.new_code=db.create_student(name,course);st.rerun()
        if st.session_state.get("new_code"):
            st.success("Share this private access code with the student. It grants access to their projects.")
            st.code(st.session_state.new_code,language=None)
            if st.button("Hide code"):st.session_state.pop("new_code");st.rerun()
        if students:
            st.dataframe([{"Name":s["name"],"Course":s["course"],"Created (UTC)":s["created"]} for s in students],use_container_width=True,hide_index=True)
            sid=st.selectbox("Reset an access code",options=[s["id"] for s in students],format_func=lambda k:next(s["name"]+" · "+s["course"]+" · "+k[:6] for s in students if s["id"]==k))
            if st.button("Generate replacement code"):
                st.session_state.new_code=db.reset_code(sid);st.rerun()
            st.caption("A replacement invalidates the previous code for future sign-ins, but does not end already active sessions.")
    with tabs[0]:
        if not p: st.info("Student projects will appear here."); return
        courses=["All courses"]+sorted(set(x["course"] for x in p if x["course"]))
        f1,f2=st.columns(2)
        course=f1.selectbox("Course",courses)
        status=f2.selectbox("Status",["All","Draft","Submitted"])
        visible=[x for x in p if (course=="All courses" or x["course"]==course) and (status=="All" or x["status"]==status.lower())]
        if not visible: st.info("No matching projects."); return
        st.dataframe([{"Student":x["name"],"Title":x["title"],"Course":x["course"],"Status":x["status"],"Last saved (UTC)":x["updated"]} for x in visible],hide_index=True,use_container_width=True)
        pid=st.selectbox("Review project",[x["id"] for x in visible],format_func=lambda k:next(f"{x['name']} — {x['title']} ({x['status']})" for x in visible if x["id"]==k))
        pr=db.project(pid); activity=db.events(pid); n=stats(pr["doc"])
        blocked=sum(json.loads(e["detail"]).get("blocked_clipboard",0) for e in activity if e["kind"]=="saved")
        m1,m2,m3,m4=st.columns(4);m1.metric("Pages",n["slides"]);m2.metric("Elements",n["elements"]);m3.metric("Save events",sum(e["kind"]=="saved" for e in activity));m4.metric("Blocked clipboard",blocked)
        st.caption("Client-reported clipboard attempts and server save events are indicators only, not proof of original authorship. No keystrokes are recorded.")
        with st.expander("Activity record"):
            st.dataframe([{"Timestamp (UTC)":e["ts"],"Action":e["kind"],"Detail":e["detail"]} for e in activity],hide_index=True,use_container_width=True)
        if pr["status"]=="submitted":
            rec=db.submission(pid=pid,include_pdf=True);show_submission(rec,True)
        else:
            pdf=render_pdf(pr["doc"],pr["title"],pr["name"])
            st.download_button("Download draft PDF",pdf,file_name=clean_filename(pr["title"])+"_draft.pdf",mime="application/pdf")
            pdf_preview(pdf,"instructor_draft_"+pid)

if st.session_state.role=="instructor":
    instructor();st.stop()
sid=st.session_state.get("sid")
student=db.student(sid)
if not student or not student["active"]: logout()
route=st.session_state.get("route","home")

if route=="home":
    header(f"Welcome, {student['name']}",student["course"] or "Student workspace")
    st.subheader("Create a project")
    with st.form("create"):
        title=st.text_input("Project title",max_chars=150)
        a,b=st.columns(2)
        preset=a.selectbox("Document format",list(PRESETS))
        template=b.selectbox("Layout",["Blank","Research layout"])
        make=st.form_submit_button("Create project",type="primary")
    if make:
        if not title.strip(): st.error("Enter a title.")
        else: reroute("edit",db.new_project(sid,title,new_document(preset,title,template)))
    st.subheader("Your projects")
    projects=db.projects(sid)
    if not projects: st.info("Create your first slide deck or research poster.")
    for pr in projects:
        with st.container(border=True):
            a,b=st.columns([5,1])
            with a:
                st.text(pr["title"])
                st.caption(f"{pr['status'].title()} · Version {pr['version']} · Updated {pr['updated'][:10]}")
            with b:
                if st.button("Open" if pr["status"]=="draft" else "View PDF",key=pr["id"],use_container_width=True): reroute("edit" if pr["status"]=="draft" else "submitted",pr["id"])
    st.stop()

pid=st.session_state.get("project_id")
pr=db.project(pid,sid) if pid else None
if not pr: reroute("home")
if pr["status"]=="submitted": route="submitted"
header(pr["title"],student["name"]+(" · "+student["course"] if student["course"] else ""))
if st.button("← My projects"): reroute("home")
if route=="submitted":
    rec=db.submission(pid=pid,include_pdf=True)
    if rec:show_submission(rec)
    else:st.error("The certified record could not be retrieved.")
elif route=="review":
    st.subheader("Review your saved submission")
    st.warning("Submission locks this project and generates a certified PDF with a QR code on every page. The record displays your name, course, title and timestamp to anyone with the verification link.")
    pdf=render_pdf(pr["doc"],pr["title"],pr["name"])
    st.download_button("Download review PDF (uncertified)",pdf,file_name=clean_filename(pr["title"])+"_draft.pdf",mime="application/pdf")
    pdf_preview(pdf,"review_"+pid)
    agreed=st.checkbox("I reviewed the PDF and confirm this is the version I want to submit.")
    a,b=st.columns(2)
    if a.button("Return to editor",use_container_width=True):reroute("edit",pid)
    if b.button("Certify and lock submission",type="primary",disabled=not agreed,use_container_width=True):
        try: db.submit(pid,sid,pr["version"],base_url,render_pdf);reroute("submitted",pid)
        except ValueError as e:st.error(str(e))
        except Exception:st.error("Could not finalize the submission. Try again or contact your instructor.")
else:
    w,h,iw,ih,kind=PRESETS[pr["doc"]["preset"]]
    ack=st.session_state.get("ack",{})
    value=editor(project_id=pid,doc=pr["doc"],version=pr["version"],dims={"w":w,"h":h,"iw":iw,"ih":ih,"kind":kind},ack_nonce=ack.get("nonce"),error=ack.get("error"),key="editor_"+pid+"_"+st.session_state.get("editor_instance","initial"),default=None)
    if isinstance(value,dict) and value.get("project_id")==pid and isinstance(value.get("nonce"),str) and value["nonce"]!=ack.get("nonce"):
        nonce=value["nonce"]
        try:
            db.save(pid,sid,int(value["base_version"]),value["doc"],value.get("blocked",0))
            st.session_state.ack={"nonce":nonce}
            if value.get("action")=="review":
                st.session_state.route="review";st.rerun()
            st.rerun()
        except ValueError as e:
            st.session_state.ack={"nonce":nonce,"error":str(e)[:180]};st.rerun()
        except Exception:
            st.session_state.ack={"nonce":nonce,"error":"Save failed. Check your connection or reduce the project size."};st.rerun()
    st.caption("Clipboard restrictions apply within the authoring canvas. Images can be uploaded. Saves are recorded periodically; use Review & submit when finished.")
