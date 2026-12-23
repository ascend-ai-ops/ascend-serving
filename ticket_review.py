"""Rebuild the scoped grant and committed tickets independently of response order."""
from hashlib import sha256
import json


def digest(obj):
    return sha256(json.dumps(obj,sort_keys=True,separators=(",",":")).encode()).hexdigest()


def audit(data,commit,run):
    if (data["commit"]!=commit or data["run"]!=run or data["release"] is not False
            or data["prediction"]!={"label":"repair","revision":"stable"}):
        raise ValueError("identity or model")
    (old,volume),(new,recovered) = data["pods"]
    if not old or not new or old==new or volume!=recovered or not volume:
        raise ValueError("replacement")
    model = digest([run,"fiber alarm",data["prediction"]])
    orders = [["blue","desk",str(i),1,"stable","pump",model] for i in range(6)]
    store = data["store"]
    if not store or orders!=data["orders"] or data["waiting"]!=[["3","late_reply"],["4","late_write"]]:
        raise ValueError("provisioning")
    if [x["status"] for x in data["initial"]]!=["created","no_reply","no_reply"]:
        raise ValueError("loss")
    if sorted(x["status"] for x in data["race"])!=["created","duplicate"]:
        raise ValueError("duplicate")
    if data["refused"]!=[{"status":"conflict"},{"status":"conflict"},{"status":"wrong_store"}]:
        raise ValueError("scope")
    record = data["seal"]
    ids = [1,2,None,4,None,3]
    scope = ["blue","desk",1]
    rows = [[o[2],digest(o),t] for o,t in zip(orders,ids)]
    seal = digest([store,scope,rows])
    if record!=dict(scope=scope,store=store,rows=rows,seal=seal) or record!=data["reopened"]:
        raise ValueError("inconsistent inventory")
    def response(i,status,cut=None):
        return dict(store=store,order=orders[i],status=status,ticket=ids[i],seal=cut)
    if (data["initial"][0]!=response(0,"created")
            or any(x!=response(5,x["status"]) for x in data["race"])
            or data["late"]!=[response(3,"created"),dict(status="closed")]):
        raise ValueError("reply provenance")
    for stage,cut in (("open",None),("closed",seal),("restored",seal)):
        absent = "absent" if cut else "unknown"
        if data[stage]!=[response(i,"present" if t else absent,cut) for i,t in enumerate(ids)]:
            raise ValueError("unsafe absence or changed ticket")
    if data["stale"]!=[dict(status="closed")]*6 or data["count"]!=4:
        raise ValueError("stale access")
    return dict(accepted=4,absent=2,unresolved_before_close=2,refused_after_replacement=6,release=False)
