"""Controller-only synthetic usage. The source must be the independently read classifier log."""
import json
from proxy import clock


def record(db, receipt):
    trace,ticket,revision,label=receipt
    key,rid=trace.split("/")
    evidence=json.dumps(receipt)
    with db:
        db.execute("BEGIN IMMEDIATE")
        row=db.execute("""SELECT ticket,route,result,evidence FROM calls
            JOIN attempts USING(name,request) LEFT JOIN usage USING(name,request)
            WHERE name=? AND request=?""",(key,rid)).fetchone()
        if not row or row[0]!=ticket:
            return "denied"
        if (revision!=row[1] or label not in ("repair","bill")
                or row[2] not in (None,label) or row[3] not in (None,evidence)):
            db.execute("INSERT OR IGNORE INTO disputes VALUES(?,?,?)",(key,rid,evidence))
            db.execute("UPDATE windows SET state='disputed',cut=? WHERE name=? AND state!='disputed'",
                       (clock(),key))
            return "conflict"
        if db.execute("SELECT 1 FROM disputes WHERE name=?",(key,)).fetchone():
            return "frozen"
        if row[3]:
            return "duplicate"
        db.execute("INSERT INTO usage VALUES(?,?,?,1)",(key,rid,evidence))
        return "posted"


def renew(db,key,epoch,duration):
    """A separate controller decision. Never mint a grant from a receipt alone."""
    with db:
        db.execute("BEGIN IMMEDIATE")
        window=db.execute("SELECT epoch,state FROM windows WHERE name=?",(key,)).fetchone()
        if (type(epoch) is not int or type(duration) is not int or not 0<duration<=300_000_000_000
                or window!=(epoch-1,"hold")):
            return "denied"
        count,known=db.execute("""SELECT count(*),count(evidence) FROM calls
            LEFT JOIN usage USING(name,request) WHERE name=?""",(key,)).fetchone()
        if not count or count!=known or db.execute("SELECT 1 FROM disputes WHERE name=?",(key,)).fetchone():
            return "pending"
        db.execute("UPDATE windows SET epoch=?,state='active',deadline=?,cut=NULL WHERE name=?",
                   (epoch,clock()+duration,key))
        return "renewed"
