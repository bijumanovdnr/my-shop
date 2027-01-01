"""Owner-only DON WEAR button navigation. Existing slash commands remain available."""
import json
import re
import time
import urllib.request
import cj_ai
import cj_import
import fulfillment
import cj_watch
import payments
import loyalty
import supplier_modes

SECTIONS = {
    24: ("🛍 Mahsulotlar", "Mahsulot qo‘shing yoki mavjud mahsulotni tanlab tahrirlang."),
    25: ("📦 Buyurtmalar", "Buyurtmani oching: mijoz, to‘lov, CJ manbasi, buyurtma raqami, tracking, holat va xarajat."),
    26: ("🤖 AI va Xitoydan import", "Mavsum, auditoriya, AI va kargo sozlamalarini boshqaring."),
    27: ("💰 Moliya", "Hisobot, savdo ustamasi va haqiqiy xarajatlar."),
    28: ("📣 Telegram kanal", "Kanalga e’lonlar va avtomatik post sozlamalari."),
    29: ("📖 Yordam", "Kerakli bo‘limni tanlang. Buyruqlarni yodlash shart emas.")
}
STATUS_CODES = ("qabul", "yolda", "tayyor", "yetkazildi", "bekor")


def persist_wizard(shop):
    w=shop.add_wizard
    if w:
        shop.set_setting("admin:import:draft",json.dumps({"wizard":w,"at":int(time.time())},ensure_ascii=False))
    elif shop.setting("admin:import:draft"):
        shop.set_setting("admin:import:draft","")

def restore_wizard(shop):
    try:
        saved=json.loads(shop.setting("admin:import:draft","{}"))
        w=saved.get("wizard")
        if isinstance(w,dict) and type(w.get("nonce")) is int and 0<=int(time.time())-saved.get("at",0)<7*86400:
            shop.add_wizard=w
            shop.panel_step=None if w.get("stage") in ("confirm","category","simple_confirm") else ("simple" if w.get("stage","").startswith("simple_") else "wizard",w["nonce"])
    except (ValueError,TypeError,AttributeError):
        pass

def menu(shop, section=0):
    shop.panel_step = None
    shop.add_wizard = None
    def key(label, n):
        return shop.button(label, f"manage:{n}")
    back = (key("‹ Boshqaruv", 0),)
    if section == 0:
        return shop.send(shop.admin, "⚙️ DON WEAR · Boshqaruv\n\nBismillahir rohmanir rohiym. Ishlaringizga Alloh baraka bersin! 🤍\nQaysi bo‘limni ochamiz?",
                         reply_markup=shop.keys((key("🛍 Mahsulotlar", 24), key("📦 Buyurtmalar", 25)),
                           (key("🤖 AI va import", 26), key("💰 Moliya", 27)),
                           (key("📣 Kanal", 28), key("📖 Yordam", 29)),
                           (key("⭐ Otzivlar",47),key("📣 SMM",49)),
                           *((({"text":"🌐 Sayt admin paneli","web_app":{"url":shop.public_url.rstrip("/")+"/admin"}},),) if shop.public_url else ()),
                           (shop.button("‹ Mijoz menyusi", "menu:0"),)))
    title, desc = SECTIONS[section]
    if section == 24:
        rows = [(key("＋ Manbadan qo‘shish", 59),), (key("＋ Tayyor sotuv narxi", 43),), (key("🛍 Mahsulotlarim", 30),), (shop.button("📣 Hozir kanalga chiqarish","apostlist:0"),)]
    elif section == 25:
        rows = [(key("📦 Buyurtmalarni tanlash", 31),)]
    elif section == 26:
        tariff = json.loads(shop.setting("cj:tariff", "{}"))
        enabled = shop.setting("cj:enabled", "on") == "on"
        ai = shop.setting("cj:ai:enabled", "on") == "on"
        warehouse = shop.setting("cj:warehouse") == "ok"
        desc += "\n\nMavsum: " + cj_ai.SEASONS[cj_ai.season(shop)][0]
        desc += "\nKimlar uchun: " + cj_ai.AUDIENCES[cj_ai.audience(shop)]
        desc += "\nImport: " + ("yoqilgan" if enabled else "o‘chirilgan")
        desc += "\nAI: " + (("yoqilgan" if ai else "o‘chirilgan") if cj_ai.configured() else "kalit sozlanmagan")
        desc += "\n\n📊 Bepul limitlar (24 soat)\n"+cj_import.limit_status(shop,int(time.time()))
        desc += "\n🔗 CJ havolasini yuboring — AI ishlatmasdan rasmli tasdiqlash tayyorlanadi."
        desc += "\nKargo: " + (cj_import.cargo_label(shop) if shop.setting("cj:cargo:rate") else f"${tariff['cargo']}/kg" if tariff else "belgilanmagan")
        if shop.setting("cj:cargo:provider"):
            desc += "\n" + cj_import.cargo_notice(shop)
        desc += "\nXitoy ichki yetkazish: CJ’dan avtomatik, aniq SKU bo‘yicha navbatda hisoblanadi. Limit yetmasa taxminiy narxni alohida tasdiqlash mumkin. To‘lovdan oldin aniq xarajat tekshiriladi."
        desc += "\nYagona xarajat zaxirasi: 12% · Ustama: "+str(shop.setting("cj:margin") or tariff.get("margin","belgilanmagan"))+"%"
        desc += "\nOmbor: " + ("tasdiqlangan" if warehouse else "tasdiqlanmagan")
        desc += "\nXitoy ombor manzili: " + ("saqlangan" if shop.setting("cj:warehouse:address") else "kiritilmagan")
        desc += "\n\nFaqat qoralama saralanadi. 🧪 Dastlabki 3 tavsiya sinov uchun. Narxlar zaxira bilan; xariddan avval haqiqiy xarajat tekshiriladi. Siz tasdiqlamaguncha e’lon qilinmaydi."
        rows = [(key("✨ AI tavsiyalari", 14), key("📋 Guruh", 17)),
                (key("🔎 Yangi qidiruv", 44), key("🔔 CJ nazorati", 45)),
                (shop.button("⏳ Narxlash navbati","cjqueue:0"),),
                (key("🗓 Mavsum tanlash", 8), key("👥 Auditoriya", 18)),
                (key("Importni o‘chirish" if enabled else "Importni yoqish", 33 if enabled else 32),),
                (key("AI ni o‘chirish" if ai else "AI ni yoqish", 35 if ai else 34),),
                (key("🚚 Kargo tarifi", 36), key("💰 Ustama", 22)),
                (key("🏠 Ombor sozlamasi", 37), key("📋 Batafsil holat", 15))]
    elif section == 27:
        rows = [(key("📊 Bugungi hisobot", 16),), (key("💰 Ustama foizi", 22),), (key("📦 Xarajat kiritish", 31),), (key("💳 Qisman to‘lov sozlamasi",51),), (shop.button("💳 Karta va cheklar","paycard:0"),)]
    elif section == 28:
        enabled = shop.setting("autopost") == "on"
        desc += "\n\nAvtomatik post: " + ("yoqilgan" if enabled else "o‘chirilgan")
        desc += "\n📅 Har kuni 12:00, 17:00, 20:00 (Toshkent) · 3 tagacha avtomatik post. Qo‘lda istalgan vaqtda chiqarish mumkin. Tasdiqlangan mos ustki/pastki kiyim bo‘lsa LOOK avtomatik, aks holda odatiy navbat. Qolgani navbatda; o‘tgan vaqtlar birdaniga to‘ldirilmaydi."
        rows = [(shop.button("📣 Hozir kanalga chiqarish","apostlist:0"),),(key("✨ Kun obrazi (LOOK)",65),),(key("LOOK avtomatik: "+("ON" if shop.setting("look:auto","on")=="on" else "OFF"),67),),(key("📋 E’lonlar holati", 3),),
                (key("Avtopostni o‘chirish" if enabled else "Avtopostni yoqish", 40 if enabled else 39),)]
    else:
        desc += "\n\n🛍 Mahsulotlar — narx, chegirma, rasm, yashirish.\n📦 Buyurtmalar — holat va xarajat.\n🤖 AI — tavsiyalar, mavsum, kargo.\n💰 Moliya — ustama va hisobot.\n📣 Kanal — e’lonlar.\n\nHech qanday CJ xaridi yoki avtomatik pul yechilishi bu panel orqali bajarilmaydi."
        rows = [(key("Texnik buyruqlar (ixtiyoriy)", 9),)]
    return shop.send(shop.admin, title+"\n\n"+desc, reply_markup=shop.keys(*rows, back))


def listing(shop, orders, page=0):
    if not 0 <= page <= 10000:
        return
    table = "orders" if orders else "products"
    where = "" if orders else " WHERE active=1"
    rows = shop.db.execute(f"SELECT * FROM {table}{where} ORDER BY id DESC LIMIT 9 OFFSET ?", (page*8,)).fetchall()
    act = "aorder" if orders else "aprod"
    pageact = "aorders" if orders else "aprods"
    buttons = [(shop.button((f"#{r['id']} · " + ("🔔 " if r["status"]=="yangi" else "") if orders else "")+f"{r['title'][:23]} · {shop.money(r['price'])}" + (" · ⏸" if not orders and r["paused"] else ""), f"{act}:{r['id']}"),) for r in rows[:8]]
    nav = []
    if page: nav.append(shop.button("‹ Oldingi", f"{pageact}:{page-1}"))
    if len(rows)>8: nav.append(shop.button("Keyingi ›", f"{pageact}:{page+1}"))
    if nav: buttons.append(tuple(nav))
    buttons.append((shop.button("‹ Orqaga", f"manage:{25 if orders else 24}"),))
    return shop.send(shop.admin, ("📦 Buyurtmani tanlang" if orders else "🛍 Mahsulotni tanlang") if rows else ("Hali buyurtma yo‘q." if orders else "Hali faol mahsulot yo‘q."), reply_markup=shop.keys(*buttons))


def post_listing(shop, page=0):
    if not 0 <= page <= 10000:
        return
    rows=shop.db.execute("SELECT id,title,price FROM products WHERE active=1 AND paused=0 "
                         "AND post IN ('queued','off') AND post_id IS NULL ORDER BY id DESC LIMIT 9 OFFSET ?",
                         (page*8,)).fetchall()
    buttons=[(shop.button(f"{r['title'][:30]} · {shop.money(r['price'])}", f"aprod:{r['id']}"),) for r in rows[:8]]
    nav=[]
    if page: nav.append(shop.button("‹ Oldingi", f"apostlist:{page-1}"))
    if len(rows)>8: nav.append(shop.button("Keyingi ›", f"apostlist:{page+1}"))
    if nav: buttons.append(tuple(nav))
    buttons.append((shop.button("‹ Kanal", "manage:28"),))
    return shop.send(shop.admin, "📣 Kanalga chiqarilmagan mahsulotni tanlang." if rows else "Kanalga chiqarilmagan faol mahsulot yo‘q.",reply_markup=shop.keys(*buttons))


def color_gallery(shop, row):
    gallery = json.loads(shop.setting("gallery:"+str(row["id"]), "[]"))
    return [row["photo"], *gallery] if row["photo"] else gallery


def color_mapping(shop, ident):
    mapping = json.loads(shop.setting("colorphotos:"+str(ident), "{}"))
    return mapping if isinstance(mapping, dict) else {}


def color_editor(shop, row, action, extras):
    ident = row["id"]
    colors = json.loads(row["colors"])
    photos = color_gallery(shop, row)
    mapping = color_mapping(shop, ident)
    if not photos or len(photos)>10 or not 1<=len(colors)<=10:
        return shop.send(shop.admin, "Avval mahsulotga rasm qo‘shing.", reply_markup=shop.keys((shop.button("‹ Mahsulot",f"aprod:{ident}"),)))
    if action == "acolors":
        if extras: return
        rows = [(shop.button(f"{c} · "+(f"{mapping[str(i)]+1}-rasm" if type(mapping.get(str(i))) is int and 0<=mapping[str(i)]<len(photos) else "tanlanmagan"),f"acolor:{ident}:{i}"),) for i,c in enumerate(colors)]
        return shop.send(shop.admin,"🎨 Qaysi rangning rasmini o‘zgartiramiz?",reply_markup=shop.keys(*rows,(shop.button("‹ Mahsulot",f"aprod:{ident}"),)))
    if len(extras)!=1: return
    n=int(extras[0])
    if action=="acolor":
        i=n
        if not 0<=i<len(colors): return
        current=mapping.get(str(i))
        j=current if type(current) is int and 0<=current<len(photos) else 0
    else:
        i,j=divmod(n,10)
        if not (0<=i<len(colors) and 0<=j<len(photos)): return
    if action=="acolorsave":
        mapping[str(i)]=j
        shop.set_setting("colorphotos:"+str(ident),json.dumps(mapping))
        return color_editor(shop,row,"acolors",[])
    rows=[(shop.button("◀",f"acolorpage:{ident}:{i*10+(j-1)%len(photos)}"),shop.button(f"{j+1}/{len(photos)}",f"acolorpage:{ident}:{i*10+j}"),shop.button("▶",f"acolorpage:{ident}:{i*10+(j+1)%len(photos)}")),
          (shop.button("✅ Shu rasmni belgilash",f"acolorsave:{ident}:{i*10+j}"),),
          (shop.button("‹ Ranglar",f"acolors:{ident}"),)]
    caption=f"🎨 {colors[i]} · {j+1}/{len(photos)}-rasm\nMos rasmni tanlang va tasdiqlang."
    try:
        return shop.screen("sendPhoto",chat_id=shop.admin,photo=photos[j],caption=caption,reply_markup=shop.keys(*rows))
    except Exception as exc:
        # No mapping change on a failed preview.
        return shop.send(shop.admin,"Rasmni ochib bo‘lmadi. Qayta urinib ko‘ring.",reply_markup=shop.keys((shop.button("‹ Ranglar",f"acolors:{ident}"),)))


def repair_first_polo_colors(shop):
    """One-time, narrowly scoped repair of the confirmed manual listing."""
    key="repair:polo-color-map:20261226"
    if shop.setting(key): return False
    rows=shop.db.execute("SELECT * FROM products WHERE title=? AND price=? AND active=1",("Erkaklar uchun keng polo sviter",219000)).fetchall()
    matches=[]
    for row in rows:
        try:
            if json.loads(row["colors"])!=["Jigarrang","Bej","Qora","Och kulrang"]: continue
            if json.loads(row["sizes"])!=["M","L","XL","2XL","3XL"]: continue
            supplier=json.loads(shop.setting("manual:supplier:"+str(row["id"]),"{}"))
            if supplier.get("source","").strip().casefold()!="cjdropshipping": continue
            photos=color_gallery(shop,row)
            if len(photos)!=4 or len(set(photos))!=4: continue
            if color_mapping(shop,row["id"])!={"0":0,"1":1,"2":2,"3":3}: continue
            matches.append(row)
        except (ValueError,TypeError,AttributeError): continue
    if len(matches)!=1:
        shop.set_setting(key,"skipped")
        return False
    ident=matches[0]["id"]
    with shop.db:
        shop.db.execute("INSERT INTO settings VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",("colorphotos:"+str(ident),json.dumps({"0":0,"1":1,"2":3,"3":2})))
        shop.db.execute("INSERT INTO settings VALUES(?,?) ON CONFLICT(key) DO NOTHING",(key,str(ident)))
    return True


def item(shop, action, ident, extras, source, STATUSES, NEXT):
    if action=="apostlist":
        if extras: return
        return post_listing(shop,ident)
    if action=="apostnow":
        if extras: return
        return shop.send(shop.admin,shop.publish_now(ident),reply_markup=shop.post_product_keys(ident),screen=True)
    if action in ("aprods","aorders"):
        if extras: return
        return listing(shop, action=="aorders", ident)
    if action in ("aorder","astatus","acost","acjref","acjtrack","acjcost","apay","apayok"):
        row = shop.db.execute("SELECT * FROM orders WHERE id=?", (ident,)).fetchone()
        if not row: return shop.send(shop.admin, "Buyurtma topilmadi.")
        if action in ("apay","apayok"):
            if len(extras)!=1 or not 0<=int(extras[0])<len(payments.CODES): return
            target=payments.CODES[int(extras[0])]
            if action=="apay": return payments.prompt(shop,row,target)
            payments.change(shop,row,target)
            return fulfillment.card(shop,shop.db.execute("SELECT * FROM orders WHERE id=?",(ident,)).fetchone(),STATUSES,NEXT)
        if action=="astatus":
            if len(extras)!=1 or not 0 <= int(extras[0]) < len(STATUS_CODES): return
            shop.admin_command("/status", f"{ident} {STATUS_CODES[int(extras[0])]}", {}, source)
            row=shop.db.execute("SELECT * FROM orders WHERE id=?",(ident,)).fetchone()
            return fulfillment.card(shop,row,STATUSES,NEXT)
        if action=="acost":
            shop.panel_step=("cost", ident)
            return shop.send(shop.admin, "Buyurtmaning barcha donalari uchun jami haqiqiy xarajatni so‘mda yozing.", reply_markup=shop.keys((shop.button("‹ Bekor qilish",f"aorder:{ident}"),)))
        if extras: return
        if action=="acjcost": return fulfillment.quote_prompt(shop,row)
        if action in ("acjref","acjtrack"):
            return fulfillment.prompt(shop,row,action)
        return fulfillment.card(shop,row,STATUSES,NEXT)
    row=shop.db.execute("SELECT * FROM products WHERE id=? AND active=1",(ident,)).fetchone()
    if not row: return shop.send(shop.admin, "Mahsulot topilmadi yoki yashirilgan.")
    if action in ("acolors","acolor","acolorpage","acolorsave"):
        return color_editor(shop,row,action,extras)
    if action=="aprod":
        rows=[]
        if not row["paused"] and row["post"] in ("queued","off") and not row["post_id"]:
            rows.append((shop.button("📣 Hozir kanalga chiqarish",f"apostnow:{ident}"),))
        if row["paused"]:
            rows.append((shop.button("▶️ Qayta ochish",f"aresume:{ident}"),shop.button("💰 Narx",f"aprice:{ident}")))
        else:
            rows.extend([(shop.button("💰 Narx",f"aprice:{ident}"),shop.button("🏷 Chegirma",f"asale:{ident}")),
                         (shop.button("📷 Rasm qo‘shish",f"aphoto:{ident}"),shop.button("Yashirish",f"ahide:{ident}"))])
        rows.append((shop.button("🎨 Rang va rasmlarni tahrirlash",f"acolors:{ident}"),))
        rows.append((shop.button("‹ Mahsulotlar","aprods:0"),))
        return shop.send(shop.admin,f"🛍 {row['title']}\nNarxi: {shop.money(row['price'])}"+("\n⏸ Buyurtma vaqtincha yopiq." if row["paused"] else "")+("\nKanal: "+({"sent":"chiqarilgan","queued":"navbatda","off":"chiqarilmagan","sending":"yuborilmoqda","check":"tekshirish kerak"}.get(row["post"],row["post"])))+("" if getattr(shop,"simple",False) else cj_watch.card_status(shop,ident))+("\nXitoy manbasi: "+fulfillment.obj(shop,f"manual:supplier:{ident}").get("source","") if shop.setting(f"manual:supplier:{ident}") else ""),reply_markup=shop.keys(*rows))
    if action in ("aresume","aresumeok"):
        if not row["paused"]: return shop.send(shop.admin,"Mahsulot allaqachon ochiq.")
        if not cj_watch.can_resume(shop,ident):
            return shop.send(shop.admin,"CJ hali aniq variant mavjudligini ko‘rsatmadi yoki to‘plam donalari yopiq. Navbatdagi tekshiruvni kuting.")
        if action=="aresume":
            return shop.send(shop.admin,"CJ’da variant, joriy narx va omborni qo‘lda tekshirdingizmi? Katalog qayta ochiladi; narx avtomatik o‘zgarmaydi.",reply_markup=shop.keys((shop.button("✅ Tekshirdim, ochish",f"aresumeok:{ident}"),),(shop.button("‹ Orqaga",f"aprod:{ident}"),)))
        if cj_watch.resume(shop,ident):
            return shop.send(shop.admin,"✅ Buyurtma qayta ochildi.",reply_markup=shop.keys((shop.button("🛍 Mahsulot",f"aprod:{ident}"),)))
        return shop.send(shop.admin,"Mahsulot holati o‘zgargan. Qayta tekshiring.")
    if action=="ahide":
        return shop.send(shop.admin,"Mahsulotni katalogdan yashirasizmi? Kanal posti o‘chirilmaydi.",reply_markup=shop.keys((shop.button("Ha, yashirish",f"ahideok:{ident}"),),(shop.button("‹ Bekor qilish",f"aprod:{ident}"),)))
    if action=="ahideok": return shop.admin_command("/hide",str(ident),{},source)
    if action in ("aprice","asale","aphoto"):
        shop.panel_step=(action[1:],ident)
        return shop.send(shop.admin, "Qo‘shimcha rasmni yuboring." if action=="aphoto" else "Yangi narxni so‘mda, faqat raqam bilan yozing.",reply_markup=shop.keys((shop.button("‹ Bekor qilish", f"aprod:{ident}"),)))


WIZARD_CATEGORIES = (("Ustki kiyim", "ustki"), ("Pastki kiyim", "pastki"),
                     ("Oyoq kiyim", "oyoq"), ("Komplekt", "look"), ("Boshqa", "boshqa"))


def currency_rates(shop):
    """Daily cached official reference rates, not a bank's actual exchange rate."""
    now=int(time.time())
    old=json.loads(shop.setting("manual:rates","{}"))
    if 0<=now-old.get("at",0)<21600 and old.get("CNY") and old.get("USD"):
        return old
    with urllib.request.urlopen("https://cbu.uz/uz/arkhiv-kursov-valyut/json/",timeout=10) as response:
        rows=json.loads(response.read(500000))
    rates={"at":now}
    for code in ("USD","CNY"):
        row=next(r for r in rows if r["Ccy"]==code)
        rate=cj_import.number(row["Rate"])/cj_import.number(row["Nominal"])
        if not 100<rate<100000: raise ValueError("rate")
        rates[code]=str(rate)
    shop.set_setting("manual:rates",json.dumps(rates))
    return rates


def manual_quote(shop,body):
    """CNY or USD amount, domestic shipping in same currency, packed grams."""
    import cj_safety
    fields=[]; options={}
    for part in body.upper().split():
        if "=" not in part:
            fields.append(part)
            continue
        key,val=part.split("=",1)
        if key not in ("FEE","CARGO") or key in options:
            raise cj_import.CJError("Qo‘shimcha sozlama: FEE=2 CARGO=9.49")
        options[key]=cj_import.number(val)
    if len(fields) not in (4,6) or fields[0] not in ("CNY","USD"):
        raise cj_import.CJError("Masalan: CNY 35 0 500. Ixtiyoriy: FEE=2 CARGO=9.49. Qo‘lda kurs uchun 1 yuan va 1 dollar so‘m kursini ham yozing.")
    curr=fields[0]
    cost,shipping,grams=map(cj_import.number,fields[1:4])
    if cost<=0 or not 1<=grams<=100000:
        raise cj_import.CJError("Mahsulot narxi va qadoqlangan vazn musbat bo‘lsin.")
    tariff=json.loads(shop.setting("cj:tariff","{}"))
    cargo=options.get("CARGO",shop.setting("cj:cargo:rate") or tariff.get("cargo"))
    margin=shop.setting("cj:margin") or tariff.get("margin")
    fee=options.get("FEE",cj_import.number("2"))
    if not cargo or margin is None or margin=="":
        raise cj_import.CJError("Avval AI va import bo‘limida kargo tarifi va ustamani belgilang.")
    if fee>20: raise cj_import.CJError("Komissiya 0–20% oralig‘ida bo‘lsin.")
    if len(fields)==6:
        rates=dict(CNY=fields[4],USD=fields[5])
    else:
        try: rates=currency_rates(shop)
        except Exception:
            raise cj_import.CJError("Kurs olinmadi. Oxiriga 1 yuan va 1 dollar uchun amaldagi so‘m kursini qo‘shib yozing.") from None
    cny,usd=map(cj_import.number,(rates["CNY"],rates["USD"]))
    if not 100<cny<100000 or not 1000<usd<100000:
        raise cj_import.CJError("Valyuta kurslarini tekshiring.")
    factor=cny/usd if curr=="CNY" else 1
    q=cj_safety.safe_quote({"usd":cost*factor,"grams":grams},
                           {"domestic":shipping*factor,"cargo":cargo,"margin":margin,"fee_percent":fee},usd)
    return {**q,"currency":curr,"cost":str(cost),"shipping":str(shipping),"grams":str(grams),
            "cny_rate":str(cny),"usd_rate":str(usd),"markup":str(margin),"base_cargo":str(cargo)}


def is_pinduoduo(supplier):
    return bool(re.search(r'pinduoduo|pinduodu[o]?|\bpdd\b|拼多多',supplier,re.I))

def pinduoduo_estimated_grams(name):
    """Conservative packaged weight by product name, not a measured weight."""
    import cj_safety
    n=name.casefold()
    for pattern,grams in (
        (r'palto|overcoat|trench|\bcoat\b',2100),
        (r'kurtka|jacket|bomber|blazer|plash',1600),
        (r'komplekt|kostyum|tracksuit|\bset\b',1600),
        (r'oversize.*shim|shim.*oversize|qishki.*shim|keng.*shim|jogger|sweatpants',900),
        (r'klassik.*shim|shim.*klassik|dress pants',700),
        (r'xudi|hudi|hoodie|svitshot|sweatshirt',1000),
        (r'sviter|sweater|cardigan|kardigan|knit|pullover',800),
        (r'futbolka|t[ -]?shirt',350),
        (r'polo',400),
    ):
        if re.search(pattern,n): return grams
    return cj_safety.estimated_grams(name)


def pinduoduo_quote(shop,body,name):
    parts=body.strip().replace(',','.').split()
    # Keep the advanced explicit format available for exceptions.
    if parts and parts[0].upper() in ('CNY','USD'):
        return manual_quote(shop,body)
    if len(parts) not in (1,2):
        raise cj_import.CJError('Faqat yuan narxini yozing, masalan: 39.8. Aniq vazn bo‘lsa: 39.8 700')
    cost=cj_import.number(parts[0])
    grams=cj_import.number(parts[1]) if len(parts)==2 else pinduoduo_estimated_grams(name)
    q=manual_quote(shop,f'CNY {cost} 2 {grams} FEE=0')
    q.update(pdd_quick=True,weight_estimated=len(parts)==1,handling_cny='2',domestic_cny='0')
    return q


# EPROLO link import: official catalogue only after confirmed free allowance.
# The supplier does not document a direct slug lookup. Never crawl catalogue pages.
# This short-lived snapshot was verified on the supplier's product page, not via API.
EPROLO_VERIFIED = {
    "key": "american-lazy-style-heavy-knit-sweater-for-men-and-women-autumnwinter-new-high-street-loose-couple-casual-round-neck-knitwear-pullover",
    "at": 1798485997,
    "name": "Erkaklar va ayollar uchun keng trikotaj sviter",
    "cost": "9.36", "grams": "600", "sizes": ["S","M","L","XL","XXL"],
    "colors": ["Qora","To‘q kulrang","Och kulrang"],
    "images": [
        "https://shopifyfile.oss-us-west-1.aliyuncs.com/attached/pingtai/202601/045D122CF5A1E86BA9D5B3662AA4A424.jpg",
        "https://shopifyfile.oss-us-west-1.aliyuncs.com/attached/pingtai/202601/60D9AD96CD34884041857F2D82A472D9.jpg",
        "https://shopifyfile.oss-us-west-1.aliyuncs.com/attached/pingtai/202601/9527B5D744A66590B4BF2F928C4092ED.jpg",
    ],
    "note": "EPROLO saytida 3 rang, 15 variant narxi/vazni ko‘rildi. Xitoyga $1.78 faqat bitta tekshirilgan hisob; qolganlari tasdiqlanmagan."
}


def eprolo_key(url):
    """Strict product paths; never follow or fetch an admin-supplied URL."""
    from urllib.parse import urlsplit, parse_qs
    try:
        p=urlsplit(url)
        if p.scheme!="https" or p.hostname not in ("eprolo.com","www.eprolo.com") or p.username or p.password or p.port not in (None,443): return ""
        slug=re.fullmatch(r"/app/product/([a-zA-Z0-9-]{1,250})/?",p.path)
        if slug: return slug.group(1).lower()
        if p.path=="/app/mproductdetail.html":
            ids=parse_qs(p.query).get("id",[])
            if len(ids)==1 and re.fullmatch(r"[0-9]{1,20}",ids[0]): return "id:"+ids[0]
    except (ValueError,TypeError): pass
    return ""


def eprolo_photo(url):
    from urllib.parse import urlsplit
    try:
        p=urlsplit(url)
        return (p.scheme=="https" and p.hostname in ("shopifyfile.oss-us-west-1.aliyuncs.com","shopifyfile.oss-accelerate.aliyuncs.com") and not p.username and not p.password and p.port in (None,443) and p.path.startswith("/attached/") and len(url)<500)
    except (ValueError,TypeError): return False


def eprolo_label(value):
    names={"black":"Qora","white":"Oq","dark gray":"To‘q kulrang","dark grey":"To‘q kulrang",
           "light gray":"Och kulrang","light grey":"Och kulrang","gray":"Kulrang","grey":"Kulrang",
           "beige":"Bej","brown":"Jigarrang","navy":"To‘q ko‘k","blue":"Ko‘k","green":"Yashil","red":"Qizil"}
    return names.get(value.casefold(),value)


def eprolo_record(row):
    """Fail closed for ambiguous option names, incomplete grids, missing prices/photos.
    Only documented catalogue fields; no inferred availability or variant combinations.
    """
    try:
        title=cj_import.text(row["title"],85)
        if not title or str(row.get("status","")).lower() not in ("1","active","published","on","true"): return None
        opts={str(x["name"]).strip().casefold():int(x["position"]) for x in row["optionlist"]}
        col=opts.get("color",opts.get("colour")); size=opts.get("size")
        if set(opts.values())!={1,2} or col not in (1,2) or size not in (1,2) or col==size: return None
        imgs={str(x["id"]):x["src"] for x in row["imagelist"] if eprolo_photo(x.get("src"))}
        colors={}; sizes=[]; pairs=set(); costs=[]; grams=[]
        for v in row["variantlist"]:
            if str(v["productid"])!=str(row["id"]): return None
            if cj_import.number(v["inventory_quantity"])<=0: continue
            c=eprolo_label(str(v[f"option{col}"]).strip()); z=str(v[f"option{size}"]).strip()
            if any(not x or len(x)>20 or "," in x or "\n" in x for x in (c,z)): return None
            photo=imgs.get(str(v["imagesid"]))
            if not photo or (c in colors and colors[c]!=photo): return None
            if (c,z) in pairs: return None
            colors[c]=photo
            if z not in sizes: sizes.append(z)
            pairs.add((c,z))
            costs.append(cj_import.number(v["cost"])); grams.append(cj_import.number(v["weight"]))
        if not 1<=len(colors)<=10 or not 1<=len(sizes)<=10 or len(pairs)!=len(colors)*len(sizes) or len(set(colors.values()))!=len(colors) or min(costs)<=0 or min(grams)<=0 or max(grams)>100000: return None
        return {"at":int(time.time()),"name":title,"cost":str(max(costs)),"grams":str(max(grams)),
                "sizes":sizes,"colors":list(colors),"images":list(colors.values()),
                "note":"Rasmiy katalog: eng yuqori kiyim narxi va vazn olindi. Xitoy ichki jo‘natma taxminiy; ombor va zaxira buyurtmadan oldin tekshiriladi."}
    except (KeyError,ValueError,TypeError,AttributeError,cj_import.CJError): return None


def eprolo_lookup(shop,key):
    import eprolo_read
    now=int(time.time())
    if key==EPROLO_VERIFIED["key"] and 0<=now-EPROLO_VERIFIED["at"]<86400:
        return dict(EPROLO_VERIFIED)
    if not eprolo_read.config(): return None
    # One page on explicit owner action, reused for six hours across all links.
    # No search loop, undocumented requests, write API, or AI model.
    try:
        cache=json.loads(shop.setting("eprolo:link:catalogue","{}"))
    except (ValueError,TypeError): cache={}
    if not isinstance(cache,dict): cache={}
    if not 0<=now-cache.get("at",0)<21600:
        # Store the attempt before the call, including failed calls; no immediate retries.
        cache={"at":now,"records":[]}
        shop.set_setting("eprolo:link:catalogue",json.dumps(cache))
        try:
            for row in eprolo_read.Client(shop.db).catalogue(1):
                if not isinstance(row,dict): continue
                data=eprolo_record(row)
                if data:
                    cache["records"].append({"keys":[str(row.get("handle","")).strip("/").lower(),"id:"+str(row["id"])],"data":data})
            shop.set_setting("eprolo:link:catalogue",json.dumps(cache,ensure_ascii=False))
        except (cj_import.CJError,ValueError,TypeError): return None
    matches=[r["data"] for r in cache.get("records",[]) if key in r["keys"]]
    return matches[0] if len(matches)==1 else None


# Official CBU archive, effective 26 December 2026, verified externally.
# A time-bounded emergency reference, never represented as today's live rate.
EPROLO_FX_REFERENCE={"at":1798225200,"USD":"12186.46","CNY":"1824.07","date":"26.12.2026"}


def eprolo_cost_quote(shop,body,name):
    """Avoid blocking an otherwise ready USD quote on the official FX outage."""
    parts=body.replace(",",".").split()
    if len(parts)!=3 or parts[0].upper() in ("USD","CNY"):
        return supplier_modes.manual(shop,"EPROLO",body,name)
    cost,shipping,grams=map(cj_import.number,parts)
    try:
        rates=currency_rates(shop)
        note=""
    except Exception:
        # Last successful cached reference is usable for a bounded four-day
        # window only, including weekends. Do not overwrite it or extend its age.
        now=int(time.time())
        try: cached=json.loads(shop.setting("manual:rates","{}"))
        except (ValueError,TypeError): cached={}
        rates=None
        for candidate in (cached,EPROLO_FX_REFERENCE):
            try:
                if 0<=now-int(candidate["at"])<4*86400 and 1000<cj_import.number(candidate["USD"])<100000 and 100<cj_import.number(candidate["CNY"])<100000:
                    rates=candidate
                    break
            except (KeyError,ValueError,TypeError,cj_import.CJError): continue
        if not rates:
            raise cj_import.CJError("Kurs olinmadi va zaxira eskirgan. Yangilangan kursni kiriting.") from None
        from datetime import datetime,timezone,timedelta
        date=rates.get("date") or datetime.fromtimestamp(int(rates["at"]),timezone(timedelta(hours=5))).strftime("%d.%m.%Y")
        note=f"CBU hozir javob bermadi; {date} sanasidagi zaxira kursi: 1 USD = {rates['USD']} so‘m. Narx taxminiy; xariddan oldin kursni tekshiring."
    q=manual_quote(shop,f"USD {cost} {shipping} {grams} {rates['CNY']} {rates['USD']}")
    q.update(quick_source="EPROLO",weight_estimated=False,shipping_estimated=False,fx_note=note)
    return q


def eprolo_link_start(shop, url):
    w=shop.add_wizard
    key=eprolo_key(url)
    if not key:
        w.update(stage="supplier_link")
        return shop.send(shop.admin,"EPROLO mahsulot havolasini yuboring (eprolo.com/app/product/… yoki mproductdetail.html?id=…).",reply_markup=shop.keys((shop.button("‹ Bekor qilish","manage:24"),)))
    # Drop tracking parameters for slug links, keep exact numeric ID for ID links.
    url="https://eprolo.com/app/"+("mproductdetail.html?id="+key[3:] if key.startswith("id:") else "product/"+key)
    w.update(supplier="EPROLO | "+url,stage="name")
    existing=shop.setting("eprolo:published:"+key)
    if existing:
        shop.add_wizard=None; shop.panel_step=None
        return shop.send(shop.admin,"Bu mahsulot katalogda bor: #"+existing+". Takrorlanmadi.")
    data=eprolo_lookup(shop,key)
    if not data:
        # API is intentionally not used before free limits are confirmed. Ask for
        # one compact data entry instead of fabricating a price/size or image.
        w["stage"]="ep_compact"
        return shop.send(shop.admin,"EPROLO · Bu havola uchun tayyor katalog ma’lumoti topilmadi. Bepul API limiti tasdiqlanmasa API ishlatilmaydi.\nBitta xabarda yuboring: nom | dollar narxi | Xitoy ichki $ | gramm | o‘lchamlar | ranglar\nMasalan: Sviter | 9.36 | 1.78 | 600 | S,M,L | Qora,Kulrang\nKeyin faqat rang rasmlari va tasdiq.",reply_markup=shop.keys((shop.button("‹ Bekor qilish","manage:24"),)))
    # Observed product weight; reserve for uncertain packed weight and local freight.
    domestic=shop.setting("supplier:eprolo:domestic","5")
    try:
        q=eprolo_cost_quote(shop,f"{data['cost']} {domestic} {data['grams']}",data["name"])
    except cj_import.CJError as err:
        w.update(stage="ep_compact")
        return shop.send(shop.admin,str(err)+"\nTarifni tekshirib, havolani qayta yuboring.",reply_markup=shop.keys((shop.button("‹ Bekor qilish","manage:24"),)))
    q.update(shipping_estimated=True,weight_estimated=True)
    w.update(name=data["name"],price=str(q["sale"]),quote=q,sizes=",".join(data["sizes"]),colors=",".join(data["colors"]),
             category=supplier_modes.category(data["name"]),stage="photo",photos=[],ep_note=data["note"],ep_at=data["at"])
    # Telegram fetches only known supplier image hosts. Keep actual Telegram
    # file IDs, not remote URLs, and bind each color explicitly.
    for i,(color,image) in enumerate(zip(data["colors"],data["images"])):
        if not eprolo_photo(image): continue
        try:
            result=shop.api.call("sendPhoto",chat_id=shop.admin,photo=image,caption=color)
            files=result.get("photo") or []
            file_id=files[-1].get("file_id") if files else None
            if file_id and not any(p["id"]==file_id for p in w["photos"]):
                w["photos"].append({"id":file_id,"order":i,"color":i})
        except Exception:
            # Image failure must not publish or block manual recovery.
            continue
    return wizard_review(shop)


def wizard_start(shop, nonce, calculated=False, provider=None, url=None):
    shop.add_wizard = {"nonce": nonce, "stage": "supplier" if calculated else "name", "calculated":calculated}
    shop.panel_step = ("wizard", nonce)
    if calculated and provider:
        w=shop.add_wizard
        w.update(provider=provider,quick=True)
        if provider==supplier_modes.SOURCES[0]:
            w["stage"]="supplier_link"
            return shop.send(shop.admin,"CJ mahsulot havolasini yuboring. Rasm, rang, o‘lcham va narx avtomatik olinadi.",reply_markup=shop.keys((shop.button("‹ Bekor qilish","manage:24"),)))
        if provider==supplier_modes.SOURCES[1]:
            w["stage"]="supplier_link"
            if url: return eprolo_link_start(shop,url)
            return shop.send(shop.admin,"EPROLO mahsulot havolasini yuboring.",reply_markup=shop.keys((shop.button("‹ Bekor qilish","manage:24"),)))
        if url:
            supplier_modes.source_for_link(provider,url)
        w.update(supplier=provider+(" | "+url if url else ""),stage="name")
        return shop.send(shop.admin,provider+" · Mahsulot nomini yozing. Havola bo‘lsa nomdan keyin | bilan qo‘shing.",reply_markup=shop.keys((shop.button("‹ Bekor qilish","manage:24"),)))
    if calculated:
        return shop.send(shop.admin,"🇨🇳 Qo‘lda import · Manba\nPlatforma nomi va mahsulot havolasini yozing. Masalan: Pinduoduo | https://...\nHavola bo‘lmasa faqat platforma nomini yozing.",reply_markup=shop.keys((shop.button("‹ Bekor qilish","manage:24"),)))
    return shop.send(shop.admin, "🛍 Mahsulot qo‘shish · 1/6\nMahsulot nomini yozing.", reply_markup=shop.keys((shop.button("‹ Bekor qilish","manage:24"),)))


def wizard_input(shop, nonce, body, msg):
    w=shop.add_wizard
    if not w or w["nonce"]!=nonce: return
    def prompt(text, *rows, waiting=True):
        shop.panel_step=("wizard",nonce) if waiting else None
        return shop.send(shop.admin,text,reply_markup=shop.keys(*rows,(shop.button("‹ Bekor qilish","manage:24"),)))
    stage=w["stage"]
    if stage=="supplier_link":
        if w.get("provider")==supplier_modes.SOURCES[1]:
            return eprolo_link_start(shop,body)
        if w.get("quick") and w.get("provider")==supplier_modes.SOURCES[0]:
            pid=cj_import.link_pid(body)
            if not pid: return prompt("Faqat CJ mahsulotining rasmiy https://cjdropshipping.com/product/... havolasini yuboring.")
            shop.add_wizard=None; shop.panel_step=None
            import cj_approval
            return cj_approval.start_manual(shop,pid)
        if body!='-' and not supplier_modes.link(body): return prompt("HTTPS havola yoki - yuboring.")
        w.update(supplier=w["provider"]+(" | "+supplier_modes.link(body) if body!='-' else ""),stage="name")
        return prompt("Mahsulot nomini yozing.")
    if stage=="ep_compact":
        if eprolo_key(body): return eprolo_link_start(shop,body)
        parts=[x.strip() for x in body.split("|")]
        if len(parts)!=6 or not 1<=len(parts[0])<=85 or any("\n" in x for x in parts):
            return prompt("Nom | dollar narxi | Xitoy ichki $ | gramm | o‘lchamlar | ranglar")
        name,cost,shipping,grams,sizes,colors=parts
        sizes=[v.strip() for v in sizes.split(",")]; colors=[v.strip() for v in colors.split(",")]
        if any(not 1<=len(vs)<=10 or len({v.casefold() for v in vs})!=len(vs) or any(not 1<=len(v)<=20 for v in vs) for vs in (sizes,colors)):
            return prompt("O‘lcham va ranglarni vergul bilan, takrorlamasdan yozing.")
        try:
            q=eprolo_cost_quote(shop,f"{cost} {shipping} {grams}",name)
        except cj_import.CJError as err: return prompt(str(err))
        w.update(name=name,price=str(q["sale"]),quote=q,sizes=",".join(sizes),colors=",".join(colors),category=supplier_modes.category(name),stage="photo",photos=[])
        return wizard_photo_prompt(shop)
    if stage=="supplier":
        supplier=body.strip()
        if not 2<=len(supplier)<=500 or "\n" in supplier: return prompt("Platforma nomini va ixtiyoriy havolasini bitta qatorda yozing.")
        w.update(supplier=supplier,stage="name")
        return prompt("Mahsulotning o‘zbekcha nomini yozing.")
    if stage=="name":
        if w.get("quick") and "|" in body:
            body,raw=map(str.strip,body.split("|",1))
            url=supplier_modes.link(raw)
            if not url or url!=raw: return prompt("Nom | HTTPS havola shaklida yozing.")
            try: supplier_modes.source_for_link(w["provider"],url)
            except cj_import.CJError as err: return prompt(str(err))
            w["supplier"]=w["provider"]+" | "+url
        if not 1<=len(body)<=85 or "\n" in body: return prompt("Nomni bitta qatorda (85 belgigacha) kiriting.")
        w.update(name=body,stage="price")
        if w.get("calculated"):
            w["stage"]="cost"
            if w.get("quick"):
                return prompt(supplier_modes.prompt(w["provider"]) or "Mahsulot narxini yozing.")
            if is_pinduoduo(w["supplier"]):
                return prompt(f"🇨🇳 Pinduoduo · Faqat kiyim narxini yuanda yozing. Masalan: 39.8\nTaxminiy qadoqlangan vazn: {pinduoduo_estimated_grams(body)} g. Aniq vazn bo‘lsa: 39.8 700 (gramm).\nIchki yetkazish 0 yuan, xizmat 2 yuan; kargo, zaxira va ustama avtomatik.")
            special=supplier_modes.prompt(w.get("provider",supplier_modes.identify(w["supplier"]) if supplier_modes.identify(w["supplier"])!=supplier_modes.SOURCES[4] else supplier_modes.SOURCES[0]))
            if special: return prompt(special)
            return prompt("Narx hisoblash: valyuta, mahsulot narxi, Xitoy ichki yetkazish narxi, qadoqlangan vazn (gramm).\nMasalan: CNY 35 0 500\nUSD ham mumkin. 0 faqat ichki yetkazish haqiqatan bepul bo‘lsa. Kartadan konvertatsiya taxmini 2%; o‘zgartirish: FEE=0 yoki FEE=3. Brend/seriya uchun haqiqiy tarifni CARGO=13 yoki CARGO=11.5 qilib yozing. Skrinshotga qiymatlarni izoh qilib yuborish ham mumkin.")
        return prompt("2/6 · Sotuv narxini so‘mda yozing. Masalan: 250000")
    if stage in ("cost","cost_edit"):
        try:
            provider=w.get("provider",supplier_modes.identify(w["supplier"]) if supplier_modes.identify(w["supplier"])!=supplier_modes.SOURCES[4] else supplier_modes.SOURCES[0])
            q=eprolo_cost_quote(shop,body,w["name"]) if provider=="EPROLO" else supplier_modes.manual(shop,provider,body,w["name"])
        except cj_import.CJError as err: return prompt(str(err))
        w.update(price=str(q["sale"]),quote=q,stage="sizes")
        if stage=="cost_edit": return wizard_review(shop)
        if msg.get("photo"):
            w["reference_photo"]=msg["photo"][-1]["file_id"]
            w["reference_unique"]=msg["photo"][-1].get("file_unique_id")
        if w.get("quick"):
            return prompt(f"Sotuv narxi: {shop.money(q['sale'])} · taxminiy foyda: {shop.money(q['profit'])}"+"\n"+supplier_modes.assumptions(q)+"\nO‘lchamlarni yozing: M,L,XL")
        if q.get('pdd_quick'):
            return wizard_pdd_sizes(shop)
        return prompt(f"Hisoblandi: {shop.money(q['sale'])}\nOddiy tannarx: {shop.money(q['normal'])} · zaxirali: {shop.money(q['high'])}\nYagona zaxira: {q['reserve_percent']}% · Ustama: {q['markup']}%\nKonvertatsiya: {q['fee_percent']}% = {shop.money(q['fee_uzs'])} · Kargo: ${q['base_cargo']}/kg\nKurs va haqiqiy komissiya xariddan oldin tekshiriladi.\nO‘lchamlarni vergul bilan yozing: S,M,L,XL")

    if stage=="pdd_weight":
        try:
            return wizard_pdd_reweight(shop,body)
        except cj_import.CJError as err:
            return wizard_pdd_weight_prompt(shop,str(err))
    if stage=="price":
        if not re.fullmatch(r"[1-9][0-9]{0,8}",body): return prompt("Narxni faqat raqam bilan yozing. Masalan: 250000")
        w.update(price=body,stage="sizes")
        return prompt("3/6 · O‘lchamlarni vergul bilan yozing. Masalan: S,M,L,XL")
    if stage in ("sizes","colors"):
        parts=[v.strip() for v in body.split(",")]
        if not 1<=len(parts)<=10 or any(not 1<=len(v)<=20 or "\n" in v for v in parts): return prompt("1–10 ta variant, har biri 20 belgigacha. Vergul bilan ajrating.")
        if stage=="colors" and len({v.casefold() for v in parts})!=len(parts): return prompt("Rang nomlarini takrorlamang.")
        w[stage]=",".join(parts)
        if stage=="sizes":
            w["stage"]="colors"
            return prompt("4/6 · Ranglarni vergul bilan yozing. Masalan: Qora,Oq")
        if w.get("quick"):
            w.update(category=supplier_modes.category(w["name"]),stage="photo")
            return wizard_photo_prompt(shop)
        w["stage"]="category"
        return prompt("5/6 · Toifani tanlang:",*((shop.button(label,f"awcat:{nonce}:{i}"),) for i,(label,_) in enumerate(WIZARD_CATEGORIES)),waiting=False)
    if stage=="photo":
        if not msg.get("photo"):
            return wizard_photo_prompt(shop)
        image=msg["photo"][-1]
        if w.get("calculated") and (w.get("reference_photo")==image["file_id"] or
                (w.get("reference_unique") and w["reference_unique"]==image.get("file_unique_id"))):
            return wizard_photo_prompt(shop,"Bu tannarx skrinshoti. Toza rasm yuboring.")
        photos=w.setdefault("photos",[])
        if any(x["id"]==image["file_id"] or (image.get("file_unique_id") and x.get("unique")==image["file_unique_id"]) for x in photos):
            return wizard_photo_prompt(shop,"Bu rasm avval qo‘shilgan.")
        if len(photos)>=10:
            return wizard_photo_prompt(shop,"10 ta rasm limiti to‘ldi.")
        colors=w["colors"].split(",")
        color=next((i for i,c in enumerate(colors) if c.casefold()==body.casefold()),None)
        photos.append({"id":image["file_id"],"unique":image.get("file_unique_id"),"order":msg.get("message_id",len(photos)),"color":color})
        return wizard_photo_prompt(shop,f"📷 {len(photos)}/10 ta rasm qabul qilindi.")
    return


def wizard_pdd_sizes(shop):
    w=shop.add_wizard; q=w["quote"]; nonce=w["nonce"]
    w["stage"]="sizes"; shop.panel_step=("wizard",nonce)
    note="taxminiy" if q["weight_estimated"] else "kiritilgan"
    return shop.send(shop.admin,
        f"Hisoblandi: {shop.money(q['sale'])}\nKiyim: {q['cost']} yuan · xizmat: 2 yuan · ichki yetkazish: 0 yuan\n"
        f"Kargo: {q['grams']} g ({note}) × ${q['base_cargo']}/kg\n"
        f"Zaxirali tannarx: {shop.money(q['high'])} · foyda: {shop.money(q['profit'])}\n"
        "Haqiqiy qadoq vazni va komissiya xariddan oldin tekshiriladi.\n"
        "O‘lchamlarni vergul bilan yozing: S,M,L,XL",
        reply_markup=shop.keys((shop.button("⚖️ Vaznni o‘zgartirish",f"awweight:{nonce}"),),
                              (shop.button("‹ Bekor qilish","manage:24"),)))


def wizard_pdd_weight_prompt(shop,notice=""):
    w=shop.add_wizard; nonce=w["nonce"]
    shop.panel_step=("wizard",nonce)
    return shop.send(shop.admin,(notice+"\n" if notice else "")+
        f"⚖️ Hozirgi vazn: {w['quote']['grams']} g. Yangi qadoqlangan vaznni grammda yozing (masalan: 700).",
        reply_markup=shop.keys((shop.button(f"Avtomatik taxmin: {pinduoduo_estimated_grams(w['name'])} g",f"awauto:{nonce}"),),
                              (shop.button("‹ Vaznni o‘zgartirmaslik",f"awweightback:{nonce}"),)))


def wizard_pdd_weight_return(shop):
    w=shop.add_wizard
    if w.pop("weight_return")=="confirm":
        return wizard_review(shop)
    return wizard_pdd_sizes(shop)


def wizard_pdd_reweight(shop,body,automatic=False):
    w=shop.add_wizard; old=w["quote"]
    raw=body.strip()
    if not automatic and not re.fullmatch(r"[0-9]{1,6}",raw):
        raise cj_import.CJError("Vaznni butun grammda yozing.")
    grams=pinduoduo_estimated_grams(w["name"]) if automatic else cj_import.number(raw)
    # Reuse the already fetched exchange rates; no new supplier/AI API calls.
    q=manual_quote(shop,f"CNY {old['cost']} 2 {grams} {old['cny_rate']} {old['usd_rate']} FEE=0")
    q.update(pdd_quick=True,weight_estimated=automatic,handling_cny="2",domestic_cny="0")
    w.update(quote=q,price=str(q["sale"]))
    return wizard_pdd_weight_return(shop)


def wizard_photo_prompt(shop, notice=""):
    w=shop.add_wizard
    nonce=w["nonce"]
    shop.panel_step=("wizard",nonce)
    rows=[]
    if w.get("photos"):
        rows.append((shop.button("✅ Rasmlar tayyor",f"awphotos:{nonce}"),))
        rows.append((shop.button("🔄 Rasmlarni qayta tanlash",f"awreset:{nonce}"),))
    elif not w.get("calculated"):
        rows.append((shop.button("Rasmsiz davom etish",f"awskip:{nonce}"),))
    rows.append((shop.button("‹ Bekor qilish","manage:24"),))
    if w.get("quick"):
        return shop.send(shop.admin,(notice+"\n" if notice else "")+"📷 Rasmlarni yuboring: "+w["colors"]+". Ranglar tartibida yoki izohga rang nomini yozing. Keyin «Rasmlar tayyor».",reply_markup=shop.keys(*rows))
    return shop.send(shop.admin,(notice+"\n\n" if notice else "")+
        "📷 Mahsulot rasmlari (1–10 ta)\nBarcha suratlarni bitta albomda yoki alohida yuboring. "
        "Tannarx ko‘rinmagan toza rasmlar bo‘lsin.\nRanglarga mos tartib: "+w["colors"]+
        ". Har bir rangning birinchi suratini shu tartibda yuboring; qo‘shimcha rakurslar oxirida. "
        "Alohida yuborsangiz, izohiga aynan rang nomini yozishingiz ham mumkin.\n"
        "Hammasi yetib kelgach «Rasmlar tayyor»ni bosing.",reply_markup=shop.keys(*rows))


def wizard_gallery(w):
    photos=sorted(w.get("photos",[]),key=lambda x:x["order"])
    mapping={}
    # Explicit colour captions take priority over the ordered default.
    for i,p in enumerate(photos):
        if p["color"] is not None:
            mapping.setdefault(str(p["color"]),i)
    remaining=(str(i) for i,_ in enumerate(w["colors"].split(",")) if str(i) not in mapping)
    for i,p in enumerate(photos):
        if p["color"] is None:
            color=next(remaining,None)
            if color is not None: mapping[color]=i
    return [p["id"] for p in photos],mapping


def wizard_review(shop):
    w=shop.add_wizard
    photos,mapping=wizard_gallery(w)
    if w.get("calculated") and len(mapping)<len(w["colors"].split(",")):
        w["stage"]="photo"
        missing=[c for i,c in enumerate(w["colors"].split(",")) if str(i) not in mapping]
        return wizard_photo_prompt(shop,"Rasm yetishmaydi: "+", ".join(missing)+". Har bir rang uchun rasm yuboring.")
    w["stage"]="confirm"; shop.panel_step=None
    w["photo"]=photos[0] if photos else None
    w["gallery"]=photos[1:]
    w["colorphotos"]=mapping
    heading="✅ Ma’lumotlarni tekshiring"
    details=f"{w['name']}\nNarx: {shop.money(int(w['price']))}\nO‘lcham: {w['sizes']}\nRang: {w['colors']}\nToifa: {w['category']}\nRasm: "+(f"{len(photos)} ta" if photos else "yo‘q")
    if photos:
        details+="\nRang → rasm:\n"+"\n".join(f"{c}: {mapping[str(i)]+1}-rasm" if str(i) in mapping else f"{c}: biriktirilmagan" for i,c in enumerate(w["colors"].split(",")))
    if w.get("calculated"):
        q=w["quote"]
        source_cost=(f"Asl narx: {q['cost']} CNY · ichki yetkazish 0 · xizmat 2 yuan · {q['grams']} g "+("(taxminiy)" if q['weight_estimated'] else "(kiritilgan)")) if q.get('pdd_quick') else f"Asl narx: {q['cost']} {q['currency']} · ichki yetkazish: {q['shipping']} · {q['grams']} g"
        details+="\n"+supplier_modes.assumptions(q)
        details+="\nManba (faqat admin): "+w["supplier"]+"\n"+source_cost+f" \nKonvertatsiya: {q.get('fee_percent','0')}% · Kargo: ${q['base_cargo']}/kg\nZaxirali tannarx: {shop.money(q['high'])} · taxminiy foyda: {shop.money(q['profit'])}\nAniq variant, zaxira va yetkazish xariddan oldin qo‘lda tekshiriladi."
    if w.get("quote",{}).get("fx_note"):
        details+="\n⚠️ "+w["quote"]["fx_note"]
    if w.get("ep_note"):
        details+="\n⚠️ "+w["ep_note"]+"\nHaqiqiy ichki yetkazish, qadoq va mavjudlik xariddan oldin tekshiriladi."
    channel="\n\nAvtopost yoqilgan: tasdiqlasangiz kanal navbatiga ham qo‘shiladi." if shop.setting("autopost")=="on" else "\n\nFaqat katalogga saqlanadi."
    rows=[(shop.button("✅ Saqlash",f"awconfirm:{w['nonce']}"),)]
    if w.get("quick"):
        rows.append((shop.button("✏️ Xarajatni o‘zgartirish",f"awcostedit:{w['nonce']}"),))
    if w.get("quote",{}).get("pdd_quick"):
        rows.append((shop.button("⚖️ Vaznni o‘zgartirish",f"awweight:{w['nonce']}"),))
    rows.append((shop.button("‹ Bekor qilish","manage:24"),))
    return shop.send(shop.admin,heading+"\n\n"+details+channel,reply_markup=shop.keys(*rows))


def wizard_callback(shop, action, nonce, extras, source):
    w=shop.add_wizard
    if not w or w["nonce"]!=nonce: return shop.send(shop.admin,"Bu shakl eskirgan. Mahsulotlar bo‘limidan qayta boshlang.")
    if action=="awcostedit" and w.get("quick") and w["stage"]=="confirm" and not extras:
        w["stage"]="cost_edit"; shop.panel_step=("wizard",nonce)
        extra={"Panda Market":" Aniqlashtirish: narx ichki-yetkazish gramm (masalan 150960 11100 700).",
               "EPROLO":" Aniqlashtirish: narx ichki-yetkazish gramm (masalan 9.78 1.78 580).",
               "Pinduoduo":" Aniqlashtirish: narx gramm (masalan 39.8 700)."}
        return shop.send(shop.admin,supplier_modes.prompt(w["provider"])+extra.get(w["provider"],""),reply_markup=shop.keys((shop.button("‹ Bekor qilish","manage:24"),)))
    if action=="awweight" and w["stage"] in ("sizes","confirm") and w.get("quote",{}).get("pdd_quick") and not extras:
        w.update(weight_return=w["stage"],stage="pdd_weight")
        return wizard_pdd_weight_prompt(shop)
    if action in ("awauto","awweightback") and w["stage"]=="pdd_weight" and not extras:
        if action=="awweightback":
            return wizard_pdd_weight_return(shop)
        try:
            return wizard_pdd_reweight(shop,"",automatic=True)
        except cj_import.CJError as err:
            return wizard_pdd_weight_prompt(shop,str(err))
    if action=="awcat" and w["stage"]=="category" and len(extras)==1 and 0<=int(extras[0])<len(WIZARD_CATEGORIES):
        w.update(category=WIZARD_CATEGORIES[int(extras[0])][1],stage="photo")
        shop.panel_step=("wizard",nonce)
        return wizard_photo_prompt(shop)
    if action=="awreset" and w["stage"]=="photo" and not extras:
        w["photos"]=[]
        return wizard_photo_prompt(shop,"Rasmlar tozalandi.")
    if action=="awphotos" and w["stage"]=="photo" and not extras and w.get("photos"):
        return wizard_review(shop)
    if action=="awskip" and w["stage"]=="photo" and not extras and not w.get("calculated") and not w.get("photos"):
        return wizard_review(shop)
    if action=="awconfirm" and w["stage"]=="confirm" and not extras:
        if w.get("ep_at") and not 0<=int(time.time())-w["ep_at"]<86400:
            return shop.send(shop.admin,"EPROLO ma’lumoti eskirdi. Yangilangan narxni tekshirib havolani qayta yuboring.",reply_markup=shop.keys((shop.button("‹ Bekor qilish","manage:24"),)))
        shop.add_wizard=None; shop.panel_step=None
        data="\n".join(w[k] for k in ("name","price","sizes","colors","category"))
        msg={"photo":[{"file_id":w["photo"]}]} if w.get("photo") else {}
        kwargs={"product_photos":(w["gallery"],w["colorphotos"])}
        if w.get("calculated"):
            kwargs["manual_supplier"]={"source":w["supplier"],"quote":w["quote"],"reference_photo":w.get("reference_photo","")}
        return shop.admin_command("/add",data,msg,source,**kwargs)

