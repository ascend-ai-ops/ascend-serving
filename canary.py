"""Bounded serial, client-side trial. The caller supplies the current site policy."""
import json
import sqlite3
from serving import compile_plan, decision

PROBES = (("fiber alarm","repair"),("invoice price","bill"))


def preview(site, request):
    plan = compile_plan(site, request)
    if request["mode"] != "deploy" or request["revision"] == "stable":
        raise ValueError("expected a distinct candidate")
    dep, route = plan["objects"]
    route["metadata"]["name"] = dep["metadata"]["name"]
    return plan


class Window:
    """One durable trial per trusted window key. No retries of uncertain sends."""
    def __init__(self, db, key, site, request, observations, expires):
        self.db, self.key = db, key
        self.request = dict(request)
        self.plan = preview(site, request)
        self.rev = request["revision"]
        self.expires = expires
        self.binding = json.dumps([self.plan, key, expires],sort_keys=True)
        ok = (len(observations)==len(PROBES)
              and decision(site,self.plan,self.rev,list(zip(observations,[v for _,v in PROBES])))=="review")
        with db:
            db.execute("""CREATE TABLE IF NOT EXISTS windows(
                id TEXT PRIMARY KEY, binding TEXT, count INTEGER, used INTEGER, state TEXT, pending TEXT)""")
            db.execute("INSERT OR IGNORE INTO windows VALUES(?,?,0,0,?,NULL)",
                       (key,self.binding,"active" if ok else "quality"))
            self._state()
            if not ok:
                db.execute("UPDATE windows SET state='quality' WHERE id=?",(key,))

    def _state(self):
        binding,count,used,state,pending = self.db.execute(
            "SELECT binding,count,used,state,pending FROM windows WHERE id=?",(self.key,)).fetchone()
        if self.binding != binding:
            raise PermissionError("changed grant")
        return count,used,state,pending

    def reserve(self, site, seq, protected, now):
        if type(protected) is not bool or type(seq) is not int:
            raise ValueError("missing traffic class or sequence")
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            count,used,state,pending = self._state()
            if seq != count+1:
                raise ValueError("duplicate or skipped request")
            if pending:
                state = "uncertain"
            if state == "active":
                try:
                    if now >= self.expires or preview(site,self.request) != self.plan:
                        state = "expired_or_changed"
                except (KeyError,TypeError,ValueError,PermissionError):
                    state = "policy"
            test = state=="active" and not protected and seq%10==0 and used<3
            route = self.rev if test else "stable"
            self.db.execute("UPDATE windows SET count=?,used=?,state=?,pending=? WHERE id=?",
                            (seq,used+int(test),state,route if test else None,self.key))
            return route

    def confirm(self, seq, result, expected):
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            count,_,state,pending = self._state()
            if count != seq or pending != self.rev:
                raise ValueError("no matching pending candidate")
            if result != dict(revision=self.rev,label=expected):
                state = "quality"
            self.db.execute("UPDATE windows SET state=?, pending=NULL WHERE id=?",(state,self.key))
            return state
