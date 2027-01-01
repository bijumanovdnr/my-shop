import hashlib,hmac,json,sqlite3,tempfile,time,threading,unittest,urllib.request,urllib.error
from urllib.parse import urlencode
from pathlib import Path
from unittest.mock import patch
from main import Shop, configure_bot, TelegramError
from test_main import FakeTelegram
import test_main
import simple_admin, web_admin, catalog_web

DATA={"title":"Klassik sviter","cost":"120000","sizes":"M,L","colors":"Qora","link":"https://buychina.uz/product/123"}
class SimpleTests(unittest.TestCase):
    msg=test_main.ShopTest.msg; click=test_main.ShopTest.click; channel_posts=test_main.ShopTest.channel_posts
    def setUp(self):
        self.db=sqlite3.connect(":memory:");self.api=FakeTelegram();self.app=Shop(self.db,self.api,1,"@test_channel","DonWearTestBot",simple=True);self.sequence=0
    def tearDown(self): self.db.close()
    def details(self,photo=True,data=None,mode="buychina"):
        d=DATA if data is None else data
        self.msg(1,"/panel")
        nonce=self.click(1,"manage:59")
        self.click(1,f"simple{'buy' if mode=='buychina' else 'free'}:{nonce}")
        for k in ("title","cost","sizes","colors"): self.msg(1,d[k])
        if d.get("link"): self.msg(1,d["link"])
        else: self.click(1,f"simpleskip:{nonce}")
        if photo:self.msg(1,"",photo=True)
        self.click(1,f"simplepreview:{nonce}")
        return nonce
    def test_free_entry_url_and_no_link(self):
        d=dict(DATA,mode="free",link="https://mobile.yangkeduo.com/goods.html?goods_id=123")
        self.app.set_setting("simple:cargo_kg","120000")
        self.assertEqual(simple_admin.quote(self.db,d)["normal"],120000)
        self.assertEqual(simple_admin.quote(self.db,d)["cargo"],0)
        with self.assertRaises(ValueError):
            simple_admin.quote(self.db,dict(d,cost="50000+500+0"))
        with patch("cj_import.request_refresh") as old:
            nonce=self.details(data=d,mode="free")
            self.assertEqual(self.app.add_wizard["stage"],"simple_confirm")
            self.click(1,f"simpleconfirm:{nonce}");self.click(1,f"simpleconfirm:{nonce}")
            old.assert_not_called()
        meta=json.loads(self.app.setting("manual:supplier:1"))
        self.assertEqual(meta["mode"],"free")
        self.assertIn(d["link"],meta["source"])
        self.assertNotIn(d["link"],str(self.channel_posts()))
        for _ in range(2):
            n=self.details(data=dict(d,link=""),mode="free")
            self.click(1,f"simpleconfirm:{n}")
        self.assertEqual(self.db.execute("SELECT count(*) FROM products").fetchone()[0],3)
        self.assertEqual(json.loads(self.app.setting("manual:supplier:2"))["source"],"Erkin")
        self.assertEqual(len(self.channel_posts()),3)
    def test_free_web_replay_and_validation(self):
        d=dict(DATA,mode="free",link="",nonce="0123456789abcdef",images=["fake"])
        with patch("web_admin.upload",return_value="image") as upload:
            a=web_admin.simple_create(self.db,d,None,1,lambda db,pid:self.app.publish_now(pid))
            b=web_admin.simple_create(self.db,d,None,1,lambda db,pid:self.app.publish_now(pid))
            self.assertEqual(a["id"],b["id"])
            self.assertEqual(upload.call_count,1)
        for link in ("http://example.com/item","https://a@b.com/a","https://example.com/a|b"):
            with self.assertRaises(ValueError): simple_admin.quote(self.db,dict(d,link=link))
        with self.assertRaises(ValueError): simple_admin.quote(self.db,dict(d,mode="other"))
    def test_optional_cargo_steps(self):
        self.app.set_setting("simple:cargo_kg","120000")
        nonce=self.click(1,"manage:59")
        self.click(1,f"simplebuy:{nonce}");self.msg(1,DATA["title"])
        self.click(1,f"simplecargo:{nonce}")
        for value in ("66325","500","10000","M,L","Qora",DATA["link"]):self.msg(1,value)
        self.msg(1,"",photo=True);self.click(1,f"simplepreview:{nonce}")
        self.assertEqual(self.app.add_wizard["quote"]["normal"],136325)
        self.assertEqual(self.app.add_wizard["stage"],"simple_confirm")
    def test_manual_end_to_end(self):
        nonce=self.details()
        self.assertEqual(self.db.execute("SELECT count(*) FROM products").fetchone()[0],0)
        self.click(2,f"simpleconfirm:{nonce}")
        self.assertEqual(len(self.channel_posts()),0)
        self.click(1,f"simpleconfirm:{nonce}")
        self.click(1,f"simpleconfirm:{nonce}")
        [row]=self.db.execute("SELECT * FROM products").fetchall()
        self.assertEqual(row["post"],"sent")
        self.assertEqual(row["price"],162000)
        self.assertEqual(len(self.channel_posts()),1)
        self.assertNotIn("buychina.uz",str(self.channel_posts()))
        self.msg(4,"/start p_1")
        n=self.click(4,"buy:1")
        self.click(4,f"size:{n}:0"); self.click(4,f"color:{n}:0");self.click(4,f"ok:{n}")
        self.assertEqual(self.db.execute("SELECT count(*) FROM orders").fetchone()[0],1)
        self.click(1,"aorder:1")
        self.assertIn(DATA["link"],str(self.api.actions[-1][1]))
        self.app.publish_one()
        self.assertEqual(len(self.channel_posts()),1)
    def test_api_and_old_controls_blocked(self):
        with patch("cj_import.admin_command") as old,patch("cj_approval.start_manual") as cj,patch("admin_ui.eprolo_link_start") as ep,patch("cj_import.request_refresh") as refresh:
            self.msg(1,"/cjsearch shirt");self.msg(1,"/autopost on")
            self.click(1,"manage:44");self.click(1,"manage:60")
            self.msg(1,"https://cjdropshipping.com/product/shirt-p-123.html")
            self.msg(1,"https://eprolo.com/app/product/shirt")
            self.click(1,"cjlist:0")
            for method in (old,cj,ep,refresh):method.assert_not_called()
        self.assertEqual(self.app.setting("autopost"),"off")
        configure_bot(self.api,1,simple=True)
        commands=[x[1] for x in self.api.actions if x[0]=="setMyCommands"]
        self.assertEqual([x["command"] for x in commands[0]["commands"]],["start","shop","myorders","help"])
    def test_fee_and_cargo_validation(self):
        with self.assertRaises(ValueError): simple_admin.quote(self.db,dict(DATA,cost="66325 + 500 + 10000"))
        self.app.set_setting("simple:cargo_kg","120000")
        q=simple_admin.quote(self.db,dict(DATA,cost="66325 + 500 + 10000"))
        self.assertEqual(q["normal"],136325);self.assertEqual(q["cargo"],60000)
        for bad in ("https://buychina.uz.evil.com/item","https://eprolo.com/item"):
            with self.assertRaises(ValueError):simple_admin.quote(self.db,dict(DATA,link=bad))
    def test_channel_uncertainty_and_retry(self):
        self.api.fail=TelegramError(500)
        nonce=self.details();self.click(1,f"simpleconfirm:{nonce}")
        self.assertEqual(self.db.execute("SELECT post FROM products").fetchone()[0],"check")
        self.api.fail=None
        self.click(1,f"simpleconfirm:{nonce}");self.app.publish_one()
        self.assertEqual(len(self.channel_posts()),1)
    def test_restart_preserves_draft_and_old_catalog_archive(self):
        nonce=self.details()
        self.app=Shop(self.db,self.api,1,"@test_channel","DonWearTestBot",simple=True)
        self.assertEqual(self.app.add_wizard["nonce"],nonce)
        self.click(1,f"simpleconfirm:{nonce}")
        with self.db:
            self.db.execute("INSERT INTO products(title,price,sizes,colors,post) VALUES('Old',100000,'[]','[]','queued')")
        self.app.set_setting("manual:supplier:2",json.dumps({"source":"Pinduoduo"}))
        self.app.set_setting("simple:migrated:v1","")
        self.app=Shop(self.db,self.api,1,"@test_channel","DonWearTestBot",simple=True)
        self.assertIsNone(self.app.product(2))
        self.assertEqual(self.db.execute("SELECT count(*) FROM products").fetchone()[0],2)
    def test_web_create_once(self):
        d=dict(DATA,nonce="0123456789abcdef",images=["fake"])
        with patch("web_admin.upload",return_value="image") as upload:
            a=web_admin.simple_create(self.db,d,None,1,lambda db,pid:self.app.publish_now(pid))
            b=web_admin.simple_create(self.db,d,None,1,lambda db,pid:self.app.publish_now(pid))
            self.assertEqual(a["id"],b["id"]);self.assertEqual(upload.call_count,1)
            self.assertEqual(len(self.channel_posts()),1)
    def test_http_admin_auth_and_catalog_private(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/"test.db"; db=sqlite3.connect(path)
            Shop(db,self.api,1,"@test_channel","DonWearTestBot",simple=True)
            db.close()
            token="not-a-real-telegram-token"
            def auth(uid):
                fields={"auth_date":str(int(time.time())),"user":json.dumps({"id":uid})}
                check="\n".join(f"{k}={v}" for k,v in sorted(fields.items()))
                fields["hash"]=hmac.new(hmac.new(b"WebAppData",token.encode(),hashlib.sha256).digest(),check.encode(),hashlib.sha256).hexdigest()
                return "tma "+urlencode(fields)
            server=catalog_web.make_http(path,port=0,username="DonWearTestBot",api=self.api,bot_token=token,admin_id=1,simple=True,publish=lambda db,pid:"Test post")
            thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
            url=f"http://127.0.0.1:{server.server_address[1]}"
            try:
                def post(route,uid,data):
                    r=urllib.request.Request(url+route,data=json.dumps(data).encode(),headers={"Authorization":auth(uid),"Content-Type":"application/json"})
                    with urllib.request.urlopen(r) as response:return json.load(response)
                with self.assertRaises(urllib.error.HTTPError) as err:post("/api/admin/quote",2,DATA)
                self.assertEqual(err.exception.code,403)
                self.assertEqual(post("/api/admin/quote",1,DATA)["sale"],162000)
                with patch("web_admin.upload",return_value="fake-file"):
                    self.assertEqual(post("/api/admin/create",1,dict(DATA,nonce="abcdef0123456789",images=["x"]))["id"],1)
                with urllib.request.urlopen(url+"/api/catalog") as response: catalog=json.load(response)
                self.assertEqual(len(catalog["products"]),1)
                self.assertNotIn("buychina.uz",json.dumps(catalog))
                with urllib.request.urlopen(url+"/admin") as response: html=response.read().decode()
                self.assertIn("BuyChina",html);self.assertIn("Erkin qo‘shish",html);self.assertNotIn("CJdropshipping",html)
            finally:server.shutdown(); server.server_close()
