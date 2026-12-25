import json
import sqlite3
import unittest
from unittest.mock import Mock, patch
from main import Shop
from test_main import FakeTelegram
import cj_ai
import cj_import

class AITests(unittest.TestCase):
    def setUp(self):
        self.db=sqlite3.connect(':memory:')
        self.api=FakeTelegram()
        self.shop=Shop(self.db,self.api,1,'@test_channel','DonWearTestBot')
        self.data={'pid':'P1','title':'Men wool style coat','variants':[{'vid':'V1','option':'black M','usd':'15','grams':'900','photo':'https://cf.cjdropshipping.com/one.jpg'}]}
        self.ai=Mock(); self.ai.review.return_value={'score':94,'title':'Qora klassik palto','description':'Minimalistik ko‘rinish.','reason':'Klassik rang va bichim.','visual':True}
    def tearDown(self): self.db.close()
    def test_cache_and_private(self):
        self.assertTrue(cj_ai.review_draft(self.shop,self.data,100000,self.ai))
        cj_import.save_draft(self.shop,self.data)
        new={**self.data}; new.pop('ai')
        self.assertFalse(cj_ai.review_draft(self.shop,new,100100,self.ai))
        self.assertEqual(new['ai']['score'],94)
        self.ai.review.assert_called_once()
        self.assertEqual(self.db.execute('SELECT count(*) FROM products').fetchone()[0],0)
        self.assertEqual(self.api.actions,[])
    def test_rate_cap_and_pause(self):
        self.shop.set_setting('cj:ai:requests',json.dumps([100000]*8))
        self.assertFalse(cj_ai.review_draft(self.shop,self.data,100001,self.ai))
        self.ai.review.assert_not_called()
        self.ai.review.side_effect=cj_ai.AILimit('Gemini limitiga yetildi')
        self.assertFalse(cj_ai.review_draft(self.shop,self.data,200000,self.ai))
        self.assertFalse(cj_ai.review_draft(self.shop,self.data,200001,self.ai))
        self.ai.review.assert_called_once()
        self.assertEqual(self.shop.setting('cj:ai:pause'),'286400')
    def test_bad_model_response(self):
        for bad in ({'score': True},{'score':101},{'score':50},{'score':'90'}):
            with self.assertRaises(cj_ai.AIError): cj_ai.normalize(bad,False)
    def test_ai_off(self):
        self.shop.set_setting('cj:ai:enabled','off')
        self.assertFalse(cj_ai.review_draft(self.shop,self.data,100000,self.ai))
        self.ai.review.assert_not_called()
    def test_http_payload(self):
        client=cj_ai.Client('dummy-key'); client.image=Mock(return_value={'inlineData':{'mimeType':'image/jpeg','data':'eA=='}})
        reply=Mock(); reply.read.return_value=json.dumps({'candidates':[{'content':{'parts':[{'text':json.dumps(self.ai.review.return_value)}]}}]}).encode()
        response=Mock(); response.__enter__=Mock(return_value=reply); response.__exit__=Mock()
        client.opener=Mock(); client.opener.open.return_value=response
        self.assertEqual(client.review(self.data)['score'],94)
        payload=json.loads(client.opener.open.call_args.args[0].data)
        self.assertIn('inlineData',payload['contents'][0]['parts'][1])
        self.assertNotIn('dummy-key',client.opener.open.call_args.args[0].full_url)
    def test_batch_review(self):
        supplier=Mock(); supplier.search.return_value=[{'id':'P1'}]; supplier.detail.return_value=self.data
        with patch('cj_ai.configured',return_value=True), patch('cj_ai.Client',return_value=self.ai), patch('cj_import.usd_rate',return_value='12500'):
            cj_import.batch(self.shop,supplier,100000)
            self.assertEqual(json.loads(self.shop.setting('cj:draft:P1'))['ai']['score'],94)
            self.assertEqual(json.loads(self.shop.setting('cj:batch'))['reviewed'],1)
            cj_import.auto_settings(self.shop,'winter')
            self.assertEqual(self.shop.setting('cj:terms'),cj_ai.TERMS)
        self.assertEqual(self.db.execute('SELECT count(*) FROM products').fetchone()[0],0)
    def test_season_switch_and_filter(self):
        self.shop.admin_command('/cjauto','yoz',{},1)
        self.assertEqual(cj_ai.season(self.shop),'summer')
        self.assertEqual(self.shop.setting('cj:next'),'0')
        supplier=Mock(); supplier.search.return_value=[{'id':'P1'}]; supplier.detail.return_value=self.data
        self.ai.review.return_value={**self.ai.review.return_value,'score':50}
        with patch('cj_ai.configured',return_value=True), patch('cj_ai.Client',return_value=self.ai), patch('cj_import.usd_rate',return_value='12500'):
            cj_import.batch(self.shop,supplier,100000)
            self.assertEqual([x.args[0] for x in supplier.search.call_args_list],cj_ai.SEASONS['summer'][1].split(','))
            cj_import.auto_settings(self.shop,'')
            self.assertNotIn('/cjimport P1',self.api.actions[-1][1]['text'])
            self.assertIn('tavsiya qilinmadi',self.api.actions[-1][1]['text'])
        self.shop.admin_command('/cjauto','baxor',{},2)
        self.assertEqual(cj_ai.season(self.shop),'spring')
        self.assertIn('yangi saralash kutilmoqda',self.api.actions[-1][1]['text'])
        self.assertNotIn('/cjimport P1',self.api.actions[-1][1]['text'])
    def test_season_buttons_admin_only(self):
        self.shop.admin_command('/panel','',{},1)
        self.assertIn('AI va import',str(self.api.actions[-1]))
        self.shop.callback({'update_id':1,'callback_query':{'id':'x','from':{'id':1},'message':{'chat':{'id':1,'type':'private'}},'data':'manage:26'}})
        self.assertIn('Mavsum tanlash',str(self.api.actions[-1]))
        self.shop.admin_command('/adminhelp','',{},1)
        self.assertIn('/cjseason',self.api.actions[-1][1]['text'])
        for uid in (2,1):
            self.shop.callback({'update_id':uid,'callback_query':{'id':'x','from':{'id':uid},'message':{'chat':{'id':uid,'type':'private'}},'data':'manage:13'}})
            self.assertEqual(cj_ai.season(self.shop),'autumn' if uid==1 else 'winter')
    def test_fingerprint_separate_seasons(self):
        self.assertNotEqual(cj_ai.fingerprint({**self.data,'season':'winter'}),cj_ai.fingerprint({**self.data,'season':'summer'}))


    def test_audience_options_and_permissions(self):
        self.assertEqual(cj_ai.audience(self.shop),'men')
        self.shop.callback({'update_id':2,'callback_query':{'id':'x','from':{'id':2},'message':{'chat':{'id':2,'type':'private'}},'data':'manage:20'}})
        self.assertEqual(cj_ai.audience(self.shop),'men')
        self.shop.admin_command('/cjauto','audience women',{},1)
        self.assertEqual(cj_ai.audience(self.shop),'women')
        self.assertTrue(all(g=='women' for _,g in cj_ai.search_terms(self.shop,'winter',0)))
        self.assertFalse(cj_ai.matches(self.data,self.shop))
        self.shop.admin_command('/cjauto','audience both',{},2)
        self.assertEqual([g for _,g in cj_ai.search_terms(self.shop,'winter',0)],['men','women','men','women'])
        self.assertNotEqual(cj_ai.fingerprint({**self.data,'audience':'women'}),cj_ai.fingerprint(self.data))
