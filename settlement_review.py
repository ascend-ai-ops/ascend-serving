"""Check the thirty-request incident batch; later traffic tests policy only."""
from collections import Counter
import json


def audit(d,sha):
    if d["commit"]!=sha or d["release"] is not False or not d["pod"]:
        raise ValueError("run")
    if (d["actions"]!=[["posted"]*29,"pending","posted","duplicate",[5,"hold"],
                       "denied","renewed","denied",[6,"active"]]
            or d["stale"]!=["denied","denied"]
            or d["freeze"]!=["conflict","frozen","denied",[6,"disputed"]]):
        raise ValueError("grant or conflict")
    expected=[]
    routes=[]
    for i in range(1,51):
        route="next" if i in (10,40) else "stable"
        trace=f"loss/{i}"
        routes.append((route,trace))
        if i<=30:
            rid,ticket=d["tickets"][i-1]
            receipt=[trace,ticket,route,"repair"]
            expected.append(tuple(receipt))
            k,units,evidence=d["usage"][i-1]
            if k!=str(i) or rid!=k or type(units) is not int or units!=1 or json.loads(evidence)!=receipt:
                raise ValueError("unit")
        else:
            window,k,edge,reply=(d["resumed"]+d["held"])[i-31]
            if window!="loss" or k!=str(i) or reply!=dict(status="ok",revision=route,label="repair"):
                raise ValueError("post-renewal response")
    if (len(d["usage"])!=30 or len(d["tickets"])!=30 or len(set(t for _,t in d["tickets"]))!=30
            or Counter(map(tuple,d["proof"]))!=Counter(expected)
            or Counter(map(tuple,d["backend"]))!=Counter(routes)
            or len(d["resumed"])!=10 or len(d["held"])!=10
            or d["conflict"]!=list(expected[9][:-1])+["bill"]
            or d["disputes"]!=[["10",json.dumps(d["conflict"])]]):
        raise ValueError("inconsistent evidence")
    return dict(recorded_units=sum(row[1] for row in d["usage"]),disputed=["loss/10"],release=False)
