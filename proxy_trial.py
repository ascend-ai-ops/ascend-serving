"""Run after the preview test in the same isolated kind namespace."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import json
import os
import time
from trial import kubectl,apply,preflight,preview,req,site,ns,PROBES
from proxy_review import audit


def execute(role,code):
    return kubectl("exec","deploy/"+role,"--","python3","-B","-c",code)


def launch(role):
    labels={"app":role}
    pod=dict(automountServiceAccountToken=False,containers=[dict(
        name="proxy",image="ops-fixture:ci",imagePullPolicy="Never",
        command=["python3","-B","/proxy.py"],env=[dict(name="ROLE",value=role)],
        securityContext=dict(allowPrivilegeEscalation=False,capabilities=dict(drop=["ALL"])),
        readinessProbe=dict(httpGet=dict(path="/health",port=8000),periodSeconds=1))])
    meta=dict(namespace=ns,name=role)
    apply(dict(apiVersion="apps/v1",kind="Deployment",metadata=meta,
               spec=dict(replicas=1,selector=dict(matchLabels=labels),
                         template=dict(metadata=dict(labels=labels),spec=pod))))
    apply(dict(apiVersion="v1",kind="Service",metadata=meta,
               spec=dict(selector=labels,ports=[dict(port=8000,targetPort=8000)])))


def traces(name):
    return [json.loads(x) for x in execute(name,"print(open('/tmp/trace').read())").splitlines() if x]


CLIENT="""
from concurrent.futures import ThreadPoolExecutor
import json
from proxy import post
def send(n):
    i=abs(n)
    edge='edge-b' if (i%2==0) != (n<0) else 'edge-a'
    body=dict(window=key,id=str(i),epoch=5,tenant='blue',model='dispatch',
              protected=(key=='drain' and i in (2,12,22)),text='fiber alarm')
    return [key,str(i),edge,post(edge,body)]
with ThreadPoolExecutor(max_workers=6) as pool:
    print(json.dumps(list(pool.map(send,requests))))
"""


def batch(key, requests):
    return json.loads(execute("writer",f"key={key!r}\nrequests={list(requests)!r}\n"+CLIENT))


dep,route=preview(site,dict(req,revision="next"))["objects"]
apply(dep)
apply(route)
for name in ("writer","edge-a","edge-b"):
    launch(name)
for name in ("assistant-next","writer","edge-a","edge-b"):
    kubectl("rollout","status","deployment/"+name,"--timeout=80s")
for text,label in PROBES:
    if preflight("assistant-next",text)!=dict(revision="next",label=label):
        raise ValueError("failed preflight")

responses=batch("cap",list(range(1,41))+list(range(-1,-11,-1)))
responses+=batch("drain",range(1,10))
with ThreadPoolExecutor(max_workers=1) as pool:
    pending=pool.submit(batch,"drain",[10])
    try:
        for _ in range(25):
            if ["next","drain/10"] in traces("assistant-next"):
                break
            time.sleep(.10)
        else:
            raise TimeoutError("candidate never received request")
        waiting=json.loads(execute("writer","from proxy import *;print(json.dumps(cut(sqlite3.connect(DB),'drain')))"))
        responses+=batch("drain",[-10]+list(range(11,31)))
        if pending.done():
            raise ValueError("no concurrent drain")
    finally:
        execute("assistant-next","open('/tmp/release','w').close()")
    responses+=pending.result(timeout=15)
ledger=json.loads(execute("writer","""from proxy import *
db=sqlite3.connect(DB)
print(json.dumps(dict(windows=db.execute('SELECT name,state,cut FROM windows ORDER BY name').fetchall(),
 calls=db.execute('SELECT name,request,edge,seq,protected,route,started,ended,result FROM calls ORDER BY name,seq').fetchall())))
"""))
report=dict(commit=os.environ["GITHUB_SHA"],waiting=waiting,ledger=ledger,responses=responses,
            backend=traces("assistant-stable")+traces("assistant-next"),release=False)
print("GATEWAY",audit(report,report["commit"]))
Path("proxy.json").write_text(json.dumps(report))
