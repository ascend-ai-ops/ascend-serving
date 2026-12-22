"""Compile scoped model service intents. No credentials or cluster writes."""
import json
import re
import sys
from urllib.parse import urlsplit
from pathlib import Path


def name(value):
    if not isinstance(value, str) or not re.fullmatch(r"[a-z][a-z0-9-]{0,40}[a-z0-9]", value):
        raise ValueError("invalid resource name")
    return value


def compile_plan(site, request):
    ns = name(site["namespace"])
    service = name(request["service"])
    if (request["tenant"] != site["tenant"] or request["model"] not in site["models"]
            or request["epoch"] != site["epoch"] or type(request["epoch"]) is not int
            or site["mode"] != "auto" or site["security"] != "clear"):
        raise PermissionError("scope, version or policy")
    model = name(request["model"])
    common = dict(tenant=site["tenant"],namespace=ns,model=model,service=service,
                  epoch=request["epoch"],auto_apply=False)
    if request["mode"] == "adopt":
        url = request["endpoint"]
        target = urlsplit(url)
        if (target.scheme != "https" or not target.hostname or target.username is not None
                or target.query or target.fragment or url != site["routes"].get(model)):
            raise PermissionError("endpoint not approved")
        return dict(common,route=url,secret_ref=name(site["secret_ref"]),objects=[])
    if request["mode"] != "deploy":
        raise ValueError("unknown mode")
    engine = request["engine"]
    spec = site["engines"][engine]
    image = spec["image"]
    revision = name(request["revision"])
    replicas, tp = request["replicas"], request["tp"]
    if (any(type(n) is not int or n<1 for n in (replicas,tp))
            or tp > site["per_node"] or replicas*tp > site["free"]-site["reserve"]):
        raise ValueError("cannot fit while retaining active and protected capacity")
    if site["volatile"] is not False:
        raise PermissionError("defer rollout until capacity stabilizes")
    labels = {"app":service,"revision":revision}
    container = dict(name="engine",image=image,ports=[dict(containerPort=8000)],
                     readinessProbe=dict(httpGet=dict(path="/health",port=8000),periodSeconds=2),
                     securityContext=dict(allowPrivilegeEscalation=False,capabilities=dict(drop=["ALL"])))
    pod = dict(containers=[container],automountServiceAccountToken=False,
               nodeSelector=spec["selector"],terminationGracePeriodSeconds=30)
    if engine == "cpu-test":
        if ns!="serving-lab" or image!="ops-fixture:ci" or tp!=1:
            raise ValueError("test only")
        container.update(imagePullPolicy="Never",env=[dict(name="REVISION",value=revision)],
                         resources=dict(requests=dict(cpu="100m",memory="64Mi"),
                                        limits=dict(cpu="500m",memory="128Mi")))
    else:
        if engine not in ("vllm-ascend","sglang") or not re.fullmatch(
                r"[a-z0-9./:_-]+@sha256:[0-9a-f]{64}",image):
            raise ValueError("unknown backend or mutable image")
        device = spec["resource"]
        if not re.fullmatch(r"[a-z0-9.-]+/[A-Za-z0-9.-]+",device) or not spec["selector"]:
            raise ValueError("device resource and placement required")
        pod["volumes"] = [dict(name="weights",persistentVolumeClaim=dict(
            claimName=name(site["models"][model]),readOnly=True))]
        container["volumeMounts"] = [dict(name="weights",mountPath="/weights",readOnly=True)]
        units = {device:str(tp)}
        container["resources"] = dict(requests=units,limits=units)
        # The approved image supplies the accelerator runtime and entry point.
        command = (["vllm","serve","/weights","--tensor-parallel-size",str(tp)]
                   if engine=="vllm-ascend" else
                   ["python3","-m","sglang.launch_server","--model-path","/weights","--tp",str(tp)])
        container["command"] = command+["--host","0.0.0.0","--port","8000","--served-model-name",model]
    deployment = dict(apiVersion="apps/v1",kind="Deployment",
        metadata=dict(namespace=ns,name=name(service+"-"+revision)),
        spec=dict(replicas=replicas,selector=dict(matchLabels=labels),
                  template=dict(metadata=dict(labels=labels),spec=pod)))
    route = dict(apiVersion="v1",kind="Service",metadata=dict(namespace=ns,name=service),
                 spec=dict(type="ClusterIP",selector=labels,ports=[dict(port=8000,targetPort=8000)]))
    return dict(common,objects=[deployment,route])


def decision(site, plan, revision, observations):
    """Only a review candidate can survive. This function cannot approve a release."""
    if (site["tenant"] != plan["tenant"] or site["namespace"] != plan["namespace"]
            or site["epoch"] != plan["epoch"] or site["mode"] != "auto"
            or site["security"] != "clear" or site["volatile"] is not False):
        return "rollback"
    if (not plan["objects"] or plan["objects"][1]["spec"]["selector"]["revision"] != revision
            or len(observations) < 2 or any(r.get("revision") != revision
            or r.get("label") != expected for r,expected in observations)):
        return "rollback"
    return "review"


if __name__=="__main__":
    site,request = [json.loads(Path(p).read_text()) for p in sys.argv[1:]]
    print(json.dumps(compile_plan(site,request),indent=2))
