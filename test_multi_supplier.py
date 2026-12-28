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
