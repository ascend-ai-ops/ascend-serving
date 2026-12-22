import sqlite3
import unittest
from canary import Window, preview
from test_serving import load


class GuardTest(unittest.TestCase):
    def setUp(self):
        self.db=sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        self.site=load("site")
        self.req=dict(load("deploy"),revision="next")
        self.obs=[dict(revision="next",label=v) for v in ("repair","bill")]

    def create(self):
        return Window(self.db,"round",self.site,self.req,self.obs,100)

    def test_preflight(self):
        self.assertEqual(preview(self.site,self.req)["objects"][1]["metadata"]["name"],"assistant-next")
        self.obs[1]=self.obs[0]
        window=self.create()
        self.assertEqual({window.reserve(self.site,i,False,i) for i in range(1,21)},{"stable"})

    def test_cap_and_protected(self):
        window=self.create()
        routed=[]
        for i in range(1,61):
            if window.reserve(self.site,i,i==10,i)=="next":
                routed.append(i)
                window.confirm(i,self.obs[0],"repair")
        self.assertEqual(routed,[20,30,40])

    def test_restart(self):
        w=self.create()
        for i in range(1,11):
            w.reserve(self.site,i,False,1)
        w=self.create()
        with self.assertRaises(ValueError):
            w.reserve(self.site,10,False,2)
        for i in range(11,21):
            self.assertEqual(w.reserve(self.site,i,False,2),"stable")
        self.assertEqual(w._state()[2],"uncertain")
        with self.assertRaises(PermissionError):
            Window(self.db,"round",self.site,self.req,self.obs,200)

    def test_revoke_and_expiry(self):
        for i,(k,v) in enumerate(dict(mode="manual",epoch=6,security="hold",volatile=True,free=0).items()):
            w=Window(self.db,str(i),self.site,self.req,self.obs,100)
            for seq in range(1,21):
                site=dict(self.site,**{k:v}) if seq==10 else self.site
                self.assertEqual(w.reserve(site,seq,False,1),"stable")
        w=self.create()
        for seq in range(1,11):
            self.assertEqual(w.reserve(self.site,seq,False,100),"stable")
