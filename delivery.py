"""Persistent, private, button-led delivery details for one order or a web cart."""
import json
import re
import time
import fulfillment

TTL = 86400

def pending(shop, uid):
    d = fulfillment.obj(shop, f"delivery:pending:{uid}")
    if d and int(d.get("time", 0)) + TTL > time.time():
        return d
    if d:
        clear(shop, uid)
    return {}

def clear(shop, uid):
    with shop.db:
        shop.db.execute("DELETE FROM settings WHERE key=?", (f"delivery:pending:{uid}",))

def save(shop, uid, state):
    state["time"] = int(time.time())
    shop.set_setting(f"delivery:pending:{uid}", json.dumps(state, ensure_ascii=False))

def group(shop, ids):
    if len(ids) > 1:
        value=json.dumps(ids)
        for oid in ids:
            shop.set_setting(f"delivery:group:{oid}", value)

def eligible(shop, uid, anchor):
    try:
        ids=json.loads(shop.setting(f"delivery:group:{anchor}", "[]")) or [int(anchor)]
    except (ValueError, TypeError):
        ids=[int(anchor)]
    if not isinstance(ids,list) or len(ids)>4: return []
    result=[]
    for oid in ids:
        if type(oid) is not int or oid<1: continue
        row=shop.db.execute("SELECT * FROM orders WHERE id=? AND uid=? AND status IN ('yangi','qabul')",(oid,uid)).fetchone()
        if row: result.append(row)
    return result

def begin(shop, uid, anchor):
    rows=eligible(shop,uid,anchor)
    if not rows:
        return shop.send(uid,"Bu buyurtma uchun manzilni tahrirlash mumkin emas. Buyurtmalarim bo‘limini tekshiring.")
    save(shop,uid,{"anchor":int(anchor),"step":"phone"})
    return shop.send(uid,"📍 Yetkazish · 1/2\nTelefon raqamingizni yozing. Masalan: +998901234567.\nFaqat do‘kon ko‘radi.",reply_markup=shop.keys((shop.button("Keyinroq",f"delivstop:{anchor}"),)))

def apply(shop,uid,anchor,info):
    rows=eligible(shop,uid,anchor)
    if not rows: return []
    ids=[r["id"] for r in rows]
    with shop.db:
        for row in rows:
            shop.db.execute("INSERT INTO settings VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",(f"fulfill:delivery:{row['id']}",info[:600]))
        shop.db.execute("DELETE FROM settings WHERE key=?",(f"delivery:pending:{uid}",))
    shop.best_effort(shop.admin,"📍 Yetkazish ma’lumoti yangilandi: "+", ".join(f"#{i}" for i in ids),reply_markup=fulfillment.notice_keys(shop,uid,ids))
    return ids

def handle_text(shop,uid,body):
    d=pending(shop,uid)
    if not d: return False
    anchor=d["anchor"]
    if not eligible(shop,uid,anchor):
        clear(shop,uid)
        shop.send(uid,"Buyurtma holati o‘zgargan. Do‘kon bilan bog‘laning.")
        return True
    keys=shop.keys((shop.button("Keyinroq",f"delivstop:{anchor}"),))
    if d["step"]=="phone":
        digits=re.sub(r"[ ()-]","",body)
        if not re.fullmatch(r"\+?[0-9]{7,15}",digits):
            shop.send(uid,"Telefonni raqam bilan kiriting. Masalan: +998901234567.",reply_markup=keys)
            return True
        d.update(step="address",phone=digits)
        save(shop,uid,d)
        shop.send(uid,"📍 Yetkazish · 2/2\nViloyat/shahar, tuman, ko‘cha va uy raqamini yozing. Kerakli izohni ham qo‘shishingiz mumkin.",reply_markup=keys)
        return True
    if not 8<=len(body)<=450 or not any(c.isalpha() for c in body):
        shop.send(uid,"Manzilni to‘liq yozing (8–450 belgi).",reply_markup=keys)
        return True
    ids=apply(shop,uid,anchor,"Telefon: "+d["phone"]+"\nManzil: "+body)
    if ids:
        shop.send(uid,"✅ Yetkazish ma’lumoti saqlandi: "+", ".join(f"#{i}" for i in ids)+". Jazakallohu xayran! 🤍",reply_markup=shop.main_menu(uid))
    else:
        shop.send(uid,"Buyurtma holati o‘zgargan. Do‘kon bilan bog‘laning.")
    return True
