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
    def test_web_admin_unauthenticated(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'test.db';db=sqlite3.connect(path);Shop(db,FakeTelegram(),1,'@test_channel','DonWearTestBot');db.close()
            server=make_http(path,port=0,admin_id=1,bot_token='secret')
            t=threading.Thread(target=server.serve_forever,daemon=True);t.start()
            try:
                for route,body in [('/api/admin',None),('/api/admin/create',b'{}')]:
                    with self.assertRaises(urllib.error.HTTPError) as e: urllib.request.urlopen(urllib.request.Request(f'http://127.0.0.1:{server.server_address[1]}'+route,data=body))
                    self.assertEqual(e.exception.code,403)
            finally: server.shutdown();server.server_close()
