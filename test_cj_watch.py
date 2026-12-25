import json
import unittest
from unittest.mock import Mock, patch
import test_main
import cj_watch
import cj_import

class WatchTests(unittest.TestCase):
    setUp=test_main.ShopTest.setUp
    tearDown=test_main.ShopTest.tearDown
    msg=test_main.ShopTest.msg
    click=test_main.ShopTest.click

    def add(self,n,pid=None):
        self.msg(1,f"/add\nPalto {n}\n250000\nM\nQora\nustki")
        self.app.set_setting(f"cj:product:{n}",json.dumps({"pid":pid or f"P{n}","vid":f"V{n}","supplier":{"vid":f"V{n}","usd":"10.00","grams":"500","option":"Black-M"}}))

    def raw(self,n,usd="10",grams="500",option="Black-M",zero=False):
        return {"availability":"found","variants":{f"V{n}":{"usd":usd,"grams":grams,"option":option,"cn_zero":zero}}}

    def state(self,n):
        return cj_watch.obj(self.app,f"cj:watch:{n}")

    def test_price_changes_dedup_and_recovery(self):
        self.add(1)
        client=Mock()
        client.inspect.return_value=self.raw(1)
        cj_watch.run(self.app,client,100000)
        self.assertEqual(self.state(1)["pending"],"")
        client.inspect.return_value=self.raw(1,usd="12.5",grams="550")
        cj_watch.run(self.app,client,101800)
        self.assertIn("10 USD → 12.5 USD",self.state(1)["pending"])
        self.assertIn("500 g → 550 g",self.state(1)["pending"])
        self.app.set_setting("cj:bundle-member:1","4")
        cj_watch.notify_pending(self.app,self.api,1)
        self.assertEqual(self.state(1)["pending"],"")
        cj_watch.run(self.app,client,103600)
        self.assertEqual(self.state(1)["pending"],"")
        client.inspect.side_effect=cj_import.CJUnavailable("removed")
        cj_watch.run(self.app,client,105400)
        self.assertIn("sotuvdan olib tashlagan",self.state(1)["pending"])
        self.assertIn("Komplekt #4",self.state(1)["pending"])
        cj_watch.notify_pending(self.app,self.api,1)
        client.inspect.side_effect=None
        cj_watch.run(self.app,client,107200)
        self.assertIn("CJ javobida variant mavjud",self.state(1)["pending"])
        self.assertIsNone(self.app.product(1))
        self.click(1,"aresume:1")
        self.click(1,"aresumeok:1")
        p=self.app.product(1)
        self.assertEqual(p["price"],250000)
        self.assertEqual(p["active"],1)

    def test_error_no_false_removal_and_pending_retry(self):
        self.add(1)
        client=Mock()
        client.inspect.return_value=self.raw(1,usd="11")
        cj_watch.run(self.app,client,100000)
        before=self.state(1)
        client.inspect.side_effect=cj_import.CJError("network fail")
        with self.assertRaises(cj_import.CJError):
            cj_watch.run(self.app,client,101800)
        self.assertEqual(self.state(1),before)
        self.assertEqual(self.app.setting("cj:watch:last_error"),"101800")
        with patch.object(self.api,"call",side_effect=test_main.TelegramError(429)):
            with self.assertRaises(test_main.TelegramError):
                cj_watch.notify_pending(self.app,self.api,1)
        self.assertEqual(self.state(1),before)
        cj_watch.notify_pending(self.app,self.api,1)
        self.assertFalse(self.state(1)["pending"])

    def test_shared_pid_rotation_limit_and_no_ai_calls(self):
        for n in range(1,7): self.add(n,"P1" if n<=2 else f"P{n}")
        client=Mock()
        def response(pid):
            nums=[1,2] if pid=="P1" else [int(pid[1:])]
            return {"availability":"found","variants":{f"V{n}":self.raw(n)["variants"][f"V{n}"] for n in nums}}
        client.inspect.side_effect=response
        with patch("cj_ai.Client.generate",side_effect=AssertionError("no AI calls")):
            first=cj_watch.run(self.app,client,100000)
            second=cj_watch.run(self.app,client,121600)
        self.assertEqual(len(first),4)
        self.assertIn("P6",second)
        self.assertEqual(client.inspect.call_count,8)
        for n in range(1,7): self.assertTrue(self.state(n)["checked"])
        self.assertEqual(self.state(1)["checked"],self.state(2)["checked"])

    def test_same_detail_budget_and_owner_ui(self):
        for n in range(1,5): self.add(n)
        client=Mock()
        client.inspect.side_effect=lambda pid:self.raw(int(pid[1:]))
        client.search.side_effect=lambda term,page=1:[{"id":f"N{term.replace(' ','')[:18]}{i}"} for i in range(5)]
        client.detail.side_effect=lambda pid:{"pid":pid,"title":"Men coat","variants":[{"vid":pid,"usd":"10","grams":"500","option":"Black-M","photo":"https://cf.cjdropshipping.com/a.jpg"}]}
        with patch("cj_import.usd_rate",return_value="12500"),patch("cj_ai.configured",return_value=False):
            cj_import.batch(self.app,client,100000)
        self.assertEqual(client.inspect.call_count,4)
        self.assertEqual(client.detail.call_count,8)
        self.assertLessEqual(client.search.call_count,4)
        self.click(2,"manage:45")
        self.assertNotIn("Faol CJ mahsulotlari",str(self.api.actions[-1]))
        self.click(1,"manage:45")
        self.assertIn("Faol CJ mahsulotlari: 4",self.api.actions[-1][1]["text"])
        self.click(1,"aprod:1")
        self.assertIn("CJ nazorati",self.api.actions[-1][1]["text"])

    def test_api_status_and_filtered_variant(self):
        client=cj_import.Client("dummy")
        raw={"pid":"P1","status":"3","variants":[{"vid":"V1","variantSellPrice":"10.00","variantWeight":500,"variantKey":"Black-M","inventories":[{"countryCode":"CN","totalInventory":0}]}]}
        with patch.object(client,"request",return_value=raw):
            result=client.inspect("P1")
        self.assertEqual(result["variants"]["V1"]["usd"],"10")
        self.assertTrue(result["variants"]["V1"]["cn_zero"])
        self.add(1)
        self.assertEqual(cj_watch.observe(result,{"vid":"V1"},{"status":"found"})["status"],"out_of_stock")
        with patch.object(client,"request",return_value={"pid":"P1","status":"3","variants":[]}):
            result=client.inspect("P1")
        self.assertEqual(cj_watch.observe(result,{"vid":"V1"},{"status":"found"})["status"],"variant_missing")
        with patch.object(client,"request",return_value={"pid":"P1","status":"2"}):
            self.assertEqual(client.inspect("P1")["availability"],"not_listed")
        with patch.object(client,"request",return_value={"pid":"P1","status":"3"}):
            with self.assertRaises(cj_import.CJError): client.inspect("P1")

    def test_explicit_error_codes(self):
        client=cj_import.Client("dummy")
        client.token="fake"
        for code,reason in ((1602002,"removed"),(1602001,"not_found")):
            reply=Mock()
            reply.read.return_value=json.dumps({"code":code,"result":False}).encode()
            context=Mock()
            context.__enter__=Mock(return_value=reply)
            context.__exit__=Mock()
            with patch.object(client.opener,"open",return_value=context),patch("cj_import.reserve_cj_call",return_value=True):
                client.last=0
                with self.assertRaises(cj_import.CJUnavailable) as exc: client.inspect("P1")
                self.assertEqual(exc.exception.reason,reason)
