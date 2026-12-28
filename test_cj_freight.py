import json
import unittest
from unittest.mock import Mock, patch
import cj_import as cj
import cj_freight as freight
import cj_safety as safety
import test_cj_approval as approvals

class FreightTests(unittest.TestCase):
    setUp=approvals.ApprovalTests.setUp
    tearDown=approvals.ApprovalTests.tearDown
    msg=approvals.ApprovalTests.msg
    click=approvals.ApprovalTests.click
    button=approvals.ApprovalTests.button
    count=approvals.ApprovalTests.count
    select_variant=approvals.ApprovalTests.select_variant

    def test_real_route_and_choice(self):
        client=cj.Client('dummy')
        with patch.object(client,'request',return_value=[
            {'logisticName':'S.F','logisticPrice':5},
            {'logisticName':'YTO China Domestic','logisticPrice':2.49,'logisticAging':'2-3'},
            {'logisticName':'unavailable','logisticPrice':0,'available':False},
            {'logisticName':'bad','logisticPrice':-1},
        ]) as api:
            self.assertEqual(client.domestic_freight('V1'),{'usd':'2.49','method':'YTO China Domestic','days':'2-3'})
            api.assert_called_once_with('logistic/freightCalculate',body={'startCountryCode':'CN','endCountryCode':'CN','products':[{'vid':'V1','quantity':1}]})
        self.assertEqual(freight.parse([{'logisticName':'YTO','logisticPrice':0}])['usd'],'0')
        self.assertEqual(freight.parse([{'logisticName':'YTO','logisticPrice':2,'taxesFee':1,'totalPostageFee':4}])['usd'],'4')
        for bad in (None,[],[{'logisticName':'Missing price'}],[{'logisticName':'Bad','logisticPrice':'NaN'}]):
            with self.assertRaises(cj.CJError): freight.parse(bad)

    def test_confirmed_warehouse_no_flat_tariff_needed(self):
        self.app.set_setting('cj:tariff','{}')
        self.app.set_setting('cj:cargo:rate','9.49')
        self.app.set_setting('cj:margin','30')
        with patch('cj_import.usd_rate',return_value='12500'):
            self.click(1,self.select_variant())
            self.assertIn('Tasdiqlash',str(self.api.actions[-1]))
            self.click(1,self.button())
        self.assertEqual(self.count(),1)
        self.app._cj.domestic_freight.assert_called_once_with('V1')

    def test_cache_reuse_and_invalidation(self):
        c=self.app._cj; v=self.raw['variants'][0]
        cfg=freight.tariff(self.app)
        self.assertEqual(freight.get(self.app,c,v,cfg,now=1000)['usd'],'2')
        freight.get(self.app,c,v,cfg,now=1100)
        self.assertEqual(c.domestic_freight.call_count,1)
        freight.get(self.app,c,{**v,'grams':'600'},cfg,now=1150)
        freight.get(self.app,c,{**v,'grams':'600'},cfg,now=1150+freight.TTL)
        self.assertEqual(c.domestic_freight.call_count,3)
        self.app.set_setting('cj:warehouse:address','Different confirmed warehouse')
        freight.get(self.app,c,{**v,'grams':'600'},freight.tariff(self.app),now=1160+freight.TTL)
        self.assertEqual(c.domestic_freight.call_count,4)

    def test_each_variant_uses_own_freight_and_max_price(self):
        import cj_ai
        self.raw['variants']=[dict(self.raw['variants'][0],vid='V'+str(i),option=o) for i,o in enumerate(['Black-M','Black-L','Camel-M','Camel-L'],1)]
        d=json.loads(self.app.setting('cj:draft:P1'))
        d['variants']=self.raw['variants']
        d['ai']['fingerprint']=cj_ai.fingerprint(d)
        cj.save_draft(self.app,d)
        costs={'V1':'1','V2':'4.75','V3':'2','V4':'3'}
        self.app._cj.domestic_freight.side_effect=lambda vid:{'usd':costs[vid],'method':'YTO','days':'2-3'}
        with patch('cj_import.usd_rate',return_value='12500'):
            self.click(1,self.select_variant())
            self.click(1,self.button())
        self.assertEqual(self.count(),1)
        self.assertEqual(self.app._cj.domestic_freight.call_count,4)
        prod=self.db.execute('SELECT * FROM products').fetchone()
        meta=json.loads(self.app.setting('cj:product:'+str(prod['id'])))
        self.assertEqual(meta['vid'],'V2')
        self.assertEqual(meta['domestic'],'4.75')
        self.assertEqual(set(meta['shipping']),set(costs))
        expected=safety.safe_quote(self.raw['variants'][1],{'cargo':'8','domestic':'4.75','margin':'25'},'12500')['sale']
        self.assertEqual(prod['price'],expected)
        self.app.set_setting('cj:tariff','{"cargo":"8","domestic":"0","margin":"25"}')
        self.assertEqual(safety.published_config(self.app,meta)['domestic'],'4.75')

    def test_missing_quote_or_quota_never_publishes(self):
        v=self.select_variant()
        for error in (cj.CJError('CJ Xitoy ichida yetkazish narxini qaytarmadi.'),cj.CJQuotaError('CJ ichki limit tugadi.')):
            self.app._cj.domestic_freight.side_effect=error
            with patch('cj_import.usd_rate',return_value='12500'):
                self.click(1,v)
            self.assertIn(str(error),self.api.actions[-1][1].get('caption',self.api.actions[-1][1].get('text','')))
            self.assertTrue(self.button().startswith('cjretry:'))
            self.assertEqual(self.count(),0)

    def test_expired_cached_shipping_change_blocks_approval(self):
        with patch('cj_import.usd_rate',return_value='12500'):
            self.click(1,self.select_variant())
            ok=self.button()
            cache=json.loads(self.app.setting('cj:freight:V1'))
            cache['at']-=freight.TTL
            self.app.set_setting('cj:freight:V1',json.dumps(cache))
            self.app._cj.domestic_freight.return_value={'usd':'10','method':'YTO','days':'2-3'}
            self.click(1,ok)
        self.assertIn('yetkazish narxi yoki usuli o‘zgargan',self.api.actions[-1][1]['text'])
        self.assertEqual(self.count(),0)

    def test_background_reserves_quota(self):
        # A single shared ledger protects both calls, reserving remaining slots for admins.
        for n,background,allowed in [(35,True,True),(36,True,False),(36,False,True),(63,False,True),(64,False,False)]:
            db=Mock()
            db.__enter__=Mock(return_value=db)
            db.__exit__=Mock(return_value=False)
            db.execute.side_effect=[Mock(**{'fetchone.return_value':None}),Mock(),Mock(**{'fetchone.return_value':{'value':json.dumps([999]*n)}}),Mock()]
            with patch('storage.Postgres',return_value=db):
                self.assertEqual(cj.reserve_cj_call('fake',now=1000,background=background),allowed)

if __name__=='__main__': unittest.main()
