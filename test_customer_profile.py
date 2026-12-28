import hashlib
import hmac
import json
import sqlite3
import tempfile
import threading
import time
import unittest
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import Request,urlopen
from urllib.error import HTTPError
import customer_profile
import loyalty
from catalog_web import make_http
from main import Shop
from test_main import FakeTelegram

TOKEN='123456:TEST_ONLY_NOT_A_REAL_TOKEN'
def signed(uid, stamp=None):
    fields={'auth_date':str(int(time.time()) if stamp is None else stamp),'query_id':'test','user':json.dumps({'id':uid,'first_name':f'User {uid}','username':f'user{uid}'})}
    key=hmac.new(b'WebAppData',TOKEN.encode(),hashlib.sha256).digest()
    data='\n'.join(f'{k}={v}' for k,v in sorted(fields.items()))
    fields['hash']=hmac.new(key,data.encode(),hashlib.sha256).hexdigest()
    return urlencode(fields)

class ProfileTest(unittest.TestCase):
    def test_signed_and_invalid(self):
        self.assertEqual(customer_profile.verify(signed(42),TOKEN)['id'],'42')
        for raw in (signed(42).replace('User+42','User+43'),signed(42,int(time.time())-3601),signed(42,int(time.time())+120),signed(42)+'&user=bad',''):
            with self.assertRaises(ValueError):customer_profile.verify(raw,TOKEN)
        with self.assertRaises(ValueError):customer_profile.verify(signed(42),'different token')
    def test_private_http(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'test.db';db=sqlite3.connect(path)
            shop=Shop(db,FakeTelegram(),1,'@channel','TestBot')
            with db:
                for uid in (42,43):
                    db.execute("INSERT INTO orders(uid,product,title,price,size,color,nonce,status,created,completed) VALUES(?,?,?,?,?,?,?,?,?,?)",(uid,uid,f'PRIVATE {uid}',100000,'M','Qora',uid,'yetkazildi',int(time.time()),int(time.time())))
                    loyalty.ledger(db,uid,uid,'purchase',uid*100)
                    loyalty.ledger(db,uid,uid,'redeem',-100)
            server=make_http(path,port=0,bot_token=TOKEN)
            thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
            url=f'http://127.0.0.1:{server.server_address[1]}'
            try:
                for uid in (42,43):
                    req=Request(url+'/api/me?uid='+str(85-uid),headers={'Authorization':'tma '+signed(uid)})
                    with urlopen(req) as res:
                        self.assertEqual(res.headers['Cache-Control'],'no-store')
                        obj=json.load(res)
                    self.assertEqual(obj['user']['id'],str(uid))
                    self.assertEqual([o['title'] for o in obj['orders']],[f'PRIVATE {uid}'])
                    self.assertEqual(obj['points'],1)
                    self.assertEqual(obj['coin_balance'],uid*100-100)
                    self.assertEqual(obj['coin_summary'],{'earned':uid*100,'used':100})
                for auth in ('','tma '+signed(42).replace('User+42','User+43'),'tma '+signed(42,int(time.time())-3601)):
                    with self.assertRaises(HTTPError) as exc:urlopen(Request(url+'/api/me',headers={'Authorization':auth}))
                    self.assertEqual(exc.exception.code,401)
                with urlopen(url+'/api/catalog') as res:self.assertNotIn('PRIVATE',res.read().decode())
            finally:server.shutdown();server.server_close();db.close()
    def test_admin_stats_and_sale(self):
        db=sqlite3.connect(':memory:');api=FakeTelegram();shop=Shop(db,api,1,'@channel','TestBot')
        shop.admin_command('/add','Coat\n200000\nM\nQora\nustki',{},1)
        shop.admin_command('/sale','1 150000',{},2)
        self.assertEqual(shop.product(1)['price'],150000);self.assertEqual(shop.setting('sale:1'),'200000')
        shop.admin_command('/sale','1 180000',{},3);self.assertEqual(shop.product(1)['price'],150000)
        with db:db.execute("INSERT INTO orders(uid,product,title,price,size,color,nonce,status,created) VALUES(2,1,'Coat',150000,'M','Qora',1,'tayyor',?)",(int(time.time()),))
        shop.admin_command('/status','1 yetkazildi',{},4)
        shop.admin_command('/cost','1 100000',{},5)
        shop.admin_command('/stats','',{},6)
        self.assertIn('50 000',api.actions[-1][1]['text'])
        self.assertEqual(customer_profile.profile(db,{'id':'2'})['points'],1)
        shop.handle({'update_id':7,'message':{'chat':{'type':'private','id':2},'from':{'id':2},'text':'/cost 1 0'}})
        self.assertEqual(db.execute('SELECT actual_cost FROM orders').fetchone()[0],100000)
        db.close()
