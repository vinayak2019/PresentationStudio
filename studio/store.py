"""Persistence for Neon PostgreSQL or explicit SQLite demo. No implicit fallback."""
import contextlib, datetime as dt, json, secrets, sqlite3, hmac, hashlib, re, time
from .model import uid, canonical, digest, validate, stats
from .integrity import policy,policy_sha,evaluate

def now(): return dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")
def code_hash(code): return digest(code.strip().encode())
PASSWORD_ITERATIONS=600_000
DUMMY_PASSWORD_HASH="pbkdf2-sha256$600000$"+"00"*16+"$"+"00"*32
def normalize_email(email):
    value=email.strip().lower() if isinstance(email,str) else ""
    if len(value)>254 or not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+",value):
        raise ValueError("Enter a valid email address.")
    return value
def password_hash(password):
    if not isinstance(password,str) or not 12<=len(password)<=128:
        raise ValueError("Choose a password of 12–128 characters.")
    salt=secrets.token_bytes(16)
    raw=hashlib.pbkdf2_hmac("sha256",password.encode(),salt,PASSWORD_ITERATIONS)
    return f"pbkdf2-sha256${PASSWORD_ITERATIONS}${salt.hex()}${raw.hex()}"
def password_matches(password,stored):
    try:
        alg,iterations,salt,expected=stored.split("$")
        if alg!="pbkdf2-sha256" or not 100_000<=int(iterations)<=2_000_000:return False
        actual=hashlib.pbkdf2_hmac("sha256",password.encode(),bytes.fromhex(salt),int(iterations))
        return hmac.compare_digest(actual,bytes.fromhex(expected))
    except (TypeError,ValueError,AttributeError):return False


class Store:
    def __init__(self,url="",demo_path=None):
        self.url=url; self.demo_path=demo_path
        if not url and not demo_path: raise ValueError("Database configuration required")
    @contextlib.contextmanager
    def conn(self):
        if self.demo_path:
            c=sqlite3.connect(self.demo_path,timeout=15); c.row_factory=sqlite3.Row
            c.execute("PRAGMA foreign_keys=ON")
        else:
            import psycopg
            from psycopg.rows import dict_row
            c=psycopg.connect(self.url,row_factory=dict_row,connect_timeout=10)
        try:
            with c: yield c
        finally:
            c.close()
    def sql(self,c,q,args=()):
        return c.execute(q if self.demo_path else q.replace("?", "%s"),args)
    def init(self):
        blob="BLOB" if self.demo_path else "BYTEA"
        with self.conn() as c:
            for q in [
                "CREATE TABLE IF NOT EXISTS ps_students (id TEXT PRIMARY KEY, name TEXT NOT NULL, course TEXT NOT NULL, code_hash TEXT UNIQUE NOT NULL, active INTEGER NOT NULL DEFAULT 1, created TEXT NOT NULL)",
                "CREATE TABLE IF NOT EXISTS ps_accounts (id TEXT PRIMARY KEY, email TEXT UNIQUE NOT NULL, name TEXT NOT NULL, password_hash TEXT NOT NULL, auth_version INTEGER NOT NULL DEFAULT 0, failures INTEGER NOT NULL DEFAULT 0, locked_until BIGINT NOT NULL DEFAULT 0, reset_hash TEXT, reset_until BIGINT NOT NULL DEFAULT 0, created TEXT NOT NULL)",
                "CREATE TABLE IF NOT EXISTS ps_course_invites (course TEXT PRIMARY KEY, code_hash TEXT UNIQUE NOT NULL, active INTEGER NOT NULL DEFAULT 1, created TEXT NOT NULL, updated TEXT NOT NULL)",
                "CREATE TABLE IF NOT EXISTS ps_enrollments (account_id TEXT NOT NULL REFERENCES ps_accounts(id), course TEXT NOT NULL REFERENCES ps_course_invites(course), student_id TEXT UNIQUE NOT NULL REFERENCES ps_students(id), PRIMARY KEY(account_id,course))",
                "CREATE TABLE IF NOT EXISTS ps_projects (id TEXT PRIMARY KEY, student_id TEXT NOT NULL REFERENCES ps_students(id), title TEXT NOT NULL, doc TEXT NOT NULL, version INTEGER NOT NULL, status TEXT NOT NULL, created TEXT NOT NULL, updated TEXT NOT NULL)",
                "CREATE TABLE IF NOT EXISTS ps_events (id TEXT PRIMARY KEY, project_id TEXT NOT NULL REFERENCES ps_projects(id), ts TEXT NOT NULL, kind TEXT NOT NULL, detail TEXT NOT NULL)",
                f"CREATE TABLE IF NOT EXISTS ps_submissions (token TEXT PRIMARY KEY, project_id TEXT UNIQUE NOT NULL REFERENCES ps_projects(id), name TEXT NOT NULL, course TEXT NOT NULL, title TEXT NOT NULL, doc TEXT NOT NULL, version INTEGER NOT NULL, submitted TEXT NOT NULL, pdf {blob} NOT NULL, pdf_sha TEXT NOT NULL, doc_sha TEXT NOT NULL)",
                "CREATE TABLE IF NOT EXISTS ps_assignments (id TEXT PRIMARY KEY, title TEXT NOT NULL, course TEXT NOT NULL, rules TEXT NOT NULL, created TEXT NOT NULL, updated TEXT NOT NULL)",
                "CREATE TABLE IF NOT EXISTS ps_project_assignments (project_id TEXT PRIMARY KEY REFERENCES ps_projects(id), assignment_id TEXT NOT NULL REFERENCES ps_assignments(id))",
                "CREATE TABLE IF NOT EXISTS ps_integrity_reviews (id TEXT PRIMARY KEY, project_id TEXT NOT NULL REFERENCES ps_projects(id), doc_sha TEXT NOT NULL, policy_sha TEXT NOT NULL, status TEXT NOT NULL, requested TEXT NOT NULL, decided TEXT, note TEXT NOT NULL, UNIQUE(project_id,doc_sha,policy_sha))",
                "CREATE TABLE IF NOT EXISTS ps_integrity_records (token TEXT PRIMARY KEY REFERENCES ps_submissions(token), report TEXT NOT NULL, assignment_title TEXT NOT NULL)",
                "CREATE INDEX IF NOT EXISTS ps_integrity_pending ON ps_integrity_reviews(status,requested)",
                "CREATE INDEX IF NOT EXISTS ps_projects_owner ON ps_projects(student_id)",
                "CREATE INDEX IF NOT EXISTS ps_events_project ON ps_events(project_id)"
            ]: self.sql(c,q)
            self.sql(c,"INSERT INTO ps_assignments VALUES (?,?,?,?,?,?) ON CONFLICT(id) DO NOTHING",("default","General project","",canonical(policy()),now(),now()))
    def assignments(self,course=None):
        with self.conn() as c:
            q="SELECT * FROM ps_assignments"
            rows=[dict(r) for r in self.sql(c,q+(" WHERE id='default' OR course='' OR course=?" if course is not None else "")+" ORDER BY title", (course,) if course is not None else ()).fetchall()]
        for r in rows:r["rules"]=policy(json.loads(r["rules"]))
        if course is not None:
            # If instructor-created assignments apply, do not allow selecting the general fallback.
            specific=[r for r in rows if r["id"]!="default"]
            if specific:return specific
        return rows
    def create_assignment(self,title,course,rules):
        aid=uid()
        with self.conn() as c:self.sql(c,"INSERT INTO ps_assignments VALUES (?,?,?,?,?,?)",(aid,title.strip()[:120],course.strip()[:120],canonical(policy(rules)),now(),now()))
        return aid
    def update_assignment(self,aid,rules):
        with self.conn() as c:self.sql(c,"UPDATE ps_assignments SET rules=?,updated=? WHERE id=?",(canonical(policy(rules)),now(),aid))
    def assignment_for(self,c,pid,lock=False):
        q="SELECT a.* FROM ps_assignments a WHERE a.id=COALESCE((SELECT assignment_id FROM ps_project_assignments WHERE project_id=?),'default')"
        if lock and not self.demo_path:q+=" FOR UPDATE"
        row=dict(self.sql(c,q,(pid,)).fetchone());row["rules"]=policy(json.loads(row["rules"]));return row
    def project_assignment(self,pid):
        with self.conn() as c:return self.assignment_for(c,pid)
    # New authentication: one account per email, one enrollment per account/course.
    def _write_lock(self,c):
        if self.demo_path:self.sql(c,"BEGIN IMMEDIATE")
        return "" if self.demo_path else " FOR UPDATE"
    def _enrollment_invite(self,c,code,lock=""):
        if not isinstance(code,str) or not 5<=len(code.strip())<=100:
            raise ValueError("Invalid or closed enrollment code.")
        row=self.sql(c,"SELECT course,active FROM ps_course_invites WHERE code_hash=?"+lock,(code_hash(code),)).fetchone()
        if not row or not row["active"]:raise ValueError("Invalid or closed enrollment code.")
        return row["course"]
    def create_invite(self,course):
        course=course.strip()
        if not course or len(course)>120:raise ValueError("Enter a course or section name (up to 120 characters).")
        code="JOIN-"+secrets.token_urlsafe(18)
        with self.conn() as c:
            result=self.sql(c,"INSERT INTO ps_course_invites (course,code_hash,active,created,updated) VALUES (?,?,?,?,?) ON CONFLICT(course) DO NOTHING",(course,code_hash(code),1,now(),now()))
            if result.rowcount!=1:raise ValueError("An enrollment code already exists for this course. Use its management controls.")
        return code
    def invites(self):
        with self.conn() as c:
            return [dict(r) for r in self.sql(c,"SELECT i.course,i.active,i.created,i.updated,(SELECT COUNT(*) FROM ps_students s JOIN ps_enrollments e ON e.student_id=s.id WHERE s.course=i.course) AS enrolled FROM ps_course_invites i ORDER BY i.course").fetchall()]
    def set_invite_active(self,course,active):
        with self.conn() as c:
            if self.sql(c,"UPDATE ps_course_invites SET active=?,updated=? WHERE course=?",(int(bool(active)),now(),course)).rowcount!=1:raise ValueError("Course not found.")
    def rotate_invite(self,course):
        code="JOIN-"+secrets.token_urlsafe(18)
        with self.conn() as c:
            if self.sql(c,"UPDATE ps_course_invites SET code_hash=?,updated=? WHERE course=?",(code_hash(code),now(),course)).rowcount!=1:raise ValueError("Course not found.")
        return code
    def _add_enrollment(self,c,aid,name,course):
        if self.sql(c,"SELECT student_id FROM ps_enrollments WHERE account_id=? AND course=?",(aid,course)).fetchone():
            raise ValueError("This account already has an enrollment in that course. Contact the instructor if access is disabled.")
        sid=uid()
        # The original ps_students table identifies a course-specific project owner.
        # Its obsolete non-null code_hash column receives an unusable random value.
        self.sql(c,"INSERT INTO ps_students (id,name,course,code_hash,created) VALUES (?,?,?,?,?)",(sid,name,course,digest(secrets.token_bytes(32)),now()))
        self.sql(c,"INSERT INTO ps_enrollments (account_id,course,student_id) VALUES (?,?,?)",(aid,course,sid))
        return sid
    def register(self,name,email,password,code):
        name=name.strip()
        if not name or len(name)>120:raise ValueError("Enter your name (up to 120 characters).")
        email=normalize_email(email);encoded=password_hash(password);aid=uid()
        with self.conn() as c:
            lock=self._write_lock(c)
            course=self._enrollment_invite(c,code,lock)
            result=self.sql(c,"INSERT INTO ps_accounts (id,email,name,password_hash,created) VALUES (?,?,?,?,?) ON CONFLICT(email) DO NOTHING",(aid,email,name,encoded,now()))
            if result.rowcount!=1:raise ValueError("An account with that email already exists. Sign in or reset your password.")
            sid=self._add_enrollment(c,aid,name,course)
        return {"id":aid,"name":name,"email":email,"auth_version":0,"sid":sid}
    def authenticate(self,email,password):
        try:email=normalize_email(email)
        except ValueError:return None
        if not isinstance(password,str) or not 1<=len(password)<=128:return None
        with self.conn() as c:
            lock=self._write_lock(c)
            row=self.sql(c,"SELECT * FROM ps_accounts WHERE email=?"+lock,(email,)).fetchone()
            t=int(time.time())
            if row is None:
                password_matches(password,DUMMY_PASSWORD_HASH)
                return None
            if row["locked_until"]>t:return None
            if not password_matches(password,row["password_hash"]):
                failures=(0 if row["locked_until"] else row["failures"])+1
                self.sql(c,"UPDATE ps_accounts SET failures=?,locked_until=? WHERE id=?",(failures,t+120 if failures>=8 else 0,row["id"]))
                return None
            self.sql(c,"UPDATE ps_accounts SET failures=0,locked_until=0 WHERE id=?",(row["id"],))
            return {k:row[k] for k in ("id","name","email","auth_version")}
    def account_session(self,aid,version):
        if not aid or version is None:return None
        with self.conn() as c:
            row=self.sql(c,"SELECT id,name,email,auth_version FROM ps_accounts WHERE id=? AND auth_version=?",(aid,version)).fetchone()
            return dict(row) if row else None
    def account_students(self,aid):
        with self.conn() as c:
            return [dict(r) for r in self.sql(c,"SELECT s.id,s.name,s.course,s.active,s.created FROM ps_students s JOIN ps_enrollments e ON e.student_id=s.id WHERE e.account_id=? ORDER BY s.course",(aid,)).fetchall()]
    def join_course(self,aid,version,code):
        with self.conn() as c:
            lock=self._write_lock(c)
            acct=self.sql(c,"SELECT id,name FROM ps_accounts WHERE id=? AND auth_version=?"+lock,(aid,version)).fetchone()
            if not acct:raise ValueError("Sign in again.")
            course=self._enrollment_invite(c,code,lock)
            return self._add_enrollment(c,aid,acct["name"],course)
    def issue_password_reset(self,aid):
        code="RESET-"+secrets.token_urlsafe(24)
        with self.conn() as c:
            if self.sql(c,"UPDATE ps_accounts SET reset_hash=?,reset_until=? WHERE id=?",(code_hash(code),int(time.time())+86400,aid)).rowcount!=1:raise ValueError("Account not found.")
        return code
    def reset_password(self,email,code,new_password):
        email=normalize_email(email)
        if not isinstance(code,str) or not 5<=len(code.strip())<=100:raise ValueError("Invalid or expired reset code.")
        encoded=password_hash(new_password)
        with self.conn() as c:
            lock=self._write_lock(c)
            row=self.sql(c,"SELECT id,reset_hash,reset_until FROM ps_accounts WHERE email=?"+lock,(email,)).fetchone()
            if not row or not row["reset_hash"] or row["reset_until"]<int(time.time()) or not hmac.compare_digest(row["reset_hash"],code_hash(code)):
                raise ValueError("Invalid or expired reset code.")
            self.sql(c,"UPDATE ps_accounts SET password_hash=?,reset_hash=NULL,reset_until=0,auth_version=auth_version+1,failures=0,locked_until=0 WHERE id=?",(encoded,row["id"]))
    def set_student_active(self,sid,active):
        with self.conn() as c:
            if self.sql(c,"UPDATE ps_students SET active=? WHERE id=? AND id IN (SELECT student_id FROM ps_enrollments)",(int(bool(active)),sid)).rowcount!=1:raise ValueError("Enrollment not found.")
    def student(self,sid):
        with self.conn() as c:
            r=self.sql(c,"SELECT s.id,s.name,s.course,s.active FROM ps_students s JOIN ps_enrollments e ON e.student_id=s.id WHERE s.id=?",(sid,)).fetchone()
            return dict(r) if r else None
    def students(self):
        with self.conn() as c:return [dict(r) for r in self.sql(c,"SELECT s.id,s.name,s.course,s.active,s.created,a.id AS account_id,a.email FROM ps_students s JOIN ps_enrollments e ON e.student_id=s.id JOIN ps_accounts a ON a.id=e.account_id ORDER BY s.course,s.name").fetchall()]
    def new_project(self,sid,title,doc,assignment_id="default"):
        pid=uid(); t=now(); doc=validate(doc)
        student=self.student(sid)
        if not student or not student["active"]:raise ValueError("Unknown student")
        if assignment_id not in {a["id"] for a in self.assignments(student["course"])}:raise ValueError("Assignment is not available to this student.")
        with self.conn() as c:
            self.sql(c,"INSERT INTO ps_projects VALUES (?,?,?,?,?,?,?,?)",(pid,sid,title.strip()[:150],canonical(doc),0,"draft",t,t))
            self.sql(c,"INSERT INTO ps_project_assignments VALUES (?,?)",(pid,assignment_id))
            self.event(c,pid,"created",dict(stats(doc),assignment=assignment_id))
        return pid
    def projects(self,sid=None):
        q="SELECT p.id,p.student_id,p.title,p.version,p.status,p.created,p.updated,s.name,s.course,a.title AS assignment_title,a.id AS assignment_id FROM ps_projects p JOIN ps_students s ON p.student_id=s.id JOIN ps_enrollments e ON e.student_id=s.id LEFT JOIN ps_project_assignments pa ON pa.project_id=p.id JOIN ps_assignments a ON a.id=COALESCE(pa.assignment_id,'default')"
        with self.conn() as c:
            return [dict(r) for r in self.sql(c,q+(" WHERE p.student_id=?" if sid else "")+" ORDER BY p.updated DESC",(sid,) if sid else ()).fetchall()]
    def project(self,pid,sid=None):
        with self.conn() as c:
            q="SELECT p.*,s.name,s.course FROM ps_projects p JOIN ps_students s ON p.student_id=s.id WHERE p.id=?"+(" AND p.student_id=?" if sid else "")
            r=self.sql(c,q,(pid,sid) if sid else (pid,)).fetchone()
            if not r: return None
            r=dict(r); r["doc"]=json.loads(r["doc"]); return r
    def event(self,c,pid,kind,detail):
        self.sql(c,"INSERT INTO ps_events VALUES (?,?,?,?,?)",(uid(),pid,now(),kind,json.dumps(detail,separators=(",",":"))))
    def save(self,pid,sid,version,doc,blocked=0):
        doc=validate(doc); dat=canonical(doc); blocked=max(0,min(1000,int(blocked)))
        with self.conn() as c:
            old=self.sql(c,"SELECT doc,version,status FROM ps_projects WHERE id=? AND student_id=?",(pid,sid)).fetchone()
            if not old or old["status"]!="draft": raise ValueError("Project is not an editable draft")
            if old["version"]!=version: raise ValueError("Draft changed in another session. Reopen the project.")
            if old["doc"]==dat and not blocked: return version
            res=self.sql(c,"UPDATE ps_projects SET doc=?,version=version+1,updated=? WHERE id=? AND student_id=? AND version=? AND status='draft'",(dat,now(),pid,sid,version))
            if res.rowcount!=1: raise ValueError("Draft changed in another session. Reopen it.")
            self.event(c,pid,"saved",dict(stats(doc),blocked_clipboard=blocked,changed=old["doc"]!=dat))
            return version+1
    def events(self,pid):
        with self.conn() as c:
            return [dict(r) for r in self.sql(c,"SELECT ts,kind,detail FROM ps_events WHERE project_id=? ORDER BY ts,id",(pid,)).fetchall()]
    def review_for(self,c,pid,doc_sha,ph):
        r=self.sql(c,"SELECT * FROM ps_integrity_reviews WHERE project_id=? AND doc_sha=? AND policy_sha=?",(pid,doc_sha,ph)).fetchone()
        return dict(r) if r else None
    def check_integrity(self,pid,sid=None,scan=None):
        pr=self.project(pid,sid)
        if not pr:raise ValueError("Project not found.")
        with self.conn() as c:
            a=self.assignment_for(c,pid)
            sha=digest(canonical(pr["doc"]).encode());ph=policy_sha(a["rules"])
            review=self.review_for(c,pid,sha,ph)
        report=evaluate(pr["doc"],a["rules"],approved=bool(review and review["status"]=="approved"),**({"scan":scan} if scan is not None else {}))
        report.update(assignment=a["title"],review=review,version=pr["version"])
        return report
    def request_review(self,pid,sid,version):
        report=self.check_integrity(pid,sid)
        if report["version"]!=version or report["hard"] or not report["needs_review"]:raise ValueError("Resolve blocking rules before requesting review; review is only needed for flagged content.")
        if report["approved"]:return
        with self.conn() as c:
            row=self.sql(c,"SELECT doc,version,status FROM ps_projects WHERE id=? AND student_id=?",(pid,sid)).fetchone()
            a=self.assignment_for(c,pid,True)
            if not row or row["status"]!="draft" or row["version"]!=version or digest(row["doc"].encode())!=report["doc_sha"] or policy_sha(a["rules"])!=report["policy_sha"]:raise ValueError("Project or integrity settings changed. Run the checks again.")
            self.sql(c,"INSERT INTO ps_integrity_reviews (id,project_id,doc_sha,policy_sha,status,requested,note) VALUES (?,?,?,?,?,?,?) ON CONFLICT(project_id,doc_sha,policy_sha) DO NOTHING",(uid(),pid,report["doc_sha"],report["policy_sha"],"pending",now(),""))
            self.event(c,pid,"integrity_review_requested",{"doc_sha":report["doc_sha"],"policy_sha":report["policy_sha"]})
    def review_queue(self):
        with self.conn() as c:
            return [dict(r) for r in self.sql(c,"SELECT r.*,p.title,p.status AS project_status,s.name,s.course FROM ps_integrity_reviews r JOIN ps_projects p ON r.project_id=p.id JOIN ps_students s ON p.student_id=s.id JOIN ps_enrollments e ON e.student_id=s.id ORDER BY r.requested DESC").fetchall()]
    def decide_review(self,rid,decision,note):
        if decision not in ("approved","rejected"):raise ValueError("Invalid review decision.")
        if not note.strip():raise ValueError("Enter a review note.")
        with self.conn() as c:
            r=self.sql(c,"SELECT r.*,p.doc,p.status AS project_status FROM ps_integrity_reviews r JOIN ps_projects p ON p.id=r.project_id WHERE r.id=?",(rid,)).fetchone()
            if not r or r["status"]!="pending" or r["project_status"]!="draft":raise ValueError("This request is no longer pending.")
            a=self.assignment_for(c,r["project_id"],True)
            if digest(r["doc"].encode())!=r["doc_sha"] or policy_sha(a["rules"])!=r["policy_sha"]:raise ValueError("The document or assignment settings changed. A new review is required.")
            result=self.sql(c,"UPDATE ps_integrity_reviews SET status=?,decided=?,note=? WHERE id=? AND status='pending'",(decision,now(),note.strip()[:1000],rid))
            if result.rowcount!=1:raise ValueError("This review has already been decided.")
            self.event(c,r["project_id"],"integrity_"+decision,{"review":rid,"note":note.strip()[:1000]})
    def submit(self,pid,sid,version,base_url,render):
        # Scan before the transaction, then re-check saved-content and policy hashes while locking.
        report=self.check_integrity(pid,sid)
        if report["version"]!=version:raise ValueError("Draft changed. Review the latest version.")
        if report["hard"]:raise ValueError("Integrity checks blocked submission: "+report["hard"][0])
        with self.conn() as c:
            if self.demo_path:self.sql(c,"BEGIN IMMEDIATE")
            locker="" if self.demo_path else " FOR UPDATE OF p"
            row=self.sql(c,"SELECT p.*,s.name,s.course FROM ps_projects p JOIN ps_students s ON p.student_id=s.id WHERE p.id=? AND p.student_id=?"+locker,(pid,sid)).fetchone()
            if not row or row["status"]!="draft" or row["version"]!=version: raise ValueError("Draft changed or has already been submitted.")
            a=self.assignment_for(c,pid,True)
            if digest(row["doc"].encode())!=report["doc_sha"] or policy_sha(a["rules"])!=report["policy_sha"]:raise ValueError("Document or assignment settings changed. Check again.")
            review=self.review_for(c,pid,report["doc_sha"],report["policy_sha"])
            report["review"]=review
            report["approved"]=bool(review and review["status"]=="approved")
            if report["needs_review"] and not report["approved"]:raise ValueError("Instructor approval of the exact saved document is required before certification.")
            report["passed"]=True;report["status"]="passed"
            token=secrets.token_urlsafe(24); submitted=now(); doc=json.loads(row["doc"])
            url=base_url.rstrip("/")+"/?verify="+token
            pdf=render(doc,row["title"],row["name"],submitted,url,token)
            res=self.sql(c,"UPDATE ps_projects SET status='submitted',updated=? WHERE id=? AND student_id=? AND version=? AND status='draft'",(submitted,pid,sid,version))
            if res.rowcount!=1: raise ValueError("Draft changed")
            self.sql(c,"INSERT INTO ps_submissions VALUES (?,?,?,?,?,?,?,?,?,?,?)",(token,pid,row["name"],row["course"],row["title"],row["doc"],version,submitted,pdf,digest(pdf),digest(row["doc"].encode())))
            self.sql(c,"INSERT INTO ps_integrity_records VALUES (?,?,?)",(token,canonical(report),a["title"]))
            self.event(c,pid,"submitted",{"version":version,"pdf_sha":digest(pdf),"integrity":"passed","policy_sha":report["policy_sha"]})
        return token
    def submission(self,token=None,pid=None,include_pdf=False):
        if not token and not pid: return None
        cols="token,project_id,name,course,title,version,submitted,pdf_sha,doc_sha"+(",pdf,doc" if include_pdf else "")
        with self.conn() as c:
            r=self.sql(c,f"SELECT {cols} FROM ps_submissions WHERE "+("token=?" if token else "project_id=?"),(token or pid,)).fetchone()
            if not r:return None
            r=dict(r)
            if include_pdf:r["pdf"]=bytes(r["pdf"]);r["doc"]=json.loads(r["doc"])
            integ=self.sql(c,"SELECT report,assignment_title FROM ps_integrity_records WHERE token=?",(r["token"],)).fetchone()
            if integ:
                full=json.loads(integ["report"])
                r["integrity"]=(full if include_pdf else {"status":full["status"],"approved":full["approved"],"ocr_enabled":full["policy"]["ocr_enabled"],"assignment":integ["assignment_title"],"policy_sha":full["policy_sha"]})
            else:r["integrity"]=None
            return r
