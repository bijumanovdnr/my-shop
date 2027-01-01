"""BuyChina and free-entry manual catalog. No external supplier/AI requests."""
import json, re, hashlib
from decimal import Decimal, ROUND_CEILING
from urllib.parse import urlsplit
from supplier_modes import category

RESERVE = Decimal("12")

def positive(raw, label, zero=False):
    s=str(raw).strip().replace(" ", "").replace("’", "").replace("'", "")
    if not re.fullmatch(r"[0-9]{1,9}",s) or (not zero and int(s)==0):
        raise ValueError(label+" — musbat butun son yozing (so‘m yoki gramm).")
    return int(s)

def setting(db,key,default=""):
    r=db.execute("SELECT value FROM settings WHERE key=?",(key,)).fetchone()
    return r["value"] if r else default

def set_setting(db,key,value):
    with db: db.execute("INSERT INTO settings VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",(key,str(value)))

def variants(raw):
    v=[x.strip() for x in str(raw).split(",")]
    if not 1<=len(v)<=10 or any(not 1<=len(x)<=20 or "\n" in x for x in v) or len({x.casefold() for x in v})!=len(v):
        raise ValueError("Rang va razmerni vergul bilan yozing (1–10 ta).")
    return v

def mode(data):
    value=data.get("mode","buychina")
    if value not in ("buychina","free"): raise ValueError("Mahsulot manbasini tanlang.")
    return value

def is_free_meta(raw):
    try: return json.loads(raw).get("mode")=="free"
    except (ValueError,TypeError,AttributeError): return False

def source_url(raw,source="buychina"):
    raw=str(raw or "").strip()
    if source=="free" and raw in ("","-"): return ""
    try:
        p=urlsplit(raw)
        valid=(p.scheme=="https" and p.hostname and "." in p.hostname and not p.username and not p.password
               and p.port in (None,443) and 10<len(raw)<=450
               and not any(c.isspace() or c in "|<>\\" or ord(c)<32 for c in raw))
        if valid and (source=="free" or (p.hostname in ("buychina.uz","www.buychina.uz") and p.path not in ("","/"))):
            return raw
    except ValueError: pass
    raise ValueError("BuyChina mahsulot havolasini yozing." if source=="buychina" else "https:// bilan boshlangan havola yozing yoki o‘tkazib yuboring.")

def validate(data):
    title=str(data.get("title","")).strip()
    if not 1<=len(title)<=85 or "\n" in title: raise ValueError("Mahsulot nomini yozing (85 belgigacha).")
    cat=data.get("category","auto")
    if cat=="auto": cat=category(title)
    if cat not in ("ustki","pastki","oyoq","look","boshqa"): raise ValueError("Toifa noto‘g‘ri.")
    return title, variants(data.get("sizes","")), variants(data.get("colors","")),cat,source_url(data.get("link",""),mode(data))

def quote(db,data):
    # Total cost in UZS, or price + boxed grams + explicitly known domestic/fees.
    validate(data)
    parts=str(data.get("cost","")).split("+")
    if mode(data)=="free" and len(parts)!=1: raise ValueError("Erkin qo‘shishda mahsulot, kargo va barcha to‘lovlarni qo‘shib, jami so‘mda yozing.")
    if len(parts) not in (1,3): raise ValueError("Jami tannarxni yozing yoki narx + gramm + boshqa xarajatlar.")
    cost=positive(parts[0],"Narx")
    grams=shipping=cargo=0
    if len(parts)==3:
        grams=positive(parts[1],"Vazn")
        if grams>100000: raise ValueError("Vazn 100 kg dan oshmasin.")
        shipping=positive(parts[2],"Ichki yetkazish va komissiya",zero=True)
        rate=positive(setting(db,"simple:cargo_kg","0"),"Kargo tarifi sozlanmagan")
        cargo=int((Decimal(rate)*grams/1000).to_integral_value(rounding=ROUND_CEILING))
    normal=cost+shipping+cargo
    margin=positive(setting(db,"simple:margin",setting(db,"cj:margin","20")),"Ustama",zero=True)
    if margin>500: raise ValueError("Ustama 0–500% bo‘lishi kerak.")
    high=int((Decimal(normal)*(1+RESERVE/100)).to_integral_value(rounding=ROUND_CEILING))
    minimum=((high//1000)+1)*1000
    sale=max(minimum,int((Decimal(high)*(1+Decimal(margin)/100)/1000).to_integral_value(rounding=ROUND_CEILING))*1000)
    if sale>999999999: raise ValueError("Narx juda katta.")
    return dict(cost=str(cost),currency="UZS",shipping=str(shipping),grams=str(grams),normal=normal,high=high,sale=sale,minimum=minimum,profit=sale-high,markup=str(margin),reserve_percent=str(RESERVE),cargo=cargo,all_in=len(parts)==1,
                assumptions=("Kargo va barcha to‘lovlar kiritilgan deb hisoblanadi." if len(parts)==1 else f"Kargo: {cargo:,} so‘m. Kiritilgan vazn va xarajatlar asosida taxmin.").replace(","," "))

def existing(db,key,url):
    ident=setting(db,key)
    if ident.isdigit(): return int(ident)
    if not url: return None
    match=setting(db,"simple:link:"+hashlib.sha256(url.encode()).hexdigest())
    return int(match) if match.isdigit() else None

def save(db,data,photos,key):
    title,sizes,colors,cat,url=validate(data)
    q=quote(db,data)
    price=positive(data.get("sale") or q["sale"],"Sotuv narxi")
    if price<q["minimum"]: raise ValueError("Narx zaxirali tannarxdan yuqori bo‘lsin.")
    if not 1<=len(photos)<=10 or len(photos)<len(colors): raise ValueError("Har bir rang uchun kamida bitta mos rasm yuboring.")
    lk="simple:link:"+hashlib.sha256(url.encode()).hexdigest() if url else None
    with db:
        old=existing(db,key,url)
        if old: return old,False
        if lk and db.execute("INSERT INTO settings VALUES(?,?) ON CONFLICT(key) DO NOTHING",(lk,"pending")).rowcount!=1:
            old=existing(db,key,url)
            if old: return old,False
            raise ValueError("Mahsulot saqlanmoqda, qayta tekshiring.")
        if db.execute("INSERT INTO settings VALUES(?,?) ON CONFLICT(key) DO NOTHING",(key,"pending")).rowcount!=1:
            raise ValueError("Shakl avval yuborilgan.")
        pid=db.execute("INSERT INTO products(title,price,sizes,colors,photo,category,post) VALUES(?,?,?,?,?,?,'off') RETURNING id",
                       (title,price,json.dumps(sizes),json.dumps(colors),photos[0],cat)).fetchone()["id"]
        q["sale"]=price;q["profit"]=price-q["high"]
        label="BuyChina" if mode(data)=="buychina" else "Erkin"
        meta={"source":label+(" | "+url if url else ""),"mode":mode(data),"quote":q}
        for k,v in (("manual:supplier:",meta),("gallery:",photos[1:]),("colorphotos:",{str(i):i for i in range(len(colors))})):
            db.execute("INSERT INTO settings VALUES(?,?)",(k+str(pid),json.dumps(v,ensure_ascii=False)))
        db.execute("UPDATE settings SET value=? WHERE key IN (?,?)",(str(pid),lk,key))
    return pid,True

def menu(shop,section=0):
    shop.panel_step=None;shop.add_wizard=None
    b=shop.button; back=(b("‹ Boshqaruv","manage:0"),)
    if section==0:
        rows=[(b("＋ Mahsulot qo‘shish","manage:59"),),(b("🛍 Mahsulotlar","manage:24"),b("📦 Buyurtmalar","manage:25")),
              (b("📊 Hisobot","manage:16"),b("⚙️ Sozlamalar","manage:27")),(b("⭐ Otzivlar","manage:47"),)]
        if shop.public_url: rows.append(({"text":"🌐 Sayt admin paneli","web_app":{"url":shop.public_url.rstrip("/")+"/admin"}},))
        rows.append((b("‹ Mijoz menyusi","menu:0"),))
        return shop.send(shop.admin,"DON WEAR · Boshqaruv",reply_markup=shop.keys(*rows))
    if section==24:
        return shop.send(shop.admin,"Mahsulotlar",reply_markup=shop.keys((b("＋ Mahsulot qo‘shish","manage:59"),),(b("Mahsulotlarim","manage:30"),),(b("Kanalga chiqmaganlar","apostlist:0"),),(b("E’lon holati","manage:28"),),back))
    if section==25: return shop.send(shop.admin,"Buyurtmalar",reply_markup=shop.keys((b("Buyurtmalarni ko‘rish","manage:31"),),back))
    if section==27:
        return shop.send(shop.admin,"Sozlamalar\nUstama: "+shop.setting("simple:margin",shop.setting("cj:margin","20"))+"%\nKargo: "+(shop.setting("simple:cargo_kg") or "sozlanmagan")+" so‘m/kg\nAI va tashqi API: o‘chiq.",
           reply_markup=shop.keys((b("Ustama","manage:70"),b("Kargo tarifi","manage:71")),(b("Qisman to‘lov","manage:51"),),(b("Karta va cheklar","paycard:0"),),back))
    if section==28: return shop.send(shop.admin,"Kanal e’lonlari · faqat tasdiqlash bilan",reply_markup=shop.keys((b("Kanalga chiqmaganlar","apostlist:0"),),(b("E’lonlar holati","manage:3"),),back))
    return menu(shop)

def start(shop,nonce):
    shop.add_wizard={"nonce":nonce,"stage":"simple_source","photos":[],"data":{}}
    shop.panel_step=("simple",nonce)
    return ask(shop)

def prompt(shop,text,rows=()):
    return shop.send(shop.admin,text,reply_markup=shop.keys(*rows,(shop.button("Bekor qilish","manage:0"),)))

def ask(shop,note=""):
    w=shop.add_wizard
    n=w["nonce"]; stage=w["stage"]; data=w.get("data",{})
    shop.panel_step=("simple",n)
    rows=[]
    if stage=="simple_source":
        message="Mahsulotni qayerdan olamiz?"
        rows=[(shop.button("🛍 BuyChina",f"simplebuy:{n}"),),(shop.button("✍️ Erkin qo‘shish",f"simplefree:{n}"),)]
    elif stage=="simple_title": message="1/6 · Mahsulot nomi nima?\nMasalan: Klassik sviter"
    elif stage=="simple_cost":
        message="2/6 · Jami xarajat qancha?\nMahsulot + kargo + boshqa to‘lovlar, so‘mda.\nMasalan: 120000"
        if mode(data)=="buychina": rows=[(shop.button("Kargoni alohida hisoblash",f"simplecargo:{n}"),)]
    elif stage=="simple_itemprice": message="Kiyimning o‘z narxi qancha?\nSo‘mda yozing."
    elif stage=="simple_grams": message="Qadoqlangan vazni necha gramm?\nMasalan: 500"
    elif stage=="simple_fees": message="Xitoy ichidagi yetkazish va komissiya jami necha so‘m?\nFaqat bepul bo‘lsa 0 yozing."
    elif stage=="simple_sizes": message="3/6 · Qaysi razmerlar bor?\nMasalan: S,M,L,XL"
    elif stage=="simple_colors": message="4/6 · Qaysi ranglar bor?\nMasalan: Qora,Bej"
    elif stage=="simple_link":
        message="5/6 · Mahsulot havolasini yuboring."
        if mode(data)=="free":
            message+="\nHavola yo‘q bo‘lsa, o‘tkazib yuboring."
            rows=[(shop.button("O‘tkazib yuborish",f"simpleskip:{n}"),)]
    elif stage=="simple_photos": return photos_prompt(shop,note)
    elif stage=="simple_editcost": message="Kargo va boshqa to‘lovlar bilan yangi jami xarajatni so‘mda yozing."
    else: return
    return prompt(shop,(note+"\n\n" if note else "")+message,rows)

def photos_prompt(shop,note=""):
    w=shop.add_wizard; n=w["nonce"]
    w["stage"]="simple_photos"
    shop.panel_step=("simple",n)
    rows=[]
    if w["photos"]:
        rows.append((shop.button("✅ Ko‘rib chiqish",f"simplepreview:{n}"),))
        rows.append((shop.button("Rasmlarni qayta tanlash",f"simplereset:{n}"),))
    return prompt(shop,(note+"\n" if note else "")+f"6/6 · Mahsulot rasmlarini ranglar tartibida yuboring.\n{len(w['photos'])}/10 ta rasm. Har bir rangga bittadan rasm.",rows)

def input_message(shop,nonce,body,msg):
    w=shop.add_wizard
    if not w or w["nonce"]!=nonce: return
    stage=w["stage"]; data=w.setdefault("data",{}); body=body.strip()
    # Retain old drafts and optional fast five-line entry.
    if stage in ("simple_details","simple_source") and len(body.splitlines())==5:
        fresh=dict(zip(("title","cost","sizes","colors","link"),[x.strip() for x in body.splitlines()]))
        try: quote(shop.db,fresh)
        except ValueError as e:
            w.update(stage="simple_source")
            return ask(shop,str(e))
        w.update(data=fresh,stage="simple_photos"); stage="simple_photos"
    elif stage=="simple_details":
        w.update(stage="simple_source")
        return ask(shop)
    if stage=="simple_photos":
        files=msg.get("photo",[])
        if not files and msg.get("document",{}).get("mime_type","").startswith("image/"):
            # File uploads may not be usable as Telegram photo IDs; ask for photo format.
            return photos_prompt(shop,"Rasmni fayl emas, surat sifatida yuboring.")
        if files:
            photo=files[-1]["file_id"]
            if photo not in w["photos"] and len(w["photos"])<10: w["photos"].append(photo)
        return photos_prompt(shop)
    try:
        if stage=="simple_title":
            if not 1<=len(body)<=85 or "\n" in body: raise ValueError("Nomni bitta qatorda, 85 belgigacha yozing.")
            data["title"]=body; w["stage"]="simple_cost"
        elif stage=="simple_cost":
            data["cost"]=str(positive(body,"Jami xarajat")); w["stage"]="simple_sizes"
        elif stage=="simple_itemprice":
            w["itemprice"]=positive(body,"Narx"); w["stage"]="simple_grams"
        elif stage=="simple_grams":
            grams=positive(body,"Vazn")
            if grams>100000: raise ValueError("Vazn 100 kg dan oshmasin.")
            w["grams"]=grams;w["stage"]="simple_fees"
        elif stage=="simple_fees":
            fees=positive(body,"Qo‘shimcha xarajat",zero=True)
            data["cost"]=f"{w['itemprice']} + {w['grams']} + {fees}";w["stage"]="simple_sizes"
        elif stage=="simple_sizes":
            data["sizes"]=",".join(variants(body));w["stage"]="simple_colors"
        elif stage=="simple_colors":
            data["colors"]=",".join(variants(body));w["stage"]="simple_link"
        elif stage=="simple_link":
            data["link"]=source_url(body,mode(data))
            try: quote(shop.db,data)
            except ValueError:
                w["stage"]="simple_cost"
                raise
            w["stage"]="simple_photos"
        elif stage=="simple_editcost":
            new=dict(data,cost=str(positive(body,"Jami xarajat")));quote(shop.db,new)
            w["data"]=new
            return review(shop,nonce)
    except ValueError as e: return ask(shop,str(e))
    return ask(shop)

def review(shop,nonce):
    w=shop.add_wizard
    if not w or w["nonce"]!=nonce or w["stage"] not in ("simple_photos","simple_editcost","simple_confirm"): return
    data=w["data"]
    if len(w["photos"])<len(variants(data["colors"])): return photos_prompt(shop,"Har bir rang uchun rasm kerak.")
    try: q=quote(shop.db,data)
    except ValueError as e: return prompt(shop,str(e))
    w.update(stage="simple_confirm",quote=q)
    shop.panel_step=None
    label="BuyChina" if mode(data)=="buychina" else "Erkin"
    text=f"{data['title']} · {label}\nRang: {data['colors']}\nRazmer: {data['sizes']}\nTannarx: {shop.money(q['normal'])}\nZaxira bilan: {shop.money(q['high'])}\nSotuv: {shop.money(q['sale'])}\nTaxminiy foyda: {shop.money(q['profit'])}\n{q['assumptions']}\nXariddan oldin haqiqiy narxni tekshiring."
    rows=((shop.button("✅ Tasdiqlash va e’lon qilish",f"simpleconfirm:{nonce}"),),(shop.button("Tannarxni o‘zgartirish",f"simpleedit:{nonce}"),))
    return shop.api.call("sendPhoto",chat_id=shop.admin,photo=w["photos"][0],caption=text,reply_markup=shop.keys(*rows,(shop.button("Bekor qilish","manage:0"),)))

def callback(shop,action,nonce):
    w=shop.add_wizard
    if not w or w["nonce"]!=nonce: return prompt(shop,"Bu shakl eskirgan. Mahsulotlar ro‘yxatini tekshiring.")
    if action in ("simplebuy","simplefree") and w["stage"]=="simple_source":
        w.update(stage="simple_title",data={"mode":"buychina" if action=="simplebuy" else "free"})
        return ask(shop)
    if action=="simplecargo" and w["stage"]=="simple_cost" and mode(w["data"])=="buychina":
        try: positive(setting(shop.db,"simple:cargo_kg","0"),"BuyChina kargo tarifi sozlanmagan")
        except ValueError: return ask(shop,"Kargo tarifini sozlamalarda belgilang yoki jami xarajatni yozing.")
        w["stage"]="simple_itemprice"
        return ask(shop)
    if action=="simpleskip" and w["stage"]=="simple_link" and mode(w["data"])=="free":
        w["data"]["link"]=""
        try: quote(shop.db,w["data"])
        except ValueError as e:
            w["stage"]="simple_cost"
            return ask(shop,str(e))
        w["stage"]="simple_photos"
        return ask(shop)
    if action=="simplereset" and w["stage"]=="simple_photos":
        w["photos"]=[]
        return ask(shop)
    if action=="simplepreview": return review(shop,nonce)
    if w["stage"]!="simple_confirm": return
    if action=="simpleedit":
        w["stage"]="simple_editcost";shop.panel_step=("simple",nonce)
        return ask(shop)
    if action=="simpleconfirm":
        try:
            q=quote(shop.db,w["data"])
            if q!=w["quote"]: return review(shop,nonce)
            pid,created=save(shop.db,w["data"],w["photos"],"simple:telegram:"+str(nonce))
        except ValueError as e: return prompt(shop,str(e))
        shop.add_wizard=None;shop.panel_step=None
        result=shop.publish_now(pid) if created else "Mahsulot avval saqlangan, takrorlanmadi."
        return shop.send(shop.admin,f"✅ Katalog va saytga saqlandi: #{pid}\n{result}",reply_markup=shop.post_product_keys(pid))
