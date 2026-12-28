"""A confirmed two-piece collection, with independently selectable variants."""
import json
from datetime import datetime,timedelta,timezone
TZ=timezone(timedelta(hours=5))
HOURS=(12,17,20)
def key(now):
    return 'look:day:'+datetime.fromtimestamp(now,TZ).strftime('%Y-%m-%d')
def pair(shop,now):
    rows=shop.db.execute("SELECT id,title,price,category,colors FROM products WHERE active=1 AND paused=0 AND post='queued' AND post_at<=? AND category IN ('ustki','pastki') ORDER BY id LIMIT 80",(now,)).fetchall()
    top=[r for r in rows if r['category']=='ustki']; bottom=[r for r in rows if r['category']=='pastki']
    if not top or not bottom: return None
    neutral={'qora','oq','bej','kulrang','och kulrang','jigarrang','qumrang'}
    def score(a,b):
        x=set(c.casefold() for c in json.loads(a['colors'])); y=set(c.casefold() for c in json.loads(b['colors']))
        return (bool(x&y),bool(x&neutral and y&neutral),-(a['price']+b['price']))
    def gender(row):
        name=row['title'].casefold()
        return 'men' if 'erkak' in name else 'women' if 'ayol' in name else ''
    options=[(a,b) for a in top for b in bottom if not (gender(a) and gender(b) and gender(a)!=gender(b)) and any(score(a,b)[:2])]
    if not options: return None
    a,b=max(options,key=lambda p:score(*p))
    return [int(a['id']),int(b['id'])]
def prompt(shop,now):
    ids=pair(shop,now)
    if not ids:return shop.send(shop.admin,'Navbatga bittadan ustki va pastki kiyim qo‘shing. LOOK uchun boshqa API ishlatilmaydi.')
    a,b=(shop.product(i) for i in ids)
    shop.set_setting('look:proposal',json.dumps(ids))
    return shop.send(shop.admin,f"Kun obrazi\n{a['title']} — {shop.money(a['price'])}\n{b['title']} — {shop.money(b['price'])}\nJami: {shop.money(a['price']+b['price'])}\nRang/bichim mosligini ko‘rib tasdiqlang. 12:00, 17:00 va 20:00 (Toshkent).",reply_markup=shop.keys((shop.button('✅ LOOKni navbatga qo‘shish','manage:66'),),(shop.button('‹ Boshqaruv','manage:0'),)))
def confirm(shop,now):
    ids=json.loads(shop.setting('look:proposal','[]'))
    if len(ids)!=2 or not all(shop.product(i) and shop.product(i)['post']=='queued' for i in ids):return shop.send(shop.admin,'LOOK eskirgan.')
    local=datetime.fromtimestamp(now,TZ)
    day=now if local.hour<12 else now+86400
    k=key(day)
    if shop.setting(k):return shop.send(shop.admin,'Bu kun uchun LOOK avval tasdiqlangan.')
    shop.set_setting(k,json.dumps(ids))
    return shop.send(shop.admin,'LOOK tasdiqlandi: '+k.split(':')[-1]+'. Avtopost yoqilgan bo‘lishi kerak.')
def selected(shop,now):
    k=key(now)
    ids=json.loads(shop.setting(k,'[]'))
    h=datetime.fromtimestamp(now,TZ).hour
    # Only already approved and queued products. No extra supplier or AI requests.
    if not ids and h==12 and shop.setting('look:auto','on')=='on' and not shop.db.execute("SELECT id FROM products WHERE active=1 AND paused=0 AND post='queued' AND category='look' LIMIT 1").fetchone():
        proposed=pair(shop,now)
        if proposed:
            with shop.db:
                shop.db.execute("INSERT INTO settings VALUES(?,?) ON CONFLICT(key) DO NOTHING",(k,json.dumps(proposed)))
            ids=json.loads(shop.setting(k,'[]'))
    if len(ids)!=2 or h not in HOURS:return None
    return ids,h
def post(shop,ids,cid):
    a,b=(shop.product(i) for i in ids)
    if not a or not b:return False
    rows=[[{"text":"Ustki kiyim","url":f"https://t.me/{shop.username}?start=p_{a['id']}"},{"text":"Pastki kiyim","url":f"https://t.me/{shop.username}?start=p_{b['id']}"}]]
    shop.api.call('sendMessage',chat_id=cid,text=f"✨ DON WEAR — Kun obrazi\n\n{a['title']} · {shop.money(a['price'])}\n{b['title']} · {shop.money(b['price'])}\n\nJami: {shop.money(a['price']+b['price'])}\nHar bir kiyimni alohida rang va o‘lchamda tanlang.",reply_markup={'inline_keyboard':rows})
    return True
