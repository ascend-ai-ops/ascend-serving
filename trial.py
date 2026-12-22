"""CI-only rollout on a throwaway local cluster."""
import json
import os
import subprocess
import time
from serving import compile_plan
from canary import Window, preview, PROBES
import sqlite3
from tempfile import TemporaryDirectory
from pathlib import Path
from canary_review import review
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

def call(host, text):
    code = """import json,sys,urllib.request
r=urllib.request.Request('http://'+sys.argv[1]+':8000/classify',data=json.dumps({'text':sys.argv[2]}).encode())
print(urllib.request.urlopen(r,timeout=3).read().decode())"""
    return json.loads(kubectl("exec","deploy/assistant-stable","--","python3","-c",code,host,text))


def preflight(host, text):
    for _ in range(20):
        try:
            return call(host,text)
        except subprocess.CalledProcessError:
            time.sleep(1)
    raise TimeoutError(host)


def configure(policy):
    apply(dict(apiVersion="v1",kind="ConfigMap",metadata=dict(name="site-policy",namespace=ns),
               data={"policy":json.dumps(policy)}))


def exercise(case,rev):
    request=dict(req,revision=rev)
    dep,route=preview(site,request)["objects"]
    apply(dep)
    kubectl("rollout","status","deployment/"+dep["metadata"]["name"],"--timeout=80s")
    apply(route)
    host=route["metadata"]["name"]
    proof=[preflight(host,text) for text,_ in PROBES]
    events=[]
    configure(site)
    with TemporaryDirectory() as folder:
        db=sqlite3.connect(Path(folder)/"window.db")
        try:
            window=Window(db,case,site,request,proof,time.monotonic_ns()+180_000_000_000)
            for i in range(1,31):
                if case=="takeover" and i==20:
                    configure(dict(site,mode="manual",epoch=6))
                policy=json.loads(json.loads(kubectl("get","configmap","site-policy","-o","json"))["data"]["policy"])
                protected=i in (4,14,24)
                target=window.reserve(policy,i,protected,time.monotonic_ns())
                text,expected=("line alarm","repair") if i==20 else PROBES[i%2]
                start=time.monotonic_ns()
                result=call(host if target==rev else "assistant",text)
                elapsed=time.monotonic_ns()-start
                if target==rev:
                    window.confirm(i,result,expected)
                events.append([i,protected,policy["epoch"],policy["mode"],target,
                               result["revision"],result["label"],window._state()[2],elapsed])
        finally:
            db.close()
    primary=json.loads(kubectl("get","svc","assistant","-o","json"))
    check=call("assistant","fiber alarm")
    kubectl("delete","service/"+host,"deployment/"+host,"--wait=true")
    return dict(case=case,preview=proof,events=events,primary=primary["spec"]["selector"],check=check)


if __name__=="__main__":
    kubectl("create","namespace",ns)
    apply(deploy("stable"))
    baseline=preflight("assistant","fiber alarm")
    results=[exercise("preflight","candidate"),exercise("regression","next"),exercise("takeover","next")]
    report=dict(commit=os.environ["GITHUB_SHA"],baseline=baseline,runs=results,release=False)
    print("EVIDENCE",json.dumps(review(report,os.environ["GITHUB_SHA"])))
    Path("canary.json").write_text(json.dumps(report))
