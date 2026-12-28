"""Offline full customer/admin regression. All supplier and Telegram operations are simulated."""
import json
import time
import unittest
from unittest.mock import patch
import fulfillment
import loyalty
import payment_receipts as pr
import telegram_webhook
import test_main
import test_cj_approval

class FullFlow(unittest.TestCase):
    setUp=test_cj_approval.ApprovalTests.setUp
    tearDown=test_cj_approval.ApprovalTests.tearDown
    msg=test_cj_approval.ApprovalTests.msg
    click=test_cj_approval.ApprovalTests.click
    channel_posts=test_cj_approval.ApprovalTests.channel_posts
    count=test_cj_approval.ApprovalTests.count
    button=test_cj_approval.ApprovalTests.button
    select_variant=test_cj_approval.ApprovalTests.select_variant
    set_variants=test_cj_approval.ApprovalTests.set_variants

    def test_42_variant_ai_to_channel_order_receipts_delivery(self):
        sizes=('M','L','XL','2XL','3XL','4XL','5XL')
        self.set_variants([f'{c}-{z}' for c in ('White','Black','Grey','Camel','Khaki','Navy') for z in sizes])
        self.app.set_setting('cj:all:calls',json.dumps([int(time.time())]*64))
        self.click(1,self.select_variant())
        with patch('cj_import.usd_rate',return_value='12500'):
            self.click(1,self.button(1,0))
            self.click(1,self.button())
        [p]=self.db.execute('SELECT * FROM products').fetchall()
        pid=p['id']
        self.app.publish_one(test_main.POST_NOON)
        self.app.publish_one(test_main.POST_NOON)
        self.assertEqual(len(self.channel_posts()),1)
        self.assertIn('Narx taxminiy',str(self.channel_posts()))
        self.msg(4,f'/start p_{pid}')
        nonce=self.click(4,f'buy:{pid}')
        self.click(4,f'size:{nonce}:6')
        self.click(4,f'color:{nonce}:5')
        self.click(4,f'ok:{nonce}')
        self.click(4,f'ok:{nonce}')
        [row]=self.db.execute('SELECT * FROM orders').fetchall()
        oid=row['id']
        self.assertEqual(row['size'],'5XL')
        self.assertEqual(fulfillment.order_source(self.app,row)[0]['option'],'Navy-5XL')
        self.click(4,f'deliv:{oid}')
        self.msg(4,'+998900000000')
        self.msg(4,'Sinov manzili, Toshkent, 1-uy')
        self.assertIn('Sinov manzili',self.app.setting(f'fulfill:delivery:{oid}'))
        self.click(1,'manage:52')
        self.click(1,'paycard:1')
        self.msg(1,'0000000000000000\nSinov Egasi')
        self.click(1,f'payenable:{pr.card(self.app)["version"]}')
        self.click(4,f'payorder:{oid}')
        self.assertFalse(pr.ready(self.app,pr.order(self.app,oid)))
        self.msg(1,f'/status {oid} qabul')
        self.assertEqual(pr.order(self.app,oid)['status'],'yangi')
        self.click(1,f'acjcost:{oid}')
        self.msg(1,str(row['price']*60//100))
        self.click(1,f'finplan:{oid}')
        self.click(1,f'finok:{oid}')
        plan=loyalty.plan(self.app,oid)
        self.assertEqual(plan['advance']+plan['total']-plan['discount']-plan['advance'],row['price'])
        self.click(4,f'payorder:{oid}')
        self.assertIn('0000 0000 0000 0000',str(self.api.actions[-1]))
        self.click(4,f'paysend:{oid}')
        self.msg(4,'chek',photo=True)
        proof_id=self.sequence
        self.msg(4,f'/cancel {oid}')
        self.assertEqual(pr.order(self.app,oid)['status'],'yangi')
        self.msg(1,f'/status {oid} bekor')
        self.assertEqual(pr.order(self.app,oid)['status'],'yangi')
        self.click(1,f'apayok:{oid}:3')
        self.assertEqual(pr.order(self.app,oid)['payment'],'pending')
        self.click(5,f'payaccept:{proof_id}')
        self.assertEqual(pr.order(self.app,oid)['payment'],'pending')
        self.click(1,f'payaccept:{proof_id}')
        self.click(1,f'payaccept:{proof_id}')
        self.assertEqual(pr.order(self.app,oid)['payment'],'partial')
        self.msg(1,f'/status {oid} qabul')
        self.click(1,f'acjref:{oid}')
        self.msg(1,'TEST-CJ-1')
        self.click(1,f'acjtrack:{oid}')
        self.msg(1,'TEST-TRACK-1')
        self.msg(1,f'/status {oid} yolda')
        self.msg(1,f'/status {oid} tayyor')
        self.msg(1,f'/status {oid} yetkazildi')
        self.assertEqual(pr.order(self.app,oid)['status'],'tayyor')
        self.click(4,f'payorder:{oid}')
        self.assertIn(self.app.money(plan['total']-plan['discount']-plan['advance']),str(self.api.actions[-1]))
        self.click(4,f'paysend:{oid}')
        self.sequence+=1
        self.app.handle({'update_id':self.sequence,'message':{'from':{'id':4},'chat':{'id':4,'type':'private'},'photo':[{'file_id':'test-remainder','file_unique_id':'test-remainder'}]}})
        self.click(1,f'payaccept:{self.sequence}')
        self.assertEqual(pr.order(self.app,oid)['payment'],'paid')
        self.msg(1,f'/cost {oid} {plan["cost"]}')
        self.msg(1,f'/status {oid} yetkazildi')
        self.assertEqual(pr.order(self.app,oid)['status'],'yetkazildi')
        self.assertGreater(loyalty.balance(self.db,4),0)
        self.app._cj.detail.assert_not_called()
        self.app._cj.domestic_freight.assert_not_called()
        self.assertEqual(len(self.channel_posts()),1)

class Regression(unittest.TestCase):
    setUp=test_main.ShopTest.setUp
    tearDown=test_main.ShopTest.tearDown
    msg=test_main.ShopTest.msg
    click=test_main.ShopTest.click
    add=test_main.ShopTest.add
    channel_posts=test_main.ShopTest.channel_posts

    def test_price_changes_after_direct_telegram_preview(self):
        self.add()
        n=self.click(4,'buy:1')
        self.click(4,f'size:{n}:0')
        self.click(4,f'color:{n}:0')
        with self.db: self.db.execute('UPDATE products SET price=300000 WHERE id=1')
        self.click(4,f'ok:{n}')
        self.assertIn('o‘zgardi',self.api.actions[-1][1]['text'])
        self.assertEqual(self.db.execute('SELECT count(*) FROM orders').fetchone()[0],0)
        n=self.click(4,'buy:1')
        self.click(4,f'size:{n}:0')
        self.click(4,f'color:{n}:0')
        self.click(4,f'ok:{n}')
        self.assertEqual(self.db.execute('SELECT price FROM orders').fetchone()[0],300000)

    def test_manual_supplier_snapshot_survives_replacement(self):
        self.add()
        old={'source':'Pinduoduo | https://yangkeduo.com/goods.html','quote':{'cost':'40'}}
        self.app.set_setting('manual:supplier:1',json.dumps(old))
        self.msg(4,'/start w1_1-0-0-1')
        self.click(4,f'webok:{self.sequence}')
        row=self.db.execute('SELECT * FROM orders').fetchone()
        self.app.set_setting('manual:supplier:1','')
        self.assertEqual(fulfillment.manual_source(self.app,row),old)
        self.assertFalse(fulfillment.quote_ok(self.app,row))

    def test_persisted_wizard_survives_expired_transient_ui(self):
        self.click(1,'manage:43')
        self.msg(1,'Sinov palto')
        self.app.set_setting('ui:admin:state',json.dumps({'time':int(time.time())-3601,'step':None,'wizard':None}))
        self.app.add_wizard=self.app.panel_step=None
        telegram_webhook.load_ui(self.app,{'message':{'from':{'id':1}}})
        self.assertEqual(self.app.add_wizard['stage'],'price')
        self.msg(1,'250000')
        self.assertEqual(self.app.add_wizard['stage'],'sizes')

    def test_hosted_interrupted_post_recovers_without_resend(self):
        self.msg(1,'/autopost on')
        self.add()
        self.db.execute("UPDATE products SET post='sending',post_at=?",(test_main.POST_NOON-301,))
        self.app.publish_one(test_main.POST_NOON)
        self.app.publish_one(test_main.POST_NOON+1)
        self.assertEqual(self.db.execute('SELECT post FROM products').fetchone()[0],'check')
        self.assertFalse(self.channel_posts())

    def test_switching_from_receipt_to_address_clears_input(self):
        self.add()
        n=self.click(4,'buy:1')
        self.click(4,f'size:{n}:0')
        self.click(4,f'color:{n}:0')
        self.click(4,f'ok:{n}')
        oid=self.db.execute('SELECT id FROM orders').fetchone()[0]
        self.app.set_setting('payment:input:4',json.dumps({'oid':oid,'at':int(time.time())}))
        self.click(4,f'deliv:{oid}')
        self.assertFalse(self.app.setting('payment:input:4'))
        self.msg(4,'+998900000000')
        self.msg(4,'Sinov manzili, Toshkent, 1-uy')
        self.assertIn('Sinov manzili',self.app.setting(f'fulfill:delivery:{oid}'))

class AdminHTTPFlow(unittest.TestCase):
    def test_signed_web_admin_all_manual_sources_and_customer_cart(self):
        from pathlib import Path
        import sqlite3
        import tempfile
        import threading
        from urllib.request import Request,urlopen
        from urllib.error import HTTPError
        from catalog_web import make_http
        from main import Shop
        from test_customer_profile import TOKEN,signed
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/'test.db'
            db=sqlite3.connect(path)
            shop=Shop(db,test_main.FakeTelegram(),1,'@test_channel','DonWearTestBot')
            shop.set_setting('cj:cargo:rate','9.49')
            shop.set_setting('cj:margin','20')
            server=make_http(path,port=0,username='DonWearTestBot',admin_id=1,bot_token=TOKEN)
            thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
            origin=f'http://127.0.0.1:{server.server_port}'
            def request(route,uid=None,body=None):
                headers={}
                if uid: headers['Authorization']='tma '+signed(uid)
                if body is not None: headers['Content-Type']='application/json'
                req=Request(origin+route,data=json.dumps(body).encode() if body is not None else None,headers=headers)
                with urlopen(req,timeout=5) as r: return json.load(r)
            try:
                for i,(provider,cost,link) in enumerate((
                    ('EPROLO','5','https://eprolo.com/app/product/test'),
                    ('Pinduoduo','39.8','https://mobile.yangkeduo.com/goods.html'),
                    ('Panda Market','95000',''),
                    ('Erkin','120000',''),
                ),1):
                    body={'provider':provider,'title':f'Sinov shim {i}','category':'auto','sizes':'M,L','colors':'Qora,Bej','link':link,'cost':cost,'nonce':f'000000000000000{i}','images':['first','second']}
                    with self.assertRaises(HTTPError) as cm: request('/api/admin/create',4,body)
                    self.assertEqual(cm.exception.code,403)
                    cm.exception.close()
                    with patch('admin_ui.currency_rates',return_value={'USD':'12500','CNY':'1700'}),patch('web_admin.upload',side_effect=['black','beige']) as upload:
                        q=request('/api/admin/quote',1,body)
                        body['sale']=q['sale']
                        created=request('/api/admin/create',1,body)
                        self.assertEqual(request('/api/admin/create',1,body)['id'],created['id'])
                        self.assertEqual(upload.call_count,2)
                    self.assertEqual(created['id'],i)
                public=request('/api/catalog')
                self.assertEqual(len(public['products']),4)
                self.assertNotIn('https://eprolo.com',json.dumps(public))
                self.assertEqual(len(request('/api/admin',1)['products']),4)
                shop.handle({'update_id':1,'message':{'from':{'id':4},'chat':{'id':4,'type':'private'},'text':'/start w1_1-1-1-2_2-0-0-1'}})
                event={'update_id':2,'callback_query':{'id':'test','from':{'id':4},'message':{'chat':{'id':4,'type':'private'}},'data':'webok:1'}}
                shop.handle(event);shop.handle(event)
                rows=db.execute('SELECT * FROM orders ORDER BY id').fetchall()
                self.assertEqual([(r['product'],r['size'],r['color'],r['quantity']) for r in rows],[(1,'L','Bej',2),(2,'M','Qora',1)])
                self.assertTrue(all(fulfillment.requires_quote(shop,r) for r in rows))
                self.assertEqual(len(request('/api/me',4)['orders']),2)
                self.assertEqual(len(request('/api/me',5)['orders']),0)
            finally:
                server.shutdown();server.server_close();db.close()
