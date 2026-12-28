"""Owner-managed receiving card and manually reviewed proof of payment.

No bank API, charge, transfer or refund. Customer card instructions are opt-in,
order-scoped and only available after explicit owner readiness confirmation.
"""
import hashlib
import json
import re
import time

import loyalty
import payments

CARD_KEY = "payment:receiving_card"
ENABLE_KEY = "payment:instructions_enabled"

def obj(shop,key):
    try:
        v=json.loads(shop.setting(key,"{}"))
        return v if isinstance(v,dict) else {}
    except (ValueError,TypeError):
        return {}

def card(shop):
    return obj(shop,CARD_KEY)

def enabled(shop):
    return bool(card(shop).get("number") and shop.setting(ENABLE_KEY)=="on" and shop.setting("finance:enabled")=="on")

def admin_menu(shop):
    c=card(shop)
    state="Yoqilgan" if enabled(shop) else "O‘chirilgan"
    return shop.send(shop.admin,"💳 To‘lov rekvizitlari\n\n"+(
        "Karta: •••• "+c["number"][-4:]+"\nQabul qiluvchi: "+c["holder"] if c else "Hali karta kiritilmagan.")+
        "\nMijozga rekvizit ko‘rsatish: "+state+
        "\nKarta almashtirilganda yangi to‘lovlar avtomatik to‘xtaydi. Mavjud cheklarni tekshirish mumkin.",
        reply_markup=shop.keys((shop.button("✏️ Karta qo‘shish / almashtirish","paycard:1"),),
            (shop.button("⏸ To‘lovni to‘xtatish" if enabled(shop) else "✅ To‘lovni yoqish","paycard:3" if enabled(shop) else "paycard:2"),),
            (shop.button("📋 Tekshirilmagan cheklar","paycard:5"),),
            *(((shop.button("👁 Rekvizitlarni ko‘rish","paycard:6"),),) if c else ()),
            (shop.button("‹ Moliya","manage:27"),)))

def admin_action(shop,n):
    shop.panel_step=None
    if n==0: return admin_menu(shop)
    if n==1:
        shop.panel_step=("paycard",0)
        return shop.send(shop.admin,"Qabul qiluvchi kartaning 16–19 raqamini va ism-familiyasini ikki qatorda yozing. Faqat pul qabul qilish uchun. PIN, CVV, amal muddati yoki SMS kod yubormang.",
            reply_markup=shop.keys((shop.button("‹ Bekor qilish","paycard:0"),)),protect_content=True)
    if n==2:
        if not card(shop): return shop.send(shop.admin,"Avval karta rekvizitlarini kiriting.")
        if shop.setting("finance:enabled")!="on": return shop.send(shop.admin,"Avval Moliya bo‘limida to‘lov rejalari uchun tayyorgarlikni tasdiqlang.")
        return shop.send(shop.admin,"Faqat qonuniy to‘lov hisobi, fiskal chek, yetkazish va pulni qaytarish shartlari tayyor bo‘lsa tasdiqlang. Mijozga real to‘lov rekvizitlari ko‘rsatiladi. Bankdagi tushumni o‘zingiz tekshirasiz.",
            reply_markup=shop.keys((shop.button("✅ Tayyor, to‘lovni yoqish",f"payenable:{card(shop)['version']}"),),(shop.button("‹ Bekor qilish","paycard:0"),)))
    if n==3:
        shop.set_setting(ENABLE_KEY,"off")
        return admin_menu(shop)
    if n==6:
        c=card(shop)
        if c: return shop.send(shop.admin,"Karta: "+c["number"]+"\nQabul qiluvchi: "+c["holder"],protect_content=True,reply_markup=shop.keys((shop.button("‹ Moliya","paycard:0"),)))
        return admin_menu(shop)
    if n==5:
        rows=shop.db.execute("SELECT value FROM settings WHERE key LIKE 'payment:proof:%'").fetchall()
        pending=[]
        for row in rows:
            try: p=json.loads(row["value"])
            except (ValueError,TypeError): continue
            if isinstance(p,dict) and p.get("state")=="pending": pending.append(p)
        pending.sort(key=lambda p:p["id"],reverse=True)
        return shop.send(shop.admin,"📋 Tekshirish kutilayotgan cheklar: "+str(len(pending)),
            reply_markup=shop.keys(*[(shop.button(f"#{p['oid']} · {shop.money(p['amount'])}",f"payreview:{p['id']}"),) for p in pending[:20]],(shop.button("‹ Moliya","paycard:0"),)))

def enable(shop,version):
    if card(shop).get("version")==version and shop.setting("finance:enabled")=="on":
        shop.set_setting(ENABLE_KEY,"on")
    return admin_menu(shop)

def save_card(shop,body,msg):
    parts=body.splitlines()
    number=re.sub(r"[ -]","",parts[0].strip()) if len(parts)==2 else ""
    holder=parts[1].strip() if len(parts)==2 else ""
    # Receiving details only, reject extra credentials and control characters.
    if not re.fullmatch(r"[0-9]{16,19}",number) or not 2<=len(holder)<=100 or any(not (ch.isalpha() or ch in " .'-’ʻʼ") for ch in holder):
        shop.panel_step=("paycard",0)
        return shop.send(shop.admin,"Karta raqami va qabul qiluvchining ism-familiyasi ikki qatorda bo‘lsin. Boshqa ma’lumot yubormang.")
    old=card(shop)
    with shop.db:
        shop.db.execute("INSERT INTO settings VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",(CARD_KEY,json.dumps({"number":number,"holder":holder,"version":int(old.get("version",0))+1},ensure_ascii=False)))
        shop.db.execute("INSERT INTO settings VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",(ENABLE_KEY,"off"))
    if msg.get("message_id"):
        try: shop.api.call("deleteMessage",chat_id=shop.admin,message_id=msg["message_id"])
        except Exception: pass
    return admin_menu(shop)

def order(shop,oid,uid=None):
    row=shop.db.execute("SELECT * FROM orders WHERE id=?",(oid,)).fetchone()
    return row if row and (uid is None or row["uid"]==uid) else None

def due(shop,row):
    if not row: return None
    p=loyalty.plan(shop,row["id"])
    if not p or p["total"]!=row["price"]*row["quantity"]: return None
    if row["payment"]=="pending" and row["status"] in ("yangi","qabul"):
        return "partial",p["advance"]
    if row["payment"]=="partial" and row["status"]=="tayyor":
        return "paid",p["total"]-p["discount"]-p["advance"]
    return None

def ready(shop,row):
    d=due(shop,row)
    if not enabled(shop) or not d or d[1]<=0: return False
    if d[0]=="partial":
        import fulfillment
        if not fulfillment.quote_ok(shop,row): return False
        if fulfillment.requires_quote(shop,row):
            p=loyalty.plan(shop,row["id"])
            cost=fulfillment.obj(shop,f"fulfill:quote:{row['id']}").get("cost")
            if type(cost) is not int or cost>p["advance"] or p["total"]-p["discount"]-cost<max(10000*row["quantity"],(cost*15+99)//100):
                return False
    return True

def proof(shop,pid):
    return obj(shop,f"payment:proof:{pid}")

def active_proof(shop,row):
    d=due(shop,row)
    if not d: return {}
    p=proof(shop,shop.setting(f"payment:stage:{row['id']}:{d[0]}","0"))
    return p if p.get("state")=="pending" else {}

def pending_proof(shop,row):
    # Even if a status changed, a real transfer may be awaiting human review.
    for stage in ("partial","paid"):
        p=proof(shop,shop.setting(f"payment:stage:{row['id']}:{stage}","0"))
        if p.get("state")=="pending": return p
    return {}

def order_button(shop,row):
    d=due(shop,row)
    if d and (ready(shop,row) or active_proof(shop,row) or obj(shop,f"payment:issued:{row['id']}:{d[0]}")):
        return (shop.button(f"💳 #{row['id']} To‘lov va chek",f"payorder:{row['id']}"),)
    return None

def instructions(shop,uid,oid):
    row=order(shop,oid,uid)
    if not row: return
    p=active_proof(shop,row)
    if p: return shop.send(uid,"Chekingiz qabul qilingan. Bank tushumi admin tomonidan tekshirilmoqda.",reply_markup=shop.keys((shop.button("‹ Buyurtmalarim","menu:2"),)))
    if not ready(shop,row):
        d=due(shop,row)
        issued=obj(shop,f"payment:issued:{oid}:{d[0]}") if d else {}
        return shop.send(uid,"Hozir to‘lov rekvizitlari ochiq emas. Iltimos, yangi pul yubormang. Avval to‘lagan bo‘lsangiz, chek yuboring.",reply_markup=shop.keys(*([(shop.button("📎 Avvalgi to‘lov cheki",f"paysend:{oid}"),)] if issued else []),(shop.button("💬 Bog‘lanish","menu:4"),)))
    c=card(shop); stage,amount=due(shop,row)
    shop.set_setting(f"payment:issued:{oid}:{stage}",json.dumps({"version":c["version"],"last4":c["number"][-4:],"amount":amount}))
    return shop.send(uid,f"💳 Buyurtma #{oid}\n"+loyalty.plan_text(shop,row)+
        f"\n\nHozir to‘lanadigan summa: {shop.money(amount)}\nQabul qiluvchi: {c['holder']}\nKarta: "+ " ".join(c["number"][i:i+4] for i in range(0,len(c["number"]),4))+
        "\n\nFaqat eng yangi rekvizitlardan foydalaning. To‘lovdan keyin chek suratini yuboring. Bot pul yechmaydi; admin bank tushumini tekshiradi.",
        reply_markup=shop.keys((shop.button("📎 Chek yuborish",f"paysend:{oid}"),),(shop.button("‹ Buyurtmalarim","menu:2"),)),protect_content=True)

def begin(shop,uid,oid):
    row=order(shop,oid,uid)
    d=due(shop,row)
    if not row or not d: return
    if active_proof(shop,row): return instructions(shop,uid,oid)
    issued=obj(shop,f"payment:issued:{oid}:{d[0]}")
    if not issued or issued.get("amount")!=d[1]:
        return shop.send(uid,"Avval to‘lov rekvizitlarini oching.",reply_markup=shop.keys((shop.button("💳 To‘lov",f"payorder:{oid}"),)))
    # Existing instructions may have been used before a pause or card change.
    # Accept proof for review, but never issue new card instructions when disabled.
    shop.set_setting(f"payment:input:{uid}",json.dumps({"oid":oid,"target":d[0],"amount":d[1],"last4":issued["last4"],"at":int(time.time())}))
    return shop.send(uid,"Bank chekini rasm sifatida yuboring. Karta PIN, CVV yoki SMS kodini yubormang. Chek faqat do‘kon egasiga tekshirish uchun ko‘rinadi.",
        reply_markup=shop.keys((shop.button("‹ Menyu","menu:0"),)))

def clear(shop,uid):
    if shop.setting(f"payment:input:{uid}"): shop.set_setting(f"payment:input:{uid}","")

def receive(shop,uid,msg,source):
    p=obj(shop,f"payment:input:{uid}")
    if not p: return False
    if not 0<=int(time.time())-p.get("at",0)<=1800:
        clear(shop,uid)
        shop.send(uid,"Chek yuborish oynasi eskirgan. Buyurtmalarimdan qayta oching.")
        return True
    row=order(shop,p.get("oid"),uid)
    if not row or due(shop,row)!=(p["target"],p["amount"]) or active_proof(shop,row):
        clear(shop,uid)
        shop.send(uid,"Bu bosqich uchun chek hozir qabul qilinmaydi.")
        return True
    photos=msg.get("photo",[])
    if not photos:
        shop.send(uid,"Iltimos, chekni rasm ko‘rinishida yuboring.")
        return True
    f=photos[-1]; fid=f.get("file_id","")
    if not fid or len(fid)>1000: return True
    unique=hashlib.sha256((f.get("file_unique_id") or fid).encode()).hexdigest()
    key=f"payment:proofhash:{unique}"
    data={"id":source,"oid":row["id"],"uid":uid,"target":p["target"],"amount":p["amount"],"last4":p["last4"],"file":fid,"state":"pending"}
    duplicate=False
    with shop.db:
        cur=shop.db.execute("INSERT INTO settings VALUES(?,?) ON CONFLICT(key) DO NOTHING",(key,str(source)))
        duplicate=cur.rowcount!=1
        if not duplicate:
            for k,v in ((f"payment:proof:{source}",json.dumps(data)),(f"payment:stage:{row['id']}:{p['target']}",str(source)),(f"payment:input:{uid}","")):
                shop.db.execute("INSERT INTO settings VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",(k,v))
    if duplicate:
        shop.send(uid,"Bu chek oldin yuborilgan. Boshqa haqiqiy chek yoki yordam orqali murojaat qiling.")
        return True
    shop.best_effort(shop.admin,f"📎 Yangi chek · #{row['id']} · {shop.money(p['amount'])}",
        reply_markup=shop.keys((shop.button("Chekni tekshirish",f"payreview:{source}"),)))
    shop.send(uid,"Chekingiz saqlandi. Bank tushumi tasdiqlanmaguncha to‘lov kutilmoqda. Jazakallohu xayran! 🤍")
    return True

def review(shop,pid):
    p=proof(shop,pid)
    if not p: return shop.send(shop.admin,"Chek topilmadi.")
    row=order(shop,p["oid"],p["uid"])
    text=f"📎 Buyurtma #{p['oid']} · {shop.money(p['amount'])}\nKarta oxiri: •••• {p['last4']}\nChek holati: {p['state']}\nBankda real tushumni, summa va takrorlanmaganini tekshiring. Rasmning o‘zi to‘lovni isbotlamaydi."
    keys=[(shop.button("‹ Cheklar","paycard:5"),)]
    if p["state"]=="pending":
        buttons=[shop.button("❌ Rad etish",f"payreject:{pid}")]
        if due(shop,row)==(p["target"],p["amount"]):
            buttons.insert(0,shop.button("✅ Bankdan tekshirdim",f"payaccept:{pid}"))
        keys.insert(0,tuple(buttons))
    try:
        return shop.api.call("sendPhoto",chat_id=shop.admin,photo=p["file"],caption=text,reply_markup=shop.keys(*keys),protect_content=True)
    except Exception:
        return shop.send(shop.admin,text+"\nRasmni ochib bo‘lmadi; mijozdan qayta bog‘lanishni so‘rang.",reply_markup=shop.keys(*keys[1:] if len(keys)>1 else keys))

def decide(shop,pid,accept):
    p=proof(shop,pid)
    if not p or p.get("state")!="pending": return shop.send(shop.admin,"Chek oldin ko‘rib chiqilgan yoki topilmadi.")
    row=order(shop,p["oid"],p["uid"])
    if accept:
        if due(shop,row)!=(p["target"],p["amount"]) or not payments.change(shop,row,p["target"],proof_record=p):
            return shop.send(shop.admin,"To‘lov holati yoki xavfsizlik tekshiruvi mos emas. Bank tushumini qayta tekshiring; chek hali kutilmoqda.")
    if not accept:
        p["state"]="rejected"
        shop.set_setting(f"payment:proof:{pid}",json.dumps(p))
        shop.best_effort(p["uid"],f"#{p['oid']} cheki tasdiqlanmadi. Bank tushumi bo‘yicha do‘kon bilan bog‘laning yoki yangi chek yuboring.",
            reply_markup=shop.keys((shop.button("📎 Yangi chek",f"paysend:{p['oid']}"),),(shop.button("💬 Yordam","menu:4"),)))
    return shop.send(shop.admin,"✅ To‘lov qo‘lda tasdiqlandi." if accept else "Chek rad etildi.",reply_markup=shop.keys((shop.button("‹ Cheklar","paycard:5"),)))

