import json
from pathlib import Path
import unittest
from serving import compile_plan

def load(file):
    return json.loads(Path(__file__).with_name(file+".json").read_text())

class Test(unittest.TestCase):
    def test_adopt(self):
        site,req=load("site"),load("adopt")
        plan=compile_plan(site,req)
        self.assertEqual(plan["objects"],[])
        self.assertFalse(plan["auto_apply"])
        for key,value in dict(tenant="red",epoch=4,endpoint="https://wrong.invalid").items():
            with self.assertRaises(PermissionError):
                compile_plan(site,dict(req,**{key:value}))

    def test_guard(self):
        req,site=load("deploy"),load("site")
        for key,val in dict(mode="manual",security="hold",volatile=True,free=1).items():
            with self.assertRaises((PermissionError,ValueError)):
                compile_plan(dict(site,**{key:val}),req)

    def test_accelerators(self):
        req,site=load("deploy"),load("site")
        for engine in ("vllm-ascend","sglang"):
            site["engines"][engine]=dict(image="example.invalid/test@sha256:"+"a"*64,
              resource="example.invalid/npu",selector={"pool":"npu"})
            plan=compile_plan(site,dict(req,engine=engine))
            dep,svc=plan["objects"]
            pod=dep["spec"]["template"]["spec"]
            self.assertEqual(svc["spec"]["selector"],dep["spec"]["selector"]["matchLabels"])
            self.assertTrue(pod["volumes"][0]["persistentVolumeClaim"]["readOnly"])
            self.assertEqual(pod["containers"][0]["resources"]["limits"],{"example.invalid/npu":"1"})
            site["engines"][engine]["image"]="example.invalid/latest"
            with self.assertRaises(ValueError):
                compile_plan(site,dict(req,engine=engine))

    def test_quality_and_revocation(self):
        from serving import decision
        site,req=load("site"),load("deploy")
        plan=compile_plan(site,req)
        good=[(dict(label=x,revision="stable"),x) for x in ["repair","bill"]]
        self.assertEqual(decision(site,plan,"stable",good),"review")
        for k,v in dict(security="hold",epoch=6,mode="manual",volatile=True).items():
            self.assertEqual(decision(dict(site,**{k:v}),plan,"stable",good),"rollback")
        self.assertEqual(decision(site,plan,"stable",good[:1]),"rollback")
        self.assertEqual(decision(site,plan,"stable",[(good[1][0],"repair"),good[1]]),"rollback")
