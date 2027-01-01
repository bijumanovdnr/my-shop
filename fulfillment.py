"""Owner-only manual supplier fulfilment. No external purchase or payment calls."""
import json
import re
import time
import cj_import as cj
import payments
import loyalty
import cj_safety as safety

CJ_HOME = "https://cjdropshipping.com/"
OPEN = ("yangi", "qabul", "yolda", "tayyor")
REFERENCE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,59}(?:\s*,\s*[A-Za-z0-9][A-Za-z0-9_-]{0,59}){0,7}")


def obj(shop, key):
    try:
        value=json.loads(shop.setting(key, "null"))
        return value if isinstance(value, dict) else {}
    except (ValueError, TypeError):
        return {}


def supplier_item(shop, local_id,size=None,color=None):
    m=obj(shop, f"cj:product:{local_id}")
    pid,vid=m.get("pid"),m.get("vid")
    v=m.get("supplier")
    if m.get("choices"):
        v=next((x["variant"] for x in m["choices"] if (x["size"],x["color"])==(size,color)),None)
        if not v: return None
        vid=v["vid"]
    if not isinstance(pid,str) or not isinstance(vid,str) or not cj.PID.fullmatch(pid) or not cj.PID.fullmatch(vid):
        return None
    if not isinstance(v,dict) or v.get("vid")!=vid or not v.get("option"):
        return None
    draft=obj(shop, "cj:draft:"+pid)
    return {"pid":pid,"vid":vid,"option":cj.text(v["option"],100),
            "name":cj.text(m.get("name") or draft.get("title"),160),
            "sku":cj.text(m.get("sku") or draft.get("sku"),100),
            "usd":cj.text(v.get("usd"),30),"variant_sku":cj.text(v.get("sku"),100)}


def valid_pair(shop,product_id,size,color):
    raw=shop.setting("variantpairs:"+str(product_id))
    if not raw: return True
    try: return [size,color] in json.loads(raw)
    except (ValueError,TypeError): return False


def source(shop, product_id, size, color):
    """Resolve saved exact published variant(s), including all three bundle components."""
    p=shop.db.execute("SELECT sizes,colors FROM products WHERE id=?",(product_id,)).fetchone()
    if not p or size not in json.loads(p["sizes"]) or color not in json.loads(p["colors"]):
        return []
    if not valid_pair(shop,product_id,size,color): return []
    bundle=obj(shop, f"cj:bundle:{product_id}")
    if bundle:
        ids=bundle.get("component_ids",[])
        if not isinstance(ids,list) or len(ids) not in (3,4) or any(type(n) is not int or n<1 for n in ids):
            return []
        items=[supplier_item(shop,n) for n in ids]
        return items if all(items) else []
    m=supplier_item(shop,product_id,size,color)
    return [m] if m else []


def snapshot(shop, oid, product_id, size, color):
    # Within the existing order transaction; no API usage, no schema change.
    details=source(shop,product_id,size,color)
    manual=obj(shop,f"manual:supplier:{product_id}")
    needs=bool(details or manual or shop.setting(f"cj:product:{product_id}") or shop.setting(f"cj:bundle:{product_id}"))
    shop.db.execute("INSERT INTO settings VALUES(?,?) ON CONFLICT(key) DO NOTHING",
                    (f"fulfill:source:{oid}",json.dumps({"items":details,"manual":manual,"needs_quote":needs},ensure_ascii=False)))


def order_source(shop,row):
    old=obj(shop, f"fulfill:source:{row['id']}")
    if "items" in old:
        return old["items"] if isinstance(old["items"],list) else []
    return source(shop,row["product"],row["size"],row["color"])


def manual_source(shop,row):
    saved=obj(shop,f"fulfill:source:{row['id']}")
    if "manual" in saved:
        return saved["manual"] if isinstance(saved["manual"],dict) else {}
    return obj(shop,f"manual:supplier:{row['product']}")

def has_manual_source(shop,row):
    return bool(manual_source(shop,row))

def requires_quote(shop,row):
    saved=obj(shop,f"fulfill:source:{row['id']}")
    if saved.get("needs_quote") is True: return True
    return bool(order_source(shop,row) or shop.setting(f"cj:product:{row['product']}") or shop.setting(f"cj:bundle:{row['product']}") or has_manual_source(shop,row))

def quote_ok(shop,row,now=None):
    if not requires_quote(shop,row): return True
    now=int(time.time()) if now is None else now
    q=obj(shop,f"fulfill:quote:{row['id']}")
    cost=q.get("cost")
    total=row["price"]*row["quantity"]
    return (type(cost) is int and cost>0 and q.get("total")==total
            and type(q.get("at")) is int and 0<=now-q["at"]<=safety.QUOTE_TTL
            and total>cost)

def quote_prompt(shop,row):
    if row["status"] not in ("yangi","qabul") or not requires_quote(shop,row):
        return shop.send(shop.admin,"Bu buyurtmada yangi xarajat tekshiruvi mavjud emas.")
    shop.panel_step=("cjcost",row["id"])
    return shop.send(shop.admin,"Platformadagi yakuniy narx, aniq rang/o‘lcham/zaxira, Xitoy ichki yetkazish, qadoqlangan vazn va kargo, kurs, konvertatsiya, bojxona va mijozgacha yetkazish: BARCHA donalar uchun ehtiyotkor jami xarajatni so‘mda kiriting. 30 daqiqa amal qiladi. Hozircha pul to‘lamang.")

def save_quote(shop,oid,body,statuses,next_states):
    row=shop.db.execute("SELECT * FROM orders WHERE id=?",(oid,)).fetchone()
    if not row or row["status"] not in ("yangi","qabul") or not requires_quote(shop,row):
        return shop.send(shop.admin,"Buyurtma tekshiruvi mavjud emas.")
    if not re.fullmatch(r"[1-9][0-9]{0,11}",body):
        shop.panel_step=("cjcost",oid)
        return shop.send(shop.admin,"Jami ehtiyotkor xarajatni so‘mda musbat raqam bilan kiriting.")
    cost=int(body); total=row["price"]*row["quantity"]
    shop.set_setting(f"fulfill:quote:{oid}",json.dumps({"cost":cost,"total":total,"at":int(time.time())}))
    if not quote_ok(shop,row):
        shop.send(shop.admin,"⛔ Zarar yoki foyda juda kam. Qabul qilmang, pul so‘ramang. Mijoz bilan yangi narxga kelishing yoki buyurtmani bekor qiling.")
    return card(shop,row,statuses,next_states)

def product_url(item):
    # CJ public product pages include the actual product ID, numeric or UUID.
    pid=item.get("pid","")
    if not isinstance(pid,str) or not cj.PID.fullmatch(pid):
        return None
    slug=re.sub(r"[^a-z0-9]+","-",item.get("name","").lower().replace("\x27","").replace("’","")).strip("-")[:130].rstrip("-") or "product"
    return CJ_HOME+"product/"+slug+"-p-"+pid+".html"


def notice_keys(shop,uid,ids):
    return shop.keys(*((shop.button(f"📦 Buyurtma #{oid}ni ochish",f"aorder:{oid}"),) for oid in ids),
                     (shop.button("💬 Javob berish",f"areply:{uid}"),{"text":"👤 Mijoz profili","url":f"tg://user?id={uid}"}))


def state(shop,oid):
    return obj(shop,f"fulfill:state:{oid}")


def save_state(shop,oid,value):
    shop.set_setting(f"fulfill:state:{oid}",json.dumps(value,ensure_ascii=False))


def store_delivery(shop,row,info):
    shop.set_setting(f"fulfill:delivery:{row['id']}",info[:600])


def card(shop,row,statuses,next_states):
    oid=row["id"]
    data=state(shop,oid)
    items=order_source(shop,row)
    total=row["price"]*row["quantity"]
    lines=[f"📦 Buyurtma #{oid}",row["title"],f"{row['size']} / {row['color']} × {row['quantity']}",
           f"Jami: {shop.money(total)} · {statuses[row['status']]}",
           f"💳 To‘lov: {payments.LABELS[row['payment']]}",
           f"\n👤 Mijoz Telegram ID: {row['uid']}", "Yetkazish ma’lumoti: "+(shop.setting(f"fulfill:delivery:{oid}") or "Mijozdan kutilmoqda.")]
    cost=row["actual_cost"]
    if cost is not None:
        lines.extend([f"\nJami haqiqiy xarajat: {shop.money(cost)}",f"Sotuv − kiritilgan xarajat: {shop.money(total-cost)}"])
    else:
        lines.append("\nJami xarajat: hali kiritilmagan.")
    rows=[(shop.button("💬 Javob berish",f"areply:{row['uid']}"),{"text":"👤 Mijoz profili","url":f"tg://user?id={row['uid']}"})]
    p=loyalty.plan(shop,oid)
    if p: lines.append("\n"+loyalty.plan_text(shop,row))
    elif row["status"] in ("yangi","qabul") and row["payment"]=="pending":
        rows.append((shop.button("💳 Oldindan/qoldiq reja",f"finplan:{oid}"),))
    rows.extend(payments.options(shop,row))
    if items:
        lines.append("\n🇨🇳 CJ mahsulotlari · saqlangan aniq variantlar")
        if row["status"] in ("yangi","qabul"):
            q=obj(shop,f"fulfill:quote:{oid}")
            lines.append("🛡 Xarid oldi tekshiruvi: "+("✅ o‘tgan (30 daqiqa)" if quote_ok(shop,row) else "⛔ tekshirilmagan, eskirgan yoki foyda yetarli emas"))
            if q.get("cost"): lines.append("Zaxirali xarajat: "+shop.money(q["cost"])+" · qoldiq: "+shop.money(total-q["cost"]))
            rows.append((shop.button("🛡 Xarid oldi jami xarajat",f"acjcost:{oid}"),))
        for i,item in enumerate(items,1):
            lines.extend([f"{i}. {item.get('name') or 'CJ mahsuloti'} · ×{row['quantity']}",
                          f"Variant: {item['option']} · saqlangan narx: {item.get('usd') or '—'} USD",
                          f"PID: {item['pid']} · VID: {item['vid']}"])
            if item.get("sku"): lines.append("SKU: "+item["sku"])
            if item.get("variant_sku"): lines.append("Variant SKU: "+item["variant_sku"])
            url=product_url(item)
            if url: rows.append(({"text":f"🔗 CJ mahsulotini ochish{(' '+str(i)) if len(items)>1 else ''}","url":url},))
        rows.append(({"text":"CJ bosh sahifasi (SKU bo‘yicha qidirish)","url":CJ_HOME},))
        lines.append("\nCJ buyurtma raqami: "+(data.get("order_ref") or "Kiritilmagan"))
        lines.append("CJ tracking: "+(data.get("tracking") or "Kiritilmagan"))
        if row["status"] in OPEN:
            warehouse=shop.setting("cj:warehouse:address")
            verified=shop.setting("cj:warehouse")=="ok"
            lines.append("Xitoy ombori: "+(warehouse or "Manzil kiritilmagan.")+("\nCJ yetkazishi tasdiqlanmagan — avval checkoutda tekshiring." if not verified else ""))
            from cj_import import cargo_label, cargo_notice
            if shop.setting("cj:cargo:provider"):
                lines.append(cargo_label(shop)+"\n"+cargo_notice(shop)+"\nCJ jo‘natilgach trackingni DTD botiga ham kiriting.")
            lines.append("Joriy narx, aniq variant, mavjudlik, ombor va mijoz to‘lovini xariddan oldin tekshiring. Bot xarid qilmaydi.")
            if row["status"]!="yangi":
                rows.append((shop.button("✏️ CJ buyurtma raqamini tahrirlash" if data.get("order_ref") else "📦 CJ’dan buyurtma berdim",f"acjref:{oid}"),))
                if data.get("order_ref"):
                    rows.append((shop.button("🚚 CJ tracking kiritish",f"acjtrack:{oid}"),))
    elif has_manual_source(shop,row):
        m=manual_source(shop,row)
        q=m.get("quote",{})
        lines.append("\nManba: "+m.get("source",""))
        from supplier_modes import link
        url=link(m.get("source",""))
        if url: rows.append(({"text":"🔗 Asl mahsulotni ochish","url":url},))
        lines.append("Saqlangan jami tannarx: "+shop.money(q["normal"]) if q.get("all_in") and type(q.get("normal")) is int else f"Saqlangan tannarx: {q.get('cost','—')} {q.get('currency','')} · {q.get('grams','—')} g")
        lines.append("Joriy narx, variant, zaxira va omborni platformada tekshiring.")
        if row["status"] in ("yangi","qabul"):
            lines.append("🛡 Xarid oldi tekshiruvi: "+("✅ o‘tgan" if quote_ok(shop,row) else "⛔ tekshirilmagan"))
            rows.append((shop.button("🛡 Xarid oldi jami xarajat",f"acjcost:{oid}"),))
        lines.append("Buyurtma raqami: "+(data.get("order_ref") or "Kiritilmagan"))
        lines.append("Trek raqami: "+(data.get("tracking") or "Kiritilmagan"))
        if row["status"] in OPEN and row["status"]!="yangi":
            rows.append((shop.button("📦 Platforma buyurtma raqami",f"acjref:{oid}"),))
            if data.get("order_ref"): rows.append((shop.button("🚚 Trek raqam kiritish",f"acjtrack:{oid}"),))
    else:
        lines.append("\n"+("Mahsulot" if getattr(shop,"simple",False) else "CJ")+" manbasi bog‘lanmagan yoki to‘liq emas. Mahsulotni qo‘lda tekshiring; taxminiy bog‘lanish berilmaydi.")
    lines.append("\nHolatni faqat haqiqiy jarayonga mos yangilang. Mijozdan to‘lov avtomatik olinmaydi.")
    actions={"qabul":"✅ Buyurtmani qabul qilish","yolda":"🚚 Yo‘lga chiqdi","tayyor":"📍 Yetkazishga tayyor","yetkazildi":"✅ Yetkazildi","bekor":"❌ Bekor qilish"}
    status_codes=("qabul","yolda","tayyor","yetkazildi","bekor")
    rows.extend((shop.button(actions[s],f"astatus:{oid}:{i}"),) for i,s in enumerate(status_codes) if s in next_states[row["status"]])
    rows.extend([(shop.button("💰 Jami xarajat kiritish",f"acost:{oid}"),),(shop.button("‹ Buyurtmalar","aorders:0"),)])
    return shop.send(shop.admin,"\n".join(lines),reply_markup=shop.keys(*rows),disable_web_page_preview=True)


def prompt(shop, row, action):
    if row["status"] not in OPEN or row["status"]=="yangi" or not (order_source(shop,row) or has_manual_source(shop,row)):
        return shop.send(shop.admin,"Avval buyurtmani qabul qiling va platforma manbasini tekshiring.")
    oid=row["id"]
    if action=="acjref" and (row["payment"] not in ("paid","partial") or not shop.setting(f"fulfill:delivery:{oid}") or (not state(shop,oid).get("order_ref") and not quote_ok(shop,row))):
        return shop.send(shop.admin,"Avval xarid oldi xarajatini tekshiring, mijoz to‘lovini tasdiqlang va yetkazish ma’lumotini oling.",reply_markup=shop.keys((shop.button("‹ Buyurtma",f"aorder:{oid}"),)))
    if action=="acjtrack" and not state(shop,oid).get("order_ref"):
        return shop.send(shop.admin,"Avval platformadagi buyurtma raqamini kiriting.")
    mode="cjref" if action=="acjref" else "cjtrack"
    shop.panel_step=(mode,oid)
    label="Platformada haqiqatda buyurtma berganingizdan keyin uning raqamini" if mode=="cjref" else "Platformadan berilgan kuzatuv raqamini"
    return shop.send(shop.admin,label+" yozing. Bir nechta bo‘lsa, vergul bilan ajrating. Hech qanday xarid yoki to‘lov bajarilmaydi.",
                     reply_markup=shop.keys((shop.button("‹ Bekor qilish",f"aorder:{oid}"),)))


def input_reference(shop,oid,mode,body,statuses,next_states):
    row=shop.db.execute("SELECT * FROM orders WHERE id=?",(oid,)).fetchone()
    if not row or row["status"] not in OPEN or row["status"]=="yangi" or not (order_source(shop,row) or has_manual_source(shop,row)):
        return shop.send(shop.admin,"Bu buyurtmani hozir tahrirlab bo‘lmaydi.")
    data=state(shop,oid)
    if mode=="cjref" and (row["payment"] not in ("paid","partial") or not shop.setting(f"fulfill:delivery:{oid}") or (not data.get("order_ref") and not quote_ok(shop,row))):
        return shop.send(shop.admin,"Avval xarid oldi xarajatini tekshiring, mijoz to‘lovini tasdiqlang va yetkazish ma’lumotini oling.")
    if mode=="cjtrack" and not data.get("order_ref"):
        return shop.send(shop.admin,"Avval platformadagi buyurtma raqamini kiriting.")
    if len(body)>240 or not REFERENCE.fullmatch(body):
        shop.panel_step=(mode,oid)
        return shop.send(shop.admin,"Raqam va lotin harflaridan foydalaning. Bir nechta raqamni vergul bilan ajrating.",reply_markup=shop.keys((shop.button("‹ Bekor qilish",f"aorder:{oid}"),)))
    value=", ".join(s.strip() for s in body.split(","))
    data["order_ref" if mode=="cjref" else "tracking"]=value
    save_state(shop,oid,data)
    return card(shop,row,statuses,next_states)


def remind(shop, now=None):
    """At most one private grouped reminder per 24h, only if new orders are waiting."""
    now=int(time.time()) if now is None else now
    last=int(shop.setting("fulfill:reminder:last","0"))
    if last and last>now-86400:
        return
    row=shop.db.execute("SELECT id FROM orders WHERE status='yangi' AND created>0 AND created<=? ORDER BY created LIMIT 1",(now-7200,)).fetchone()
    if not row: return
    shop.set_setting("fulfill:reminder:last",now)
    shop.best_effort(shop.admin,"🔔 Ko‘rib chiqilmagan buyurtmalar bor. Boshqaruvdan tekshiring. Alloh ishlaringizga baraka bersin!",
                     reply_markup=shop.keys((shop.button("📦 Buyurtmalar","aorders:0"),)))

