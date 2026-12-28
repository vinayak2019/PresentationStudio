"""Persistence for Neon PostgreSQL or explicit SQLite demo. No implicit fallback."""
import contextlib, datetime as dt, json, secrets, sqlite3, hmac
from .model import uid, canonical, digest, validate, stats
from .integrity import policy,policy_sha,evaluate

def now(): return dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")
def code_hash(code): return digest(code.strip().encode())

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
    def create_student(self,name,course):
        sid=uid(); code="PS-"+secrets.token_urlsafe(21)
        with self.conn() as c:
            self.sql(c,"INSERT INTO ps_students (id,name,course,code_hash,created) VALUES (?,?,?,?,?)",(sid,name.strip()[:120],course.strip()[:120],code_hash(code),now()))
        return code
    def reset_code(self,sid):
        code="PS-"+secrets.token_urlsafe(21)
        with self.conn() as c: self.sql(c,"UPDATE ps_students SET code_hash=? WHERE id=?",(code_hash(code),sid))
        return code
    def student_by_code(self,code):
        if not code or len(code)>150: return None
        with self.conn() as c:
            r=self.sql(c,"SELECT id,name,course,active FROM ps_students WHERE code_hash=? AND active=1",(code_hash(code),)).fetchone()
            return dict(r) if r else None
    def student(self,sid):
        with self.conn() as c:
            r=self.sql(c,"SELECT id,name,course,active FROM ps_students WHERE id=?",(sid,)).fetchone()
            return dict(r) if r else None
    def students(self):
        with self.conn() as c: return [dict(r) for r in self.sql(c,"SELECT id,name,course,active,created FROM ps_students ORDER BY name").fetchall()]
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
        q="SELECT p.id,p.student_id,p.title,p.version,p.status,p.created,p.updated,s.name,s.course,a.title AS assignment_title,a.id AS assignment_id FROM ps_projects p JOIN ps_students s ON p.student_id=s.id LEFT JOIN ps_project_assignments pa ON pa.project_id=p.id JOIN ps_assignments a ON a.id=COALESCE(pa.assignment_id,'default')"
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
            return [dict(r) for r in self.sql(c,"SELECT r.*,p.title,p.status AS project_status,s.name,s.course FROM ps_integrity_reviews r JOIN ps_projects p ON r.project_id=p.id JOIN ps_students s ON p.student_id=s.id ORDER BY r.requested DESC").fetchall()]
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
