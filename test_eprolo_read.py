import unittest
from unittest.mock import patch
import eprolo_read as ep
from cj_import import CJError

class EproloTests(unittest.TestCase):
    @patch.dict("os.environ",{},clear=True)
    def test_closed_without_confirmed_limits(self):
        client=ep.Client(None)
        with patch.object(client.opener,"open") as network:
            with self.assertRaises(CJError): client.catalogue()
            with self.assertRaises(CJError): client.request("add_order.html",{})
            network.assert_not_called()
    @patch.dict("os.environ",{"EPROLO_READ_CONFIRMED":"1","EPROLO_API_KEY":"test","EPROLO_API_SECRET":"test","EPROLO_FREE_DAILY":"100","EPROLO_FREE_MINUTE":"1","EPROLO_FREE_MONTHLY":"1000"},clear=True)
    def test_cap_minimum(self):
        self.assertEqual(ep.config()[2:],(12,1,180))
    def test_only_cn_exact_variant(self):
        c=ep.Client(None)
        with patch.object(c,"request",return_value={"variantlist":[{"id":"v","productid":"p","logistics_cost_list":[{"cost_list":[{"countrycode":"US","ship_method":"X","cost":0}]}]}]}):
            with self.assertRaises(CJError): c.china_freight("p","v")

class EproloLinkTests(unittest.TestCase):
    def setUp(self):
        import sqlite3
        from main import Shop
        from test_main import FakeTelegram
        self.db=sqlite3.connect(':memory:')
        self.shop=Shop(self.db,FakeTelegram(),1,'@test_channel','DonWearTestBot')
        self.shop.set_setting('cj:cargo:rate','9.49')
        self.shop.set_setting('cj:margin','20')
    def tearDown(self): self.db.close()

    @patch.dict("os.environ",{},clear=True)
    def test_verified_link_preview_confirm_and_no_api(self):
        import admin_ui, json
        data=admin_ui.EPROLO_VERIFIED
        url='https://eprolo.com/app/product/'+data['key']+'?utm_source=test'
        real_call=self.shop.api.call
        def photo_call(method,**args):
            if method=='sendPhoto':
                return {'message_id':9,'photo':[{'file_id':'img-'+str(data['colors'].index(args['caption']))}]}
            return real_call(method,**args)
        with patch('admin_ui.time.time',return_value=data['at']+100), patch('admin_ui.currency_rates',return_value={'CNY':'1700','USD':'12000'}), patch.object(self.shop.api,'call',side_effect=photo_call), patch('eprolo_read.Client.catalogue') as api:
            self.shop.handle({'update_id':123,'message':{'chat':{'type':'private','id':1},'from':{'id':1},'text':url}})
            w=self.shop.add_wizard
            self.assertEqual(w['stage'],'confirm')
            self.assertEqual(w['sizes'],'S,M,L,XL,XXL')
            self.assertEqual(w['colorphotos'],{'0':0,'1':1,'2':2})
            self.assertEqual(w['quote']['grams'],'600')
            self.assertTrue(w['quote']['shipping_estimated'])
            self.assertEqual(self.db.execute('select count(*) from products').fetchone()[0],0)
            admin_ui.wizard_callback(self.shop,'awconfirm',123,[],124)
            self.assertEqual(self.db.execute('select count(*) from products').fetchone()[0],1)
            self.assertEqual(json.loads(self.shop.setting('colorphotos:1')),{'0':0,'1':1,'2':2})
            self.shop.handle({'update_id':125,'message':{'chat':{'type':'private','id':1},'from':{'id':1},'text':url}})
            self.assertEqual(self.db.execute('select count(*) from products').fetchone()[0],1)
            self.assertIsNone(self.shop.add_wizard)
            api.assert_not_called()

    @patch.dict("os.environ",{},clear=True)
    def test_uncached_and_expired_without_api(self):
        import admin_ui
        with patch('admin_ui.time.time',return_value=admin_ui.EPROLO_VERIFIED['at']+86401), patch('eprolo_read.Client.catalogue') as api:
            self.assertIsNone(admin_ui.eprolo_lookup(self.shop,admin_ui.EPROLO_VERIFIED['key']))
            admin_ui.wizard_start(self.shop,2,True,'EPROLO','https://eprolo.com/app/product/another-sweater')
            self.assertEqual(self.shop.add_wizard['stage'],'ep_compact')
            api.assert_not_called()
        self.assertEqual(admin_ui.eprolo_key('https://eprolo.com.evil.com/app/product/a'),'')
        self.assertEqual(admin_ui.eprolo_key('https://eprolo.com/app/mproductdetail.html?id=123&foo=x'),'id:123')

    def test_catalogue_exact_variants_and_images(self):
        import admin_ui
        row={'id':1,'status':1,'handle':'test','title':'Shirt','optionlist':[{'name':'Size','position':1},{'name':'Color','position':2}],
            'imagelist':[{'id':2,'src':admin_ui.EPROLO_VERIFIED['images'][0]}],
            'variantlist':[{'productid':1,'inventory_quantity':3,'option1':'M','option2':'Black','imagesid':2,'cost':'10','weight':'500'}]}
        record=admin_ui.eprolo_record(row)
        self.assertEqual(record['sizes'],['M'])
        self.assertEqual(record['colors'],['Qora'])
        self.assertEqual(record['grams'],'500')
        row['variantlist'][0]['imagesid']=9
        self.assertIsNone(admin_ui.eprolo_record(row))

    def test_currency_outage_fallback_expires(self):
        import admin_ui
        ref=admin_ui.EPROLO_FX_REFERENCE
        with patch('admin_ui.currency_rates',side_effect=OSError('offline')), patch('admin_ui.time.time',return_value=ref['at']+3*86400):
            q=admin_ui.eprolo_cost_quote(self.shop,'9.36 5 600','Sviter')
            self.assertEqual(q['usd_rate'],ref['USD'])
            self.assertIn('zaxira kursi',q['fx_note'])
            self.assertGreater(q['sale'],q['high'])
        with patch('admin_ui.currency_rates',side_effect=OSError('offline')), patch('admin_ui.time.time',return_value=ref['at']+4*86400+1):
            with self.assertRaises(CJError): admin_ui.eprolo_cost_quote(self.shop,'9.36 5 600','Sviter')
