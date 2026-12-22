"""Check independent client, writer and classifier receipts."""
from collections import Counter


def audit(data,sha):
    if data["commit"]!=sha or data["release"] is not False or data["waiting"]!=[["10"]]:
        raise ValueError("incorrect trial or drain")
    first,last=data["ledger"]["windows"]
    if first!=["cap","active",None] or last[:2]!=["drain","manual"] or type(last[2]) is not int:
        raise ValueError("policy")
    cut=last[2]
    rows=data["ledger"]["calls"]
    expected=[(k,i) for k,n in (("cap",40),("drain",30)) for i in range(1,n+1)]
    if [(r[0],r[3]) for r in rows]!=expected:
        raise ValueError("reservation order")
    routes={}
    edges=set()
    for key,rid,edge,i,protected,route,start,end,label in rows:
        if (edge not in ("edge-a","edge-b") or label!="repair" or not 0<start<end
                or protected!=int(key=="drain" and rid in ("2","12","22"))):
            raise ValueError("invalid receipt")
        test=(i in (10,20,30) if key=="cap" else i==10)
        if route!=("next" if test else "stable") or (test and protected):
            raise ValueError("budget")
        if key=="drain":
            if i==10 and not (rid=="10" and start<cut<end):
                raise ValueError("missing in-flight update")
            if i>10 and not cut<start<end<rows[49][7]:
                raise ValueError("drain overlap")
        routes[key,rid]=(route,edge)
        edges.add(edge)
    if len(routes)!=70 or len(edges)!=2 or Counter(map(tuple,data["backend"]))!=Counter(
            (route,key+"/"+rid) for (key,rid),(route,_) in routes.items()):
        raise ValueError("backend delivery")
    expected_ids=Counter((k,str(i)) for k,i in expected)
    ok,duplicates=Counter(),Counter()
    for k,rid,edge,response in data["responses"]:
        if (k,rid) not in routes:
            raise ValueError("unexpected response")
        route,winner=routes[k,rid]
        if response=={"status":"duplicate"} and edge!=winner:
            duplicates[k,rid]+=1
        elif response==dict(status="ok",revision=route,label="repair") and edge==winner:
            ok[k,rid]+=1
        else:
            raise ValueError("client mismatch")
    if ok!=expected_ids or duplicates!=Counter([("cap",str(i)) for i in range(1,11)]+[("drain","10")]):
        raise ValueError("delivery count")
    return dict(unique=sum(ok.values()),duplicates=sum(duplicates.values()),candidate=4,
                protected=3,completed_during_drain=20,release=False)
