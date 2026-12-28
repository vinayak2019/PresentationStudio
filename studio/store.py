"""Persistence for Neon PostgreSQL or explicit SQLite demo. No implicit fallback."""
import contextlib, datetime as dt, json, secrets, sqlite3, hmac
from .model import uid, canonical, digest, validate, stats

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
                "CREATE INDEX IF NOT EXISTS ps_projects_owner ON ps_projects(student_id)",
                "CREATE INDEX IF NOT EXISTS ps_events_project ON ps_events(project_id)"
            ]: self.sql(c,q)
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
    def new_project(self,sid,title,doc):
        pid=uid(); t=now(); doc=validate(doc)
        with self.conn() as c:
            self.sql(c,"INSERT INTO ps_projects VALUES (?,?,?,?,?,?,?,?)",(pid,sid,title.strip()[:150],canonical(doc),0,"draft",t,t))
            self.event(c,pid,"created",stats(doc))
        return pid
    def projects(self,sid=None):
        q="SELECT p.id,p.student_id,p.title,p.version,p.status,p.created,p.updated,s.name,s.course FROM ps_projects p JOIN ps_students s ON p.student_id=s.id"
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
    def submit(self,pid,sid,version,base_url,render):
        # Only freeze the current saved version, atomically with PDF generation and record.
        with self.conn() as c:
            locker="" if self.demo_path else " FOR UPDATE OF p"
            row=self.sql(c,"SELECT p.*,s.name,s.course FROM ps_projects p JOIN ps_students s ON p.student_id=s.id WHERE p.id=? AND p.student_id=?"+locker,(pid,sid)).fetchone()
            if not row or row["status"]!="draft" or row["version"]!=version: raise ValueError("Draft changed or has already been submitted.")
            token=secrets.token_urlsafe(24); submitted=now(); doc=json.loads(row["doc"])
            url=base_url.rstrip("/")+"/?verify="+token
            pdf=render(doc,row["title"],row["name"],submitted,url,token)
            res=self.sql(c,"UPDATE ps_projects SET status='submitted',updated=? WHERE id=? AND student_id=? AND version=? AND status='draft'",(submitted,pid,sid,version))
            if res.rowcount!=1: raise ValueError("Draft changed")
            self.sql(c,"INSERT INTO ps_submissions VALUES (?,?,?,?,?,?,?,?,?,?,?)",(token,pid,row["name"],row["course"],row["title"],row["doc"],version,submitted,pdf,digest(pdf),digest(row["doc"].encode())))
            self.event(c,pid,"submitted",{"version":version,"pdf_sha":digest(pdf)})
        return token
    def submission(self,token=None,pid=None,include_pdf=False):
        if not token and not pid: return None
        cols="token,project_id,name,course,title,version,submitted,pdf_sha,doc_sha"+(",pdf,doc" if include_pdf else "")
        with self.conn() as c:
            r=self.sql(c,f"SELECT {cols} FROM ps_submissions WHERE "+("token=?" if token else "project_id=?"),(token or pid,)).fetchone()
            if not r:return None
            r=dict(r)
            if include_pdf:r["pdf"]=bytes(r["pdf"]);r["doc"]=json.loads(r["doc"])
            return r
