import sqlite3
import unittest
from unittest.mock import patch, call
from main import Shop
from test_main import FakeTelegram
from cj_import import Client, CJError, price_usz, run_probe

class CJTests(unittest.TestCase):
    def setUp(self):
        self.db=sqlite3.connect(":memory:")
        self.api=FakeTelegram()
        self.shop=Shop(self.db,self.api,1,"@test_channel","DonWearTestBot")
        self.client=Client("fake")
        self.data={"pid":"P1","productNameEn":"Hoodie","productSku":"SKU","bigImage":"https://cf.cjdropshipping.com/one.jpg",
                   "variants":[{"vid":"V1","variantWeight":500,"variantSellPrice":10,"variantKey":"Black-M"}]}
    def tearDown(self): self.db.close()
    def test_owner_results_notification_persists_and_retries(self):
        import json
        from cj_import import notify_results, RESULT_NOTICE_KEY
        from main import TelegramError
        self.assertFalse(notify_results(self.shop,self.api,1,now=100))
        self.assertEqual(self.api.actions,[])
        with patch.object(self.api,"call",side_effect=TelegramError(429,1200)) as mocked:
            self.assertFalse(notify_results(self.shop,self.api,1,3,2,now=100))
            self.assertFalse(notify_results(self.shop,self.api,1,1,0,now=200))
            mocked.assert_called_once()
        pending=json.loads(self.shop.setting(RESULT_NOTICE_KEY))
        self.assertEqual((pending["found"],pending["reviewed"],pending["retry_at"]),(4,2,1300))
        self.assertTrue(notify_results(self.shop,self.api,1,now=1300))
        method,fields=self.api.actions[-1]
        self.assertEqual((method,fields["chat_id"]),("sendMessage",1))
        self.assertIn("4 ta yangi",fields["text"])
        self.assertIn("2 ta AI",fields["text"])
        self.assertEqual(self.shop.setting(RESULT_NOTICE_KEY),"{}")
        self.assertFalse(notify_results(self.shop,self.api,1,now=2200))
        self.assertEqual(len(self.api.actions),1)
        self.assertEqual(self.db.execute("SELECT count(*) FROM products").fetchone()[0],0)

    def test_limit_status_and_automatic_resume(self):
        import json
        import cj_import as cj
        from unittest.mock import Mock
        now=100000
        calls=list(range(99000,99036))
        self.shop.set_setting("cj:all:calls",json.dumps(calls))
        self.shop.set_setting("cj:ai:enabled","off")
        ready=99002+86400
        supplier=Mock()
        supplier.token=None
        supplier.search.return_value=[{"id":"P1"}]
        supplier.detail.return_value={"pid":"P1","title":"Men hoodie","variants":[{"vid":"V1","grams":"500","usd":"10"}]}
        with patch("cj_import.usd_rate",return_value="12500"):
            cj.batch(self.shop,supplier,now)
            self.assertEqual(int(self.shop.setting("cj:next")),ready)
            self.assertEqual(cj.search_runs(self.shop,now),[])
            supplier.search.assert_not_called()
            status=cj.limit_status(self.shop,now)
            self.assertIn("CJ avtomatik: 0/36",status)
            self.assertIn("CJ jami: 28/64",status)
            self.assertIn(cj.local_when(ready),status)
            cj.batch(self.shop,supplier,ready-1)
            supplier.search.assert_not_called()
            cj.batch(self.shop,supplier,ready)
        supplier.search.assert_called_once()
        supplier.detail.assert_called_once()
        self.assertEqual(cj.search_runs(self.shop,ready),[ready])
        self.assertIn("P1",json.loads(self.shop.setting("cj:batch"))["products"])

    def test_rolling_limits_show_separate_release_times(self):
        import json
        import cj_import as cj
        now=100000
        self.shop.set_setting("cj:all:calls",json.dumps(list(range(99000,99064))))
        self.shop.set_setting("cj:search:runs",json.dumps(list(range(98000,98004))))
        self.shop.set_setting("cj:ai:requests",json.dumps(list(range(97000,97008))))
        with patch("cj_ai.configured",return_value=True):
            status=cj.limit_status(self.shop,now)
        self.assertIn("CJ jami: 0/64",status)
        self.assertIn("CJ avtomatik: 0/36",status)
        self.assertIn("CJ qidiruv: 0/4",status)
        self.assertIn("AI: 0/8",status)
        self.assertEqual(cj.background_ready_at(self.shop,now),99030+86400)
        self.assertIn(cj.local_when(97000+86400),status)

    def test_price(self):
        self.assertEqual(price_usz(10,500,2,8,12500,25),250000)
        for wrong in ("nan","-1","0"):
            with self.assertRaises(CJError): price_usz(10,500,2,wrong,12500,25)
    def test_draft_and_parse(self):
        with patch.object(self.client,"request",side_effect=[{"content":[{"productList":[{"id":"P1"}]}]},self.data]):
            result=run_probe(self.shop,self.client)
        self.assertEqual(result["variants"][0]["grams"],"500")
        self.assertEqual(self.shop.setting("cj:last"),"P1")
        self.assertEqual(self.db.execute("SELECT count(*) FROM products").fetchone()[0],0)
        self.assertEqual(self.api.actions,[])
    def test_background_search_larger_page_and_rank(self):
        import cj_import as cj
        self.client.background=True
        items=[{'id':f'P{i}','nameEn':'Men polo sweater','sellPrice':str(20-i)} for i in range(18)]
        items.extend([{'id':'OTHER','nameEn':'Men summer shorts','sellPrice':'1'},{'id':'SEEN','nameEn':'Men polo sweater','sellPrice':'1'}])
        with patch.object(self.client,'request',return_value={'content':[{'productList':items}]}) as request:
            got=self.client.search('men polo sweater')
            self.assertEqual(len(got),20)
            request.assert_called_once_with('product/listV2',{'keyWord':'men polo sweater','page':1,'size':20})
        ranked=cj.rank_search_hits(got,'men polo sweater','winter',{'SEEN':1})
        self.assertEqual(ranked[0]['id'],'P17')
        self.assertEqual(ranked[-1]['id'],'OTHER')
        self.assertEqual(ranked[-2]['id'],'SEEN')

    def test_gallery_from_supplier(self):
        images=['https://cf.cjdropshipping.com/two.jpg','https://bad.example/photo.jpg']
        with patch.object(self.client,'request',return_value={**self.data,'productImageSet':__import__('json').dumps(images)}):
            self.assertEqual(self.client.detail('P1')['photos'],[self.data['bigImage'],images[0]])

    def test_real_cj_pack_weight_range(self):
        # Actual supplier format observed on a second coat: all variant prices
        # and weights were present but the shared packed weight was a range.
        data={**self.data,"packWeight":"1073.00-1220.00","variants":[
            {"vid":"V1","pid":"P1","variantWeight":"1073.0","variantSellPrice":"12.33","variantKey":"Black-L"}]}
        with patch.object(self.client,"request",return_value=data) as request:
            v=self.client.detail("P1")["variants"][0]
            self.assertEqual(v["grams"],"1220.00")
            self.assertEqual(v["usd"],"12.33")
            self.assertEqual(self.client.inspect("P1")["variants"]["V1"]["grams"],"1220")
            self.assertEqual(request.call_count,2)
        self.assertEqual(str(__import__("cj_import").packed_grams({"variantWeight":"500"},{"packWeight":"n/a"})),"500")
        self.assertEqual(__import__("cj_import").packed_grams({},{"packWeight":"1200-1000"}),0)

    def test_factory_stock_and_unfiltered_detail(self):
        row=self.data["variants"][0]
        row["inventories"]=[{"countryCode":"CN","totalInventory":0,"cjInventory":0,"factoryInventory":12}]
        with patch.object(self.client,"request",return_value=self.data) as request:
            self.assertEqual(self.client.detail("P1")["variants"][0]["vid"],"V1")
            self.assertFalse(self.client.inspect("P1")["variants"]["V1"]["cn_zero"])
            self.assertEqual(request.call_args_list,[call("product/query",{"pid":"P1"})]*2)

    def test_variant_endpoint_fallback_and_no_wrong_product(self):
        base={**self.data,"variants":[]}
        variant={"pid":"P1","vid":"V2","variantWeight":430,"variantSellPrice":8,"variantKey":"Black-L"}
        with patch.object(self.client,"request",side_effect=[base,[dict(variant,pid="OTHER"),variant]]) as request:
            got=self.client.detail("P1")
            self.assertEqual([v["vid"] for v in got["variants"]],["V2"])
            self.assertEqual(request.call_args_list,[call("product/query",{"pid":"P1"}),call("product/variant/query",{"pid":"P1"})])
        with patch.object(self.client,"request",side_effect=[base,[dict(variant,variantWeight=0)]]):
            with self.assertRaisesRegex(CJError,"aniq variant"): self.client.detail("P1")
        self.client.background=True
        with patch.object(self.client,"request",return_value=base) as request:
            with self.assertRaises(CJError): self.client.detail("P1")
            self.assertEqual(request.call_count,1)

    def test_known_unavailable_never_falls_back(self):
        for rows in ([{"countryCode":"CN","totalInventory":"0","factoryInventory":0}],
                     [{"countryCode":"US","totalInventory":9}]):
            self.data["variants"][0]["inventories"]=rows
            with patch.object(self.client,"request",return_value=self.data) as request:
                with self.assertRaisesRegex(CJError,"mavjud variant"): self.client.detail("P1")
                self.assertEqual(request.call_count,1)

    def test_private_quote_for_different_product(self):
        self.shop._cj=self.client
        self.shop.set_setting("cj:warehouse","ok")
        self.shop.set_setting("cj:warehouse:address","Confirmed warehouse")
        self.shop.set_setting("cj:cargo:rate","9.49")
        self.shop.set_setting("cj:margin","30")
        other={"pid":"P2","productNameEn":"Men Casual Trousers","variants":[]}
        v={"pid":"P2","vid":"V2","variantWeight":450,"variantSellPrice":8,"variantKey":"Black-L"}
        with patch("cj_import.usd_rate",return_value="12500"),patch("cj_ai.Client.generate",side_effect=AssertionError("no AI")),patch.object(self.client,"request",side_effect=[other,[v],[{"logisticName":"YTO","logisticPrice":1.49}]]) as request:
            for uid in (2,1):
                self.shop.handle({"update_id":uid,"message":{"chat":{"type":"private","id":uid},"from":{"id":uid},"text":"/cjquote P2"}})
            result=[m for _,m in self.api.actions if m.get("chat_id")==1][-1]["text"]
            self.assertIn("Xitoy ichki: $1.49",result)
            self.assertIn("450 g",result)
            self.assertIn("Tavsiya sotuv narxi",result)
            self.assertEqual(request.call_count,3)
        self.assertEqual(self.db.execute("SELECT count(*) FROM products").fetchone()[0],0)
        self.assertFalse(self.shop.setting("cj:draft:P2"))

    def test_admin_only(self):
        self.shop._cj=self.client
        with patch.object(self.client,"search") as search:
            self.shop.handle({"update_id":1,"message":{"chat":{"type":"private","id":2},"from":{"id":2},"text":"/cjsearch hoodie"}})
            search.assert_not_called()
    def test_no_publication_without_confirmed_arguments(self):
        self.shop.admin_command("/cjpublish","P1",{},9)
        self.assertEqual(self.db.execute("SELECT count(*) FROM products").fetchone()[0],0)
    def test_publish_exact_variant_and_dedupe(self):
        self.shop._cj=self.client
        original=self.api.call
        def call(method,**params):
            if method=="sendPhoto":
                return {"photo":[{"file_id":"fakephoto"}]}
            return original(method,**params)
        self.api.call=call
        self.shop.set_setting('cj:warehouse','ok')
        self.shop.set_setting('cj:warehouse:address','Test confirmed warehouse')
        self.shop.set_setting('cj:tariff','{"domestic":"2","cargo":"8","margin":"25"}')
        with patch("cj_import.usd_rate",return_value="12500"), patch.object(self.client,"request",side_effect=[self.data,[{"logisticName":"YTO China Domestic","logisticPrice":2}]]):
            for _ in range(2):
                self.shop.admin_command("/cjpublish","P1 | V1 | Qora hudi | ustki | M | Qora | 12500 | 8 | 2 | 25",{},99)
        rows=self.db.execute("SELECT * FROM products").fetchall()
        self.assertEqual(len(rows),1)
        self.assertEqual(rows[0]["price"],280000)
        self.assertEqual(rows[0]["post"],"off")
        self.assertEqual(self.shop.setting("cj:published:V1"),str(rows[0]["id"]))
    def test_batch(self):
        from cj_import import batch
        self.shop.set_setting("cj:season","custom")
        self.shop.set_setting("cj:terms","hoodie")
        self.shop.set_setting("cj:tariff",'{"domestic":"2","cargo":"8","margin":"25"}')
        with patch("cj_ai.configured",return_value=False), patch("cj_import.usd_rate",return_value="12500"), patch.object(self.client,"request",side_effect=[{"content":[{"productList":[{"id":"P1"},{"id":"P1"}]}]},self.data]) as request:
            batch(self.shop,self.client,100000)
            batch(self.shop,self.client,100001)
            self.assertEqual(request.call_count,2)
        self.assertIn('280000',self.shop.setting("cj:draft:P1"))
        self.assertEqual(self.db.execute("SELECT count(*) FROM products").fetchone()[0],0)
        self.assertEqual(self.api.actions,[])
