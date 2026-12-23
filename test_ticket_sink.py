from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from ticket_sink import create,connect,fence,handle,request


class Receiver(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name)/"db"
        self.orders = [["blue",project,str(i),1,"v1","pump","inference"]
                       for project in ("desk","other") for i in range(3)]
        self.store = create(self.path,self.orders,{("blue","desk","1"):"lost_after",
                                                 ("blue","desk","2"):"lost_before"})

    def call(self,i,write=True):
        return request(self.path,self.store,self.orders[i],write)

    def test_lost_replies_and_scope(self):
        self.assertIsNone(self.call(1))
        self.assertIsNone(self.call(2))
        self.assertEqual(self.call(2,False)["status"],"unknown")
        seal = fence(self.path,self.store,["blue","desk",1])
        self.assertEqual(seal,fence(self.path,self.store,["blue","desk",1]))
        self.assertEqual(self.call(1,False)["status"],"present")
        self.assertEqual(self.call(2,False)["status"],"absent")
        for i in range(3):
            self.assertEqual(self.call(i)["status"],"closed")
        self.assertEqual(self.call(3)["status"],"created")

    def test_competing_clients(self):
        with ThreadPoolExecutor(6) as pool:
            results = list(pool.map(self.call,[0]*12))
        self.assertEqual(sum(r["status"]=="created" for r in results),1)
        self.assertEqual({r["ticket"] for r in results},{1})
        for i in (0,1,2,3,4,5,6):
            order = list(self.orders[0])
            order[i] = 2 if i==3 else "changed"
            self.assertEqual(handle(self.path,self.store,order,True)["status"],"conflict")

    def test_restore_checks(self):
        self.call(0)
        fence(self.path,self.store,["blue","desk",1])
        with closing(connect(self.path)) as db,db:
            db.execute("DELETE FROM tickets")
        self.assertEqual(self.call(0,False)["status"],"inconsistent")
        with self.assertRaises(ValueError):
            fence(self.path,self.store,["blue","desk",1])
        with self.assertRaises(FileExistsError):
            create(self.path,self.orders)
