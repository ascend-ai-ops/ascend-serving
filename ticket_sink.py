"""Synthetic work order recipient. Provisioning and closure are local controller operations."""
from contextlib import closing
from hashlib import sha256
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
import json
from pathlib import Path
import sqlite3
import sys
import time
from uuid import uuid4


def digest(data):
    return sha256(json.dumps(data,sort_keys=True,separators=(",",":")).encode()).hexdigest()


def validate(order):
    if (type(order)!=list or len(order)!=7 or type(order[3])!=int or order[3]<1
            or any(type(v)!=str or not v or len(v)>160 for j,v in enumerate(order) if j!=3)):
        raise ValueError("invalid order")


def create(path,orders,failures=None):
    """Provision exactly once. Scope is tenant, project, request. No automatic repair."""
    identity = uuid4().hex
    with Path(path).open("xb"):
        pass
    with closing(sqlite3.connect(path)) as db,db:
        db.executescript("""
          PRAGMA journal_mode=WAL;
          PRAGMA synchronous=FULL;
          CREATE TABLE binding(store TEXT PRIMARY KEY);
          CREATE TABLE grants(tenant,project,request,epoch,body,fault,
                              PRIMARY KEY(tenant,project,request));
          CREATE TABLE tickets(id INTEGER PRIMARY KEY,tenant,project,request,body,
                               UNIQUE(tenant,project,request));
          CREATE TABLE fences(tenant,project,epoch,seal,PRIMARY KEY(tenant,project,epoch));
          CREATE TABLE waiting(tenant,project,request,phase,PRIMARY KEY(tenant,project,request));
        """)
        db.execute("INSERT INTO binding VALUES(?)",(identity,))
        for order in orders:
            validate(order)
            db.execute("INSERT INTO grants VALUES(?,?,?,?,?,?)",(*order[:4],digest(order),
                       (failures or {}).get(tuple(order[:3]),"normal")))
    return identity


def connect(path):
    db = sqlite3.connect(Path(path).resolve().as_uri()+"?mode=rw",uri=True,timeout=5)
    db.execute("PRAGMA synchronous=FULL")
    return db


def inventory(db,scope):
    tenant,project,epoch = scope
    return [list(r) for r in db.execute("""SELECT request,body,id FROM grants
            LEFT JOIN (SELECT tenant,project,request,id FROM tickets) USING(tenant,project,request)
            WHERE tenant=? AND project=? AND epoch=? ORDER BY request""",scope)]


def fence(path,store,scope):
    """A successful return certifies the last possible commit for this exact scope."""
    with closing(connect(path)) as db,db:
        db.execute("BEGIN IMMEDIATE")
        if (len(scope)!=3 or type(scope[2])!=int or
            db.execute("SELECT store FROM binding").fetchall()!=[(store,)]):
            raise ValueError("different recipient")
        rows = inventory(db,scope)
        if not rows:
            raise ValueError("unknown grant")
        seal = digest([store,scope,rows])
        db.execute("INSERT OR IGNORE INTO fences VALUES(?,?,?,?)",(*scope,seal))
        if db.execute("SELECT seal FROM fences WHERE tenant=? AND project=? AND epoch=?",scope).fetchone()!=(seal,):
            raise ValueError("changed sealed inventory")
        return dict(store=store,scope=list(scope),rows=rows,seal=seal)


def handle(path,store,order,write):
    validate(order)
    key = order[:3]
    scope = [*order[:2],order[3]]
    with closing(connect(path)) as db,db:
        db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
        if db.execute("SELECT store FROM binding").fetchall()!=[(store,)]:
            return dict(status="wrong_store")
        expected = db.execute("SELECT body FROM grants WHERE tenant=? AND project=? AND request=?",key).fetchone()
        if expected!=(digest(order),):
            return dict(status="conflict")
        closed = db.execute("SELECT seal FROM fences WHERE tenant=? AND project=? AND epoch=?",scope).fetchone()
        if write and closed:
            return dict(status="closed")
        ticket = db.execute("SELECT id,body FROM tickets WHERE tenant=? AND project=? AND request=?",key).fetchone()
        if ticket and ticket[1]!=expected[0]:
            return dict(status="conflict")
        if write and not ticket:
            ident = db.execute("INSERT INTO tickets(tenant,project,request,body) VALUES(?,?,?,?)",
                               (*key,expected[0])).lastrowid
            status = "created"
        elif ticket:
            ident,status = ticket[0],("duplicate" if write else "present")
        else:
            ident,status = None,("absent" if closed else "unknown")
        if closed and closed[0]!=digest([store,scope,inventory(db,scope)]):
            return dict(status="inconsistent")
        return dict(store=store,order=order,ticket=ident,status=status,seal=closed[0] if closed else None)


def request(path,store,order,write):
    """These fault points are fixed at provisioning, outside the request payload."""
    validate(order)
    if not write:
        return handle(path,store,order,False)
    before = handle(path,store,order,False)
    if before.get("seal"):
        return dict(status="closed")
    if before["status"] not in ("unknown","present"):
        return before
    with closing(connect(path)) as db:
        mode = db.execute("SELECT fault FROM grants WHERE tenant=? AND project=? AND request=? AND body=?",
                          (*order[:3],digest(order))).fetchone()
        if not mode or db.execute("SELECT store FROM binding").fetchone()!=(store,):
            return handle(path,store,order,write)
        mode = mode[0]
        if mode=="lost_before":
            return None
        if mode=="lost_after":
            handle(path,store,order,True)
            return None
        if mode in ("late_reply","late_write"):
            if mode=="late_reply":
                answer = handle(path,store,order,True)
            with db:
                db.execute("INSERT OR IGNORE INTO waiting VALUES(?,?,?,?)",(*order[:3],mode))
            end = time.monotonic()+35
            while time.monotonic()<end:
                if db.execute("SELECT 1 FROM fences WHERE tenant=? AND project=? AND epoch=?",
                              (*order[:2],order[3])).fetchone():
                    return answer if mode=="late_reply" else handle(path,store,order,True)
                time.sleep(.02)
            raise TimeoutError("missing local fence")
    return handle(path,store,order,True)


class Handler(BaseHTTPRequestHandler):
    def log_message(self,*args):
        pass

    def do_GET(self):
        if self.path!="/health":
            return self.send_error(404)
        self.send_response(200)
        self.end_headers()

    def do_POST(self):
        if self.path not in ("/submit","/lookup"):
            return self.send_error(404)
        try:
            size = int(self.headers["Content-Length"])
            if not 1<=size<=4096:
                raise ValueError("size")
            data = json.loads(self.rfile.read(size))
            result = request(self.server.database,data["store"],data["order"],self.path=="/submit")
        except (ValueError,KeyError,TypeError):
            return self.send_error(400)
        except (sqlite3.Error,TimeoutError):
            return self.send_error(503)
        if result is None:
            self.close_connection = True
            return
        body = json.dumps(result).encode()
        self.send_response(200)
        self.send_header("Content-Length",str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def serve(path,addr):
    with ThreadingHTTPServer(addr,Handler) as server:
        server.database = path
        server.serve_forever()


if __name__=="__main__":
    serve(sys.argv[1],("0.0.0.0",8000))
