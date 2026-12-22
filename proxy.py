"""Isolated CPU lab only. Two HTTP edges, one order-scoped admission writer."""
from contextlib import closing
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
import sqlite3
import time
import uuid
from urllib.request import Request, urlopen

DB = "/ledger/grants.db"
ROLE = os.getenv("ROLE","writer")
clock = time.monotonic_ns


def post(host, body):
    req = Request("http://"+host+":8000/classify",data=json.dumps(body).encode(),
                  headers={"Content-Type":"application/json"})
    with urlopen(req,timeout=60) as r:
        return json.load(r)


def setup(db):
    db.executescript("""
        CREATE TABLE IF NOT EXISTS windows (
          name TEXT PRIMARY KEY, epoch INTEGER, deadline INTEGER, state TEXT, cut INTEGER);
        CREATE TABLE IF NOT EXISTS calls (
          name TEXT, request TEXT, payload TEXT, edge TEXT, seq INTEGER,
          protected INTEGER, route TEXT, started INTEGER, ended INTEGER, result TEXT,
          PRIMARY KEY(name,request), UNIQUE(name,seq));
        CREATE TABLE IF NOT EXISTS attempts (
          name TEXT, request TEXT, ticket TEXT UNIQUE, PRIMARY KEY(name,request));
        CREATE TABLE IF NOT EXISTS usage (
          name TEXT, request TEXT, evidence TEXT, units INTEGER, PRIMARY KEY(name,request));
        CREATE TABLE IF NOT EXISTS disputes (
          name TEXT, request TEXT, evidence TEXT, PRIMARY KEY(name,request,evidence));
    """)


def recover(db):
    # Do not compare monotonic deadlines across boots or issue grants at startup.
    setup(db)
    with db:
        db.execute("BEGIN IMMEDIATE")
        db.execute("UPDATE windows SET state='hold',cut=? WHERE state='active'", (clock(),))


def open_window(db, key, epoch, duration):
    with db:
        db.execute("INSERT INTO windows VALUES (?,?,?,'active',NULL)",(key,epoch,clock()+duration))


def cut(db,key):
    with db:
        db.execute("BEGIN IMMEDIATE")
        if not db.execute("UPDATE windows SET state='manual',cut=? WHERE name=? AND state='active'",
                          (clock(),key)).rowcount:
            raise ValueError("not active")
        return db.execute("SELECT request FROM calls WHERE name=? AND route='next' AND ended IS NULL",
                          (key,)).fetchall()


def reserve(db, body):
    key,rid=body["window"],body["id"]
    if (body["tenant"]!="blue" or body["model"]!="dispatch" or type(body["protected"]) is not bool
            or body["edge"] not in ("edge-a","edge-b") or type(body["epoch"]) is not int):
        raise PermissionError("scope")
    payload=json.dumps({k:body[k] for k in ("tenant","epoch","model","protected","text")},sort_keys=True)
    with db:
        db.execute("BEGIN IMMEDIATE")
        row=db.execute("SELECT epoch,deadline,state FROM windows WHERE name=?",(key,)).fetchone()
        if not row or row[0]!=body["epoch"]:
            raise PermissionError("stale epoch")
        old=db.execute("SELECT payload FROM calls WHERE name=? AND request=?",(key,rid)).fetchone()
        if old:
            if old[0]!=payload:
                raise PermissionError("request conflict")
            return "duplicate"
        count,used=db.execute("SELECT count(*),coalesce(sum(route='next'),0) FROM calls WHERE name=?",
                              (key,)).fetchone()
        seq=count+1
        now=clock()
        test=(row[2]=="active" and now<row[1] and seq%10==0 and used<3 and not body["protected"])
        route="next" if test else "stable"
        db.execute("INSERT INTO calls VALUES(?,?,?,?,?,?,?,?,NULL,NULL)",
                   (key,rid,payload,body["edge"],seq,body["protected"],route,now))
        db.execute("INSERT INTO attempts VALUES(?,?,?)",(key,rid,str(uuid.uuid4())))
        return route


def forward(db,body):
    route=reserve(db,body)
    if route=="duplicate":
        return dict(status=route)
    # A committed reservation is in flight. A timeout never frees its budget.
    ticket,=db.execute("SELECT ticket FROM attempts WHERE name=? AND request=?",
                       (body["window"],body["id"])).fetchone()
    result=post("assistant-next" if route=="next" else "assistant",
                {"ticket":ticket,"text":body["text"],"trace":body["window"]+"/"+body["id"]})
    if result["revision"]!=route:
        raise ValueError("wrong backend")
    with db:
        db.execute("UPDATE calls SET ended=?,result=? WHERE name=? AND request=?",
                   (clock(),result["label"],body["window"],body["id"]))
    return dict(status="ok",**result)


class API(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path!="/health":
            return self.send_error(404)
        self.send_response(200)
        self.end_headers()

    def do_POST(self):
        if self.path!="/classify":
            return self.send_error(404)
        try:
            body=json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            if ROLE=="writer":
                with closing(sqlite3.connect(DB,timeout=10)) as db:
                    result=forward(db,body)
            else:
                result=post("writer",dict(body,edge=ROLE))
        except PermissionError:
            result=dict(status="denied")
        except Exception:
            return self.send_error(503)
        self.send_response(200)
        self.end_headers()
        self.wfile.write(json.dumps(result).encode())


if __name__=="__main__":
    if ROLE=="writer":
        with closing(sqlite3.connect(DB)) as db:
            recover(db)
    ThreadingHTTPServer(("0.0.0.0",8000),API).serve_forever()
