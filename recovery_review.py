"""Offline verifier for a lost HTTP reply across writer Pod replacement."""
from collections import Counter


def audit(data,sha):
    old,new=data["pods"]
    if (data["commit"]!=sha or data["release"] is not False or not old or not new or old==new
            or data["interrupted"]!=503 or data["before"]!=["next","loss/10"]):
        raise ValueError("missing interruption")
    first,last=data["windows"]
    if (first!=[["cap","active",None],["drain","manual",data["manual"]],["loss","active",None]]
            or last[1]!=first[1] or type(data["manual"]) is not int
            or [x[:2] for x in last]!=[["cap","hold"],["drain","manual"],["loss","hold"]]
            or not last[0][2]==last[2][2]>data["manual"]):
        raise ValueError("grant restored")
    if data["probes"]!=["duplicate","duplicate","denied","denied"]:
        raise ValueError("retry or authority")
    rows=data["rows"]
    if len(rows)!=30:
        raise ValueError("reservation count")
    for i,(rid,seq,route,start,end,result) in enumerate(rows,1):
        if rid!=str(i) or seq!=i or route!=("next" if i==10 else "stable"):
            raise ValueError("wrong route")
        if (start<last[2][2])!=(i<=10) or not start>0:
            raise ValueError("cut")
        if (i==10 and (end,result)!=(None,None)) or (i!=10 and not (end>start and result=="repair")):
            raise ValueError("result")
    if Counter(map(tuple,data["backend"]))!=Counter((r[2],"loss/"+r[0]) for r in rows):
        raise ValueError("delivery mismatch")
    return dict(unknown=["loss/10"],stable_after_restart=len(rows)-10,release=False)
