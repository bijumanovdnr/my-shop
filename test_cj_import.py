import sqlite3
import unittest
from unittest.mock import patch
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
        self.assertEqual(rows[0]["price"],344000)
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
        self.assertIn('344000',self.shop.setting("cj:draft:P1"))
        self.assertEqual(self.db.execute("SELECT count(*) FROM products").fetchone()[0],0)
        self.assertEqual(self.api.actions,[])
