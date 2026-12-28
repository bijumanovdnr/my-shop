"""Telegram Mini App authentication and private customer/admin reporting."""
import hashlib
import hmac
import json
import re
import time
import loyalty
from datetime import datetime, timezone, timedelta
from urllib.parse import parse_qsl

TZ=timezone(timedelta(hours=5))
MAX_AGE=3600

def verify(raw, token, now=None):
    if not token or not isinstance(raw,str) or not 1<=len(raw)<=8192:
        raise ValueError("authentication")
    pairs=parse_qsl(raw,keep_blank_values=True,strict_parsing=True,max_num_fields=32)
    fields=dict(pairs)
    if len(fields)!=len(pairs): raise ValueError("duplicate")
    signature=fields.pop('hash','')
    if not re.fullmatch(r'[0-9a-f]{64}',signature): raise ValueError("hash")
    check='\n'.join(f'{k}={v}' for k,v in sorted(fields.items()))
    secret=hmac.new(b'WebAppData',token.encode(),hashlib.sha256).digest()
    expected=hmac.new(secret,check.encode(),hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected,signature): raise ValueError("hash")
    stamp=int(fields.get('auth_date','0'))
    now=time.time() if now is None else now
    if not -30 <= now-stamp <= MAX_AGE: raise ValueError("expired")
    user=json.loads(fields.get('user','null'))
    if not isinstance(user,dict) or type(user.get('id')) is not int or not 0<user['id']<2**52: raise ValueError("user")
    name=' '.join(str(user.get(k,'')).strip() for k in ('first_name','last_name')).strip()[:100]
    handle=user.get('username','')
    if not isinstance(handle,str) or not re.fullmatch(r'[A-Za-z0-9_]{1,32}',handle): handle=''
    return {'id':str(user['id']),'name':name or 'DON WEAR mijoz','username':handle}

def profile(db,user):
    uid=int(user['id'])
    rows=db.execute("SELECT id,title,price,size,color,quantity,status,payment FROM orders WHERE uid=? ORDER BY id DESC LIMIT 50",(uid,)).fetchall()
    counts=db.execute("SELECT COUNT(*) AS total, SUM(CASE WHEN status='yetkazildi' THEN 1 ELSE 0 END) AS done, SUM(CASE WHEN status NOT IN ('yetkazildi','bekor') THEN 1 ELSE 0 END) AS active FROM orders WHERE uid=?",(uid,)).fetchone()
    count=counts['done'] or 0
    coins=db.execute("SELECT COALESCE(SUM(amount),0) AS balance, COALESCE(SUM(CASE WHEN kind<>'redeem' THEN amount ELSE 0 END),0) AS earned, COALESCE(SUM(CASE WHEN kind='redeem' THEN -amount ELSE 0 END),0) AS used FROM coin_ledger WHERE uid=?",(uid,)).fetchone()
    return {'user':user,'orders':[{'id':str(r['id']),'title':r['title'],'price':r['price'],'size':r['size'],'color':r['color'],'quantity':r['quantity'],'status':r['status'],'payment':r['payment']} for r in rows],
            'summary':{'total':int(counts['total']),'active':int(counts['active'] or 0),'delivered':int(count)},'points':int(count),'coin_balance':max(0,int(coins['balance'])),'coin_summary':{'earned':int(coins['earned']),'used':int(coins['used'])},'points_note':'DON COIN: 1 coin = 1 so‘mlik chegirma. Bonus haqiqiy foydadan; ishlatish uchun botdagi Buyurtmalarim bo‘limiga o‘ting.'}

def day_start(now=None):
    day=datetime.fromtimestamp(now if now is not None else time.time(),TZ)
    return int(day.replace(hour=0,minute=0,second=0,microsecond=0).timestamp())

def stats(shop):
    start=day_start()
    created=shop.db.execute("SELECT COUNT(*) AS n, COALESCE(SUM(price*quantity),0) AS total FROM orders WHERE created>=? AND status<>'bekor'",(start,)).fetchone()
    done=shop.db.execute("SELECT COUNT(*) AS n, COALESCE(SUM(price*quantity),0) AS total, COALESCE(SUM(CASE WHEN actual_cost IS NOT NULL THEN price*quantity-actual_cost ELSE 0 END),0) AS profit, SUM(CASE WHEN actual_cost IS NULL THEN 1 ELSE 0 END) AS missing FROM orders WHERE completed>=? AND status='yetkazildi'",(start,)).fetchone()
    paid=shop.db.execute("SELECT COUNT(*) AS n,COALESCE(SUM(price*quantity),0) AS total FROM orders WHERE created>=? AND payment='paid'",(start,)).fetchone()
    top=shop.db.execute("SELECT product,MAX(title) AS title,SUM(quantity) AS qty FROM orders WHERE status='yetkazildi' GROUP BY product ORDER BY qty DESC LIMIT 5").fetchall()
    coins=shop.db.execute("SELECT COALESCE(SUM(CASE WHEN b>0 THEN b ELSE 0 END),0) AS n FROM (SELECT SUM(amount) AS b FROM coin_ledger GROUP BY uid) a").fetchone()["n"]
    partial=shop.db.execute("SELECT COALESCE(SUM(p.advance),0) AS n FROM payment_plans p JOIN orders o ON o.id=p.oid WHERE o.payment='partial'").fetchone()["n"]
    discounts=shop.db.execute("SELECT COALESCE(SUM(-l.amount),0) AS n FROM coin_ledger l JOIN orders o ON o.id=l.oid WHERE l.kind='redeem' AND o.completed>=? AND o.status='yetkazildi'",(start,)).fetchone()["n"]
    realized=shop.db.execute("SELECT COALESCE(SUM(o.price*o.quantity-COALESCE(p.discount,0)-o.actual_cost),0) AS n FROM orders o LEFT JOIN payment_plans p ON o.id=p.oid WHERE o.completed>=? AND o.status='yetkazildi' AND o.payment='paid' AND o.actual_cost IS NOT NULL",(start,)).fetchone()["n"]
    return shop.send(shop.admin,"📊 Bugungi hisobot (Toshkent vaqti)\n"
        f"Yangi, bekor qilinmagan: {created['n']} ta · {shop.money(created['total'])}\n"
        f"Yetkazilgan: {done['n']} ta · {shop.money(done['total'])}\n"
        f"Xarajati kiritilgan buyurtmalar farqi: {shop.money(done['profit'])}\n"
        f"Xarajati hali noma’lum: {done['missing'] or 0} ta\n"
        f"Bugungi buyurtmalardan to‘langan deb belgilangan: {paid['n']} ta · {shop.money(paid['total'])}\n"
        f"Jami faol avans: {shop.money(partial)}\n"
        f"Bugun ishlatilgan bonus: {shop.money(discounts)}\n"
        f"Bugun yakunlangan, to‘langan savdo: chegirmadan keyingi foyda {shop.money(realized)} (kiritilgan xarajat asosida)\n"
        f"DON COIN umumiy sof balans: {max(0,coins):,} coin\n"
        "To‘lov qo‘lda tasdiqlanadi; hisob bank bilan avtomatik bog‘lanmagan.\n"
        "/cost ID JAMI_XARAJAT — haqiqiy xarajat (so‘m)\n\n"
        "🏆 Yetkazilgan mahsulotlar (jami):\n"+("\n".join(f"{r['title'][:55]} · {r['qty']} dona" for r in top) or "Hali yo‘q."))

def set_cost(shop,arg):
    m=re.fullmatch(r'([1-9][0-9]{0,17}) ([0-9]{1,12})',arg)
    if not m: return shop.send(shop.admin,"/cost ID JAMI_XARAJAT (so‘m, barcha dona uchun)")
    with shop.db:
        cur=shop.db.execute("UPDATE orders SET actual_cost=? WHERE id=?",(int(m[2]),int(m[1])))
    if cur.rowcount: loyalty.settle(shop,int(m[1]))
    return shop.send(shop.admin,"Xarajat saqlandi. /stats" if cur.rowcount else "Buyurtma topilmadi.")
