import copy
import json
from unittest.mock import Mock, patch
import unittest
import test_main
import cj_ai
import cj_import
import cj_approval

class ApprovalTests(unittest.TestCase):
    tearDown = test_main.ShopTest.tearDown
    msg = test_main.ShopTest.msg
    click = test_main.ShopTest.click
    channel_posts = test_main.ShopTest.channel_posts
    # Reuse the real Telegram callback harness, not live services.
    def setUp(self):
        test_main.ShopTest.setUp(self)
        self.raw={'pid':'P1','title':'Men wool coat','variants':[{'vid':'V1','option':'Black-M','usd':'10','grams':'500','photo':'https://cf.cjdropshipping.com/one.jpg'}]}
        d={**copy.deepcopy(self.raw),'season':'winter'}
        d['ai']={'score':94,'title':'Klassik palto','description':'Minimalistik bichim.','reason':'Mavsumga mos.','visual':True,'fingerprint':cj_ai.fingerprint(d)}
        cj_import.save_draft(self.app,d)
        self.app.set_setting('cj:batch',json.dumps({'season':'winter','products':{'P1':1}}))
        self.app.set_setting('cj:tariff',json.dumps({'cargo':'8','domestic':'2','margin':'25'}))
        self.app.set_setting('cj:warehouse','ok')
        self.app.set_setting('cj:warehouse:address','Test confirmed warehouse')
        self.msg(1,'/autopost on')
        self.app._cj=Mock()
        self.app._cj.detail.side_effect=lambda _:copy.deepcopy(self.raw)
        self.app._cj.domestic_freight.return_value={'usd':'2','method':'YTO China Domestic','days':'2-3'}
        orig=self.api.call
        def call(method,**params):
            r=orig(method,**params)
            if method=='sendPhoto': r['photo']=[{'file_id':'fakephoto'+str(len(self.api.actions))}]
            return r
        self.api.call=call
    def count(self):
        return self.db.execute('SELECT count(*) FROM products').fetchone()[0]
    def button(self,row=0,col=0):
        return self.api.actions[-1][1]['reply_markup']['inline_keyboard'][row][col]['callback_data']
    def select_variant(self):
        self.msg(1,'/cjreview')
        self.click(1,self.button())
        return self.button()
    def test_review_approval_and_dedupe(self):
        v=self.select_variant()
        self.assertEqual(self.count(),0)
        with patch('cj_import.usd_rate',return_value='12500'):
            self.click(2,v)
            self.app._cj.detail.assert_not_called()
            self.click(1,v)
            ok=self.button()
            self.click(2,ok)
            self.assertEqual(self.count(),0)
            self.click(1,ok)
            self.click(1,ok)
        self.assertEqual(self.count(),1)
        row=self.db.execute('SELECT * FROM products').fetchone()
        self.assertEqual((row['price'],row['post'],json.loads(row['sizes']),json.loads(row['colors'])),(280000,'queued',['M'],['Qora']))
        self.assertEqual(self.app.setting('description:'+str(row['id'])),'Minimalistik bichim.')
        self.app.publish_one(test_main.POST_NOON)
        self.app.publish_one(test_main.POST_NOON)
        self.assertEqual(len(self.channel_posts()),1)
        self.assertIn('Minimalistik bichim.',self.channel_posts()[0][1]['caption'])
    def test_coat_all(self):
        import fulfillment
        self.raw['variants']=[dict(self.raw['variants'][0],vid='V'+str(i),option=o) for i,o in enumerate(['Black-M','Black-L','Camel-M','Camel-L'],1)]
        d=json.loads(self.app.setting('cj:draft:P1'))
        d['variants']=self.raw['variants']
        d['ai']['fingerprint']=cj_ai.fingerprint(d)
        cj_import.save_draft(self.app,d)
        with patch('cj_import.usd_rate',return_value='12500'):
            self.click(1,self.select_variant())
            self.click(1,self.button())
        self.assertEqual(self.count(),1)
        pid=self.db.execute('SELECT id FROM products').fetchone()[0]
        self.assertEqual(fulfillment.source(self.app,pid,'L','Tuya rang')[0]['vid'],'V4')
        self.app.publish_one(test_main.POST_NOON)
        self.assertIn('M, L',self.channel_posts()[0][1]['caption'])

    def set_variants(self,options):
        self.raw['variants']=[dict(self.raw['variants'][0],vid=f'V{i}',option=o,
                                   photo='https://cf.cjdropshipping.com/'+o.split('-')[0]+'.jpg')
                              for i,o in enumerate(options,1)]
        d=json.loads(self.app.setting('cj:draft:P1'))
        d['variants']=copy.deepcopy(self.raw['variants'])
        d['ai']['fingerprint']=cj_ai.fingerprint(d)
        cj_import.save_draft(self.app,d)
        return d

    def test_sparse_colors_one_listing_and_no_invalid_order(self):
        import fulfillment
        import web_orders
        options=[f'{c}-{z}' for c in ('Black','Camel','Grey','White','Brown') for z in ('S','M','L','XL','2XL','3XL') if (c,z)!=('Camel','3XL')]
        self.set_variants(options)
        v=self.select_variant()
        buttons=self.api.actions[-1][1]['reply_markup']['inline_keyboard']
        self.assertEqual(sum(b['callback_data'].startswith('cjvariant:') for row in buttons for b in row),1)
        with patch('cj_import.usd_rate',return_value='12500'):
            self.click(1,v)
            self.click(1,self.button())
        self.assertEqual(self.count(),1)
        p=self.db.execute('SELECT * FROM products').fetchone()
        pid=p['id']
        self.assertEqual(self.app._cj.domestic_freight.call_count,29)
        self.assertEqual(len(json.loads(self.app.setting('variantpairs:'+str(pid)))),29)
        self.assertEqual(fulfillment.source(self.app,pid,'S','Qora')[0]['vid'],'V1')
        self.assertFalse(fulfillment.valid_pair(self.app,pid,'3XL','Tuya rang'))
        self.assertRaises(ValueError,web_orders.get_items,self.app,[(pid,5,1,1)])
        self.assertEqual(web_orders.get_items(self.app,[(pid,0,1,1)])[0]['color'],'Tuya rang')
        n=self.click(3,'buy:'+str(pid))
        self.click(3,f'size:{n}:5')
        self.assertNotIn('Tuya rang',str(self.api.actions[-1][1]['reply_markup']))
        self.click(3,f'color:{n}:1')
        self.click(3,f'ok:{n}')
        self.assertEqual(self.db.execute('SELECT count(*) FROM orders').fetchone()[0],0)
        self.app.publish_one(test_main.POST_NOON)
        self.assertEqual(len(self.channel_posts()),1)
        self.assertEqual(self.channel_posts()[0][0],'sendMediaGroup')
        self.assertEqual(len(self.channel_posts()[0][1]['media']),5)

    def test_old_partial_button_and_low_quota_do_not_spend(self):
        import time
        d=self.set_variants(['Black-M','Camel-L','Camel-XL'])
        partial=cj_approval.token(self.app,{'kind':'variant','pid':'P1','vid':'V1','ids':['V1'],
                     'fingerprint':d['ai']['fingerprint'],'owner':True})
        self.click(1,'cjvariant:'+partial)
        self.assertIn('Eski qisman',self.api.actions[-1][1]['text'])
        self.app._cj.detail.assert_not_called()
        self.app.set_setting('cj:all:calls',json.dumps([int(time.time())]*62))
        self.click(1,self.select_variant())
        self.assertTrue(self.button().startswith('cjretry:'))
        self.app._cj.detail.assert_not_called()
        self.app._cj.domestic_freight.assert_not_called()
        self.assertEqual(self.count(),0)

    def test_rejected_stays_hidden_and_old_buttons_are_invalid(self):
        d=self.set_variants(['Black-M','Camel-L'])
        v=self.select_variant()
        reject=self.button(1,0)
        self.click(1,reject)
        self.assertFalse(self.app.setting('cj:draft:P1'))
        self.assertTrue(self.app.setting('cj:rejected:P1'))
        cj_import.save_draft(self.app,d)
        self.assertFalse(self.app.setting('cj:draft:P1'))
        self.click(1,v)
        self.app._cj.detail.assert_not_called()
        self.msg(1,'/cjreview')
        self.assertIn('Topilgan: 0',self.api.actions[-1][1]['text'])

    def test_admin_menu_replaced_and_customer_messages_preserved(self):
        self.msg(1,'/panel')
        old=int(self.app.setting('admin:screen'))
        self.msg(3,'/start')
        self.msg(1,'/cjreview')
        self.assertNotEqual(int(self.app.setting('admin:screen')),old)
        deleted=[p for m,p in self.api.actions if m=='deleteMessage']
        self.assertIn({'chat_id':1,'message_id':old},deleted)
        self.assertTrue(all(p['chat_id']==1 for p in deleted))

    def test_warehouse_and_price_change(self):
        v=self.select_variant()
        self.app.set_setting('cj:warehouse','off')
        self.click(1,v)
        self.assertIn('ombori tasdiqlanishi',self.api.actions[-1][1]['text'])
        self.app.set_setting('cj:warehouse','ok')
        with patch('cj_import.usd_rate',return_value='12500'):
            self.click(1,v)
            ok=self.button()
            self.raw['variants'][0]['usd']='11'
            self.click(1,ok)
            self.assertIn('o‘zgargan',self.api.actions[-1][1]['text'])
        self.assertEqual(self.count(),0)
    def test_reject(self):
        self.select_variant()
        self.click(1,self.button(1,0))
        self.msg(1,'/cjreview')
        self.assertIn('tayyor tavsiya yo‘q',self.api.actions[-1][1]['text'])
        self.assertEqual(self.count(),0)

    def test_group_explicit_confirmation(self):
        v=self.select_variant()
        with patch('cj_import.usd_rate',return_value='12500'):
            self.click(1,v)
            self.click(1,self.button(1,0))
            group=self.button()
            self.assertEqual(self.count(),0)
            self.click(2,group)
            self.assertEqual(self.count(),0)
            self.click(1,group)
            self.click(1,group)
        self.assertEqual(self.count(),1)

    def test_exact_variant_delimiters(self):
        for raw in ('Black-M','M Black','Dark-Gray-M','M / dark gray'):
            self.assertTrue(cj_approval.options({'option':raw},'Men coat'))
        for raw in ('Black','M','Black-White-M','M-XL-Black'):
            self.assertIsNone(cj_approval.options({'option':raw},'Men coat'))

    def test_paginated_recommendations_owner_only(self):
        products={}
        for i in range(8):
            d={**copy.deepcopy(self.raw),'pid':f'P{i+1}','season':'winter'}
            d['variants'][0]['vid']=f'V{i+1}'
            d['ai']={'score':95-i,'title':f'Palto {i+1}','description':'Klassik.','reason':'Mos.','visual':False,'fingerprint':cj_ai.fingerprint(d)}
            cj_import.save_draft(self.app,d)
            products[d['pid']]=1
        self.app.set_setting('cj:batch',json.dumps({'season':'winter','products':products}))
        self.msg(1,'/cjreview')
        msg=self.api.actions[-1][1]
        self.assertIn('Sahifa 1/2',msg['text'])
        self.assertIn('Tavsiya: 8',msg['text'])
        rows=msg['reply_markup']['inline_keyboard']
        self.assertEqual(sum(r[0]['callback_data'].startswith('cjview:') for r in rows),6)
        self.click(2,'cjlist:1')
        self.assertNotIn('Sahifa 2/2',str(self.api.actions[-1]))
        self.click(1,'cjlist:1')
        msg=self.api.actions[-1][1]
        self.assertIn('Sahifa 2/2',msg['text'])
        self.assertEqual(sum(r[0]['callback_data'].startswith('cjview:') for r in msg['reply_markup']['inline_keyboard']),2)
        self.click(1,self.button())
        self.assertIn('faqat katalog matnini',self.api.actions[-1][1]['caption'])
        self.assertEqual(self.count(),0)


    def test_all_found_owner_review_without_api_and_low_score_approval(self):
        original=json.loads(self.app.setting('cj:draft:P1'))
        def add(pid, score, option='Black-M'):
            d=copy.deepcopy(original)
            d['pid']=pid
            d['variants'][0].update(vid='V'+pid[1:],option=option)
            if score is None: d.pop('ai')
            else: d['ai'].update(score=score,fingerprint=cj_ai.fingerprint(d))
            cj_import.save_draft(self.app,d)
            return d
        low=add('P2',25)
        add('P3',None)
        add('P4',None,'Unknown')
        self.app.set_setting('cj:batch',json.dumps({'season':'winter','products':{f'P{i}':1 for i in range(1,5)}}))
        with patch('cj_ai.Client.generate',side_effect=AssertionError('No AI browsing')):
            self.msg(1,'/cjreview')
            self.assertIn('Topilgan: 4',self.api.actions[-1][1]['text'])
            self.assertIn('Tavsiya: 1',self.api.actions[-1][1]['text'])
            buttons=self.api.actions[-1][1]['reply_markup']['inline_keyboard']
            ids=[r[0]['callback_data'] for r in buttons if r[0]['callback_data'].startswith('cjview:')]
            self.assertEqual(len(ids),4)
            self.click(1,ids[0])
            self.click(1,self.button(1,0)) # Reject; still has next in original traversal.
            self.assertIn('Topilgan: 3',self.api.actions[-1][1]['text'])
            self.assertFalse(self.app.setting('cj:draft:P1'))
            nav=self.button()
            self.click(1,nav)
            self.assertIn('25/100',self.api.actions[-1][1]['caption'])
            variant=self.button()
            self.click(1,ids[2])
            self.assertIn('AI bahosi mavjud emas',self.api.actions[-1][1]['caption'])
            self.click(1,ids[3])
            self.assertIn('Aniq variant yo‘q',self.api.actions[-1][1]['caption'])
            self.assertEqual(self.button(),'manage:56')
            self.app._cj.detail.assert_not_called()
            self.app._cj.domestic_freight.assert_not_called()
            self.assertEqual(self.count(),0)
            self.raw={k:low[k] for k in ('pid','title','variants')}
            with patch('cj_import.usd_rate',return_value='12500'):
                self.click(1,variant)
                self.click(1,self.button())
            self.assertEqual(self.count(),1)

    def test_manual_link_all_variants_gallery_and_confirmation(self):
        url='https://cjdropshipping.com/product/lapel-polo-sweater-mens-loose-sweater-p-P1.html?share=1'
        self.raw['title']='Lapel Polo Sweater Mens Loose Sweater'
        root='https://cf.cjdropshipping.com/'
        self.raw['variants']=[dict(self.raw['variants'][0],vid=f'V{i}',option=f'{color}-{size}',photo=root+color+'.jpg') for i,(color,size) in enumerate(((c,z) for c in ('Beige','Black','Brown','Grey') for z in ('M','L','XL','2XL','3XL')),1)]
        self.raw['photos']=[root+str(i)+'.jpg' for i in range(5)]
        existing=self.app.setting('cj:draft:P1')
        with patch('cj_import.usd_rate',return_value='12500'),patch('cj_ai.Client.generate',side_effect=AssertionError('no AI')):
            self.msg(2,url)
            self.app._cj.detail.assert_not_called()
            self.msg(1,url)
            self.app._cj.detail.assert_called_once_with('P1')
            self.assertEqual(self.app._cj.domestic_freight.call_count,20)
            self.assertEqual(self.count(),0)
            self.assertEqual(self.app.setting('cj:draft:P1'),existing)
            self.assertEqual(len([x for x in self.api.actions if x[0]=='sendPhoto']),10)
            ok=self.button()
            self.click(2,ok)
            self.assertEqual(self.count(),0)
            self.click(1,ok)
            self.click(1,ok)
        self.assertEqual(self.count(),1)
        row=self.db.execute('SELECT * FROM products').fetchone()
        self.assertEqual(row['title'],'Erkaklar uchun keng polo sviter')
        self.assertEqual(len(json.loads(row['colors'])),4)
        self.assertEqual(len(json.loads(row['sizes'])),5)
        self.assertEqual(len(json.loads(self.app.setting('gallery:'+str(row['id'])))),8)
        self.assertEqual(len(self.channel_posts()),0)
        self.app.publish_one(test_main.POST_NOON)
        self.assertEqual(len(self.channel_posts()),1)
        method,post=self.channel_posts()[0]
        self.assertEqual(method,'sendMediaGroup')
        self.assertEqual(len(post['media']),9)
        self.assertIn('M, L, XL, 2XL, 3XL',post['media'][0]['caption'])
        self.assertIn('https://t.me/',post['media'][0]['caption'])
        self.assertEqual(self.db.execute("SELECT post FROM products").fetchone()['post'],'sent')
        self.app.card(2,row)
        nav=self.api.actions[-1][1]['reply_markup']['inline_keyboard'][0]
        self.assertEqual(nav[1]['text'],'1/9')
        self.app.handle({'update_id':999,'callback_query':{'id':'cb','from':{'id':2},'message':{'chat':{'type':'private','id':2},'message_id':12},'data':nav[2]['callback_data']}})
        self.assertEqual(self.api.actions[-1][0],'editMessageMedia')
        self.assertIn('2/9',str(self.api.actions[-1][1]['reply_markup']))

    def test_manual_link_low_quota_and_changed_variants(self):
        import time
        url='https://www.cjdropshipping.com/product/coat-p-P1.html'
        self.raw['variants']=[dict(self.raw['variants'][0],vid=f'V{i}',option=f'{c}-{z}') for i,(c,z) in enumerate(((c,z) for c in ('Black','Camel') for z in ('M','L','XL')),1)]
        self.app.set_setting('cj:all:calls',json.dumps([int(time.time())]*59))
        self.msg(1,url)
        self.assertIn('6 ta variant · bitta e’lon',self.api.actions[-1][1]['caption'])
        self.app._cj.domestic_freight.assert_not_called()
        variant=self.button()
        self.assertTrue(variant.startswith('cjretry:'))
        self.click(1,variant)
        self.assertIn('hali yetarli emas',self.api.actions[-1][1]['text'])
        self.app._cj.detail.assert_called_once()
        self.app._cj.domestic_freight.assert_not_called()
        self.app.set_setting('cj:all:calls','[]')
        with patch('cj_import.usd_rate',return_value='12500'):
            self.click(1,variant)
            ok=self.button()
            self.raw['variants'][0]['usd']='22'
            self.click(1,ok)
        self.assertIn('o‘zgargan',self.api.actions[-1][1]['text'])
        self.assertEqual(self.count(),0)

    def test_42_variants_low_quota_estimated_one_listing_and_checkout_gate(self):
        import time
        import fulfillment
        options=[f'{c}-{z}' for c in ('White','Black','Grey','Camel','Khaki','Navy') for z in ('M','L','XL','2XL','3XL','4XL','5XL')]
        self.set_variants(options)
        self.app.set_setting('cj:all:calls',json.dumps([int(time.time())]*33))
        self.click(1,self.select_variant())
        self.assertIn('42 ta variant',self.api.actions[-1][1]['caption'])
        self.assertTrue(self.app.setting('cj:pricing:P1'))
        estimate=self.button(1,0)
        self.click(2,estimate)
        self.assertEqual(self.count(),0)
        with patch('cj_import.usd_rate',return_value='12500'):
            self.click(1,estimate)
            self.assertIn('Taxminiy narx',self.api.actions[-1][1]['caption'])
            self.assertIn('42 variant',self.api.actions[-1][1]['caption'])
            ok=self.button()
            self.click(1,ok)
        self.assertEqual(self.count(),1)
        self.app._cj.detail.assert_not_called()
        self.app._cj.domestic_freight.assert_not_called()
        pid=self.db.execute('SELECT id FROM products').fetchone()[0]
        self.assertEqual(len(json.loads(self.app.setting('variantpairs:'+str(pid)))),42)
        self.assertTrue(json.loads(self.app.setting('cj:product:'+str(pid)))['estimated'])
        self.assertFalse(fulfillment.quote_ok(self.app,{'id':123,'product':pid,'size':'M','color':'Oq','price':300000,'quantity':1}))
        self.assertEqual(len(self.channel_posts()),0)
        self.app.publish_one(test_main.POST_NOON)
        self.assertIn('Narx taxminiy',str(self.channel_posts()))
        self.assertEqual(self.count(),1)

    def test_progressive_queue_and_historical_freight(self):
        import time
        import cj_freight
        options=[f'{c}-{z}' for c in ('Black','White') for z in ('S','M','L','XL','2XL','3XL')]
        self.set_variants(options)
        now=int(time.time())
        self.app.set_setting('cj:all:calls',json.dumps([now]*62))
        self.click(1,self.select_variant())
        token=self.button()
        # No supplier request while capped. The durable job continues in batches.
        cj_approval.process_pricing_queue(self.app,self.app._cj,self.api,1,now)
        self.app._cj.domestic_freight.assert_not_called()
        self.app.set_setting('cj:all:calls','[]')
        cj_approval.process_pricing_queue(self.app,self.app._cj,self.api,1,now)
        self.assertEqual(self.app._cj.domestic_freight.call_count,6)
        for v in self.raw['variants'][:6]:
            cache=json.loads(self.app.setting('cj:freight:'+v['vid']))
            cache['at']-=cj_freight.TTL+1
            self.app.set_setting('cj:freight:'+v['vid'],json.dumps(cache))
        cj_approval.process_pricing_queue(self.app,self.app._cj,self.api,1,now)
        self.assertEqual(self.app._cj.domestic_freight.call_count,12)
        self.assertIn('12 variant narxlandi',self.api.actions[-1][1]['text'])
        self.assertTrue(json.loads(self.app.setting('cj:pricing:P1'))['notified'])
        self.assertEqual(self.count(),0)
        with patch('cj_import.usd_rate',return_value='12500'):
            self.click(1,token)
        self.assertIn('Taxminiy narx',self.api.actions[-1][1]['caption'])
        self.assertEqual(self.app._cj.domestic_freight.call_count,12)

    def test_owner_selected_ai_uses_global_budget_not_link_slot(self):
        client=cj_import.Client(key='fake')
        self.app._cj=client
        selected=cj_approval.select_client(self.app,owner_review=True)
        self.assertTrue(selected.owner_review)
        self.assertIsNone(selected.owner_link)
        self.assertFalse(selected.background)

    def test_manual_link_strict_host(self):
        for url in ['http://cjdropshipping.com/product/coat-p-P1.html','https://cjdropshipping.com.evil.test/product/a-p-P1.html','https://a@cjdropshipping.com/product/coat-p-P1.html','https://cjdropshipping.com/product/coat-p-P1.html/extra','https://cjdropshipping.com:8080/product/coat-p-P1.html']:
            self.assertIsNone(cj_import.link_pid(url))
            self.msg(1,url)
        self.app._cj.detail.assert_not_called()
