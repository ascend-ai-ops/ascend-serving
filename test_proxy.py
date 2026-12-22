from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from tempfile import TemporaryDirectory
import sqlite3
import unittest
from proxy import cut,open_window,reserve,setup


class ProxyTest(unittest.TestCase):
    def setUp(self):
        tmp=TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path=tmp.name+"/test.db"
        self.db=sqlite3.connect(self.path)
        self.addCleanup(self.db.close)
        setup(self.db)
        open_window(self.db,"test",5,60_000_000_000)

    def call(self,i,**changes):
        body=dict(tenant="blue",id=str(i),model="dispatch",protected=False,
                  window="test",epoch=5,edge="edge-a",text="fiber alarm")
        with closing(sqlite3.connect(self.path)) as db:
            return reserve(db,dict(body,**changes))

    def test_shared_cap(self):
        with ThreadPoolExecutor(max_workers=8) as pool:
            results=list(pool.map(lambda i:self.call(i%60,edge="edge-b" if i>=60 else "edge-a"),range(120)))
        self.assertEqual(results.count("duplicate"),60)
        self.assertEqual(results.count("next"),3)
        self.assertEqual(len(cut(self.db,"test")),3)

    def test_manual(self):
        for i in range(20):
            self.call(i,protected=i==9)
        self.assertEqual(cut(self.db,"test"),[("19",)])
        for i in range(20,41):
            self.assertEqual(self.call(i),"stable")
        for field,value in dict(epoch=6,model="other",tenant="red",protected=1,text="conflict").items():
            with self.assertRaises(PermissionError):
                self.call(1,**{field:value})
        with self.assertRaises(sqlite3.IntegrityError):
            open_window(self.db,"test",5,1)

    def test_restart(self):
        from proxy import recover
        for i in range(10):
            self.call(i)
        with closing(sqlite3.connect(self.path)) as other:
            recover(other)
            recover(other)
        self.assertEqual(self.call(9,edge="edge-b"),"duplicate")
        self.assertEqual(self.db.execute("SELECT state FROM windows").fetchone(),("hold",))
        for i in range(10,30):
            self.assertEqual(self.call(i),"stable")
        self.assertEqual(self.db.execute("SELECT request FROM calls WHERE route='next' AND ended IS NULL").fetchall(),[("9",)])

    def test_missing_volume_and_manual(self):
        from proxy import recover
        cut(self.db,"test")
        before=self.db.execute("SELECT * FROM windows").fetchall()
        recover(self.db)
        self.assertEqual(before,self.db.execute("SELECT * FROM windows").fetchall())
        with closing(sqlite3.connect(":memory:")) as db:
            recover(db)
            with self.assertRaises(PermissionError):
                reserve(db,dict(tenant="blue",id="1",model="dispatch",protected=False,
                                window="test",epoch=5,edge="edge-a",text="fiber alarm"))
