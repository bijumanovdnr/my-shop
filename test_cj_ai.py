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

    def test_three_per_call_and_existing_rolling_cap(self):
        items=[{**self.data,'pid':f'P{i}'} for i in range(25)]
        self.ai.review_many.side_effect=lambda group:[self.ai.review.return_value for _ in group]
        self.assertEqual(cj_ai.review_drafts(self.shop,items,100000,self.ai),24)
        self.assertEqual(self.ai.review_many.call_count,8)
        self.assertTrue(all(len(c.args[0])==3 for c in self.ai.review_many.call_args_list))
        self.ai.review.assert_not_called()
        self.assertNotIn('ai',items[-1])
        self.assertEqual(cj_ai.review_drafts(self.shop,[items[-1]],100001,self.ai),0)
        self.assertEqual(cj_ai.budget_status(self.shop,100001),'8/8 so‘rov (24 soat)')
        self.assertEqual(self.db.execute('SELECT count(*) FROM products').fetchone()[0],0)

    def test_group_response_independent_images_and_mapping(self):
        client=cj_ai.Client('dummy-key')
        client.image=Mock(return_value={'inlineData':{'mimeType':'image/jpeg','data':'eA=='}})
        client.generate=Mock(return_value=[{**self.ai.review.return_value,'item':i,'score':80+i} for i in (3,1,2)])
        result=client.review_many([self.data]*3)
        self.assertEqual([r['score'] for r in result],[81,82,83])
        self.assertEqual([r['visual'] for r in result],[True,False,False])
        payload=client.generate.call_args.args[0]
        self.assertEqual(payload['generationConfig']['maxOutputTokens'],1024)
        self.assertEqual(sum('inlineData' in p for p in payload['contents'][0]['parts']),1)
        client.generate.return_value=[{**self.ai.review.return_value,'item':1}]*3
        with self.assertRaises(cj_ai.AIError):
            client.review_many([self.data]*3)

    def test_group_failure_preserves_budget_and_pauses(self):
        self.ai.review_many.side_effect=cj_ai.AILimit('limit')
        items=[{**self.data,'pid':f'P{i}'} for i in range(6)]
        self.assertEqual(cj_ai.review_drafts(self.shop,items,100000,self.ai),0)
        self.assertTrue(all('ai' not in d for d in items))
        self.assertEqual(cj_ai.budget_status(self.shop,100000),'1/8 so‘rov (24 soat)')
        self.assertEqual(cj_ai.review_drafts(self.shop,items,100001,self.ai),0)
        self.ai.review_many.assert_called_once()

    def test_search_rotation_retention_and_manual_guard(self):
        self.shop.set_setting("cj:all:calls","[]") # fake supplier has no API reservations
        supplier=Mock()
        supplier.search.side_effect=lambda term,page: [{'id':f'P{(supplier.search.call_count-1)//4+1}'}]
        supplier.detail.side_effect=lambda pid:{**self.data,'pid':pid,'variants':[{**self.data['variants'][0],'vid':pid+'V'}]}
        with patch('cj_ai.configured',return_value=True),patch('cj_ai.Client',return_value=self.ai),patch('cj_import.usd_rate',return_value='12500'):
            for i in range(4):
                now=100000+i*1800
                self.shop.set_setting('cj:next','0')
                cj_import.batch(self.shop,supplier,now)
                self.assertIn(f'P{i+1}',json.loads(self.shop.setting('cj:batch'))['products'])
            self.shop.set_setting('cj:next','0')
            cj_import.batch(self.shop,supplier,108000)
        self.assertEqual(len(supplier.search.call_args_list),16)
        self.assertEqual(set(json.loads(self.shop.setting('cj:batch'))['products']),{'P1','P2','P3','P4'})
        self.assertEqual(len(cj_import.search_runs(self.shop,108000)),4)
        self.assertEqual(int(self.shop.setting('cj:next')),186400)


    def test_transient_retries_are_bounded_and_counted(self):
        self.ai.review.side_effect=cj_ai.AITransient('temporary')
        for now,delay in ((100000,900),(100900,1800),(102700,86400)):
            self.assertFalse(cj_ai.review_draft(self.shop,self.data,now,self.ai))
            self.assertEqual(int(self.shop.setting('cj:ai:pause')),now+delay)
            self.assertFalse(cj_ai.review_draft(self.shop,self.data,now+1,self.ai))
        self.assertEqual(self.ai.review.call_count,3)
        self.assertEqual(cj_ai.budget_status(self.shop,102700),'3/8 so‘rov (24 soat)')
        self.assertEqual(self.shop.setting('cj:ai:kind'),'hold')

    def test_legacy_pause_and_independent_queue_recovery(self):
        now=100000
        d={**self.data,'season':'winter','audience':'men','updated':now-3600}
        cj_import.save_draft(self.shop,d)
        self.shop.set_setting('cj:batch',json.dumps({'season':'winter','audience':'both','products':{'P1':1},'fx':'12500'}))
        self.shop.set_setting('cj:next',now+21600)
        self.shop.set_setting('cj:ai:status','Gemini javobi olinmadi')
        self.shop.set_setting('cj:ai:pause',now-3600+86400)
        self.shop.set_setting('cj:ai:requests',json.dumps([now-3600]))
        self.assertEqual(cj_import.review_queue(self.shop,now,self.ai),1)
        self.assertEqual(json.loads(self.shop.setting('cj:draft:P1'))['ai']['score'],94)
        self.assertEqual(cj_ai.budget_status(self.shop,now),'2/8 so‘rov (24 soat)')
        self.assertEqual(self.shop.setting('cj:next'),str(now+21600))
        self.assertEqual(cj_import.review_queue(self.shop,now+900,self.ai),0)
        self.assertEqual(self.db.execute('SELECT count(*) FROM products').fetchone()[0],0)
        self.ai.review.assert_called_once()

    def test_legacy_real_quota_not_migrated(self):
        self.shop.set_setting('cj:ai:status','Gemini to‘lov yoki so‘rov limitiga yetildi')
        self.shop.set_setting('cj:ai:pause',180000)
        cj_ai.migrate_retry(self.shop)
        self.assertEqual(self.shop.setting('cj:ai:pause'),'180000')

    def test_transport_errors_keep_secret_out(self):
        from urllib.error import HTTPError, URLError
        client=cj_ai.Client('dummy-key')
        client.opener=Mock()
        for code,cls in ((429,cj_ai.AILimit),(503,cj_ai.AITransient),(403,cj_ai.AIError)):
            client.opener.open.side_effect=HTTPError('secret-url',code,'secret-body',{},None)
            with self.assertRaises(cls) as exc:
                client.generate({})
            self.assertNotIn('secret',str(exc.exception))
        client.opener.open.side_effect=URLError('secret-url')
        with self.assertRaises(cj_ai.AITransient) as exc:
            client.generate({})
        self.assertNotIn('secret',str(exc.exception))

class StyleTests(unittest.TestCase):
    setUp=AITests.setUp
    tearDown=AITests.tearDown

    def test_season_and_style(self):
        for season,title in [('winter','summer shorts'),('summer','winter fleece hoodie'),('winter','Men retro leather boots'),('spring','ski suit'),('autumn','beachwear')]:
            self.assertTrue(cj_ai.conflict(dict(title=title,season=season)))
        for season,title in [('winter','Padded vest'),('summer','Linen shirt'),('winter','Lined Chelsea boots'),('winter','Retro bomber jacket')]:
            self.assertFalse(cj_ai.conflict(dict(title=title,season=season)))
        self.data.update(title='Vintage leather boots',season='winter')
        cj_ai.review_draft(self.shop,self.data,100000,self.ai)
        self.assertLess(self.data['ai']['score'],70)

    def test_rotation_and_feedback(self):
        self.shop.set_setting('cj:audience','both')
        for season in cj_ai.POOLS:
            first=cj_ai.search_terms(self.shop,season,0)
            self.assertEqual(len(first),4)
            self.shop.set_setting('cj:mix:'+season+':both','3')
            self.assertNotEqual(first,cj_ai.search_terms(self.shop,season,0))
        d=dict(title='Men skinny jeans',season='winter',audience='men')
        cj_ai.remember_rejection(self.shop,d)
        self.assertEqual(cj_ai.preference(self.shop,d),1)
        for change in [dict(season='spring'),dict(audience='women'),dict(title='straight jeans')]:
            self.assertEqual(cj_ai.preference(self.shop,{**d,**change}),0)


    def test_every_season_has_shoes_and_accessories(self):
        import cj_approval as ap
        for season,pools in cj_ai.EXTRAS.items():
            for audience in ('men','women','both'):
                self.shop.set_setting('cj:audience',audience)
                seen=set()
                for turn in range(4*max(map(len,pools))):
                    self.shop.set_setting('cj:mix:'+season+':'+audience,turn)
                    queries=cj_ai.search_terms(self.shop,season,0)
                    self.assertEqual(len(queries),4)
                    self.assertTrue(all(t.split(' ',1)[1] in cj_ai.POOLS[season][1].split(',') for t,g in queries[:3]))
                    self.assertIn(ap.category(queries[3][0]),('oyoq','boshqa'))
                    seen.update(t for t,g in queries)
                for gender in (('men','women') if audience=='both' else (audience,)):
                    for t in sum(pools,()):
                        self.assertIn(gender+' '+t,seen)
        self.assertEqual(ap.options({'option':'black EU 42'},'Leather sneakers'),('oyoq','EU 42','Qora'))
        self.assertEqual(ap.options({'option':'beige one size'},'Bucket hat'),('boshqa','ONE SIZE','Bej'))
        self.assertIsNone(ap.options({'option':'black'},'Summer cap'))
