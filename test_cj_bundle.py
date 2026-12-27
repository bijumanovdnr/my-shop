import copy
import json
from unittest.mock import patch
import test_cj_approval as ap_tests
import cj_ai
import cj_import
import cj_bundle
import unittest

class BundleTests(unittest.TestCase):
    setUp=ap_tests.ApprovalTests.setUp
    tearDown=ap_tests.ApprovalTests.tearDown
    msg=ap_tests.ApprovalTests.msg
    click=ap_tests.ApprovalTests.click
    button=ap_tests.ApprovalTests.button
    count=ap_tests.ApprovalTests.count
    channel_posts=ap_tests.ApprovalTests.channel_posts

    def seed(self,extra=False):
        raw=[self.raw,
             {'pid':'P2','title':'Men winter trousers','variants':[{'vid':'V2','option':'Black-M','usd':'10','grams':'500','photo':'https://cf.cjdropshipping.com/two.jpg'}]},
             {'pid':'P3','title':'Men classic boots','variants':[{'vid':'V3','option':'Brown-42','usd':'10','grams':'500','photo':'https://cf.cjdropshipping.com/three.jpg'}]}]
        if extra: raw.append({'pid':'P4','title':'Men wrist watch','variants':[dict(self.raw['variants'][0],vid='V4',option='Silver')]})
        for r in raw:
            d={**copy.deepcopy(r),'season':'winter','audience':'men'}
            d['ai']={'score':94,'title':r['title'],'description':'Klassik.','reason':'Mavsumga mos.','visual':True,'fingerprint':cj_ai.fingerprint(d)}
            cj_import.save_draft(self.app,d)
        self.app.set_setting('cj:batch',json.dumps({'season':'winter','products':{r['pid']:1 for r in raw}}))
        self.app._cj.detail.side_effect=lambda pid:copy.deepcopy(next(x for x in raw if x['pid']==pid))
        return raw

    def test_four_piece(self):
        import fulfillment
        self.seed(True)
        self.msg(1,'/cjreview')
        with patch('cj_import.usd_rate',return_value='12500'):
            self.click(1,self.button())
            self.click(1,self.button())
        self.assertEqual(self.count(),5)
        row=self.db.execute("SELECT * FROM products WHERE category='look'").fetchone()
        items=fulfillment.source(self.app,row['id'],json.loads(row['sizes'])[0],json.loads(row['colors'])[0])
        self.assertEqual([i['vid'] for i in items],['V1','V2','V3','V4'])

    def test_margin_owner_only_and_new_prices(self):
        self.msg(2,'/cjmargin 99')
        self.assertEqual(json.loads(self.app.setting('cj:tariff'))['margin'],'25')
        self.click(1,'manage:22')
        self.msg(1,'30')
        self.assertEqual(json.loads(self.app.setting('cj:tariff'))['margin'],'30')
        self.msg(1,'/cjmargin 999')
        self.assertEqual(json.loads(self.app.setting('cj:tariff'))['margin'],'30')

    def test_bundle_approval_price_and_dedupe(self):
        self.seed()
        self.msg(1,'/cjreview')
        look=self.button()
        self.assertTrue(look.startswith('cjlook:'))
        with patch('cj_import.usd_rate',return_value='12500'):
            self.click(2,look)
            self.assertEqual(self.count(),0)
            self.click(1,look)
            approve=self.button()
            self.assertTrue(approve.startswith('cjlookok:'))
            self.assertIn('798 000',self.api.actions[-1][1]['text'])
            self.click(1,approve)
            self.click(1,approve)
        self.assertEqual(self.count(),4)
        row=self.db.execute("SELECT * FROM products WHERE category='look'").fetchone()
        self.assertEqual(row['price'],798000)
        self.assertEqual(json.loads(row['sizes']),['M / M / 42'])
        meta=json.loads(self.app.setting('cj:bundle:'+str(row['id'])))
        self.assertEqual(meta['single_total'],840000)
        self.assertEqual(len(meta['component_ids']),3)
        self.msg(1,'/price '+str(meta['component_ids'][0])+' 100000')
        self.assertIn('Avval to‘plamni',self.api.actions[-1][1]['text'])
        for offset in (0,5*3600,8*3600,86400): self.app.publish_one(ap_tests.test_main.POST_NOON+offset)
        self.assertEqual(len(self.channel_posts()),4)
        self.assertIn('To‘plam chegirmasi: 5%',self.channel_posts()[-1][1]['caption'])

    def test_no_loss_or_stale_quote(self):
        self.seed()
        self.msg(1,'/cjreview')
        t=self.button()
        with patch('cj_import.usd_rate',return_value='12500'):
            self.msg(1,'/cjmargin 0')
            self.click(1,t)
            self.assertIn('tannarxni qoplamaydi',self.api.actions[-1][1]['text'])
            self.msg(1,'/cjmargin 25')
            self.click(1,t)
            approve=self.button()
            self.msg(1,'/cjmargin 30')
            self.click(1,approve)
            self.assertIn('ustama yoki kurs o‘zgardi',self.api.actions[-1][1]['text'])
        self.assertEqual(self.count(),0)

