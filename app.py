import os, hmac, json, time, re, io, csv, base64, copy
from pathlib import Path
from urllib.parse import urlsplit
import streamlit as st
import streamlit.components.v1 as components
from studio.model import PRESETS, new_document, stats, digest, uid, canonical, footer_h
from studio.store import Store
from studio.exports import render_pdf, render_pptx
from studio.integrity import policy, policy_sha, rect, area, intersection
from studio.figures import FIGURE_TYPES, editor_doc, read_data, sanitize, figure_png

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
    if pid:
        if st.session_state.get("project_id")!=pid:st.session_state.pop("editor_page",None)
        st.session_state.project_id=pid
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
            integrity=rec.get("integrity")
            if integrity:
                st.success("Passed the configured integrity checks at submission.")
                st.write("**Assignment:**",integrity["assignment"])
                st.caption(("Flagged content reviewed by instructor. " if integrity["approved"] else "")+("OCR text screening enabled." if integrity["ocr_enabled"] else "OCR screening was disabled for this assignment.")+" This is not proof of AI-free work or authorship.")
            else:st.info("Legacy certification: document fingerprint verified; no integrity-check record was created.")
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

def sign_in_student(account):
    st.session_state.clear()
    st.session_state.role="student"
    st.session_state.aid=account["id"]
    st.session_state.auth_version=account["auth_version"]
    if account.get("sid"):st.session_state.sid=account["sid"]
    st.session_state.route="home"
    st.rerun()

if not st.session_state.get("role"):
    header("Presentation Studio","Create slides and research posters in a monitored authoring workspace.")
    a,b=st.columns([1.45,1])
    with a:
        st.subheader("Student workspace")
        login_tab,register_tab,reset_tab=st.tabs(["Sign in","Create account","Reset password"])
        with login_tab:
            st.write("Already registered? Sign in with your email and password.")
            with st.form("student_login"):
                email=st.text_input("Email",max_chars=254)
                pw=st.text_input("Password",type="password",max_chars=128)
                login=st.form_submit_button("Open workspace",type="primary",use_container_width=True)
            if login:
                account=db.authenticate(email,pw)
                if account:sign_in_student(account)
                else:time.sleep(.6);st.error("Email or password incorrect, or sign-in temporarily locked. Try again later.")
        with register_tab:
            st.write("Use the enrollment code your instructor shared with the class. You only need it to join a course.")
            with st.form("student_register",clear_on_submit=True):
                reg_name=st.text_input("Full name",max_chars=120)
                reg_email=st.text_input("Email address",max_chars=254)
                reg_code=st.text_input("Class enrollment code",type="password",max_chars=100)
                reg_pw=st.text_input("Create password",type="password",max_chars=128,help="Use at least 12 characters, and a password you do not use elsewhere.")
                reg_confirm=st.text_input("Confirm password",type="password",max_chars=128)
                register=st.form_submit_button("Create account",type="primary",use_container_width=True)
            if register:
                try:
                    if reg_pw!=reg_confirm:raise ValueError("Passwords do not match.")
                    account=db.register(reg_name,reg_email,reg_pw,reg_code)
                    sign_in_student(account)
                except ValueError as ex:st.error(str(ex))
        with reset_tab:
            st.write("If you forgot your password, ask the instructor for a one-time password reset code.")
            with st.form("student_reset",clear_on_submit=True):
                reset_email=st.text_input("Account email",max_chars=254)
                reset_code=st.text_input("Password reset code",type="password",max_chars=100)
                new_pw=st.text_input("New password",type="password",max_chars=128)
                new_confirm=st.text_input("Confirm new password",type="password",max_chars=128)
                reset=st.form_submit_button("Reset password",type="primary",use_container_width=True)
            if reset:
                try:
                    if new_pw!=new_confirm:raise ValueError("Passwords do not match.")
                    db.reset_password(reset_email,reset_code,new_pw)
                    st.success("Password updated. Use the Sign in tab with your new password.")
                except ValueError as ex:st.error(str(ex))
    with b:
        st.subheader("Instructor access")
        st.write("Manage class enrollment, review work and retrieve certified submissions.")
        with st.form("instructor_login"):
            pw=st.text_input("Instructor password",type="password")
            entered=st.form_submit_button("Sign in",use_container_width=True)
        if entered:
            if hmac.compare_digest(pw.encode(),password.encode()):
                st.session_state.clear();st.session_state.role="instructor";st.rerun()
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
def integrity_report(report,doc=None,instructor=False):
    a,b,c=st.columns(3)
    a.metric("Readable native words",report["native_words"])
    b.metric("Peak external-image coverage",f"{max((p['coverage_pct'] for p in report['pages']),default=0):.1f}%")
    c.metric("OCR words in images",report["ocr_words"] if report["ocr_words"] is not None else "Off")
    if report["hard"]:
        st.error("Submission blocked — fix these requirements:")
        for x in report["hard"]:st.write("• "+x)
    if report["flags"]:
        st.warning("Content flagged for inspection. Flags do not establish AI use.")
        for x in report["flags"]:st.write("• "+x)
    review=report.get("review")
    if review:
        st.info(f"Review: {review['status'].title()}"+(" — "+review["note"] if review["note"] else ""))
    if report["passed"]:st.success("All configured submission checks are satisfied.")
    elif report.get("needs_review") and not report["hard"]:st.info("Instructor approval is required for the exact saved content and current rules.")
    st.dataframe([{"Page":p["page"],"Readable words":p["native_words"],"External images":p["external_images"],"Image coverage (%)":p["coverage_pct"],"OCR words":p["ocr_words"],"Estimated native word share (%)":p["native_share_pct"]} for p in report["pages"]],hide_index=True,use_container_width=True)
    if report["images"]:
        with st.expander("Image screening details",expanded=instructor):
            for im in report["images"]:
                cols=st.columns([1,3])
                if instructor and doc:
                    e=next((e for pg in doc["pages"] for e in pg["items"] if e["id"]==im["id"]),None)
                    if e:cols[0].image(base64.b64decode(e["src"].split(",",1)[1]),use_container_width=True)
                with cols[1] if instructor and doc else st.container():
                    st.write(f"**Page {im['page']}, image {im['image']}** — {im['coverage']}% coverage")
                    st.write("Caption:",im["caption"] or "Missing")
                    st.write("Source:",im["source_kind"],im["source"])
                    if "ocr" in im:st.caption(f"OCR: {im['ocr']['status']}; {im['ocr']['words']} words")
                    for flag in im["flags"]:st.warning(flag)
    st.caption("Word counts and coverage are estimates; OCR may miss text or flag legitimate figures. Neither proves who wrote the content.")

def rule_fields(default):
    a,b,c=st.columns(3)
    out={}
    out["max_image_pct"]=a.slider("Max individual image coverage (%)",5,90,default["max_image_pct"])
    out["max_total_image_pct"]=b.slider("Max combined image coverage (%)",5,95,default["max_total_image_pct"])
    out["max_images"]=c.number_input("Max external images per project",1,40,default["max_images"])
    out["min_slide_words"]=a.number_input("Minimum readable words per slide",0,150,default["min_slide_words"])
    out["min_poster_words"]=b.number_input("Minimum readable words per poster",0,500,default["min_poster_words"])
    out["min_native_share"]=c.slider("Flag native word share below (%)",0,100,default["min_native_share"])
    out["ocr_enabled"]=a.checkbox("Enable OCR text screening",value=default["ocr_enabled"])
    out["require_review"]=b.checkbox("Require instructor approval of flags",value=default["require_review"])
    out["require_caption"]=c.checkbox("Require figure captions",value=default["require_caption"])
    out["require_source"]=a.checkbox("Require source details",value=default["require_source"])
    out["ocr_word_limit"]=b.number_input("Flag image when OCR words reach",5,300,default["ocr_word_limit"])
    out["ocr_page_word_limit"]=c.number_input("Flag page when image OCR words reach",5,1000,default["ocr_page_word_limit"])
    return policy(out)

def show_submission(rec,instructor=False):
    st.success("Certified submission • "+rec["submitted"])
    st.write(f"**{rec['title']}** · {rec['name']}")
    if rec.get("integrity"):
        with st.expander("Saved integrity report"):
            integrity_report(rec["integrity"],rec["doc"],instructor)
    else:st.info("This legacy submission predates the integrity checks.")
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
    header("Instructor dashboard","Manage class enrollment and review projects.")
    p=db.projects(); students=db.students()
    a,b,c,d=st.columns(4)
    a.metric("Students",len({s["account_id"] for s in students}));b.metric("Projects",len(p));c.metric("Drafts",sum(x["status"]=="draft" for x in p));d.metric("Certified",sum(x["status"]=="submitted" for x in p))
    tabs=st.tabs(["Projects","Class enrollment","Assignment rules","Review queue"])
    with tabs[2]:
        st.subheader("Integrity policies")
        st.caption("Rules apply to all drafts linked to the assignment. Changing a rule invalidates previous approvals; certified records are unchanged.")
        assignments=db.assignments()
        sel=st.selectbox("Assignment",["__new__"]+[r["id"] for r in assignments],format_func=lambda k:"Create a new assignment" if k=="__new__" else next(a["title"]+" · "+(a["course"] or "All courses") for a in assignments if a["id"]==k),index=1)
        selected=next((r for r in assignments if r["id"]==sel),None)
        with st.form("policy_"+sel):
            if selected is None:
                title=st.text_input("Assignment title",max_chars=120)
                course=st.selectbox("Course / section",[""]+[r["course"] for r in db.invites()],format_func=lambda c:c or "All courses")
            rules=rule_fields(selected["rules"] if selected else policy())
            apply=st.form_submit_button("Save integrity rules",type="primary")
        if apply:
            if selected:db.update_assignment(sel,rules)
            elif title.strip():db.create_assignment(title,course,rules)
            else:st.error("Enter an assignment title.");st.stop()
            st.success("Rules saved.");st.rerun()
        st.caption("Copy/cut/paste remains disabled in the editor. If OCR is enabled but unavailable, review is required even when the flag-approval option is off.")
    with tabs[3]:
        st.subheader("Flagged submission review")
        requests=db.review_queue()
        st.metric("Pending requests",sum(r["status"]=="pending" for r in requests))
        if not requests:st.info("Requests appear when a student submits flagged content for review.")
        else:
            st.dataframe([{"Student":r["name"],"Project":r["title"],"Course":r["course"],"Review":r["status"],"Requested (UTC)":r["requested"],"Note":r["note"]} for r in requests],hide_index=True,use_container_width=True)
            rid=st.selectbox("Open review request",[r["id"] for r in requests],format_func=lambda k:next(f"{r['name']} — {r['title']} — {r['status']} ({r['requested']})" for r in requests if r["id"]==k))
            r=next(r for r in requests if r["id"]==rid);pr=db.project(r["project_id"])
            with st.spinner("Checking current content…"):report=db.check_integrity(pr["id"])
            stale=report["doc_sha"]!=r["doc_sha"] or report["policy_sha"]!=r["policy_sha"]
            if stale:st.warning("This request is stale. The student must request review of the current content and rules.")
            elif r["status"]=="pending" and pr["status"]=="draft":
                integrity_report(report,pr["doc"],True)
                pdf_preview(render_pdf(pr["doc"],pr["title"],pr["name"]),"review_queue_"+rid)
                with st.form("decision_"+rid):
                    note=st.text_area("Review note (required)",max_chars=1000)
                    a,b=st.columns(2);approve=a.form_submit_button("Approve flagged content",type="primary",disabled=bool(report["hard"]));reject=b.form_submit_button("Request revision")
                if approve or reject:
                    try:db.decide_review(rid,"approved" if approve else "rejected",note);st.rerun()
                    except ValueError as ex:st.error(str(ex))
            else:st.info("Decision: "+r["status"]+" — "+r["note"])
    with tabs[1]:
        st.subheader("Class enrollment codes")
        st.write("Generate one code per course or section and share it with the whole class. Students use it to register or join the course, then sign in with their own password.")
        with st.form("add_course",clear_on_submit=True):
            course_name=st.text_input("Course / section",max_chars=120,placeholder="CHEM 121 – Fall 2027")
            create=st.form_submit_button("Generate class enrollment code",type="primary")
        if create:
            try:
                code=db.create_invite(course_name)
                st.session_state.issued_invite={"course":course_name.strip(),"code":code};st.rerun()
            except ValueError as ex:st.error(str(ex))
        if st.session_state.get("issued_invite"):
            issued=st.session_state.issued_invite
            st.success("Share this enrollment code with "+issued["course"]+". Copy it now; only the hash is stored.")
            st.code(issued["code"],language=None)
            if st.button("Hide class code"):st.session_state.pop("issued_invite",None);st.rerun()
        invites=db.invites()
        if invites:
            st.dataframe([{"Course":r["course"],"Enrollment": "Open" if r["active"] else "Closed","Registered students":r["enrolled"],"Updated (UTC)":r["updated"]} for r in invites],hide_index=True,use_container_width=True)
            selected_course=st.selectbox("Manage course enrollment",options=[r["course"] for r in invites])
            selected_invite=next(r for r in invites if r["course"]==selected_course)
            c1,c2=st.columns(2)
            if c1.button("Close enrollment" if selected_invite["active"] else "Reopen enrollment"):
                db.set_invite_active(selected_course,not selected_invite["active"]);st.session_state.pop("issued_invite",None);st.rerun()
            if c2.button("Generate replacement class code"):
                st.session_state.issued_invite={"course":selected_course,"code":db.rotate_invite(selected_course)};st.rerun()
            st.caption("Closing or rotating a code blocks future use of that code (rotation preserves the current open/closed setting). Existing registered students can still sign in.")
        st.divider()
        st.subheader("Registered students")
        if students:
            roster_courses=["All registered courses"]+sorted({s["course"] for s in students})
            roster_filter=st.selectbox("Filter roster by course",roster_courses)
            roster=[s for s in students if roster_filter=="All registered courses" or s["course"]==roster_filter]
            st.dataframe([{"Name":s["name"],"Email":s["email"],"Course":s["course"],"Access":"Active" if s["active"] else "Disabled","Registered (UTC)":s["created"]} for s in roster],use_container_width=True,hide_index=True)
            with st.expander("Manage individual enrollment / password recovery"):
                selected_sid=st.selectbox("Student enrollment",options=[s["id"] for s in roster],format_func=lambda k:next(s["name"]+" · "+s["email"]+" · "+s["course"] for s in roster if s["id"]==k))
                selected_student=next(s for s in roster if s["id"]==selected_sid)
                if st.button("Disable enrollment" if selected_student["active"] else "Enable enrollment"):
                    db.set_student_active(selected_sid,not selected_student["active"]);st.rerun()
                if st.button("Issue one-time password reset code"):
                    st.session_state.issued_reset={"email":selected_student["email"],"code":db.issue_password_reset(selected_student["account_id"])};st.rerun()
                st.caption("Only issue a reset after confirming the student's identity. The code is valid for 24 hours and works once.")
                if st.session_state.get("issued_reset"):
                    reset=st.session_state.issued_reset
                    st.warning("Privately share this reset code with "+reset["email"]+".")
                    st.code(reset["code"],language=None)
                    if st.button("Hide reset code"):st.session_state.pop("issued_reset",None);st.rerun()
        else:st.info("Students appear here automatically after self-registration.")
    with tabs[0]:
        if not p: st.info("Student projects will appear here."); return
        courses=["All courses"]+sorted(set(x["course"] for x in p if x["course"]))
        f1,f2,f3=st.columns(3)
        course=f1.selectbox("Course",courses)
        status=f2.selectbox("Status",["All","Draft","Submitted"])
        options=["All assignments"]+sorted(set(x["assignment_title"] for x in p))
        assignment_filter=f3.selectbox("Assignment filter",options)
        visible=[x for x in p if (course=="All courses" or x["course"]==course) and (status=="All" or x["status"]==status.lower()) and (assignment_filter=="All assignments" or x["assignment_title"]==assignment_filter)]
        if not visible: st.info("No matching projects."); return
        st.dataframe([{"Student":x["name"],"Title":x["title"],"Course":x["course"],"Assignment":x["assignment_title"],"Status":x["status"],"Last saved (UTC)":x["updated"]} for x in visible],hide_index=True,use_container_width=True)
        pid=st.selectbox("Review project",[x["id"] for x in visible],format_func=lambda k:next(f"{x['name']} — {x['title']} ({x['status']})" for x in visible if x["id"]==k))
        pr=db.project(pid); activity=db.events(pid); n=stats(pr["doc"]);st.caption("Assignment: "+db.project_assignment(pid)["title"])
        blocked=sum(json.loads(e["detail"]).get("blocked_clipboard",0) for e in activity if e["kind"]=="saved")
        m1,m2,m3,m4=st.columns(4);m1.metric("Pages",n["slides"]);m2.metric("Elements",n["elements"]);m3.metric("Save events",sum(e["kind"]=="saved" for e in activity));m4.metric("Blocked clipboard",blocked)
        st.caption("Client-reported clipboard attempts and server save events are indicators only, not proof of original authorship. No keystrokes are recorded.")
        with st.expander("Activity record"):
            st.dataframe([{"Timestamp (UTC)":e["ts"],"Action":e["kind"],"Detail":e["detail"]} for e in activity],hide_index=True,use_container_width=True)
        if pr["status"]=="submitted":
            rec=db.submission(pid=pid,include_pdf=True);show_submission(rec,True)
        else:
            if st.button("Run integrity check",key="check_"+pid):
                with st.spinner("Screening external images…"):st.session_state["integrity_cache_"+pid]=db.check_integrity(pid)
            if "integrity_cache_"+pid in st.session_state:
                report=st.session_state["integrity_cache_"+pid]
                if report["doc_sha"]==digest(canonical(pr["doc"]).encode()) and report["policy_sha"]==policy_sha(db.project_assignment(pid)["rules"]):
                    integrity_report(report,pr["doc"],True)
            pdf=render_pdf(pr["doc"],pr["title"],pr["name"])
            st.download_button("Download draft PDF",pdf,file_name=clean_filename(pr["title"])+"_draft.pdf",mime="application/pdf")
            pdf_preview(pdf,"instructor_draft_"+pid)

if st.session_state.role=="instructor":
    instructor();st.stop()
account=db.account_session(st.session_state.get("aid"),st.session_state.get("auth_version"))
if not account:logout()
aid=account["id"]
enrollments=db.account_students(aid)
active_enrollments=[r for r in enrollments if r["active"]]
sid=st.session_state.get("sid")
student=next((r for r in active_enrollments if r["id"]==sid),None)
route=st.session_state.get("route","home")
if route!="home" and not student:reroute("home")

if route=="home":
    header(f"Welcome, {account['name']}",account["email"])
    with st.expander("Join another course",expanded=not active_enrollments):
        with st.form("join_course",clear_on_submit=True):
            join_code=st.text_input("New class enrollment code",type="password",max_chars=100)
            join=st.form_submit_button("Join course",type="primary")
        if join:
            try:
                st.session_state.sid=db.join_course(aid,account["auth_version"],join_code)
                st.session_state.pop("student_course",None)
                st.session_state.pop("project_id",None)
                st.session_state.pop("editor_page",None)
                st.rerun()
            except ValueError as ex:st.error(str(ex))
    if not active_enrollments:
        st.info("No active course enrollments. Use a new class enrollment code, or contact your instructor.")
        st.stop()
    course_options=[r["id"] for r in active_enrollments]
    if st.session_state.get("student_course") not in course_options:
        st.session_state.pop("student_course",None)
    selected_sid=st.selectbox("Course workspace",course_options,index=course_options.index(sid) if sid in course_options else 0,format_func=lambda k:next(r["course"] for r in active_enrollments if r["id"]==k),key="student_course")
    if selected_sid!=sid:
        st.session_state.sid=selected_sid
        st.session_state.pop("project_id",None)
        st.session_state.pop("editor_page",None)
    sid=selected_sid
    student=next(r for r in active_enrollments if r["id"]==sid)
    st.subheader("Create a project")
    assignments=db.assignments(student["course"])
    with st.form("create"):
        assignment=st.selectbox("Assignment",[a["id"] for a in assignments],format_func=lambda sel:next(a["title"] for a in assignments if a["id"]==sel))
        title=st.text_input("Project title",max_chars=150)
        a,b=st.columns(2)
        preset=a.selectbox("Document format",list(PRESETS))
        template=b.selectbox("Layout",["Blank","Research layout"])
        make=st.form_submit_button("Create project",type="primary")
    if make:
        if not title.strip(): st.error("Enter a title.")
        else: reroute("edit",db.new_project(sid,title,new_document(preset,title,template),assignment))
    st.subheader("Your projects")
    projects=db.projects(sid)
    if not projects: st.info("Create your first slide deck or research poster.")
    for pr in projects:
        with st.container(border=True):
            a,b=st.columns([5,1])
            with a:
                st.text(pr["title"])
                st.caption(f"{pr['assignment_title']} · {pr['status'].title()} · Version {pr['version']} · Updated {pr['updated'][:10]}")
            with b:
                if st.button("Open" if pr["status"]=="draft" else "View PDF",key=pr["id"],use_container_width=True): reroute("edit" if pr["status"]=="draft" else "submitted",pr["id"])
    st.stop()

pid=st.session_state.get("project_id")
pr=db.project(pid,sid) if pid else None
if not pr: reroute("home")
if pr["status"]=="submitted": route="submitted"
if route=="edit":
    st.markdown("""<style>
    .block-container{max-width:none;padding-top:.85rem;padding-bottom:.8rem;padding-left:1.5rem;padding-right:1.5rem}
    [data-testid="stHeader"]{display:none}
    </style>""",unsafe_allow_html=True)

else:
    header(pr["title"],student["name"]+(" · "+student["course"] if student["course"] else ""))
    if st.button("← My projects"): reroute("home")
if route=="submitted":
    rec=db.submission(pid=pid,include_pdf=True)
    if rec:show_submission(rec)
    else:st.error("The certified record could not be retrieved.")
elif route=="review":
    st.subheader("Review your saved submission")
    st.warning("Submission locks this project and generates a certified PDF with a QR code on every page. Verification displays your name, course, title and timestamp.")
    with st.spinner("Running integrity checks on your saved document…"):report=db.check_integrity(pid,sid)
    st.subheader("Integrity check")
    st.caption("Assignment: "+report["assignment"])
    integrity_report(report)
    if report["needs_review"] and not report["hard"] and not report["approved"] and not report.get("review"):
        if st.button("Request instructor review",type="primary"):
            try:db.request_review(pid,sid,pr["version"]);st.rerun()
            except ValueError as ex:st.error(str(ex))
    if report.get("review") and report["review"]["status"]=="pending":st.info("Your instructor can review this version. Return here after approval.")
    if report.get("review") and report["review"]["status"]=="rejected":st.warning("Revise your document before requesting another review.")
    pdf=render_pdf(pr["doc"],pr["title"],pr["name"])
    st.caption("Preview only. Students can download a PDF only after the server certifies the submission.")
    pdf_preview(pdf,"review_"+pid)
    agreed=st.checkbox("I reviewed the PDF and confirm this is the version I want to submit.")
    a,b=st.columns(2)
    if a.button("Return to editor",use_container_width=True):reroute("edit",pid)
    if b.button("Certify and lock submission",type="primary",disabled=not agreed or not report["passed"],use_container_width=True):
        try: db.submit(pid,sid,pr["version"],base_url,render_pdf);reroute("submitted",pid)
        except ValueError as e:st.error(str(e))
        except Exception:st.error("Could not finalize the submission. Try again or contact your instructor.")
elif route=="builder":
    st.subheader("Scientific figure builder")
    st.caption("Create a chart or table from data, or draw chemistry from a SMILES representation. No imported picture is used for these figures.")
    if st.button("Return to editor"):reroute("edit",pid)
    doc=copy.deepcopy(pr["doc"]);page=next((p for p in doc["pages"] if p["id"]==st.session_state.get("builder_page")),doc["pages"][0])
    existing=next((e for e in page["items"] if e["id"]==st.session_state.get("builder_selected") and e["type"] in FIGURE_TYPES),None)
    types=["table","chart","molecule"]
    typ=st.selectbox("Figure type",types,index=types.index(existing["type"]) if existing else 0,format_func=lambda k:{"table":"Table","chart":"Data plot","molecule":"Chemical structure / reaction"}[k])
    old=existing if existing and existing["type"]==typ else {}
    spec={"type":typ}
    if typ in ("table","chart"):
        default_rows=old.get("rows") if typ=="table" else [[old.get("xlabel","Wavelength (nm)"),old.get("ylabel","Absorbance")]]+old.get("pairs",[]) if old else None
        if not default_rows:default_rows=[["Wavelength (nm)","Absorbance"],[400,.15],[450,.42],[500,.80],[550,.36],[600,.12]]
        buff=io.StringIO();csv.writer(buff).writerows(default_rows)
        f=st.file_uploader("Import CSV or Excel (first worksheet)",type=["csv","xlsx"],key="builder_file_"+typ)
        manual=st.text_area("Or enter comma-separated data with a header row",value=buff.getvalue().strip(),height=180,key="manual_"+typ+"_"+(existing["id"] if existing else "new"))
        try:rows=read_data(f.getvalue(),f.name) if f else read_data(manual.encode(),"manual.csv")
        except Exception as ex:st.error("Unable to read data: "+str(ex)[:150]);st.stop()
        st.dataframe(rows[:13],hide_index=True,use_container_width=True)
        if typ=="table":
            if len(rows)>13 or len(rows[0])>8:st.warning("Table supports the first 12 data rows and 8 columns. Reduce the input to include all intended values.")
            spec["rows"]=[r[:8] for r in rows[:13]]
        else:
            options=list(range(len(rows[0])))
            if len(options)<2:st.error("A chart needs at least two columns.");st.stop()
            a,b=st.columns(2)
            xidx=a.selectbox("X column",options,format_func=lambda v:rows[0][v])
            yidx=b.selectbox("Y column",options,index=1,format_func=lambda v:rows[0][v])
            kinds=["scatter","line","bar"]
            spec["kind"]=st.selectbox("Chart style",kinds,index=kinds.index(old.get("kind","scatter")))
            spec["xlabel"]=a.text_input("X-axis label",value=rows[0][xidx],max_chars=80)
            spec["ylabel"]=b.text_input("Y-axis label",value=rows[0][yidx],max_chars=80)
            spec["title"]=st.text_input("Chart title",value=old.get("title",""),max_chars=120)
            spec["pairs"]=[[r[xidx],r[yidx]] for r in rows[1:] if r[xidx]!="" and r[yidx]!=""]
    else:
        st.caption("Use a molecular SMILES, e.g. CCO, or an atom-consistent reaction SMILES such as CC=O>>CCO.")
        spec["smiles"]=st.text_input("SMILES / reaction SMILES",value=old.get("smiles","CCO"),max_chars=350)
    spec["caption"]=st.text_input("Figure caption",value=old.get("caption",""),max_chars=220)
    spec["source"]=st.text_input("Data or structure source",value=old.get("source",""),max_chars=240)
    try:
        spec.update(sanitize(spec));st.image(figure_png(spec),width=520)
    except Exception as ex:st.warning("Figure cannot be rendered yet: "+str(ex)[:140]);st.stop()
    if st.button("Update figure" if existing else "Add figure to page",type="primary"):
        w,h,_,_,_=PRESETS[doc["preset"]]
        if existing:
            spec.update({k:existing[k] for k in ("id","x","y","w","h")});page["items"][page["items"].index(existing)]=spec
        else:
            ew,eh=min(w*.55,520),min(h*.52,325)
            usable=h-footer_h(h)
            xs=list(range(15,max(16,int(w-ew)-14),24))+[max(0,w-ew-15)]
            ys=list(range(15,max(16,int(usable-eh)-14),24))+[max(0,usable-eh-15)]
            # Prefer empty space so adding a figure does not obscure existing narrative text.
            def cost(pos):
                x,y=pos;r=(x,y,x+ew,y+eh)
                return (sum(area(intersection(r,rect(e))) for e in page["items"] if e["type"]!="shape"),y,x)
            x,y=min(((x,y) for y in ys for x in xs),key=cost)
            spec.update(id=uid(),x=x,y=y,w=ew,h=eh);page["items"].append(spec)
        try:db.save(pid,sid,pr["version"],doc);reroute("edit",pid)
        except ValueError as ex:st.error(str(ex))
else:
    w,h,iw,ih,kind=PRESETS[pr["doc"]["preset"]]
    ack=st.session_state.get("ack",{})
    value=editor(project_id=pid,project_title=pr["title"],author=student["name"],initial_page=st.session_state.get("editor_page"),doc=editor_doc(pr["doc"]),version=pr["version"],dims={"w":w,"h":h,"iw":iw,"ih":ih,"kind":kind},ack_nonce=ack.get("nonce"),error=ack.get("error"),key="editor_"+pid+"_"+st.session_state.get("editor_instance","initial"),default=None)
    if isinstance(value,dict) and value.get("project_id")==pid and isinstance(value.get("nonce"),str) and value["nonce"]!=ack.get("nonce"):
        nonce=value["nonce"]
        try:
            db.save(pid,sid,int(value["base_version"]),value["doc"],value.get("blocked",0))
            st.session_state.ack={"nonce":nonce}
            st.session_state.editor_page=value.get("page_id")
            if value.get("action")=="home":reroute("home")
            if value.get("action")=="logout":logout()
            if value.get("action")=="review":
                st.session_state.route="review";st.rerun()
            if value.get("action")=="builder":
                st.session_state.builder_page=value.get("page_id")
                st.session_state.builder_selected=value.get("selected_id")
                st.session_state.route="builder";st.rerun()
            st.rerun()
        except ValueError as e:
            st.session_state.ack={"nonce":nonce,"error":str(e)[:180]};st.rerun()
        except Exception:
            st.session_state.ack={"nonce":nonce,"error":"Save failed. Check your connection or reduce the project size."};st.rerun()
    st.caption("Clipboard restrictions apply within the authoring canvas. External images require source details and captions under default integrity rules. Use Insert → Data / molecule for scientific figures; Review & submit runs server-side integrity checks.")
