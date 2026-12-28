import sqlite3
import unittest

from main import Shop, TelegramError, configure_bot

# 12:00 Tashkent on a fixed date (07:00 UTC).
POST_NOON = 1798354800  # 2026-12-27 07:00 UTC


class FakeTelegram:
    def __init__(self):
        self.actions = []
        self.can_post = True
        self.fail = None

    def call(self, method, **params):
        self.actions.append((method, params))
        if method == "getMe":
            return {"id": 45, "username": "DonWearTestBot"}
        if method == "getChat":
            return {"id": -1004444, "type": "channel"}
        if method == "getChatMember":
            return {"status": "administrator", "can_post_messages": self.can_post}
        if params.get("chat_id") == -1004444 and method.startswith("send") and self.fail:
            raise self.fail
        if method == "sendMediaGroup": return [{"message_id":len(self.actions)*100+i} for i in range(len(params["media"]))]
        return {"message_id": len(self.actions)}


class ShopTest(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.api = FakeTelegram()
        self.app = Shop(self.db, self.api, 1, "@test_channel", "DonWearTestBot")
        self.sequence = 0

    def tearDown(self):
        self.db.close()

    def msg(self, uid, text, kind="private", photo=False):
        self.sequence += 1
        msg = {"chat": {"type": kind, "id": uid}, "from": {"id": uid}}
        if photo:
            msg.update(caption=text, photo=[{"file_id": "test-file-id"}])
        else:
            msg["text"] = text
        self.app.handle({"update_id": self.sequence, "message": msg})

    def click(self, uid, data):
        self.sequence += 1
        self.app.handle({"update_id": self.sequence, "callback_query": {"id": str(self.sequence),
            "from": {"id": uid}, "message": {"chat": {"type": "private", "id": uid}}, "data": data}})
        return self.sequence

    def add(self, uid=1, photo=False, price="250000", kind="private"):
        return self.msg(uid, f"/add\nKo‘ylak\n{price}\nM, L\nOq, Qora", photo=photo, kind=kind)

    def channel_posts(self):
        return [(m, p) for m, p in self.api.actions if p.get("chat_id") == -1004444 and m.startswith("send")]

    def test_customer_flow_from_channel_to_order_and_status(self):
        self.msg(1, "/autopost on")
        self.add(photo=True)
        self.app.publish_one(POST_NOON)
        self.app.publish_one(POST_NOON)
        [(method, post)] = self.channel_posts()
        self.assertEqual(method, "sendPhoto")
        self.assertEqual(post["photo"], "test-file-id")
        self.assertEqual(post["reply_markup"]["inline_keyboard"][0][0]["url"],
                         "https://t.me/DonWearTestBot?start=p_1")
        self.assertEqual(post["reply_markup"]["inline_keyboard"][1][0]["url"],"https://t.me/DonWearTestBot?start=catalog")
        self.msg(4, "/start p_1")
        self.assertEqual(self.api.actions[-1][0], "sendPhoto")
        n = self.click(4, "buy:1")
        self.click(7, f"size:{n}:0")
        self.click(4, f"size:{n}:1")
        self.click(4, f"color:{n}:0")
        self.click(4, f"ok:{n}")
        self.click(4, f"ok:{n}")
        [row] = self.db.execute("SELECT * FROM orders").fetchall()
        self.assertEqual((row["uid"], row["size"], row["color"], row["price"]), (4, "L", "Oq", 250000))
        self.assertTrue(any(p.get("chat_id") == 1 and "Yangi buyurtma #1" in p.get("text", "")
                            for _, p in self.api.actions))
        self.msg(1, "/status 1 yolda")  # no skipping required step
        self.assertEqual(self.db.execute("SELECT status FROM orders").fetchone()[0], "yangi")
        self.msg(1, "/status 1 qabul")
        self.assertTrue(any(p.get("chat_id") == 4 and "Tasdiqlandi" in p.get("text", "")
                            for _, p in self.api.actions))
        self.msg(7, "/myorders")
        self.assertIn("Hali buyurtma yo‘q", self.api.actions[-1][1]["text"])
        self.assertNotIn("uid", post["caption"])

    def test_welcome_menu_commands_and_public_trial_browsing(self):
        self.app.trial = True
        self.app.public_url = "https://example.com"
        self.msg(4, "/start")
        msg = self.api.actions[-1][1]
        self.assertIn("Assalomu alaykum va rahmatullohi va barokatuh", msg["text"])
        self.assertIn("haqiqiy buyurtmalar", msg["text"].lower())
        self.assertNotIn("Admin panel", str(msg["reply_markup"]))
        self.msg(1, "/start")
        self.assertIn("Admin panel", str(self.api.actions[-1][1]["reply_markup"]))
        self.msg(4, "/")
        self.assertIn("/shop", self.api.actions[-1][1]["text"])
        self.msg(4, "ℹ️ Yordam")
        self.assertIn("/catalog", self.api.actions[-1][1]["text"])
        self.add()
        self.msg(4, "🛍 Katalog")
        self.click(4, "view:1")
        self.assertIn("Haqiqiy buyurtma", self.api.actions[-1][1]["text"])
        self.assertNotIn("reply_markup", self.api.actions[-1][1])
        self.click(4, "buy:1")
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM drafts").fetchone()[0], 0)
        configure_bot(self.api, 1, trial=True)
        commands = [params for method, params in self.api.actions if method == "setMyCommands"]
        self.assertEqual(commands[0]["scope"], {"type": "default"})
        self.assertNotIn("add", [x["command"] for x in commands[0]["commands"]])
        self.assertEqual(commands[1]["scope"], {"type": "chat", "chat_id": 1})
        self.assertIn("panel", [x["command"] for x in commands[1]["commands"]])
        self.assertNotIn("add", [x["command"] for x in commands[1]["commands"]])
        self.assertTrue(all(x["description"] for item in commands for x in item["commands"]))
        self.assertTrue(any(method == "setMyDescription" for method, _ in self.api.actions))

    def test_trial_limits_orders_and_posts_to_owner(self):
        self.app.trial = True
        self.app.public_url = "https://example.com"
        self.msg(1, "/start")
        self.assertEqual(self.api.actions[-1][1]["reply_markup"]["inline_keyboard"][0][0]["text"], "🛍 Do‘kon sayti")
        self.msg(1, "/shop")
        self.assertEqual(self.api.actions[-1][1]["reply_markup"]["inline_keyboard"][0][0]["web_app"]["url"],self.app.public_url)
        self.msg(1, "/autopost on")
        self.assertNotEqual(self.app.setting("autopost"), "on")
        self.add()
        self.app.set_setting("autopost", "on")
        with self.db:
            self.db.execute("UPDATE products SET post='queued'")
        self.app.publish_one(POST_NOON)
        self.assertEqual(self.channel_posts(), [])
        self.msg(4, "/start w1_1-0-0-1")
        self.click(4, "buy:1")
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM web_drafts").fetchone()[0], 0)
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM drafts").fetchone()[0], 0)
        self.msg(1, "/start w1_1-0-0-1")
        nonce = self.sequence
        self.click(1, f"webok:{nonce}")
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM orders").fetchone()[0], 1)

    def test_inline_menu_removes_legacy_keyboard_once_and_contact(self):
        self.app.public_url = "https://example.com"
        self.msg(4, "/start")
        self.assertTrue(any(p.get("reply_markup", {}).get("remove_keyboard") for _,p in self.api.actions))
        menu = self.api.actions[-1][1]["reply_markup"]
        self.assertNotIn("keyboard", menu)
        self.assertIn("inline_keyboard", menu)
        self.assertEqual(menu["inline_keyboard"][0][0]["web_app"]["url"], self.app.public_url)
        self.msg(4, "/menu")
        self.assertEqual(sum(bool(p.get("reply_markup",{}).get("remove_keyboard")) for _,p in self.api.actions), 1)
        self.click(4, "menu:4")
        self.msg(4, "M o‘lcham bormi?")
        self.assertTrue(any(p.get("chat_id")==1 and "M o‘lcham bormi?" in p.get("text","") for _,p in self.api.actions))
        self.assertIn("Jazakallohu", self.api.actions[-1][1]["text"])
        self.msg(4, "Assalomu alaykum")
        self.assertIn("Alloh", self.api.actions[-1][1]["text"])

    def test_admin_sections_and_button_edit_permissions(self):
        self.msg(1, "/panel")
        root = self.api.actions[-1][1]
        self.assertIn("AI va import", str(root["reply_markup"]))
        self.assertNotIn("/cjpublish", root["text"])
        self.click(1, "manage:24")
        self.assertIn("Mahsulotlarim", str(self.api.actions[-1]))
        self.add()
        self.click(1, "manage:30")
        self.assertIn("aprod:1", str(self.api.actions[-1]))
        self.click(4, "aprice:1")
        self.assertIsNone(self.app.panel_step)
        self.click(1, "aprice:1")
        self.msg(1, "210000")
        self.assertEqual(self.app.product(1)["price"],210000)
        self.click(1, "ahide:1")
        self.assertIsNotNone(self.app.product(1))
        self.click(4, "ahideok:1")
        self.assertIsNotNone(self.app.product(1))
        self.click(1, "ahideok:1")
        self.assertIsNone(self.app.product(1))

    def test_guided_add_requires_owner_and_confirmation(self):
        self.click(5,"manage:43")
        self.assertIsNone(self.app.add_wizard)
        nonce=self.click(1,"manage:43")
        self.msg(1,"Klassik palto")
        self.msg(1,"noto'g'ri")
        self.assertEqual(self.app.add_wizard["stage"],"price")
        self.msg(1,"250000")
        self.msg(1,"S,M,L")
        self.msg(1,"Qora,Oq")
        self.click(1,f"awcat:{nonce}:0")
        self.msg(1,"",photo=True)
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM products").fetchone()[0],0)
        self.click(1,f"awphotos:{nonce}")
        self.click(5,f"awconfirm:{nonce}")
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM products").fetchone()[0],0)
        self.click(1,f"awconfirm:{nonce}")
        self.click(1,f"awconfirm:{nonce}")
        row=self.app.product(1)
        self.assertEqual(row["title"],"Klassik palto")
        self.assertEqual(row["photo"],"test-file-id")
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM products").fetchone()[0],1)

    def test_album_color_order_and_customer_photo(self):
        import json
        nonce=self.click(1,"manage:43")
        for value in ("Kurtka","250000","M,L","Qora,Oq,Ko‘k"):
            self.msg(1,value)
        self.click(1,f"awcat:{nonce}:0")
        def photo(uid,mid,file,caption=""):
            self.sequence+=1
            self.app.handle({"update_id":self.sequence,"message":{"chat":{"type":"private","id":uid},"from":{"id":uid},"message_id":mid,"media_group_id":"album","caption":caption,"photo":[{"file_id":file}]}})
        photo(5,100,"not-owner")
        photo(1,102,"white")
        photo(1,101,"black")
        photo(1,103,"blue")
        for i in range(104,111): photo(1,i,"extra-"+str(i))
        photo(1,111,"too-many")
        photo(1,112,"white")
        self.assertEqual(len(self.app.add_wizard["photos"]),10)
        self.click(5,f"awphotos:{nonce}")
        self.assertEqual(self.app.add_wizard["stage"],"photo")
        self.click(1,f"awconfirm:{nonce}")
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM products").fetchone()[0],0)
        self.click(1,f"awphotos:{nonce}")
        self.assertIn("Oq: 2-rasm",self.api.actions[-1][1]["text"])
        self.click(1,f"awconfirm:{nonce}")
        self.assertEqual(self.app.product(1)["photo"],"black")
        self.assertEqual(json.loads(self.app.setting("gallery:1"))[0],"white")
        self.assertEqual(len(json.loads(self.app.setting("gallery:1"))),9)
        self.assertEqual(json.loads(self.app.setting("colorphotos:1")),{"0":0,"1":1,"2":2})
        n=self.click(4,"buy:1")
        self.click(4,f"size:{n}:0")
        self.click(4,f"color:{n}:1")
        method,params=self.api.actions[-1]
        self.assertEqual(method,"sendPhoto")
        self.assertEqual(params["photo"],"white")
        self.assertIn("Oq",params["caption"])
        self.click(4,f"ok:{n}")
        self.assertEqual(self.db.execute("SELECT color FROM orders").fetchone()[0],"Oq")

    def test_caption_color_priority_and_reset(self):
        import admin_ui
        w={"colors":"Qora,Oq","photos":[{"id":"white","order":1,"color":1},{"id":"black","order":2,"color":None}]}
        self.assertEqual(admin_ui.wizard_gallery(w),(["white","black"],{"1":0,"0":1}))
        nonce=self.click(1,"manage:43")
        for value in ("Kurtka","250000","M,L","Qora,Oq"):
            self.msg(1,value)
        self.click(1,f"awcat:{nonce}:0")
        self.msg(1,"",photo=True)
        self.click(1,f"awreset:{nonce}")
        self.assertEqual(self.app.add_wizard["photos"],[])
        self.click(1,f"awskip:{nonce}")
        self.click(1,f"awconfirm:{nonce}")
        self.assertIsNone(self.app.product(1)["photo"])

    def test_manual_supplier_price_flow_private_and_approval(self):
        import json
        import fulfillment
        from unittest.mock import patch
        self.app.set_setting("cj:cargo:rate","9.49")
        self.app.set_setting("cj:margin","30")
        self.click(5,"manage:56")
        self.assertIsNone(self.app.add_wizard)
        nonce=self.click(1,"manage:56")
        self.msg(1,"Pinduoduo | supplier-link")
        self.msg(1,"Klassik sviter")
        self.msg(1,"CNY 35 -1 500")
        self.assertEqual(self.app.add_wizard["stage"],"cost")
        with patch("admin_ui.currency_rates",return_value={"CNY":"1700","USD":"12000"}):
            self.msg(1,"CNY 35 0 500",photo=True)
        q=self.app.add_wizard["quote"]
        self.assertEqual(q["normal"],117630)
        self.assertEqual(q["fee_uzs"],1190)
        self.assertEqual(q["fee_percent"],"2")
        self.assertEqual(q["reserve_percent"],"12")
        self.assertGreater(q["sale"],q["high"])
        self.msg(1,"M,L")
        self.msg(1,"Qora")
        self.click(1,f"awcat:{nonce}:0")
        self.msg(1,"",photo=True)
        self.assertEqual(self.app.add_wizard["stage"],"photo")
        self.sequence+=1
        self.app.handle({"update_id":self.sequence,"message":{"chat":{"type":"private","id":1},"from":{"id":1},"photo":[{"file_id":"clean-photo"}]}})
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM products").fetchone()[0],0)
        self.click(1,f"awphotos:{nonce}")
        self.click(5,f"awconfirm:{nonce}")
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM products").fetchone()[0],0)
        self.click(1,f"awconfirm:{nonce}")
        row=self.app.product(1)
        self.assertEqual(row["photo"],"clean-photo")
        self.assertEqual(row["price"],q["sale"])
        m=json.loads(self.app.setting("manual:supplier:1"))
        self.assertEqual(m["reference_photo"],"test-file-id")
        self.assertEqual(m["source"],"Pinduoduo | supplier-link")
        self.assertTrue(fulfillment.requires_quote(self.app,{"product":1,"id":999,"size":"M","color":"Qora"}))
        self.assertEqual(self.app.setting("cj:ai:requests","[]"),"[]")

    def test_pinduoduo_short_price_flow(self):
        from unittest.mock import patch
        self.app.set_setting("cj:cargo:rate","9.49")
        self.app.set_setting("cj:margin","20")
        self.click(1,"manage:56")
        self.msg(1,"Pinduoduo")
        self.msg(1,"Erkaklar oversize shim")
        self.assertIn("Faqat kiyim narxini",self.api.actions[-1][1]["text"])
        with patch("admin_ui.currency_rates",return_value={"CNY":"1700","USD":"12000"}):
            self.msg(1,"39,8")
        q=self.app.add_wizard["quote"]
        self.assertEqual((q["cost"],q["shipping"],q["grams"],q["fee_percent"]),("39.8","2","900","0"))
        self.assertTrue(q["weight_estimated"])
        self.assertEqual(q["domestic_cny"],"0")
        self.assertEqual(self.app.add_wizard["stage"],"sizes")
        self.assertEqual(self.app.setting("cj:ai:requests","[]"),"[]")

    def test_pinduoduo_weight_estimates(self):
        from admin_ui import pinduoduo_estimated_grams
        cases={"Futbolka":350,"Polo":400,"Klassik shim":700,"Oversize shim":900,
               "Polo sviter":800,"Xudi":1000,"Qishki kurtka":1600,"Palto":2100,
               "Noma’lum mahsulot":1000}
        for title,grams in cases.items():
            with self.subTest(title=title):
                self.assertEqual(pinduoduo_estimated_grams(title),grams)

    def test_pinduoduo_reweight_before_save_without_api(self):
        import json
        from unittest.mock import patch
        self.app.set_setting("cj:cargo:rate","9.49")
        self.app.set_setting("cj:margin","20")
        nonce=self.click(1,"manage:56")
        self.msg(1,"Pinduoduo")
        self.msg(1,"Erkaklar oversize shim")
        self.assertIn("900 g",self.api.actions[-1][1]["text"])
        with patch("admin_ui.currency_rates",return_value={"CNY":"1700","USD":"12000"}):
            self.msg(1,"39.8")
        w=self.app.add_wizard
        original=w["quote"]["sale"]
        self.assertIn(f"awweight:{nonce}",str(self.api.actions[-1]))
        self.click(4,f"awweight:{nonce}")
        self.assertEqual(w["stage"],"sizes")
        with patch("admin_ui.currency_rates",side_effect=AssertionError("unexpected network")):
            self.click(1,f"awweight:{nonce}")
            self.msg(1,"0")
            self.assertEqual(w["stage"],"pdd_weight")
            self.assertEqual(w["quote"]["grams"],"900")
            self.msg(1,"700")
            self.assertEqual(w["stage"],"sizes")
            self.assertEqual(w["quote"]["grams"],"700")
            self.assertFalse(w["quote"]["weight_estimated"])
            self.assertLess(w["quote"]["sale"],original)
            self.msg(1,"M,L")
            self.msg(1,"Qora")
            self.click(1,f"awcat:{nonce}:1")
            self.msg(1,"",photo=True)
            self.click(1,f"awphotos:{nonce}")
            self.assertEqual(w["stage"],"confirm")
            self.click(1,f"awweight:{nonce}")
            self.click(1,f"awweightback:{nonce}")
            self.assertEqual(w["quote"]["grams"],"700")
            self.click(1,f"awweight:{nonce}")
            self.click(1,f"awauto:{nonce}")
            self.assertEqual(w["quote"]["sale"],original)
            self.assertTrue(w["quote"]["weight_estimated"])
            self.assertEqual(w["stage"],"confirm")
            self.click(1,f"awweight:{nonce}")
            self.msg(1,"1100")
            self.assertGreater(w["quote"]["sale"],original)
            self.assertEqual(w["photo"],"test-file-id")
            self.click(1,f"awconfirm:{nonce}")
        self.assertEqual(self.app.product(1)["price"],w["quote"]["sale"])
        self.assertEqual(json.loads(self.app.setting("manual:supplier:1"))["quote"]["grams"],"1100")
        self.assertEqual(self.app.setting("cj:ai:requests","[]"),"[]")

    def test_manual_import_override_fee_tariff_and_margin(self):
        import admin_ui
        import cj_import
        self.app.set_setting("cj:cargo:rate","9.49")
        self.app.set_setting("cj:margin","20")
        with __import__('unittest').mock.patch("admin_ui.currency_rates",return_value={"CNY":"1700","USD":"12000"}):
            q=admin_ui.manual_quote(self.app,"CNY 35 0 500 FEE=0 CARGO=13")
            self.assertEqual(q["normal"],137500)
            self.assertEqual(q["fee_uzs"],0)
            self.assertEqual(q["sale"],185000)
            with self.assertRaises(cj_import.CJError):
                admin_ui.manual_quote(self.app,"CNY 35 0 500 FEE=21")
    def test_order_status_from_button(self):
        self.add()
        nonce=self.click(4,"buy:1")
        self.click(4,f"size:{nonce}:0")
        self.click(4,f"color:{nonce}:0")
        self.click(4,f"ok:{nonce}")
        self.click(1,"aorder:1")
        self.assertIn("astatus:1:0",str(self.api.actions[-1]))
        self.click(4,"astatus:1:0")
        self.assertEqual(self.db.execute("SELECT status FROM orders").fetchone()[0],"yangi")
        self.click(1,"astatus:1:0")
        self.assertEqual(self.db.execute("SELECT status FROM orders").fetchone()[0],"qabul")
        self.click(1,"acost:1")
        self.msg(1,"120000")
        self.assertEqual(self.db.execute("SELECT actual_cost FROM orders").fetchone()[0],120000)

    def test_admin_cargo_and_warehouse_buttons(self):
        self.click(4, "manage:38")
        self.assertNotEqual(self.app.setting("cj:warehouse"),"ok")
        self.click(1, "manage:37")
        self.assertNotEqual(self.app.setting("cj:warehouse"),"ok")
        self.click(1, "manage:36")
        self.msg(1,"9.9")
        self.assertEqual(self.app.setting("cj:cargo:rate"),"9.9")
        self.click(1,"manage:38")
        self.assertNotEqual(self.app.setting("cj:warehouse"),"ok")
        self.click(1,"manage:46")
        self.msg(1,"Test warehouse, recipient and code 123")
        self.click(1,"manage:38")
        self.assertEqual(self.app.setting("cj:warehouse"),"ok")
        self.click(1,"manage:42")
        self.assertEqual(self.app.setting("cj:warehouse"),"off")

    def test_authorization_validation_and_default_disabled(self):
        self.add(uid=4)
        self.add(kind="group")
        self.add(price="-12")
        self.assertEqual(self.db.execute("SELECT count(*) FROM products").fetchone()[0], 0)
        self.msg(4, "/autopost on")
        self.add()
        self.app.publish_one(POST_NOON)
        self.assertEqual(self.channel_posts(), [])
        self.api.can_post = False
        self.msg(1, "/autopost on")
        self.assertEqual(self.app.setting("autopost"), "")
        self.assertIn("Post joylash", self.api.actions[-1][1]["text"])

    def test_three_scheduled_posts_then_tomorrow_no_catchup(self):
        self.msg(1, "/autopost on")
        for _ in range(5):
            self.add()
        self.app.publish_one(POST_NOON-1)
        self.assertEqual(len(self.channel_posts()),0)
        for offset, expected in ((0,1),(1,1),(5*3600,2),(5*3600+60,2),(8*3600,3),(8*3600+60,3),(9*3600,3)):
            self.app.publish_one(POST_NOON+offset)
            self.assertEqual(len(self.channel_posts()),expected)
        self.assertEqual(self.db.execute("SELECT count(*) FROM products WHERE post='queued'").fetchone()[0],2)
        reloaded=Shop(self.db,self.api,1,"@test_channel","DonWearTestBot")
        reloaded.publish_one(POST_NOON+8*3600+120)
        self.assertEqual(len(self.channel_posts()),3)
        reloaded.publish_one(POST_NOON+86400)
        self.assertEqual(len(self.channel_posts()),4)
        reloaded.publish_one(POST_NOON+86400+5*3600)
        self.assertEqual(len(self.channel_posts()),5)

    def test_missed_slot_does_not_send_multiple(self):
        self.msg(1, "/autopost on")
        for _ in range(4):
            self.add()
        self.app.publish_one(POST_NOON+2*3600)
        self.assertEqual(len(self.channel_posts()),0)
        self.app.publish_one(POST_NOON+5*3600+60)
        self.app.publish_one(POST_NOON+5*3600+120)
        self.assertEqual(len(self.channel_posts()),1)

    def test_failure_does_not_duplicate_an_ambiguous_public_post(self):
        self.msg(1, "/autopost on")
        self.add()
        self.api.fail = TelegramError()
        self.app.publish_one(POST_NOON)
        self.app.publish_one(POST_NOON+100)
        self.assertEqual(len(self.channel_posts()), 1)
        self.assertEqual(self.db.execute("SELECT post FROM products").fetchone()[0], "check")
        self.msg(1, "/markposted 1")
        self.assertEqual(self.db.execute("SELECT post FROM products").fetchone()[0], "sent")

    def test_retry_after_and_pause(self):
        self.msg(1, "/autopost on")
        self.add()
        self.api.fail = TelegramError(429, 90)
        self.app.publish_one(POST_NOON)
        self.api.fail = None
        self.app.publish_one(POST_NOON+89)
        self.assertEqual(len(self.channel_posts()), 1)
        self.msg(1, "/autopost off")
        self.app.publish_one(POST_NOON+100)
        self.assertEqual(len(self.channel_posts()), 1)
        self.assertEqual(self.db.execute("SELECT post FROM products").fetchone()[0], "off")

    def test_restart_preserves_state_and_never_reposts_interrupted_send(self):
        self.msg(1, "/autopost on")
        self.add()
        with self.db:
            self.db.execute("UPDATE products SET post='sending'")
        reloaded = Shop(self.db, self.api, 1, "@test_channel", "DonWearTestBot")
        reloaded.publish_one(POST_NOON)
        self.assertEqual(self.db.execute("SELECT post FROM products").fetchone()[0], "check")
        self.assertEqual(self.channel_posts(), [])

    def test_manual_channel_publish_from_save_and_menu_without_autopost(self):
        self.add(photo=True)
        self.assertIn("apostnow:1", str(self.api.actions[-1][1]))
        self.click(1, "manage:28")
        self.assertIn("apostlist:0", str(self.api.actions[-1][1]))
        self.click(1, "apostlist:0")
        self.assertIn("aprod:1", str(self.api.actions[-1][1]))
        self.click(1, "aprod:1")
        self.assertIn("apostnow:1", str(self.api.actions[-1][1]))
        self.click(4, "apostnow:1")
        self.assertFalse(self.channel_posts())
        self.click(1, "apostnow:1")
        self.assertIn("kanalga chiqarildi", self.api.actions[-1][1]["text"])
        self.assertEqual(self.app.product(1)["post"], "sent")
        self.assertTrue(self.app.product(1)["post_id"])
        self.assertNotEqual(self.app.setting("autopost"), "on")
        self.click(1, "apostnow:1")
        self.assertEqual(len(self.channel_posts()), 1)
        self.click(1, "apostlist:0")
        self.assertNotIn("aprod:1", str(self.api.actions[-1][1]))

    def test_manual_send_preserves_automatic_schedule_no_duplicate(self):
        self.msg(1, "/autopost on")
        self.add()
        self.add()
        self.assertIn("kanalga chiqarildi", self.app.publish_now(1, POST_NOON-20))
        self.app.publish_one(POST_NOON)
        self.app.publish_one(POST_NOON+1)
        self.assertEqual(len(self.channel_posts()), 2)
        self.assertEqual([x["post"] for x in self.db.execute("SELECT post FROM products ORDER BY id")], ["sent","sent"])
        self.assertNotEqual(self.app.product(1)["post_id"],self.app.product(2)["post_id"])

    def test_manual_publish_retries_and_uncertainty(self):
        self.add()
        self.api.fail = TelegramError(429, 90)
        self.assertIn("chekladi", self.app.publish_now(1, POST_NOON))
        self.assertEqual(self.app.product(1)["post"], "off")
        self.assertIn("kutishni", self.app.publish_now(1, POST_NOON+89))
        self.assertEqual(len(self.channel_posts()), 1)
        self.api.fail = TelegramError()
        self.assertIn("tasdiqlanmadi", self.app.publish_now(1, POST_NOON+90))
        self.assertEqual(self.app.product(1)["post"], "check")
        self.api.fail = None
        self.app.publish_now(1, POST_NOON+91)
        self.assertEqual(len(self.channel_posts()), 2)
        self.msg(1, "/retry 1")
        self.assertEqual(self.app.product(1)["post"],"off")
        self.assertNotEqual(self.app.setting("autopost"),"on")
        self.app.publish_now(1, POST_NOON+92)
        self.assertEqual(len(self.channel_posts()), 3)
        self.assertEqual(self.app.product(1)["post"],"sent")

    def test_manual_post_denies_unavailable_channel_or_product(self):
        self.add()
        self.app.trial = True
        self.assertIn("Sinov", self.app.publish_now(1))
        self.app.trial = False
        self.api.can_post = False
        self.assertIn("tekshirilmadi", self.app.publish_now(1))
        self.api.can_post = True
        self.app.set_setting("channel_id","-1005555")
        self.assertIn("tekshirilmadi", self.app.publish_now(1))
        self.app.set_setting("channel_id","-1004444")
        with self.db:
            self.db.execute("UPDATE products SET paused=1 WHERE id=1")
        self.assertIn("faol emas", self.app.publish_now(1))
        self.assertFalse(self.channel_posts())

    def test_product_hidden_before_confirmation(self):
        self.add()
        n = self.click(4, "buy:1")
        self.click(4, f"size:{n}:0")
        self.click(4, f"color:{n}:0")
        self.msg(1, "/hide 1")
        self.click(4, f"ok:{n}")
        self.assertEqual(self.db.execute("SELECT count(*) FROM orders").fetchone()[0], 0)



class RelayTest(unittest.TestCase):
    setUp, tearDown = ShopTest.setUp, ShopTest.tearDown
    msg, click, add = ShopTest.msg, ShopTest.click, ShopTest.add

    def enable(self):
        self.app.trial = self.app.relay = True
        self.msg(1, "/autopost on")

    def test_panel_is_private_and_gallery_is_saved(self):
        self.enable()
        self.click(9,"manage:1")
        self.assertIsNone(self.app.panel_step)
        self.click(1,"manage:1")
        self.msg(1,"Ko‘ylak\n250000\nM,L\nOq\nustki",photo=True)
        pid=self.sequence
        self.assertEqual(self.app.product(pid)["title"],"Ko‘ylak")
        self.click(1,"manage:5")
        self.msg(9,f"/photo {pid}",photo=True)
        self.assertFalse(self.app.setting(f"gallery:{pid}"))
        self.msg(1,str(pid),photo=True)
        self.assertIn("test-file-id",self.app.setting(f"gallery:{pid}"))

    def test_channel(self):
        self.enable()
        post = dict(chat={"id":-5},message_id=34,caption="#donwear\nShim\n50000\nL\nOq\npastki")
        self.app.handle(dict(channel_post=post,update_id=12))
        self.assertIsNone(self.app.product(12))
        post["chat"]["id"]=-1004444
        self.app.handle(dict(channel_post=post,update_id=12))
        buttons=[params for method,params in self.api.actions if method=="editMessageReplyMarkup"]
        self.assertEqual(buttons[-1]["reply_markup"]["inline_keyboard"][0][0]["url"],"https://t.me/DonWearTestBot?start=p_12")
        post["caption"]=post["caption"].replace("50000","60000")
        self.app.handle(dict(edited_channel_post=post,update_id=13))
        self.assertEqual(self.app.product(12)["price"],60000)
        self.assertIsNone(self.app.product(13))
        self.app.publish_one(POST_NOON)
        self.assertFalse(ShopTest.channel_posts(self))
        self.add()
        self.app.publish_one(POST_NOON)
        self.assertEqual(len(ShopTest.channel_posts(self)),1)
        self.msg(1,"/price 2 45000")
        self.assertEqual(self.app.product(2)["price"],45000)
        self.assertTrue(any(m=="editMessageText" for m,_ in self.api.actions))

    def test_order_relay(self):
        self.enable()
        self.add()
        pid=self.sequence
        self.msg(8,f"/start w1_{pid}-0-0-1")
        nonce=self.sequence
        real=self.api.call
        def fail(method,**params):
            if params.get("chat_id")==1:
                raise TelegramError(403)
            return real(method,**params)
        self.api.call=fail
        self.click(8,f"webok:{nonce}")
        self.assertIsNone(self.db.execute("SELECT * FROM orders").fetchone())
        self.api.call=real
        self.click(8,f"webok:{nonce}")
        oid=nonce*10+1
        self.msg(5,f"/cancel {oid}")
        self.assertEqual(self.db.execute("SELECT status FROM orders").fetchone()[0],"yangi")
        self.msg(8,f"/cancel {oid}")
        self.assertEqual(self.db.execute("SELECT status FROM orders").fetchone()[0],"bekor")

if __name__ == "__main__":
    unittest.main()


