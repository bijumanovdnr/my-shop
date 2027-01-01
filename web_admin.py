"""Owner-only Mini App. No supplier API calls or payment/order creation."""
import base64
import json
import re
import secrets
import sqlite3
import time
from contextlib import contextmanager
from storage import Postgres
import supplier_modes
import cj_import
import cj_safety
import simple_admin

@contextmanager
def writer(path,url):
    db=Postgres(url) if url else sqlite3.connect(path,timeout=5)
    if not url: db.row_factory=sqlite3.Row
    try: yield db
    finally: db.close()

class Settings:
    def __init__(self,db): self.db=db
    def setting(self,k,default=''):
        r=self.db.execute('SELECT value FROM settings WHERE key=?',(k,)).fetchone()
        return r['value'] if r else default
    def set_setting(self,k,v):
        with self.db: self.db.execute('INSERT INTO settings VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value',(k,str(v)))

def list_data(db):
    s=Settings(db)
    products=[]
    for r in db.execute('SELECT id,title,price,category,post,active FROM products ORDER BY id DESC LIMIT 100').fetchall():
        raw=json.loads(s.setting('manual:supplier:'+str(r['id']),'{}'))
        products.append({**dict(r),'source':raw.get('source','CJ' if s.setting('cj:product:'+str(r['id'])) else '—')})
    orders=[dict(r) for r in db.execute('SELECT id,title,price,quantity,size,color,status,payment FROM orders ORDER BY id DESC LIMIT 50').fetchall()]
    return {'products':products,'orders':orders,'providers':list(supplier_modes.SOURCES),'margin':s.setting('cj:margin','20')}

def validate(data):
    provider=data.get('provider')
    if provider not in supplier_modes.SOURCES: raise ValueError('Manbani tanlang.')
    title=str(data.get('title','')).strip()
    if not 1<=len(title)<=85 or '\n' in title: raise ValueError('Nom 1–85 belgi.')
    category=data.get('category')
    if category=='auto': category=supplier_modes.category(title)
    if category not in ('ustki','pastki','oyoq','look','boshqa'): raise ValueError('Toifa.')
    fields=[]
    for key in ('sizes','colors'):
        a=[v.strip() for v in str(data.get(key,'')).split(',')]
        if not 1<=len(a)<=10 or any(not 1<=len(v)<=20 or '\n' in v for v in a) or len(set(x.casefold() for x in a))!=len(a): raise ValueError('Rang va o‘lchamlarni vergul bilan yozing.')
        fields.append(a)
    raw=str(data.get('link','')).strip()
    url=supplier_modes.link(raw)
    if raw and raw!=url: raise ValueError('Haqiqiy HTTPS havolani kiriting.')
    if provider==supplier_modes.SOURCES[0]: raise ValueError('CJ mahsulot havolasini Telegram botga yuboring — avtomatik import qilinadi.')
    if url: supplier_modes.source_for_link(provider,url)
    return provider,title,category,*fields,url

def quote(db,data):
    provider,title,*_=validate(data)
    s=Settings(db)
    q=supplier_modes.manual(s,provider,str(data.get('cost','')),title)
    return {**q,'assumptions':supplier_modes.assumptions(q)}

def upload(api,admin,encoded):
    if not isinstance(encoded,str) or len(encoded)>2_800_000: raise ValueError('Rasm hajmi 2 MB dan oshmasin.')
    try: content=base64.b64decode(encoded,validate=True)
    except Exception: raise ValueError('Rasm formati.') from None
    if len(content)>2_000_000: raise ValueError('Rasm hajmi.')
    if content.startswith(b'\xff\xd8\xff'): mime,ext='image/jpeg','jpg'
    elif content.startswith(b'\x89PNG\r\n\x1a\n'): mime,ext='image/png','png'
    else: raise ValueError('JPG yoki PNG rasm kerak.')
    if not api: raise ValueError('Telegram ulanmagan.')
    import urllib.request
    b='donwear'+secrets.token_hex(16)
    body=(f'--{b}\r\nContent-Disposition: form-data; name="chat_id"\r\n\r\n{admin}\r\n--{b}\r\nContent-Disposition: form-data; name="photo"; filename="product.{ext}"\r\nContent-Type: {mime}\r\n\r\n').encode()+content+f'\r\n--{b}--\r\n'.encode()
    try:
        req=urllib.request.Request(api.base+'sendPhoto',data=body,headers={'Content-Type':'multipart/form-data; boundary='+b})
        with api.opener.open(req,timeout=20) as r: obj=json.load(r)
        return obj['result']['photo'][-1]['file_id']
    except Exception: raise ValueError('Rasm Telegramga yuklanmadi. Qayta urinib ko‘ring.') from None

def create(db,data,api,admin):
    provider,title,category,sizes,colors,url=validate(data)
    q=quote(db,data)
    price=int(data.get('sale') or q['sale'])
    if not q['minimum']<=price<=999999999: raise ValueError('Sotuv narxi zaxirali tannarxdan yuqori bo‘lsin.')
    nonce=str(data.get('nonce',''))
    if not re.fullmatch(r'[a-f0-9-]{16,64}',nonce): raise ValueError('Shaklni yangilang.')
    key='webadmin:add:'+nonce
    s=Settings(db)
    if s.setting(key): return {'id':int(s.setting(key))}
    images=data.get('images',[])
    if not isinstance(images,list) or not 1<=len(images)<=10: raise ValueError('1–10 ta toza rasm yuklang.')
    if len(images)<len(colors): raise ValueError('Har bir rang uchun bittadan mos rasm yuklang.')
    photos=[upload(api,admin,img) for img in images]
    with db:
        lock=db.execute('INSERT INTO settings VALUES(?,?) ON CONFLICT(key) DO NOTHING',(key,'pending'))
        if lock.rowcount!=1: raise ValueError('Bu shakl avval saqlangan.')
        queue=data.get('queue') is True and s.setting('autopost')=='on'
        ident=db.execute('INSERT INTO products(title,price,sizes,colors,photo,category,post) VALUES(?,?,?,?,?,?,?) RETURNING id',(title,price,json.dumps(sizes),json.dumps(colors),photos[0],category,'queued' if queue else 'off')).fetchone()['id']
        meta={'source':provider+(' | '+url if url else ''),'quote':q}
        for k,v in [('manual:supplier:',meta),('gallery:',photos[1:]),('colorphotos:',{str(i):i for i in range(min(len(colors),len(photos)))})]:
            db.execute('INSERT INTO settings VALUES(?,?)',(k+str(ident),json.dumps(v,ensure_ascii=False)))
        db.execute('UPDATE settings SET value=? WHERE key=?',(str(ident),key))
    return {'id':ident,'queued':queue}

def simple_list(db):
    result=list_data(db)
    result.pop('providers',None)
    result['margin']=simple_admin.setting(db,'simple:margin',simple_admin.setting(db,'cj:margin','20'))
    result['cargo_kg']=simple_admin.setting(db,'simple:cargo_kg','')
    return result

def simple_create(db,data,api,admin,publish):
    nonce=str(data.get('nonce',''))
    if not re.fullmatch(r'[a-f0-9-]{16,64}',nonce): raise ValueError('Shaklni yangilang.')
    key='simple:web:'+nonce
    _,_,colors,_,url=simple_admin.validate(data)
    q=simple_admin.quote(db,data)
    if data.get('sale') and simple_admin.positive(data['sale'],'Narx')<q["minimum"]: raise ValueError('Sotuv narxi juda past.')
    old=simple_admin.existing(db,key,url)
    if old: return {'id':old,'message':'Avval saqlangan; takrorlanmadi.'}
    images=data.get('images',[])
    if not isinstance(images,list) or not len(colors)<=len(images)<=10: raise ValueError('Har bir rang uchun bittadan mos rasm yuklang.')
    photos=[upload(api,admin,img) for img in images]
    pid,created=simple_admin.save(db,data,photos,key)
    msg='Avval saqlangan; takrorlanmadi.'
    if created:
        try: msg=publish(db,pid) if publish else 'Katalogga saqlandi; kanalga ulanish mavjud emas.'
        except Exception: msg='Katalogga saqlandi. Kanal holatini Telegram admin panelidan tekshiring.'
    return {'id':pid,'message':msg}
