"""Offline launch smoke tests: no real Telegram, supplier, payment, or posts."""
import json
import tempfile
import threading
import time
import unittest
import sqlite3
from urllib.request import Request,urlopen
from urllib.error import HTTPError
from unittest.mock import Mock
import main, delivery, telegram_webhook, cj_watch, cj_import
from unittest.mock import patch
from catalog_web import make_http
import test_main
from test_main import FakeTelegram

class LaunchTests(unittest.TestCase):
    setUp=test_main.ShopTest.setUp
    tearDown=test_main.ShopTest.tearDown
    msg=test_main.ShopTest.msg
    click=test_main.ShopTest.click

    def test_dtd_cargo_setup_idempotent_private_and_safe(self):
        address = "Test warehouse, recipient and code TEST123"
        self.app.set_setting("cj:tariff", json.dumps({"cargo":"8", "domestic":"0", "margin":"25"}))
        self.app.set_setting("cj:warehouse", "ok")
        with patch("cj_import.Client.request", side_effect=AssertionError("No calls")):
            self.assertTrue(cj_import.configure_cargo(self.app, address))
            self.assertEqual(self.app.setting("cj:warehouse:address"), address)
            self.assertEqual(self.app.setting("cj:warehouse"), "off")
            self.assertEqual(self.app.setting("cj:tariff"), "{}")
            self.assertEqual(self.app.setting("cj:margin"), "25")
            self.assertEqual(self.app.setting("cj:cargo:rate"), "9.49")
            self.click(4, "manage:37")
            self.assertNotIn(address, str(self.api.actions[-1]))
            self.click(1, "manage:26")
            self.assertIn("$9.49/kg", self.api.actions[-1][1]["text"])
            self.assertIn("CJ’dan avtomatik", self.api.actions[-1][1]["text"])
            self.click(1, "manage:37")
            self.assertIn(address, self.api.actions[-1][1]["text"])
            self.click(1, "manage:36")
            self.msg(1, "9.49")
            config=json.loads(self.app.setting("cj:tariff"))
            self.assertEqual(config, {})
            self.assertEqual(self.app.setting("cj:cargo:rate"), "9.49")
            self.click(1, "manage:38")
            self.assertEqual(self.app.setting("cj:warehouse"), "ok")
            self.assertFalse(cj_import.configure_cargo(self.app, address))
            self.assertEqual(self.app.setting("cj:warehouse"), "ok")
            self.assertEqual(json.loads(self.app.setting("cj:tariff")), config)

    def test_pricing_default_once_then_owner_can_change_without_scan(self):
        self.app.set_setting("cj:margin","30")
        self.app.set_setting("cj:tariff",json.dumps({"cargo":"9.49","domestic":"0","margin":"30"}))
        self.app.set_setting("cj:next","12345")
        self.assertTrue(cj_import.configure_pricing_v2(self.app))
        self.assertEqual(self.app.setting("cj:margin"),"20")
        self.assertEqual(json.loads(self.app.setting("cj:tariff"))["margin"],"20")
        self.msg(1,"/cjmargin 10")
        self.assertFalse(cj_import.configure_pricing_v2(self.app))
        self.assertEqual(self.app.setting("cj:margin"),"10")
        self.assertEqual(self.app.setting("cj:next"),"12345")

    def test_cart_delivery_survives_restart_and_payments(self):
        for name in ("Palto","Shim"):
            self.msg(1,f"/add\n{name}\n250000\nM\nQora")
        self.msg(4,"/start w1_1-0-0-1_2-0-0-2")
        self.click(4,f"webok:{self.sequence}")
        rows=self.db.execute("SELECT * FROM orders ORDER BY id").fetchall()
        self.assertEqual(len(rows),2)
        anchor=rows[0]["id"]
        self.click(5,f"deliv:{anchor}")
        self.assertFalse(delivery.pending(self.app,5))
        self.click(4,f"deliv:{anchor}")
        self.msg(4,"abc")
        self.assertEqual(delivery.pending(self.app,4)["step"],"phone")
        self.msg(4,"+998 90 123 45 67")
        self.assertEqual(delivery.pending(self.app,4)["step"],"address")
        self.app=main.Shop(self.db,self.api,1,"@test_channel","DonWearTestBot")
        self.msg(4,"Toshkent shahri, test tuman, test manzil 1")
        for row in rows:
            self.assertIn("+998901234567",self.app.setting(f"fulfill:delivery:{row['id']}"))
        self.assertFalse(delivery.pending(self.app,4))
        self.click(4,f"apayok:{anchor}:1")
        self.assertEqual(self.db.execute("SELECT payment FROM orders WHERE id=?",(anchor,)).fetchone()[0],"pending")
        self.click(1,f"apay:{anchor}:1")
        self.assertIn("apayok",str(self.api.actions[-1]))
        self.click(1,f"apayok:{anchor}:1")
        self.assertEqual(self.db.execute("SELECT payment FROM orders WHERE id=?",(anchor,)).fetchone()[0],"paid")
        self.msg(4,f"/cancel {anchor}")
        self.assertEqual(self.db.execute("SELECT status FROM orders WHERE id=?",(anchor,)).fetchone()[0],"yangi")
        self.click(1,f"apayok:{anchor}:2")
        self.assertEqual(self.db.execute("SELECT payment FROM orders WHERE id=?",(anchor,)).fetchone()[0],"refunded")
        self.msg(4,"/myorders")
        self.assertIn("Qaytarildi",self.api.actions[-1][1]["text"])

    def test_pause_stale_cart_and_bundle(self):
        for n in range(1,5):
            self.msg(1,f"/add\nTest {n}\n250000\nM\nQora")
            if n<4:
                self.app.set_setting(f"cj:product:{n}",json.dumps({"pid":f"P{n}","vid":f"V{n}","supplier":{"usd":"10","grams":"500","option":"Black-M"}}))
                self.app.set_setting(f"cj:bundle-member:{n}","4")
        self.app.set_setting("cj:bundle:4",json.dumps({"component_ids":[1,2,3]}))
        self.msg(4,"/start w1_1-0-0-1_4-0-0-1")
        nonce=self.sequence
        client=Mock()
        def inspect(pid):
            n=int(pid[1:])
            return {"availability":"found","variants":{f"V{n}":{"usd":"10","grams":"500","option":"Black-M","cn_zero":n==1}}}
        client.inspect.side_effect=inspect
        cj_watch.run(self.app,client,100000)
        self.assertIsNone(self.app.product(1))
        self.assertIsNone(self.app.product(4))
        self.click(4,f"webok:{nonce}")
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM orders").fetchone()[0],0)
        self.click(1,"aresumeok:1")
        self.assertIsNone(self.app.product(1))
        self.click(1,"aresumeok:4")
        self.assertIsNone(self.app.product(4))
        client.inspect.side_effect=lambda pid:{"availability":"found","variants":{"V"+pid[1:]:{"usd":"10","grams":"500","option":"Black-M"}}}
        cj_watch.run(self.app,client,120000)
        self.assertIsNone(self.app.product(1))
        self.click(1,"aresumeok:1")
        self.click(1,"aresumeok:4")
        self.assertIsNotNone(self.app.product(4))

class WebhookTests(unittest.TestCase):
    def test_cj_cap_stops_real_requests(self):
        client=cj_import.Client("test")
        client.token="test-token"
        with patch.dict("os.environ",{"DONWEAR_DATABASE_URL":"test"}),patch("cj_import.reserve_cj_call",return_value=False),patch.object(client.opener,"open") as network:
            with self.assertRaises(cj_import.CJQuotaError):
                client.search("coat")
            network.assert_not_called()

    def test_registration_and_no_pending_drop(self):
        api=Mock()
        api.call.side_effect=[{"url":""},True,{"url":"https://example.com/telegram/webhook","pending_update_count":0}]
        telegram_webhook.register(api,"https://example.com","fake-secret")
        kwargs=api.call.call_args_list[1].kwargs
        self.assertEqual(kwargs["max_connections"],1)
        self.assertFalse(kwargs["drop_pending_updates"])
        self.assertEqual(kwargs["secret_token"],"fake-secret")
        api=Mock()
        api.call.return_value={"url":"https://unrelated.example.com"}
        with self.assertRaises(RuntimeError): telegram_webhook.register(api,"https://example.com","fake-secret")
        self.assertEqual(api.call.call_count,1)

    def test_http_authenticated_inbox_replay_and_ui_state(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=tmp+"/local.db"
            def db_factory():
                db=sqlite3.connect(path)
                db.row_factory=sqlite3.Row
                return db
            db=db_factory()
            api=FakeTelegram()
            shop=main.Shop(db,api,1,"@test_channel","TestBot")
            inbox=telegram_webhook.Inbox(None,"test-token",db_factory)
            server=make_http(path,port=0,inbox=inbox)
            thread=threading.Thread(target=server.serve_forever,daemon=True); thread.start()
            endpoint=f"http://127.0.0.1:{server.server_port}/telegram/webhook"
            def post(obj,secret):
                req=Request(endpoint,data=json.dumps(obj).encode(),headers={"X-Telegram-Bot-Api-Secret-Token":secret,"Content-Type":"application/json"})
                try:
                    with urlopen(req,timeout=5) as r:return r.status
                except HTTPError as e: return e.code
            def update(n,text,uid=1):
                return {"update_id":n,"message":{"from":{"id":uid},"chat":{"id":uid,"type":"private"},"text":text}}
            try:
                event=update(100,"/start")
                self.assertEqual(post(event,"wrong"),403)
                self.assertEqual(post({"update_id":"wrong"},inbox.secret),400)
                self.assertEqual(post(event,inbox.secret),200)
                self.assertEqual(post(event,inbox.secret),200)
                self.assertEqual(db.execute("SELECT COUNT(*) FROM telegram_inbox").fetchone()[0],1)
                inbox.process(shop,main.TelegramError)
                n=len(api.actions)
                self.assertEqual(post(event,inbox.secret),200)
                inbox.process(shop,main.TelegramError)
                self.assertEqual(len(api.actions),n)
                self.assertIsNone(db.execute("SELECT payload FROM telegram_inbox").fetchone()[0])
                # Admin input and customer support survive restart; messages are only mocked.
                self.assertEqual(post(update(101,"/cjmargin"),inbox.secret),200)
                inbox.process(shop,main.TelegramError)
                db.close();db=db_factory()
                shop=main.Shop(db,api,1,"@test_channel","TestBot")
                self.assertEqual(post(update(102,"35"),inbox.secret),200)
                inbox.process(shop,main.TelegramError)
                self.assertEqual(shop.setting("cj:margin"),"35")
            finally:
                server.shutdown();server.server_close();db.close()
