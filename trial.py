"""CI-only rollout on a throwaway local cluster."""
import json
import os
import subprocess
import time
from serving import compile_plan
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

def probe(rev):
    code="""import urllib.request,json
r=urllib.request.Request('http://assistant:8000/classify',data=b'{"text":"fiber alarm"}')
print(urllib.request.urlopen(r,timeout=3).read().decode())"""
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
candidate=deploy("candidate")
apply(candidate)
try:
    bad=probe("candidate")
finally:
    apply(stable)
after=probe("stable")
if before!=after or before["label"]!="repair" or bad["label"]!="bill":
    raise ValueError("unexpected quality verdict")
print("EVIDENCE",json.dumps(dict(before=before,rejected=bad,after=after,release=False)))
