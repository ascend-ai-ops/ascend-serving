from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import sqlite3
import tempfile
import unittest
from proxy import setup,open_window,reserve,recover
from settlement import record,renew


class Settlement(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path=tmp.name+"/ledger"
        db=self.db=sqlite3.connect(self.path)
        self.addCleanup(db.close)
        setup(db)
        open_window(db,"w",5,10**10)
        reserve(db,dict(window="w",id="1",tenant="blue",epoch=5,model="dispatch",
                        protected=False,edge="edge-a",text="fiber alarm"))
        recover(db)
        self.proof=["w/1",db.execute("SELECT ticket FROM attempts").fetchone()[0],"stable","repair"]

    def test_unknown(self):
        self.assertEqual(renew(self.db,"w",6,10**9),"pending")
        self.assertEqual(record(self.db,["w/1","foreign","stable","repair"]),"denied")
        self.assertEqual(renew(self.db,"w",6,10**9),"pending")

    def test_race(self):
        def replay(i):
            with closing(sqlite3.connect(self.path)) as db:
                return record(db,self.proof)
        with ThreadPoolExecutor(max_workers=6) as pool:
            outcomes=list(pool.map(replay,range(24)))
        self.assertEqual(outcomes.count("posted"),1)
        self.assertEqual(outcomes.count("duplicate"),23)
        self.assertEqual(self.db.execute("SELECT sum(units) FROM usage").fetchone(),(1,))
        for epoch in (True,5,7):
            self.assertEqual(renew(self.db,"w",epoch,10**9),"denied")
        self.assertEqual(renew(self.db,"w",6,10**9),"renewed")
        self.assertEqual(renew(self.db,"w",6,10**9),"denied")

    def test_dispute(self):
        self.assertEqual(record(self.db,self.proof),"posted")
        self.assertEqual(record(self.db,self.proof[:-1]+["bill"]),"conflict")
        recover(self.db)
        self.assertEqual(record(self.db,self.proof),"frozen")
        self.assertEqual(renew(self.db,"w",6,10**9),"denied")
