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
    if role=="writer":
        apply(dict(apiVersion="v1",kind="PersistentVolumeClaim",metadata=dict(name="ledger",namespace=ns),
                   spec=dict(accessModes=["ReadWriteOnce"],resources=dict(requests=dict(storage="64Mi")))))
        pod["securityContext"]=dict(fsGroup=65532)
        pod["volumes"]=[dict(name="ledger",persistentVolumeClaim=dict(claimName="ledger"))]
        pod["containers"][0]["volumeMounts"]=[dict(name="ledger",mountPath="/ledger")]
    meta=dict(namespace=ns,name=role)
    apply(dict(apiVersion="apps/v1",kind="Deployment",metadata=meta,
               spec=dict(replicas=1,strategy=dict(type="Recreate"),selector=dict(matchLabels=labels),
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

execute("writer","from proxy import *;db=sqlite3.connect(DB);[open_window(db,k,5,300_000_000_000) for k in ('cap','drain')]")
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

# Keep the client outside the writer that will be replaced.
from recovery_review import audit as review_restart


def identity():
    item,=json.loads(kubectl("get","pods","-l","app=writer","-o","json"))["items"]
    return item["metadata"]


def snapshot(query):
    return json.loads(execute("writer",f"from proxy import *;print(json.dumps(sqlite3.connect(DB).execute({query!r}).fetchall()))"))


def send_range(ids):
    answers=json.loads(execute("edge-a","key='loss';requests="+repr(ids)+"\n"+CLIENT.replace("max_workers=6","max_workers=1")))
    if any(reply!=dict(status="ok",revision="stable",label="repair") for *_,reply in answers):
        raise ValueError("stable service")


execute("writer","from proxy import *;open_window(sqlite3.connect(DB),'loss',5,300_000_000_000)")
send_range(list(range(1,10)))
old=identity()
policy="SELECT name,state,cut FROM windows ORDER BY name"
before=snapshot(policy)
request="""from proxy import post
from urllib.error import HTTPError
body=dict(window='loss',id='10',epoch=5,tenant='blue',model='dispatch',protected=False,text='fiber alarm')
"""
with ThreadPoolExecutor(max_workers=1) as pool:
    task=pool.submit(execute,"edge-a",request+"""
try:
    print(post('edge-b',body))
except HTTPError as e:
    print(e.code)
""")
    try:
        for _ in range(35):
            hits=[r for r in traces("assistant-next") if r[1]=="loss/10"]
            if hits:
                break
            time.sleep(.1)
        if not hits or task.done():
            raise ValueError("no in-flight delivery")
        kubectl("delete","pod",old["name"],"--grace-period=1","--timeout=45s")
        interrupted=int(task.result(timeout=20))
    finally:
        execute("assistant-next","open('/tmp/resume','w').close()")
kubectl("rollout","status","deployment/writer","--timeout=80s")
new=identity()
after=snapshot(policy)
probes=json.loads(execute("edge-a",request+"""
import json
print(json.dumps([post("edge-a",b)["status"] for b in
    [body,dict(body,window="drain"),dict(body,epoch=4),dict(body,text="billing price")]]))
"""))
send_range(list(range(11,31)))
report=dict(commit=os.environ["GITHUB_SHA"],pods=[old["uid"],new["uid"]],release=False,
            before=hits[0],windows=[before,after],manual=ledger["windows"][1][2],
            interrupted=interrupted,probes=probes,
            rows=snapshot("SELECT request,seq,route,started,ended,result FROM calls WHERE name='loss' ORDER BY seq"),
            backend=[r for r in traces("assistant-stable")+traces("assistant-next") if r[1].startswith("loss/")])
print("RECOVERY",review_restart(report,report["commit"]))
Path("recovery.json").write_text(json.dumps(report))

# Read completion records independently, outside the failed HTTP exchange.
from settlement_review import audit as review_usage


def completions(name):
    lines=execute(name,"print(open('/tmp/completed').read())").splitlines()
    return [json.loads(line) for line in lines if line and json.loads(line)[0].startswith("loss/")]


proof=completions("assistant-stable")+completions("assistant-next")
tickets=snapshot("SELECT request,ticket FROM attempts WHERE name='loss' ORDER BY CAST(request AS INTEGER)")
admin="""from proxy import *
from settlement import record,renew
db=sqlite3.connect(DB)
def approve(epoch):
    return renew(db,"loss",epoch,120_000_000_000)
def status():
    return db.execute("SELECT epoch,state FROM windows WHERE name='loss'").fetchone()
"""
actions=json.loads(execute("writer",admin+"proof="+repr(proof)+"""
late,=[r for r in proof if r[0]=="loss/10"]
first=[record(db,r) for r in proof if r!=late]
print(json.dumps([first,approve(6),record(db,late),record(db,late),status(),
                  approve(5),approve(6),approve(6),status()]))
"""))
stale=json.loads(execute("edge-a",request+"""
import json
print(json.dumps([post("edge-a",b)["status"] for b in [body,dict(body,epoch=6)]]))
"""))


def more(start):
    code="key='loss';requests="+repr(list(range(start,start+10)))+"\n"
    return json.loads(execute("edge-b",code+CLIENT.replace("max_workers=6","max_workers=1").replace("epoch=5","epoch=6")))


resumed=more(31)
late,=[r for r in proof if r[0]=="loss/10"]
conflict=late[:-1]+["bill"]
freeze=json.loads(execute("writer",admin+"late="+repr(late)+"\nconflict="+repr(conflict)+"""
print(json.dumps([record(db,conflict),record(db,late),approve(7),status()]))
"""))
held=more(41)
usage_report=dict(commit=os.environ["GITHUB_SHA"],release=False,pod=identity()["uid"],
    proof=proof,tickets=tickets,actions=actions,stale=stale,resumed=resumed,
    conflict=conflict,freeze=freeze,held=held,
    usage=snapshot("SELECT request,units,evidence FROM usage WHERE name='loss' ORDER BY CAST(request AS INTEGER)"),
    disputes=snapshot("SELECT request,evidence FROM disputes WHERE name='loss'"),
    backend=[r for r in traces("assistant-stable")+traces("assistant-next") if r[1].startswith("loss/")])
print("SETTLEMENT",review_usage(usage_report,report["commit"]))
Path("settlement.json").write_text(json.dumps(usage_report))
