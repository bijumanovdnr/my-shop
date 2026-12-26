import json
import sqlite3
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path

from catalog_web import make_http
from main import Shop
import test_main
import web_orders


class WebOrderTest(unittest.TestCase):
    setUp=test_main.ShopTest.setUp
    tearDown=test_main.ShopTest.tearDown
    msg=test_main.ShopTest.msg
    click=test_main.ShopTest.click
    add=test_main.ShopTest.add
    def test_two_web_lines_send_exact_variants_quantity_once(self):
        self.msg(1, "/add\nKurtka\n270000\nM,L\nQora, Oq\nustki")
        self.msg(1, "/add\nShim\n195000\nM,L\nQora, Oq\npastki")
        self.msg(4, "/start w1_1-1-0-2_2-0-1-1")
        n = self.sequence
        self.assertIn("735", self.api.actions[-1][1]["text"])
        self.click(5, f"webok:{n}")  # another customer cannot confirm this draft
        self.assertEqual(self.db.execute("SELECT count(*) FROM orders").fetchone()[0], 0)
        self.click(4, f"webok:{n}")
        self.click(4, f"webok:{n}")
        rows = self.db.execute("SELECT uid,title,price,size,color,quantity FROM orders ORDER BY id").fetchall()
        self.assertEqual([tuple(x) for x in rows], [
            (4, "Kurtka", 270000, "L", "Qora", 2), (4, "Shim", 195000, "M", "Oq", 1)])
        notifications = [p for _,p in self.api.actions if p.get("chat_id")==1 and "Saytdan yangi" in p.get("text","")]
        self.assertEqual(len(notifications),1)
        self.assertIn("#1",self.api.actions[-1][1]["text"])
        self.assertIn("#2",self.api.actions[-1][1]["text"])

    def test_stale_price_cannot_be_confirmed(self):
        self.add()
        self.msg(4, "/start w1_1-0-0-1")
        n = self.sequence
        with self.db:
            self.db.execute("UPDATE products SET price=1 WHERE id=1")
        self.click(4, f"webok:{n}")
        self.assertIn("o‘zgardi", self.api.actions[-1][1]["text"])
        self.assertEqual(self.db.execute("SELECT count(*) FROM orders").fetchone()[0], 0)

    def test_invalid_repeated_or_unavailable_items_not_accepted(self):
        self.add()
        for ref in ("w1_1-0-0-1_1-0-0-1", "w1_2-0-0-1", "w1_1-9-0-1", "w1_1-0-0-9"):
            self.msg(4, "/start "+ref)
            self.assertIn("mavjud emas", self.api.actions[-1][1]["text"])
        self.assertEqual(self.db.execute("SELECT count(*) FROM web_drafts").fetchone()[0], 0)

    def test_v2_db_order_survives_migration_and_reload(self):
        old=sqlite3.connect(":memory:")
        old.executescript("""
        CREATE TABLE orders(id INTEGER PRIMARY KEY,uid INTEGER NOT NULL,product INTEGER NOT NULL,
          title TEXT NOT NULL,price INTEGER NOT NULL,size TEXT NOT NULL,color TEXT NOT NULL,
          status TEXT NOT NULL DEFAULT 'yangi',nonce INTEGER NOT NULL,UNIQUE(uid,nonce));
        INSERT INTO orders VALUES(17,4,2,'Eski buyurtma',220000,'M','Oq','qabul',123);
        """)
        try:
            Shop(old,self.api,1,"@test_channel","DonWearTestBot")
            Shop(old,self.api,1,"@test_channel","DonWearTestBot")
            self.assertEqual(tuple(old.execute("SELECT id,title,status,quantity FROM orders").fetchone()),
                             (17, "Eski buyurtma","qabul",1))
        finally:
            old.close()


class PublicHTTPTest(unittest.TestCase):
    def test_site_and_catalog_are_read_only_and_exclude_private_fields(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/"test.sqlite3"
            db=sqlite3.connect(path)
            from test_main import FakeTelegram
            shop=Shop(db,FakeTelegram(),1,"@test_channel","DonWearTestBot")
            for i,title in enumerate(("Kofta","Yashirin"),start=1):
                shop.handle({"update_id":i,"message":{"chat":{"type":"private","id":1},"from":{"id":1},
                    "text":f"/add\n{title}\n250000\nM,L\nOq\nustki"}})
            with db:
                db.execute("UPDATE products SET active=0 WHERE id=2")
            with db:
                db.execute("UPDATE products SET photo=? WHERE id=1",("private-file-id",))
            shop.set_setting("gallery:1",json.dumps(["private-gallery-"+str(i) for i in range(9)]))
            shop.set_setting("colorphotos:1",json.dumps({"0":9}))
            server=make_http(path,port=0,username="DonWearTestBot",channel="@test_channel",api=FakeTelegram())
            th=threading.Thread(target=server.serve_forever,daemon=True)
            th.start()
            url=f"http://127.0.0.1:{server.server_address[1]}"
            try:
                with urllib.request.urlopen(url+"/") as r:
                    self.assertIn(b"Sevimlilar",r.read())
                    self.assertIn("object-src 'none'",r.headers["Content-Security-Policy"])
                with urllib.request.urlopen(url+"/api/catalog") as r:
                    body=json.load(r)
                self.assertEqual(body["season"],"winter")
                shop.set_setting("cj:season","spring")
                with urllib.request.urlopen(url+"/api/catalog") as r:
                    self.assertEqual(json.load(r)["season"],"spring")
                for name in ("winter","spring","summer","autumn"):
                    with urllib.request.urlopen(url+"/season/"+name+".jpg") as r:
                        self.assertEqual(r.headers["Content-Type"],"image/jpeg")
                        self.assertTrue(r.read().startswith(b"\xff\xd8"))
                self.assertEqual(len(body["products"]),1)
                self.assertEqual(body["products"][0]["title"],"Kofta")
                self.assertNotIn("source",body["products"][0])
                self.assertEqual(body["products"][0]["color_photos"],{"0":9})
                self.assertEqual(body["products"][0]["gallery"][-1],"/photo/1/9")
                self.assertNotIn("private-file-id",json.dumps(body))
                self.assertNotIn("private-gallery",json.dumps(body))
                for route in ("/orders","/../main.py","/.env","/photo/2"):
                    with self.assertRaises(urllib.error.HTTPError) as caught:
                        urllib.request.urlopen(url+route)
                    self.assertEqual(caught.exception.code,404)
            finally:
                server.shutdown();server.server_close();db.close()


if __name__ == "__main__":
    unittest.main()

