"""DON COIN, verified reviews, referral attribution and no-cost SMM drafts.

Only completed, fully paid orders with actual costs can fund rewards. The owner
reviews public submissions; customer IDs, phone numbers and addresses are never
intentionally included in posts. No additional AI or supplier API requests.
"""
import json
import re
import time
from datetime import datetime, timezone, timedelta

SCHEMA = (
    """CREATE TABLE IF NOT EXISTS coin_ledger (
      event TEXT PRIMARY KEY, uid BIGINT NOT NULL, oid BIGINT NOT NULL,
      kind TEXT NOT NULL, amount BIGINT NOT NULL)""",
    """CREATE TABLE IF NOT EXISTS referrals (
      uid BIGINT PRIMARY KEY, referrer BIGINT NOT NULL, oid BIGINT)""",
    """CREATE TABLE IF NOT EXISTS reviews (
      oid BIGINT PRIMARY KEY, uid BIGINT NOT NULL, rating INTEGER NOT NULL,
      body TEXT NOT NULL, media_type TEXT NOT NULL, media TEXT NOT NULL,
      consent INTEGER NOT NULL, status TEXT NOT NULL, created BIGINT NOT NULL)""",
    """CREATE TABLE IF NOT EXISTS payment_plans (
      oid BIGINT PRIMARY KEY, cost BIGINT NOT NULL, total BIGINT NOT NULL,
      advance BIGINT NOT NULL, discount BIGINT NOT NULL, created BIGINT NOT NULL)""",
    "CREATE INDEX IF NOT EXISTS coin_uid ON coin_ledger(uid)",
    "CREATE INDEX IF NOT EXISTS coin_oid ON coin_ledger(oid)",
    "CREATE INDEX IF NOT EXISTS review_status ON reviews(status,created)",
)
PROD_CHANNEL = "@donwear_otziv"
TZ = timezone(timedelta(hours=5))

def initialize(db):
    with db:
        for sql in SCHEMA:
            db.execute(sql)

def balance(db, uid):
    row = db.execute("SELECT COALESCE(SUM(amount),0) AS n FROM coin_ledger WHERE uid=?", (uid,)).fetchone()
    return int(row["n"])

def ledger(db, oid, uid, kind, amount):
    db.execute("INSERT INTO coin_ledger(event,uid,oid,kind,amount) VALUES(?,?,?,?,?) "
               "ON CONFLICT(event) DO UPDATE SET amount=excluded.amount",
               (f"{kind}:{oid}", uid, oid, kind, amount))

def plan(shop, oid):
    return shop.db.execute("SELECT * FROM payment_plans WHERE oid=?", (oid,)).fetchone()

def settle(shop, oid):
    """Recompute entitlement after payment/completion/cost/review changes.
    A corrected cost or refund reduces points, even if the points were spent.
    """
    with shop.db:
        row = shop.db.execute("SELECT * FROM orders WHERE id=?", (oid,)).fetchone()
        if not row: return
        p = plan(shop, oid)
        total = row["price"] * row["quantity"] - (p["discount"] if p else 0)
        eligible = row["status"] == "yetkazildi" and row["payment"] == "paid" and row["actual_cost"] is not None
        budget = max(0, (total - row["actual_cost"]) // 10) if eligible else 0
        base = min(budget, total // 100)
        ledger(shop.db, oid, row["uid"], "purchase", base)
        budget -= base
        review = shop.db.execute("SELECT * FROM reviews WHERE oid=?", (oid,)).fetchone()
        # Referral must be attributed before the customer's first order; the
        # first paid and delivered order owns the referral reward permanently.
        ref = shop.db.execute("SELECT * FROM referrals WHERE uid=?", (row["uid"],)).fetchone()
        if eligible and ref and ref["oid"] is None:
            shop.db.execute("UPDATE referrals SET oid=? WHERE uid=? AND oid IS NULL", (oid, row["uid"]))
            ref = shop.db.execute("SELECT * FROM referrals WHERE uid=?", (row["uid"],)).fetchone()
        # Reserve up to 3000 for a verified referral. Award the remaining
        # budget for an honest review (regardless of score or consent).
        referral = min(3000, budget) if ref and ref["oid"] == oid else 0
        if ref and ref["oid"] == oid:
            ledger(shop.db, oid, ref["referrer"], "referral", referral)
        budget -= referral
        if review:
            reward = min(budget, 5000 if review["media"] else 2000)
            ledger(shop.db, oid, row["uid"], "review", reward)

def attribute(shop, uid, raw):
    if not re.fullmatch(r"ref_[1-9][0-9]{0,17}", raw): return
    referrer = int(raw[4:])
    if uid in (shop.admin, referrer) or referrer == shop.admin: return
    # Never attribute an existing customer or an unverified referrer.
    if shop.db.execute("SELECT 1 FROM orders WHERE uid=? LIMIT 1", (uid,)).fetchone(): return
    if not shop.db.execute("SELECT 1 FROM orders WHERE uid=? AND status='yetkazildi' AND payment='paid' LIMIT 1", (referrer,)).fetchone(): return
    with shop.db:
        shop.db.execute("INSERT INTO referrals(uid,referrer) VALUES(?,?) ON CONFLICT(uid) DO NOTHING", (uid, referrer))

def channel(shop):
    return shop.setting("review:channel")

def url(shop):
    ch = channel(shop)
    return "https://t.me/" + ch[1:] if re.fullmatch(r"@[A-Za-z0-9_]{5,32}", ch) else ""

def validate(shop, target):
    if not re.fullmatch(r"@[A-Za-z0-9_]{5,32}", target): return False
    if target.lower() == shop.channel.lower(): return False
    try:
        me = shop.api.call("getMe")
        chat = shop.api.call("getChat", chat_id=target)
        # Main channel's numeric ID and review channel must also differ.
        if chat.get("type") != "channel" or str(chat["id"]) == shop.setting("channel_id"): return False
        member = shop.api.call("getChatMember", chat_id=chat["id"], user_id=me["id"])
        return member.get("status") == "administrator" and bool(member.get("can_post_messages"))
    except Exception:
        return False

def configure(shop):
    if shop.username.lower() == "donwear_shop_bot" and not channel(shop) and validate(shop, PROD_CHANNEL):
        shop.set_setting("review:channel", PROD_CHANNEL)

def customer(shop, uid):
    amount = balance(shop.db, uid)
    rows = []
    if shop.db.execute("SELECT 1 FROM orders WHERE uid=? AND status='yetkazildi' AND payment='paid' LIMIT 1", (uid,)).fetchone():
        invitation = f"https://t.me/{shop.username}?start=ref_{uid}"
        share = "\n\nDo‘stingizga yuboring: " + invitation
    else: share = "\n\nBirinchi haqiqiy buyurtmangiz yakunlangach taklif havolangiz ochiladi."
    if url(shop):
        rows.append(({"text":"⭐ Mijozlar fikri", "url":url(shop)},))
    rows.append((shop.button("📦 Buyurtmalarim", "menu:2"), shop.button("‹ Menyu", "menu:0")))
    return shop.send(uid, f"🪙 DON COIN\nBalans: {max(0,amount):,} coin\n"
        "1 coin = 1 so‘mlik chegirma; naqd pulga almashtirilmaydi.\n"
        "Xarid: 1% gacha. Samimiy fikr: 2 000 gacha; rasm/video: 5 000 gacha. "
        "Do‘stingizning ilk to‘liq yakunlangan xaridi: 3 000 gacha. "
        "Jami bonus buyurtmaning haqiqiy foydasining 10%idan oshmaydi. "
        "Chegirma xarajatni qoplashi va foyda qolishiga qarab qo‘llanadi. "
        "Bekor qilingan yoki qaytarilgan xarid bonuslari qayta hisoblanadi."
        + share, reply_markup=shop.keys(*rows), disable_web_page_preview=True)

def eligible_review(shop, uid, oid):
    return shop.db.execute("SELECT * FROM orders WHERE id=? AND uid=? AND status='yetkazildi' AND payment='paid'", (oid,uid)).fetchone()

def invite(shop, row):
    if row["status"] != "yetkazildi" or row["payment"] != "paid": return
    if shop.db.execute("SELECT 1 FROM reviews WHERE oid=?", (row["id"],)).fetchone(): return
    key=f"review:invite:{row['id']}"
    if shop.setting(key): return
    shop.set_setting(key,"1")
    shop.best_effort(row["uid"], "Assalomu alaykum! 🤍 Xaridingiz muborak bo‘lsin! "
        "Mahsulotimiz sizga qanday bo‘ldi? Samimiy fikringiz ijobiy yoki salbiy bo‘lishidan qat’i nazar, "
        "foyda chegarasi doirasida 5 000 DON COINgacha bonus olishingiz mumkin. Alloh baraka bersin!",
        reply_markup=shop.keys((shop.button("⭐ Mahsulotni baholash",f"review:{row['id']}"),),
                               (shop.button("🪙 Bonuslarim","coin:0"),)))

def clear(shop, uid):
    with shop.db:
        shop.db.execute("DELETE FROM settings WHERE key=?", (f"review:input:{uid}",))

def state(shop, uid):
    try: return json.loads(shop.setting(f"review:input:{uid}","{}"))
    except ValueError: return {}

def review_start(shop, uid, oid):
    if not eligible_review(shop,uid,oid): return shop.send(uid,"Faqat to‘langan va topshirilgan buyurtmani baholash mumkin.")
    if shop.db.execute("SELECT 1 FROM reviews WHERE oid=?", (oid,)).fetchone():
        return shop.send(uid,"Bu buyurtmaga fikringiz avval yozilgan. Rahmat! 🤍")
    clear(shop,uid)
    return shop.send(uid,"Mahsulotni 1 dan 5 gacha baholang. Har qanday samimiy fikr qadrlanadi.",
        reply_markup=shop.keys(tuple(shop.button(str(n)+" ⭐",f"rate:{oid}:{n}") for n in range(1,6)),
                               (shop.button("‹ Menyu","menu:0"),)))

def review_rate(shop,uid,oid,rating):
    if not 1<=rating<=5 or not eligible_review(shop,uid,oid): return
    if shop.db.execute("SELECT 1 FROM reviews WHERE oid=?", (oid,)).fetchone(): return
    import delivery
    delivery.clear(shop,uid)
    shop.ask_pending.discard(uid)
    shop.set_setting(f"review:input:{uid}",json.dumps({"oid":oid,"rating":rating}))
    return shop.send(uid,"Fikringizni bitta xabarda yozing; istasangiz mahsulot rasmi yoki videosini izoh bilan yuboring. "
        "Ism, telefon, manzil, yuz yoki boshqa maxfiy ma’lumotlarni qo‘shmang.",
        reply_markup=shop.keys((shop.button("‹ Bekor qilish","menu:0"),)))

def review_input(shop,uid,msg,body):
    s=state(shop,uid)
    if not s or "body" in s: return False
    if not eligible_review(shop,uid,s["oid"]):
        clear(shop,uid); return False
    media_type,media = "", ""
    if msg.get("photo"): media_type,media="photo",msg["photo"][-1]["file_id"]
    elif msg.get("video"): media_type,media="video",msg["video"]["file_id"]
    if not body and not media:
        shop.send(uid,"Matn, mahsulot rasmi yoki video yuboring."); return True
    if len(body)>650:
        shop.send(uid,"Fikringizni 650 belgigacha qisqartiring."); return True
    s.update(body=body,media_type=media_type,media=media)
    shop.set_setting(f"review:input:{uid}",json.dumps(s,ensure_ascii=False))
    shop.send(uid,"Fikringizni (rasm/video bo‘lsa ularni ham) ommaviy DON WEAR otziv kanalida anonim tarzda joylashimizga rozimisiz? "
        "Rozilik bermasangiz ham bonus sharti bir xil.",
        reply_markup=shop.keys((shop.button("✅ Roziman",f"consent:{s['oid']}:1"),),
            (shop.button("🔒 Faqat do‘konga",f"consent:{s['oid']}:0"),),(shop.button("‹ Bekor qilish","menu:0"),)))
    return True

def review_submit(shop,uid,oid,consent):
    if consent not in (0,1): return
    s=state(shop,uid)
    if s.get("oid")!=oid or "body" not in s or not eligible_review(shop,uid,oid): return
    with shop.db:
        cur=shop.db.execute("INSERT INTO reviews(oid,uid,rating,body,media_type,media,consent,status,created) "
                "VALUES(?,?,?,?,?,?,?,?,?) ON CONFLICT(oid) DO NOTHING",
                (oid,uid,s["rating"],s["body"],s["media_type"],s["media"],consent,"pending" if consent else "private",int(time.time())))
        shop.db.execute("DELETE FROM settings WHERE key=?", (f"review:input:{uid}",))
    if cur.rowcount!=1: return shop.send(uid,"Bu buyurtmaga avval fikr bildirilgan.")
    settle(shop,oid)
    entry=shop.db.execute("SELECT amount FROM coin_ledger WHERE event=?",(f"review:{oid}",)).fetchone()
    reward=entry["amount"] if entry else 0
    shop.best_effort(shop.admin,f"⭐ Yangi tasdiqlangan xaridor fikri · #{oid} · {s['rating']}/5",
        reply_markup=shop.keys((shop.button("Fikrni ko‘rish",f"revadmin:{oid}"),)))
    return shop.send(uid,"Samimiy fikringiz uchun rahmat! 🤍 "+(f"{reward:,} DON COIN hisoblandi." if reward else
        "Bonus haqiqiy xarajat va foyda aniqlangach hisoblanadi (foyda bo‘lmasa bonus yo‘q)."),
        reply_markup=shop.keys((shop.button("🪙 Bonuslarim","coin:0"),),(shop.button("‹ Menyu","menu:0"),)))

def review_text(shop,r):
    row=shop.db.execute("SELECT title FROM orders WHERE id=?",(r["oid"],)).fetchone()
    return ("DON WEAR | Mijoz fikri\n"+("⭐"*r["rating"])+f" ({r['rating']}/5)\n"
            +(row["title"]+"\n" if row else "")+r["body"]+
            "\n\nTasdiqlangan xaridor. Fikr uchun bonus olish imkoniyati bor; bahoga bog‘liq emas.")

def send_review(shop,r,chat,box=None):
    opts={"reply_markup":box} if box else {}
    text=review_text(shop,r)
    if r["media_type"] in ("photo","video") and r["media"]:
        return shop.api.call("sendPhoto" if r["media_type"]=="photo" else "sendVideo",chat_id=chat,
                             **{r["media_type"]:r["media"],"caption":text,**opts})
    return shop.api.call("sendMessage",chat_id=chat,text=text,disable_web_page_preview=True,**opts)

def review_admin(shop,oid):
    r=shop.db.execute("SELECT * FROM reviews WHERE oid=?", (oid,)).fetchone()
    if not r: return shop.send(shop.admin,"Fikr topilmadi.")
    buttons=[]
    if r["consent"] and r["status"]=="pending":
        buttons.append((shop.button("✅ Kanalga joylash",f"revpost:{oid}"),))
    if r["status"]=="pending": buttons.append((shop.button("🔒 Maxfiy ma’lumot bor / joylamaslik",f"revhold:{oid}"),))
    buttons.append((shop.button("‹ Fikrlar","manage:47"),))
    shop.send(shop.admin,f"Fikr #{oid} · holat: {r['status']}. Rasm/matnda shaxsiy ma’lumot yo‘qligini tekshiring. "
        "Salbiy fikr ham bonus oladi va faqat salbiyligi uchun yashirilmasligi kerak.")
    return send_review(shop,r,shop.admin,shop.keys(*buttons))

def review_hold(shop,oid):
    with shop.db:
        shop.db.execute("UPDATE reviews SET status='held' WHERE oid=? AND status='pending'", (oid,))
    return reviews(shop)

def review_post(shop,oid):
    r=shop.db.execute("SELECT * FROM reviews WHERE oid=? AND consent=1 AND status='pending'", (oid,)).fetchone()
    if not r: return shop.send(shop.admin,"Joylashga ruxsatli yangi fikr yo‘q.")
    if shop.trial and not shop.relay or not validate(shop,channel(shop)):
        return shop.send(shop.admin,"Otziv kanaliga Post Messages huquqi kerak.")
    with shop.db:
        cur=shop.db.execute("UPDATE reviews SET status='sending' WHERE oid=? AND status='pending'",(oid,))
    if cur.rowcount!=1: return
    try:
        send_review(shop,r,channel(shop),shop.keys(({"text":"🛍 DON WEAR","url":f"https://t.me/{shop.username}"},)))
    except Exception:
        with shop.db: shop.db.execute("UPDATE reviews SET status='check' WHERE oid=?",(oid,))
        return shop.send(shop.admin,"Post natijasi noma’lum. Takroriy post bo‘lmasligi uchun kanalni qo‘lda tekshiring.")
    with shop.db: shop.db.execute("UPDATE reviews SET status='posted' WHERE oid=?",(oid,))
    return shop.send(shop.admin,"✅ Otziv kanaliga joylandi.")

def reviews(shop):
    rows=shop.db.execute("SELECT oid,rating,status FROM reviews ORDER BY CASE WHEN status='pending' THEN 0 ELSE 1 END,created DESC LIMIT 20").fetchall()
    buttons=[(shop.button(f"#{r['oid']} · {r['rating']}⭐ · {r['status']}",f"revadmin:{r['oid']}"),) for r in rows]
    return shop.send(shop.admin,"⭐ Mijozlar fikri\nKanal: "+(channel(shop) or "ulanmagan")+"\n"
        "Ommaviy post faqat mijoz roziligi va sizning tasdiqlashingiz bilan. "
        "Bonus haqiqiy xaridga bog‘langan.",reply_markup=shop.keys(*buttons,
        (shop.button("🔗 Kanalni ulash","manage:48"),),(shop.button("‹ Boshqaruv","manage:0"),)))

def connect_channel(shop,body):
    if body.startswith("https://t.me/"): body="@"+body[len("https://t.me/"):]
    if not validate(shop,body):
        shop.panel_step=48
        return shop.send(shop.admin,"Kanalni tekshirib bo‘lmadi. Botga faqat post joylash huquqini bering va @kanal yuboring.")
    shop.set_setting("review:channel",body)
    return reviews(shop)

def request_discount(shop,uid,oid):
    row=shop.db.execute("SELECT * FROM orders WHERE id=? AND uid=? AND status IN ('yangi','qabul') AND payment='pending'",(oid,uid)).fetchone()
    if not row or plan(shop,oid) or balance(shop.db,uid)<=0:
        return shop.send(uid,"Bu buyurtmada hozir bonus ishlatib bo‘lmaydi.")
    if shop.setting(f"coin:request:{oid}"):
        return shop.send(uid,"Bonus so‘rovi avval qabul qilingan.")
    shop.set_setting(f"coin:request:{oid}","1")
    shop.best_effort(shop.admin,f"🪙 #{oid}: mijoz imkon qadar DON COIN ishlatmoqchi.",
        reply_markup=shop.keys((shop.button("Buyurtmani ochish",f"aorder:{oid}"),)))
    return shop.send(uid,"So‘rov qabul qilindi. Yakuniy chegirma xavfsiz xarajat tekshiruvidan keyin ko‘rsatiladi.")

def available_discount(shop,row,cost):
    if not shop.setting(f"coin:request:{row['id']}"): return 0
    total=row["price"]*row["quantity"]
    # At least 15% cost margin (plus 10k per item) stays after redemption.
    safe=max(0,total-cost-max(10000*row["quantity"],(cost*15+99)//100))
    return max(0,min(balance(shop.db,row["uid"]),safe,total//10))

def finance_preview(shop,row,cost):
    total=row["price"]*row["quantity"]
    if cost<=0 or total-cost<max(10000*row["quantity"],(cost*15+99)//100):
        return shop.send(shop.admin,"⛔ Xarajat yuqori yoki foyda yetarli emas; to‘lov rejasini ochmang.")
    discount=available_discount(shop,row,cost)
    due=total-discount
    advance=max((due*70+99)//100,cost)
    # A genuine remainder and at least 15% deferred. Unsafe orders are not solicited.
    if advance*100>due*85:
        return shop.send(shop.admin,"⛔ Xavfsiz avans 85%dan yuqori. Xarajatni kamaytiring yoki yangi narxni mijoz bilan kelishing.")
    data={"oid":row["id"],"cost":cost,"total":total,"discount":discount,"advance":advance,"at":int(time.time())}
    shop.set_setting("finance:preview",json.dumps(data))
    return shop.send(shop.admin,f"#{row['id']} · Jami {shop.money(total)}\nDON COIN: {shop.money(discount)}\n"
        f"Oldindan {shop.money(advance)} · Qolgani {shop.money(due-advance)}\n"
        "Tasdiqlasangiz mijozga rejani yuboramiz. Pul yechilmaydi. Qonuniy hisob va qaytarish imkonini tekshiring.",
        reply_markup=shop.keys((shop.button("✅ Rejani tasdiqlash",f"finok:{row['id']}"),),
                               (shop.button("‹ Bekor qilish",f"aorder:{row['id']}"),)))

def finance_begin(shop,oid):
    import fulfillment
    row=shop.db.execute("SELECT * FROM orders WHERE id=?",(oid,)).fetchone()
    if not row or row["status"] not in ("yangi","qabul") or row["payment"]!="pending" or plan(shop,oid):
        return shop.send(shop.admin,"Bu buyurtmaga yangi reja tuzib bo‘lmaydi.")
    if shop.setting("finance:enabled")!="on":
        return shop.send(shop.admin,"To‘lov rejalari yopiq. Qonuniy to‘lov hisobingiz va refund imkoningiz tayyor bo‘lgach Moliya bo‘limidan yoqing.")
    if fulfillment.requires_quote(shop,row):
        if not fulfillment.quote_ok(shop,row):
            return shop.send(shop.admin,"Avval CJ xarid oldi zaxirali jami xarajatni tasdiqlang.")
        return finance_preview(shop,row,fulfillment.obj(shop,f"fulfill:quote:{oid}")["cost"])
    shop.panel_step=("finprice",oid)
    return shop.send(shop.admin,"Barcha dona, kargo, to‘lov komissiyasi va zaxira bilan eng yuqori jami xarajatni so‘mda yozing.")

def finance_input(shop,oid,body):
    if not re.fullmatch(r"[1-9][0-9]{0,11}",body):
        shop.panel_step=("finprice",oid); return shop.send(shop.admin,"Musbat butun so‘m summasini yozing.")
    row=shop.db.execute("SELECT * FROM orders WHERE id=? AND status IN ('yangi','qabul') AND payment='pending'",(oid,)).fetchone()
    if not row or plan(shop,oid) or shop.setting("finance:enabled")!="on": return
    return finance_preview(shop,row,int(body))

def finance_confirm(shop,oid):
    import fulfillment
    if shop.setting("finance:enabled")!="on": return
    data=fulfillment.obj(shop,"finance:preview")
    row=shop.db.execute("SELECT * FROM orders WHERE id=? AND status IN ('yangi','qabul') AND payment='pending'",(oid,)).fetchone()
    if (not row or plan(shop,oid) or data.get("oid")!=oid or not 0<=int(time.time())-data.get("at",0)<=1800
        or data["total"]!=row["price"]*row["quantity"] or available_discount(shop,row,data["cost"])!=data["discount"]):
        return shop.send(shop.admin,"Reja eskirgan. Qayta hisoblang.")
    if fulfillment.requires_quote(shop,row) and (not fulfillment.quote_ok(shop,row) or
        fulfillment.obj(shop,f"fulfill:quote:{oid}").get("cost")!=data["cost"]):
        return shop.send(shop.admin,"CJ xarajat tekshiruvi eskirgan. Qayta tekshiring.")
    with shop.db:
        cur=shop.db.execute("INSERT INTO payment_plans(oid,cost,total,advance,discount,created) VALUES(?,?,?,?,?,?) ON CONFLICT(oid) DO NOTHING",
            (oid,data["cost"],data["total"],data["advance"],data["discount"],int(time.time())))
        if cur.rowcount!=1: return
        if data["discount"]: ledger(shop.db,oid,row["uid"],"redeem",-data["discount"])
    import payment_receipts
    btn=payment_receipts.order_button(shop,row)
    shop.best_effort(row["uid"],f"📋 Buyurtma #{oid} · to‘lov rejasi\n"
        +plan_text(shop,row)+"\nTo‘lov va qaytarish shartlarini do‘kon bilan kelishing. Bot pul olmaydi.",
        reply_markup=shop.keys(*([btn] if btn else []),(shop.button("💬 Bog‘lanish","menu:4"),),(shop.button("📦 Buyurtmalarim","menu:2"),)))
    return shop.send(shop.admin,"✅ Reja saqlandi va mijozga bildirishnoma yuborishga urinish bajarildi.")

def plan_text(shop,row):
    p=plan(shop,row["id"])
    if not p: return ""
    if row["payment"]=="refunded": return "💳 To‘lov qaytarildi; reja yopiq."
    if row["status"]=="bekor" and row["payment"]=="pending": return "To‘lov rejasi bekor qilingan."
    paid=p["total"]-p["discount"] if row["payment"]=="paid" else p["advance"] if row["payment"]=="partial" else 0
    return (f"Jami: {shop.money(p['total'])}\nBONUS chegirma: {shop.money(p['discount'])}\n"
        f"Oldindan: {shop.money(p['advance'])}\nKelganda: {shop.money(p['total']-p['discount']-p['advance'])}\n"
        f"Tasdiqlangan to‘lov: {shop.money(paid)}")

def release_discount(shop,row):
    if plan(shop,row["id"]):
        with shop.db: ledger(shop.db,row["id"],row["uid"],"redeem",0)

def finance_switch(shop):
    active=shop.setting("finance:enabled")=="on"
    return shop.send(shop.admin,"💳 Qisman to‘lov: "+("yoqilgan" if active else "o‘chirilgan")+
        "\nQonuniy savdo hisobingiz, yetkazish va qaytarish qoidalari hamda zaxirangiz tayyor bo‘lmaguncha yoqmang. "
        "Bu faqat qo‘lda tasdiqlash, hech qanday bank integratsiyasi yoki avtomatik pul yechish yo‘q.",
        reply_markup=shop.keys((shop.button("O‘chirish" if active else "✅ Hammasi tayyor, yoqish","manage:55" if active else "manage:52"),),
                               (shop.button("‹ Moliya","manage:27"),)))

TOPICS=("Yangi kolleksiya","Uslub maslahati","Hamyonbop tanlov","Mijozlar fikri","Juma tabrigi","Mavsumiy tanlov","Hafta yakuni")
TIPS=(
    "Yangi mavsum uchun katalogimizni ko‘rib chiqing. Rang, o‘lcham va yakuniy narxni buyurtmadan oldin tekshiramiz.",
    "Uslub maslahati: oddiy rangdagi ustki kiyimni mos shim va poyabzal bilan uyg‘unlashtiring. O‘lchamni tekshirishga yordam beramiz.",
    "O‘zingizga mos va byudjetingizga qulay variant izlayapsizmi? Katalogimizdan tanlang, savollarni botga yuboring.",
    "Haqiqiy xaridorlarning roziligi bilan ulashilgan fikrlarni kuzating. Har bir samimiy fikr biz uchun muhim.",
    "Juma muborak! 🤍 Alloh kuningizga va xaridlaringizga baraka bersin. Katalogimizni bemalol tomosha qiling.",
    "Mavsumga mos kiyim tanlashda mato, o‘lcham va parvarish tavsifini tekshiring. Bizga savolingizni yuboring.",
    "Hafta yakuni: o‘zingizga mos uslubni katalogdan toping. Xaridingizdan oldin variant va xarajatni tasdiqlaymiz.")
def smm_menu(shop):
    day=datetime.now(TZ).weekday()
    return shop.send(shop.admin,f"📣 SMM · Bugungi mavzu: {TOPICS[day]}\n"
        "Bepul matn shablonlari. AI/CJ limitiga qo‘shimcha so‘rov ketmaydi. "
        "Telegramga faqat tasdiqlangan post chiqadi; Instagram uchun matnni qo‘lda joylang.",
        reply_markup=shop.keys(*( (shop.button(t,f"smm:{i}"),) for i,t in enumerate(TOPICS)),
                               (shop.button("‹ Boshqaruv","manage:0"),)))
def smm_draft(shop,topic):
    if not 0<=topic<len(TOPICS): return
    body=f"DON WEAR | {TOPICS[topic]}\n\n{TIPS[topic]}\n\n🛍 @"+shop.username
    if topic==3 and url(shop): body+="\n⭐ "+url(shop)
    shop.set_setting("smm:draft",body)
    shop.set_setting("smm:status","draft")
    return smm_preview(shop)
def smm_preview(shop):
    return shop.send(shop.admin,"📋 Qoralama — Telegram / Instagram\n\n"+shop.setting("smm:draft"),
        reply_markup=shop.keys((shop.button("✏️ Matnni tahrirlash","manage:53"),),
            (shop.button("✅ Telegramga joylash","manage:54"),),(shop.button("‹ SMM","manage:49"),)))
def smm_edit(shop,body):
    if not 1<=len(body)<=3000:
        shop.panel_step=53; return shop.send(shop.admin,"Matn 1–3000 belgidan bo‘lsin.")
    shop.set_setting("smm:draft",body); shop.set_setting("smm:status","draft")
    return smm_preview(shop)
def smm_post(shop):
    body=shop.setting("smm:draft")
    if not body or shop.setting("smm:status")!="draft": return shop.send(shop.admin,"Yangi qoralama tanlang.")
    try: cid=shop.validate_channel()
    except Exception: cid=None
    if not cid or shop.trial and not shop.relay: return shop.send(shop.admin,"Savdo kanaliga post joylash huquqi tasdiqlanmagan.")
    shop.set_setting("smm:status","sending")
    try: shop.api.call("sendMessage",chat_id=cid,text=body,reply_markup=shop.channel_buttons(),disable_web_page_preview=True)
    except Exception:
        shop.set_setting("smm:status","check"); return shop.send(shop.admin,"Natija noma’lum. Takrorlamang; kanalni tekshiring.")
    shop.set_setting("smm:status","posted")
    return shop.send(shop.admin,"✅ Tasdiqlangan SMM posti kanalga joylandi.")

