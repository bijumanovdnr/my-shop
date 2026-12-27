import copy
import json
import unittest
from unittest.mock import Mock, patch
import cj_ai
import cj_import as cj
import cj_safety as s
import cj_watch
import fulfillment
import test_main

CFG={'cargo':'9.49','domestic':'1.43','margin':'25'}
V={'vid':'V1','option':'Black-M','usd':'2.99','grams':'500','photo':'https://cf.cjdropshipping.com/a.jpg'}

class SafetyTests(unittest.TestCase):
    def test_conservative_formula(self):
        q=s.safe_quote(V,CFG,'12200')
        self.assertEqual(q['billable'],500)
        self.assertEqual(q['cargo'],'9.49')
        self.assertGreater(q['high'],q['normal'])
        self.assertGreaterEqual(q['sale'],q['minimum'])
        self.assertGreaterEqual(q['profit'],10000)
        self.assertGreater(s.sale_price(dict(V,grams='900'),CFG,'12200'),q['sale'])
        self.assertGreater(s.sale_price(V,CFG,'14000'),q['sale'])
        self.assertGreater(s.sale_price(V,dict(CFG,domestic='5'), '12200'),q['sale'])
        with self.assertRaises(cj.CJError): s.safe_quote(dict(V,grams='0'),CFG,'12200')

    def test_launch_price_formula_and_owner_markup(self):
        v={'usd':'8.51','grams':'1220'}
        cfg={'cargo':'9.49','domestic':'2.49','margin':'20'}
        q=s.safe_quote(v,cfg,'12171.29')
        self.assertEqual(q['sale'],370000)
        self.assertEqual(q['reserve_percent'],'12')
        self.assertEqual(q['domestic'],'2.49')
        self.assertEqual(q['cargo'],'9.49')
        self.assertLess(s.sale_price(v,dict(cfg,margin='5'),'12171.29'),q['sale'])
        self.assertGreater(s.sale_price(v,dict(cfg,margin='30'),'12171.29'),q['sale'])
        self.assertGreater(s.sale_price(v,dict(cfg,cargo='13'),'12171.29'),q['sale'])
        self.assertGreater(s.sale_price(v,dict(cfg,fee_percent='2'),'12171.29'),q['sale'])

    def test_material_evidence_and_low_cost_rank(self):
        basic={'pid':'P1','title':'Men winter pants','variants':[V]}
        evidence=dict(basic,pid='P2',evidence={'description':'cotton fleece lined seams'})
        dear=copy.deepcopy(evidence); dear['variants'][0]['usd']='9'
        self.assertLess(s.rank(evidence,CFG,'12200'),s.rank(basic,CFG,'12200'))
        self.assertLess(s.rank(evidence,CFG,'12200'),s.rank(dear,CFG,'12200'))
        self.assertNotEqual(cj_ai.fingerprint(evidence),cj_ai.fingerprint(basic))
        self.assertEqual(s.evidence({'description':'<p>Polyester &amp; cotton</p>'})['description'],'Polyester & cotton')

    def test_budget_target_and_max_variant(self):
        cheap={'pid':'cheap','title':'Men knit sweater','variants':[dict(V,usd='7')]}
        dear={'pid':'dear','title':'Men wool coat','variants':[dict(V,usd='64.68')],'evidence':{'material':'wool','description':'lined'}}
        self.assertLess(s.budget_rank(cheap,CFG,'12200'),s.budget_rank(dear,CFG,'12200'))
        self.assertTrue(150000<=s.budget_estimate(cheap,CFG,'12200')<=350000)
        self.assertGreater(s.budget_estimate({**cheap,'variants':cheap['variants']+dear['variants']},CFG,'12200'),350000)
        self.assertEqual(s.estimated_grams('Erkaklar shim'),900)

    def test_packed_weight_uses_largest_known(self):
        c=cj.Client('fake')
        raw={'pid':'P1','productNameEn':'Men trousers','packingWeight':700,
             'materialNameEn':'Cotton','description':'<p>Fleece lined</p>',
             'variants':[{'vid':'V1','variantSellPrice':3,'variantWeight':500,'packingWeight':550,'variantKey':'Black-M'}]}
        with patch.object(c,'request',return_value=raw):
            d=c.detail('P1')
            self.assertEqual(d['variants'][0]['grams'],'700')
            self.assertEqual(d['evidence']['material'],'Cotton')
            self.assertEqual(c.inspect('P1')['variants']['V1']['grams'],'700')

class SafeFlowTests(unittest.TestCase):
    setUp=test_main.ShopTest.setUp
    tearDown=test_main.ShopTest.tearDown
    msg=test_main.ShopTest.msg
    click=test_main.ShopTest.click

    def setup_product(self):
        self.msg(1,'/add\nShim\n220000\nM\nQora\npastki')
        self.app.set_setting('cj:product:1',json.dumps({'pid':'P1','vid':'V1','supplier':V,'exchange':'12200',**CFG}))
        self.app.set_setting('cj:tariff',json.dumps(CFG))
    def test_final_quote_blocks_loss_and_expiry(self):
        self.setup_product()
        self.msg(4,'/start w1_1-0-0-1')
        self.click(4,f'webok:{self.sequence}')
        row=self.db.execute('SELECT * FROM orders').fetchone()
        oid=row['id']
        self.click(1,f'astatus:{oid}:0')
        self.assertEqual(self.db.execute('SELECT status FROM orders').fetchone()[0],'yangi')
        self.click(1,f'acjcost:{oid}')
        self.msg(1,'230000')
        self.assertFalse(fulfillment.quote_ok(self.app,row))
        self.click(1,f'apayok:{oid}:1')
        self.assertEqual(self.db.execute('SELECT payment FROM orders').fetchone()[0],'pending')
        self.click(1,f'acjcost:{oid}')
        self.msg(1,'170000')
        self.assertTrue(fulfillment.quote_ok(self.app,row))
        self.click(1,f'astatus:{oid}:0')
        self.assertEqual(self.db.execute('SELECT status FROM orders').fetchone()[0],'qabul')
        q=json.loads(self.app.setting(f'fulfill:quote:{oid}'))
        self.assertFalse(fulfillment.quote_ok(self.app,row,q['at']+s.QUOTE_TTL+1))
    def test_price_guard_and_watch_pause(self):
        self.setup_product()
        self.msg(1,'/sale 1 50000')
        self.assertEqual(self.db.execute('SELECT price FROM products WHERE id=1').fetchone()[0],220000)
        client=Mock()
        client.inspect.return_value={'availability':'found','variants':{'V1':{'usd':'15','grams':'900','option':'Black-M','cn_zero':False}}}
        with patch('cj_ai.Client.generate',side_effect=AssertionError('No AI calls')):
            cj_watch.run(self.app,client,1000,fx='12200')
        self.assertIsNone(self.app.product(1))
        self.assertFalse(cj_watch.can_resume(self.app,1))
        self.assertIn('xavfsiz',json.loads(self.app.setting('cj:watch:1'))['pending'])
        self.assertEqual(client.inspect.call_count,1)
        self.msg(1,'/price 1 600000')
        self.assertTrue(cj_watch.can_resume(self.app,1))
