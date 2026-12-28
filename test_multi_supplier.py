import unittest, json, time, tempfile, sqlite3, threading, urllib.request, urllib.error
import supplier_modes, daily_look, web_admin
from main import Shop
from test_main import FakeTelegram
from catalog_web import make_http
from pathlib import Path
from unittest.mock import patch

class TestMultiSupplier(unittest.TestCase):
    def setUp(self):
        self.db=sqlite3.connect(':memory:')
        self.shop=Shop(self.db,FakeTelegram(),1,'@test_channel','DonWearTestBot')
    def tearDown(self): self.db.close()
    def test_panda_no_dtd(self):
        self.shop.set_setting('cj:cargo:rate','99')
        q=supplier_modes.manual(self.shop,'Panda Market','150960 11100 700 8.9 12500','Kurtka')
        self.assertEqual(q['normal'],239935)
        self.assertEqual(q['base_cargo'],'8.9')
    def test_quick_supplier_quotes_have_independent_costs(self):
        self.shop.set_setting('cj:cargo:rate','9.49')
        self.shop.set_setting('cj:margin','20')
        rates={'CNY':'1700','USD':'12000'}
        with patch('admin_ui.currency_rates',return_value=rates):
            panda=supplier_modes.manual(self.shop,'Panda Market','150960','Kurtka')
            pdd=supplier_modes.manual(self.shop,'Pinduoduo','39.8','Shim')
            ep=supplier_modes.manual(self.shop,'EPROLO','9.78','Sviter')
        self.assertEqual((panda['currency'],panda['base_cargo'],panda['shipping']),('UZS','8.9','15000'))
        self.assertTrue(panda['shipping_estimated'])
        self.assertEqual((pdd['currency'],pdd['base_cargo'],pdd['shipping']),('CNY','9.49','2'))
        self.assertEqual((ep['currency'],ep['base_cargo'],ep['shipping']),('USD','9.49','5'))
        self.assertTrue(ep['shipping_estimated'])
        with patch('admin_ui.currency_rates',side_effect=AssertionError('No FX required')):
            free=supplier_modes.manual(self.shop,'Erkin','100000','Shim')
        self.assertEqual(free['normal'],100000)
        self.assertEqual(free['sale'],135000)
        self.assertEqual(free['base_cargo'],'0')
    def test_only_official_links_route_to_cj(self):
        self.assertEqual(supplier_modes.identify('https://eprolo.com/app/product/shirt'),'EPROLO')
        self.assertEqual(supplier_modes.identify('https://evil.example/cjdropshipping.com/product/a'),'Erkin')
        self.assertEqual(supplier_modes.identify('https://cjdropshipping.com.evil.example/product/a'),'Erkin')
        self.assertEqual(supplier_modes.identify('https://mobile.yangkeduo.com/goods.html'),'Pinduoduo')
    def test_quick_wizard_preview_no_supplier_api(self):
        import admin_ui
        self.shop.set_setting('cj:cargo:rate','9.49')
        self.shop.set_setting('cj:margin','20')
        admin_ui.wizard_start(self.shop,123,calculated=True,provider='Panda Market')
        self.assertEqual(self.shop.add_wizard['stage'],'name')
        admin_ui.wizard_input(self.shop,123,'Kurtka',{})
        with patch('admin_ui.currency_rates',return_value={'CNY':'1700','USD':'12000'}):
            admin_ui.wizard_input(self.shop,123,'150960',{})
        admin_ui.wizard_input(self.shop,123,'M,L',{})
        admin_ui.wizard_input(self.shop,123,'Qora',{})
        self.assertEqual(self.shop.add_wizard['category'],'ustki')
        self.assertEqual(self.shop.add_wizard['stage'],'photo')
        admin_ui.wizard_input(self.shop,123,'Qora',{'photo':[{'file_id':'photo'}]})
        admin_ui.wizard_callback(self.shop,'awphotos',123,[],1)
        self.assertEqual(self.shop.add_wizard['stage'],'confirm')
        self.assertEqual(self.db.execute('SELECT COUNT(*) FROM products').fetchone()[0],0)
        admin_ui.wizard_callback(self.shop,'awcostedit',123,[],1)
        with patch('admin_ui.currency_rates',return_value={'CNY':'1700','USD':'12000'}):
            admin_ui.wizard_input(self.shop,123,'150960 11100 700',{})
        self.assertEqual(self.shop.add_wizard['stage'],'confirm')
        self.assertEqual(self.shop.add_wizard['quote']['grams'],'700')
        self.assertFalse(self.shop.add_wizard['quote']['shipping_estimated'])
        self.assertEqual(self.db.execute('SELECT COUNT(*) FROM products').fetchone()[0],0)
    def test_cj_selected_only_accepts_cj_product_url(self):
        import admin_ui
        admin_ui.wizard_start(self.shop,42,calculated=True,provider='CJdropshipping')
        with patch('cj_approval.start_manual') as call:
            admin_ui.wizard_input(self.shop,42,'https://eprolo.com/app/product/shirt',{})
            call.assert_not_called()
            admin_ui.wizard_input(self.shop,42,'https://cjdropshipping.com/product/shirt-p-123.html',{})
            call.assert_called_once_with(self.shop,'123')
        self.assertIsNone(self.shop.add_wizard)
    def test_web_manual_and_idempotency(self):
        d={'provider':'Erkin','title':'Shim','category':'pastki','sizes':'M,L','colors':'Qora,Bej','link':'https://example.com/a','cost':'100000 0 500 9.49 12500','nonce':'0123456789abcdef','images':['a','b']}
        with patch('web_admin.upload',side_effect=['first','second']):
            a=web_admin.create(self.db,d,None,1)
            b=web_admin.create(self.db,d,None,1)
        self.assertEqual(a['id'],b['id'])
        self.assertEqual(self.db.execute('SELECT COUNT(*) FROM products').fetchone()[0],1)
        self.assertIn('https://example.com/a',self.shop.setting('manual:supplier:1'))
        self.assertEqual(json.loads(self.shop.setting('colorphotos:1')),{'0':0,'1':1})
    def test_look_requires_two_confirmed_queued(self):
        now=int(time.time())
        self.assertIsNone(daily_look.pair(self.shop,now))
        for i,cat in enumerate(('ustki','pastki')):
            self.db.execute("INSERT INTO products(title,price,sizes,colors,category,post) VALUES(?,?,?,?,?,'queued')",(cat,150000,'["M"]','["Qora"]',cat))
        self.assertEqual(daily_look.pair(self.shop,now),[1,2])
    def test_automatic_look_three_slots(self):
        import test_main
        now=test_main.POST_NOON
        for name,cat,color in [('Ustki','ustki','Qora'),('Shim','pastki','Qora'),('Boshqa','oyoq','Qora')]:
            self.db.execute("INSERT INTO products(title,price,sizes,colors,category,post) VALUES(?,?,?,?,?,'queued')",(name,150000,'["M"]',json.dumps([color]),cat))
        self.shop.set_setting('autopost','on')
        self.shop.set_setting('channel_id','-1004444')
        for offset in (0,5*3600,8*3600,8*3600):
            self.shop.publish_one(now+offset)
        posts=[p for m,p in self.shop.api.actions if p.get('chat_id')==-1004444 and m.startswith('send')]
        self.assertEqual(len(posts),3)
        self.assertIn('Kun obrazi',posts[-1]['text'])
        self.assertIn('start=p_1',str(posts[-1]))
        self.assertEqual(self.shop.product(3)['post'],'queued')
    def test_manual_drafts_are_independent(self):
        import cj_approval
        for pid in ('P1','P2'):
            d={'pid':pid,'title':'Polo','variants':[],'photos':[],'expires':int(time.time())+100}
            d['manual_review']={'fingerprint':cj_approval.manual_fingerprint(d)}
            self.shop.set_setting('cj:manual:draft:'+pid,json.dumps(d))
        self.assertEqual(cj_approval.candidate(self.shop,'P1',True)['pid'],'P1')
        self.assertEqual(cj_approval.candidate(self.shop,'P2',True)['pid'],'P2')
    def test_owner_link_capacity(self):
        import cj_import as cj
        from unittest.mock import Mock
        for pid,allowed in [('P1',True),('P3',False)]:
            db=Mock()
            db.__enter__=Mock(return_value=db)
            db.__exit__=Mock(return_value=False)
            db.execute.side_effect=[Mock(**{'fetchone.return_value':None}),Mock(),Mock(**{'fetchone.return_value':{'value':'[]'}}),Mock(**{'fetchone.return_value':{'value':json.dumps({'P1':999,'P2':999})}}),Mock(),Mock()]
            with patch('storage.Postgres',return_value=db):
                self.assertEqual(cj.reserve_cj_call('fake',now=1000,owner_link=pid),allowed)
    def test_manual_wizard_restored_after_restart(self):
        import admin_ui
        admin_ui.wizard_start(self.shop,123,calculated=True,provider='Panda Market')
        admin_ui.wizard_input(self.shop,123,'Kurtka',{})
        admin_ui.persist_wizard(self.shop)
        restarted=Shop(self.db,FakeTelegram(),1,'@test_channel','DonWearTestBot')
        self.assertEqual(restarted.add_wizard['name'],'Kurtka')
        self.assertEqual(restarted.panel_step,('wizard',123))

    def test_web_images_cover_all_colors(self):
        data={'provider':'Erkin','title':'Shim','category':'pastki','sizes':'M,L','colors':'Qora,Bej','link':'https://example.com/a','cost':'100000 0 500 9.49 12500','nonce':'0123456789abcdef','images':['a']}
        with patch('web_admin.upload') as upload:
            with self.assertRaisesRegex(ValueError,'Har bir rang'):
                web_admin.create(self.db,data,None,1)
            upload.assert_not_called()

    def test_invalid_look_does_not_block_other_product(self):
        import test_main
        now=test_main.POST_NOON
        for name,cat in [('Ustki','ustki'),('Shim','pastki'),('Boshqa','oyoq')]:
            self.db.execute("INSERT INTO products(title,price,sizes,colors,category,post) VALUES(?,?,?,?,?,'queued')",(name,150000,'["M"]','["Qora"]',cat))
        self.shop.set_setting('autopost','on')
        self.shop.set_setting('channel_id','-1004444')
        self.shop.set_setting(daily_look.key(now),'[1,2]')
        self.db.execute("UPDATE products SET paused=1 WHERE id=1")
        self.shop.publish_one(now)
        self.assertEqual(self.shop.product(2)['post'],'sent')

    def test_web_admin_unauthenticated(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'test.db';db=sqlite3.connect(path);Shop(db,FakeTelegram(),1,'@test_channel','DonWearTestBot');db.close()
            server=make_http(path,port=0,admin_id=1,bot_token='secret')
            t=threading.Thread(target=server.serve_forever,daemon=True);t.start()
            try:
                origin=f'http://127.0.0.1:{server.server_address[1]}'
                with urllib.request.urlopen(origin+'/admin') as page:
                    markup=page.read().decode()
                    self.assertIn('id="pastephotos"',markup)
                    self.assertIn('accept="image/*"',markup)
                    self.assertIn("img-src 'self' blob: data:",page.headers['Content-Security-Policy'])
                with urllib.request.urlopen(origin+'/') as page:
                    self.assertNotIn("blob:",page.headers['Content-Security-Policy'])
                for route,body in [('/api/admin',None),('/api/admin/create',b'{}')]:
                    with self.assertRaises(urllib.error.HTTPError) as e: urllib.request.urlopen(urllib.request.Request(f'http://127.0.0.1:{server.server_address[1]}'+route,data=body))
                    self.assertEqual(e.exception.code,403)
            finally: server.shutdown();server.server_close()
