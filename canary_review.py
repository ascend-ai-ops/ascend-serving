"""Independent replay of synthetic service traffic and the approved exposure budget."""
import json
from pathlib import Path
import sys


def review(report, commit):
    stable={"revision":"stable","label":"repair"}
    if report["commit"]!=commit or report["release"] is not False or report["baseline"]!=stable:
        raise ValueError("wrong trial")
    if [r["case"] for r in report["runs"]]!=["preflight","regression","takeover"]:
        raise ValueError("missing scenario")
    result={}
    for row in report["runs"]:
        case=row["case"]
        if row["primary"]!={"app":"assistant","revision":"stable"} or row["check"]!=stable:
            raise ValueError("stable service changed")
        rev="candidate" if case=="preflight" else "next"
        labels=["bill","repair"] if case=="preflight" else ["repair","bill"]
        if row["preview"]!=[dict(revision=rev,label=x) for x in labels] or len(row["events"])!=30:
            raise ValueError("incomplete probe or ledger")
        routed=[]
        for n,event in enumerate(row["events"],1):
            i,protected,epoch,mode,target,actual,label,state,elapsed=event
            manual=case=="takeover" and n>=20
            test=case!="preflight" and (n==10 or (n==20 and not manual))
            expected="bill" if n%2 or (n==20 and test) else "repair"
            verdict="policy" if manual else "quality" if case=="preflight" or n>=20 else "active"
            if (n!=i or protected is not (i in (4,14,24)) or epoch!=(6 if manual else 5)
                    or mode!=("manual" if manual else "auto") or target!=actual
                    or actual!=(rev if test else "stable") or label!=expected or state!=verdict
                    or type(elapsed) is not int or elapsed<=0):
                raise ValueError("incorrect traffic or response")
            if test:
                routed.append(i)
        result[case]=dict(candidate=routed,protected=3,final=verdict)
    return result


if __name__=="__main__":
    print(review(json.loads(Path(sys.argv[1]).read_bytes()),sys.argv[2]))
