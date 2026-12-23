"""After the serving exercises, add an independently persisted business endpoint."""
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import time
from trial import kubectl,apply,ns,preflight
from ticket_sink import digest
from ticket_review import audit


def run(role,source):
    return json.loads(kubectl("exec","deploy/"+role,"--","python3","-B","-c",source))


def provision():
    meta = dict(namespace=ns,name="recipient")
    labels = dict(app="recipient")
    apply(dict(apiVersion="v1",kind="PersistentVolumeClaim",metadata=meta,
               spec=dict(accessModes=["ReadWriteOnce"],resources=dict(requests=dict(storage="64Mi")))))
    pod = dict(automountServiceAccountToken=False,securityContext=dict(fsGroup=65532),
               volumes=[dict(name="orders",persistentVolumeClaim=dict(claimName="recipient"))],
               containers=[dict(name="sink",image="ops-fixture:ci",imagePullPolicy="Never",
                   command=["python3","-B","/ticket_sink.py","/orders/db"],
                   volumeMounts=[dict(name="orders",mountPath="/orders")],
                   readinessProbe=dict(httpGet=dict(path="/health",port=8000),periodSeconds=1),
                   securityContext=dict(allowPrivilegeEscalation=False,capabilities=dict(drop=["ALL"])))])
    apply(dict(apiVersion="apps/v1",kind="Deployment",metadata=meta,spec=dict(replicas=1,
         strategy=dict(type="Recreate"),selector=dict(matchLabels=labels),
         template=dict(metadata=dict(labels=labels),spec=pod))))
    apply(dict(apiVersion="v1",kind="Service",metadata=meta,
               spec=dict(selector=labels,ports=[dict(port=8000,targetPort=8000)])))


def identity():
    kubectl("rollout","status","deployment/recipient","--timeout=80s")
    pods = json.loads(kubectl("get","pods","-l","app=recipient","-o","json"))["items"]
    pod, = [p["metadata"]["uid"] for p in pods if not p["metadata"].get("deletionTimestamp")]
    volume = json.loads(kubectl("get","pvc","recipient","-o","json"))["spec"]["volumeName"]
    return [pod,volume]


def experiment():
    provision()
    first = identity()
    prediction = preflight("assistant","fiber alarm")
    if prediction!=dict(label="repair",revision="stable"):
        raise ValueError("unexpected action")
    run_id = os.environ["GITHUB_RUN_ID"]
    model = digest([run_id,"fiber alarm",prediction])
    orders = [["blue","desk",str(i),1,"stable","pump",model] for i in range(6)]
    modes = {tuple(orders[i][:3]):k for i,k in enumerate(
        ["normal","lost_after","lost_before","late_reply","late_write","normal"])}
    admin = "from ticket_sink import *\npath='/orders/db'\n"
    store = run("recipient",admin+f"print(json.dumps(create(path,{orders!r},{modes!r})))")
    client = f"""import json
from ticket_client import call
orders={orders!r}
store={store!r}
def send(i,write=True):
    return call('recipient',store,orders[i],write)
"""
    def edge(code,role="edge-a"):
        return run(role,client+"print(json.dumps("+code+"))")
    def read():
        return edge("[send(i,False) for i in range(6)]")
    def close():
        return run("recipient",admin+f"print(json.dumps(fence(path,{store!r},['blue','desk',1])))")
    # A fresh pod may be ready shortly before kube-proxy has refreshed its route.
    for _ in range(20):
        if edge("send(0,False)")["status"]=="unknown":
            break
        time.sleep(.25)
    else:
        raise TimeoutError("recipient not ready")
    initial = edge("[send(i) for i in (0,1,2)]")
    with ThreadPoolExecutor(2) as pool:
        race = list(pool.map(lambda role:edge("send(5)",role),("edge-a","edge-b")))
        late = [pool.submit(edge,f"send({i})",role) for i,role in [(3,"edge-a"),(4,"edge-b")]]
        for _ in range(35):
            waiting = run("recipient",admin+"""print(json.dumps(connect(path).execute(
              'SELECT request,phase FROM waiting ORDER BY request').fetchall()))""")
            if len(waiting)==2:
                break
            time.sleep(.15)
        opened = read()
        refused = edge("""[call('recipient',store,['red']+orders[0][1:]),
                          call('recipient',store,orders[1][:-1]+['changed']),
                          call('recipient','other',orders[0])]""")
        seal = close()
        released = [f.result(timeout=45) for f in late]
    closed = read()
    kubectl("rollout","restart","deployment/recipient")
    second = identity()
    reopened = close()
    for _ in range(20):
        restored = read()
        if all(r["status"] in ("present","absent") for r in restored):
            break
        time.sleep(.25)
    stale = edge("[send(i) for i in range(6)]")
    count = run("recipient",admin+"print(connect(path).execute('SELECT count(*) FROM tickets').fetchone()[0])")
    return dict(commit=os.environ["GITHUB_SHA"],run=run_id,orders=orders,prediction=prediction,store=store,
                initial=initial,race=race,open=opened,waiting=waiting,late=released,refused=refused,
                seal=seal,closed=closed,pods=[first,second],reopened=reopened,restored=restored,
                stale=stale,count=count,release=False)


if __name__=="__main__":
    data = experiment()
    print("RECIPIENT",audit(data,os.environ["GITHUB_SHA"],os.environ["GITHUB_RUN_ID"]))
    Path("recipient.json").write_text(json.dumps(data,sort_keys=True)+"\n")
