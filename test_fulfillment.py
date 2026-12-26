import json
import time
import unittest
from unittest.mock import patch
import fulfillment
import test_main

class FulfilmentTests(unittest.TestCase):
    setUp=test_main.ShopTest.setUp
    tearDown=test_main.ShopTest.tearDown
    msg=test_main.ShopTest.msg
    click=test_main.ShopTest.click

    def add_cj(self):
        self.msg(1,"/add\nPalto\n250000\nM\nQora\nustki")
        pid="2411230857571612900"
        self.app.set_setting("cj:product:1",json.dumps({"pid":pid,"vid":"V1","name":"Coat Retro Gentleman Men's Clothing Wool Overcoat","sku":"CJTEST",
            "supplier":{"vid":"V1","option":"Black-M","sku":"CJTEST-M","usd":"64.68"}}))
        return pid

    def order(self):
        self.msg(4,"/start w1_1-0-0-2")
        self.click(4,f"webok:{self.sequence}")
        return self.db.execute("SELECT * FROM orders").fetchone()

    def test_flow_exact_url_and_private_state(self):
        pid=self.add_cj()
        with patch("cj_import.Client.request",side_effect=AssertionError("No CJ calls")),patch("cj_ai.Client.generate",side_effect=AssertionError("No AI calls")):
            row=self.order()
            oid=row["id"]
            self.assertEqual(row["quantity"],2)
            self.assertTrue(any(f"aorder:{oid}" in str(p) for _,p in self.api.actions if p.get("chat_id")==1))
            self.click(4,f"aorder:{oid}")
            self.assertNotIn(pid,str(self.api.actions[-1]))
            self.click(1,f"aorder:{oid}")
            msg=self.api.actions[-1][1]
            self.assertIn("Black-M",msg["text"])
            self.assertIn("CJTEST-M",msg["text"])
            self.assertIn("500 000",msg["text"])
            self.assertIn(f"https://cjdropshipping.com/product/coat-retro-gentleman-mens-clothing-wool-overcoat-p-{pid}.html",str(msg["reply_markup"]))
            self.assertNotIn("acjref",str(msg["reply_markup"]))
            self.click(1,f"astatus:{oid}:0")
            self.assertEqual(self.db.execute("SELECT status FROM orders").fetchone()[0],"yangi")
            self.click(1,f"acjcost:{oid}")
            self.msg(1,"400000")
            self.click(1,f"astatus:{oid}:0")
            self.assertIn("acjref",str(self.api.actions[-1]))
            self.click(4,f"acjref:{oid}")
            self.assertIsNone(self.app.panel_step)
            self.click(1,f"acjtrack:{oid}")
            self.assertIsNone(self.app.panel_step)
            self.click(1,f"acjref:{oid}")
            self.assertIsNone(self.app.panel_step)
            self.click(4,f"apayok:{oid}:1")
            self.assertEqual(self.db.execute("SELECT payment FROM orders").fetchone()[0],"pending")
            self.click(1,f"apay:{oid}:1")
            self.click(1,f"apayok:{oid}:1")
            self.msg(4,f"/delivery {oid} 998901234567 Toshkent")
            self.click(1,f"acjref:{oid}")
            self.msg(1,"invalid !")
            self.assertEqual(self.app.panel_step,("cjref",oid))
            self.msg(1,"CJ12345")
            self.click(1,f"acjtrack:{oid}")
            self.msg(1,"TRACK-123, TRACK-456")
            self.click(1,f"acost:{oid}")
            self.msg(1,"400000")
            self.assertIn("100 000",self.api.actions[-1][1]["text"])
            self.assertIn("TRACK-123",self.api.actions[-1][1]["text"])
            self.assertEqual(fulfillment.state(self.app,oid),{"order_ref":"CJ12345","tracking":"TRACK-123, TRACK-456"})
            self.assertEqual(self.db.execute("SELECT status FROM orders").fetchone()[0],"qabul")
            self.db.execute("DELETE FROM settings WHERE key=?",(f"fulfill:delivery:{oid}",))
            self.msg(5,f"/delivery {oid} 998901234567 wrong")
            self.assertFalse(self.app.setting(f"fulfill:delivery:{oid}"))
            self.msg(4,f"/delivery {oid} 998901234567 Toshkent")
            self.click(1,f"aorder:{oid}")
            self.assertIn("998901234567",self.api.actions[-1][1]["text"])
            self.msg(4,"/myorders")
            self.assertNotIn("TRACK-123",self.api.actions[-1][1]["text"])
            self.assertNotIn("998901234567",self.api.actions[-1][1]["text"])
            # Snapshot is independent of subsequent changes to the imported catalog record.
            self.app.set_setting("cj:product:1","{}")
            self.assertEqual(fulfillment.order_source(self.app,row)[0]["pid"],pid)

    def test_bundle_links_and_incomplete_sources(self):
        for n in range(1,4):
            self.msg(1,f"/add\nKiyim {n}\n200000\nM\nQora\nustki")
            self.app.set_setting(f"cj:product:{n}",json.dumps({"pid":f"P{n}","vid":f"V{n}","name":f"Men coat {n}","supplier":{"vid":f"V{n}","option":"Black-M","usd":"10"}}))
        self.msg(1,"/add\nKomplekt\n570000\nM / M / 42\nQora / Qora / Oq\nlook")
        self.app.set_setting("cj:bundle:4",json.dumps({"component_ids":[1,2,3]}))
        items=fulfillment.source(self.app,4,"M / M / 42","Qora / Qora / Oq")
        self.assertEqual([i["pid"] for i in items],["P1","P2","P3"])
        self.assertEqual(fulfillment.source(self.app,4,"L","Qora / Qora / Oq"),[])
        self.app.set_setting("cj:product:3","{}")
        self.assertEqual(fulfillment.source(self.app,4,"M / M / 42","Qora / Qora / Oq"),[])
        self.assertIsNone(fulfillment.product_url({"pid":"../evil","name":"bad"}))

    def test_reminder_bounded_and_manual_product(self):
        self.msg(1,"/add\nOddiy kiyim\n250000\nM\nQora")
        row=self.order()
        self.click(1,f"aorder:{row['id']}")
        self.assertIn("CJ manbasi bog‘lanmagan",self.api.actions[-1][1]["text"])
        now=int(time.time())
        self.db.execute("UPDATE orders SET created=?",(now-8000,))
        self.db.commit()
        fulfillment.remind(self.app,now)
        fulfillment.remind(self.app,now+1800)
        notices=[p for m,p in self.api.actions if m=="sendMessage" and "Ko‘rib chiqilmagan" in p.get("text","")]
        self.assertEqual(len(notices),1)
        self.assertEqual(notices[0]["chat_id"],1)
        self.msg(1,f"/status {row['id']} qabul")
        fulfillment.remind(self.app,now+90000)
        self.assertEqual(len([p for _,p in self.api.actions if "Ko‘rib chiqilmagan" in p.get("text","")]),1)

    def test_persistent_order_survives_notification_failure(self):
        self.app.persistent=True
        self.app.relay=True
        self.add_cj()
        # Simulate hosted path with a temporary DB: reserve notice after durable order.
        product=self.db.execute("SELECT id FROM products").fetchone()["id"]
        self.msg(4,"/start w1_"+str(product)+"-0-0-1")
        nonce=self.sequence
        real=self.api.call
        def fail_notice(method,**params):
            if method=="sendMessage" and params.get("chat_id")==1:
                raise test_main.TelegramError(403)
            return real(method,**params)
        self.api.call=fail_notice
        self.click(4,f"webok:{nonce}")
        self.assertEqual(self.db.execute("SELECT count(*) FROM orders").fetchone()[0],1)
        self.api.call=real
        self.click(4,f"webok:{nonce}")
        self.assertEqual(self.db.execute("SELECT count(*) FROM orders").fetchone()[0],1)
        row=self.db.execute("SELECT * FROM orders").fetchone()
        self.assertTrue(fulfillment.order_source(self.app,row))
