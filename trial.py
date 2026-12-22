"""CI-only rollout on a throwaway local cluster."""
import json
import os
import subprocess
import time
from serving import compile_plan, decision
from test_serving import load

if os.environ.get("GITHUB_ACTIONS")!="true":
    raise RuntimeError("CI only")
site,req=load("site"),load("deploy")
ns="serving-lab"
def kubectl(*args, obj=None):
    return subprocess.check_output(["kubectl","--context=kind-serving-lab","-n",ns,*args],
        input=json.dumps(obj) if obj else None,text=True,timeout=100).strip()

def apply(obj):
    kubectl("apply","-f","-",obj=obj)

def deploy(rev):
    dep,route=compile_plan(site,dict(req,revision=rev))["objects"]
    apply(dep)
    kubectl("rollout","status","deployment/"+dep["metadata"]["name"],"--timeout=80s")
    return route

def probe(rev, text='fiber alarm'):
    code="""import urllib.request,json
r=urllib.request.Request('http://assistant:8000/classify',data=b'{"text":"fiber alarm"}')
print(urllib.request.urlopen(r,timeout=3).read().decode())"""
    code=code.replace("fiber alarm",text)
    for _ in range(25):
        try:
            result=json.loads(kubectl("exec","deploy/assistant-stable","--","python3","-c",code))
            if result["revision"]==rev:
                return result
        except subprocess.CalledProcessError:
            pass
        time.sleep(1)
    raise RuntimeError("route did not converge")

kubectl("create","namespace",ns)
stable=deploy("stable")
apply(stable)
before=probe("stable")
plan=compile_plan(site,dict(req,revision="candidate"))
candidate=deploy("candidate")
verdict="rollback"
try:
    apply(candidate)
    bad=probe("candidate")
    billing=probe("candidate","invoice price")
    verdict=decision(load("site"),plan,"candidate",[(bad,"repair"),(billing,"bill")])
finally:
    if verdict=="rollback":
        apply(stable)
if verdict!="rollback":
    raise ValueError("unexpectedly accepted bad candidate")
after=probe("stable")
if before!=after or before["label"]!="repair" or bad["label"]!="bill":
    raise ValueError("unexpected quality verdict")
print("EVIDENCE",json.dumps(dict(before=before,rejected=bad,after=after,verdict=verdict,release=False)))
