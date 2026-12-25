"""Bounded read-only monitoring of published CJ variants; no automatic price or listing edits."""
import json
import datetime
import cj_import as cj

MAX_WATCH = 4
LABELS = {
    "found":"CJ javobida variant mavjud", "removed":"CJ sotuvdan olib tashlagan",
    "not_found":"CJ hisobida topilmadi yoki ochiq emas", "not_listed":"CJ sotuvga tasdiqlamagan",
    "variant_missing":"Xitoy uchun aniq variant qaytmadi", "out_of_stock":"Xitoy zaxirasi 0",
    "incomplete":"CJ narx/variant ma’lumoti to‘liq emas",
}


def obj(store,key):
    try:
        v=json.loads(store.setting(key,"{}"))
        return v if isinstance(v,dict) else {}
    except (TypeError,ValueError):
        return {}


def active(store):
    rows=store.db.execute("SELECT p.id,p.title,s.value,w.value AS watch,b.value AS bundle FROM products p JOIN settings s ON s.key='cj:product:' || CAST(p.id AS TEXT) LEFT JOIN settings w ON w.key='cj:watch:' || CAST(p.id AS TEXT) LEFT JOIN settings b ON b.key='cj:bundle-member:' || CAST(p.id AS TEXT) WHERE p.active=1 ORDER BY p.id").fetchall()
    grouped={}
    for row in rows:
        try: m=json.loads(row["value"])
        except (TypeError,ValueError): continue
        if not isinstance(m,dict): continue
        pid,vid=m.get("pid"),m.get("vid")
        old=m.get("supplier",{})
        if not isinstance(pid,str) or not isinstance(vid,str) or not cj.PID.fullmatch(pid) or not cj.PID.fullmatch(vid) or not isinstance(old,dict):
            continue
        try: watch=json.loads(row["watch"] or "{}")
        except (TypeError,ValueError): watch={}
        grouped.setdefault(pid,[]).append({"id":row["id"],"title":row["title"],"vid":vid,"old":old,"watch":watch if isinstance(watch,dict) else {},"bundle":row["bundle"] or ""})
    return grouped


def decimal(value):
    try:
        n=cj.number(value)
        return format(n.normalize(),"f") if n else ""
    except cj.CJError:
        return ""


def baseline(entry):
    old=entry["old"]
    return {"status":"found","usd":decimal(old.get("usd")),"grams":decimal(old.get("grams")),"option":cj.text(old.get("option"),100)}


def observe(raw,entry,previous):
    # A successful product/query with countryCode=CN can omit variants not in that country.
    # Missing is not necessarily a permanent deletion, and absent stock is never assumed zero.
    out=dict(previous)
    status=raw.get("availability")
    if status in ("removed","not_found","not_listed"):
        out["status"]=status
        return out
    variants=raw["variants"]
    v=variants.get(entry["vid"])
    if v is None:
        out["status"]="variant_missing"
        return out
    out["status"]="out_of_stock" if v.get("cn_zero") is True else "found"
    price,grams,option=v.get("usd"),v.get("grams"),v.get("option")
    if not price or not grams or not option:
        if out["status"]=="found": out["status"]="incomplete"
    if price: out["usd"]=price
    if grams: out["grams"]=grams
    if option: out["option"]=option
    return out


def describe_change(entry,prev,new,bundle):
    lines=[]
    if new["status"]!=prev["status"]:
        lines.append("Holat: "+LABELS.get(prev["status"],prev["status"])+" → "+LABELS[new["status"]])
    if new.get("usd") and prev.get("usd") and new["usd"]!=prev["usd"]:
        lines.append("CJ narxi: "+prev["usd"]+" USD → "+new["usd"]+" USD")
    if new.get("grams") and prev.get("grams") and new["grams"]!=prev["grams"]:
        lines.append("Vazn: "+prev["grams"]+" g → "+new["grams"]+" g")
    if new.get("option") and prev.get("option") and new["option"]!=prev["option"]:
        lines.append("Variant: "+prev["option"]+" → "+new["option"])
    if not lines: return ""
    suffix="\nKomplekt #"+bundle+" ham ta’sirlanishi mumkin." if bundle else ""
    return "⚠️ CJ nazorati · #"+str(entry["id"])+"\n"+entry["title"][:100]+"\n"+"\n".join(lines)+suffix+"\nSaytdagi narx/e’lon o‘zgartirilmadi. Xariddan oldin CJ’da tekshiring."


def run(store,client,now,limit=MAX_WATCH):
    """Use at most four of the existing detail slots, oldest PID first."""
    grouped=active(store)
    def priority(pid):
        return (min(e["watch"].get("checked",0) for e in grouped[pid]),pid)
    attempted=set()
    for pid in sorted(grouped,key=priority)[:min(limit,MAX_WATCH)]:
        attempted.add(pid)
        try:
            raw=client.inspect(pid)
        except cj.CJUnavailable as err:
            raw={"availability":err.reason,"variants":{}}
        except cj.CJError:
            store.set_setting("cj:watch:last_error",now)
            raise
        # Unknown API/network failures propagate: no false delisting and no extra requests.
        for entry in grouped[pid]:
            key=f"cj:watch:{entry['id']}"
            saved=entry["watch"]
            previous=saved.get("current") or baseline(entry)
            current=observe(raw,entry,previous)
            bundle=entry["bundle"]
            msg=describe_change(entry,previous,current,bundle)
            result={"checked":now,"current":current,"pending":msg or saved.get("pending","")}
            store.set_setting(key,json.dumps(result,ensure_ascii=False))
    if attempted: store.set_setting("cj:watch:last_error",0)
    return attempted


def notify_pending(store,api,admin):
    """Send private alerts from persistent state even when discovery subsequently fails."""
    if not api or not admin: return
    sent=0
    for entries in active(store).values():
        for entry in entries:
            key=f"cj:watch:{entry['id']}"
            d=entry["watch"]
            if not d.get("pending"): continue
            api.call("sendMessage",chat_id=admin,text=d["pending"],reply_markup={"inline_keyboard":[[{"text":"🛍 Mahsulotni tekshirish","callback_data":f"aprod:{entry['id']}"}],[{"text":"🔔 CJ nazorati","callback_data":"manage:45"}]]})
            d["pending"]=""
            store.set_setting(key,json.dumps(d,ensure_ascii=False))
            sent+=1
            if sent>=8: return


def stamp(ts):
    if not ts: return "Hali tekshirilmagan"
    return datetime.datetime.fromtimestamp(ts,datetime.timezone(datetime.timedelta(hours=5))).strftime("%d.%m %H:%M")


def card_status(store,ident):
    m=obj(store,f"cj:product:{ident}")
    if not m: return ""
    d=obj(store,f"cj:watch:{ident}")
    if not d.get("checked"): return "\n\n🔔 CJ nazorati: hali tekshirilmagan."
    cur=d["current"]
    detail=LABELS.get(cur.get("status"),"Noma’lum")
    initial=decimal(m.get("supplier",{}).get("usd"))
    change=("\nE’lon paytidagi CJ narxi: "+initial+" USD") if initial and initial!=cur.get("usd") else ""
    # Price can be last known if current status is unavailable.
    return f"\n\n🔔 CJ nazorati: {detail}\nSo‘nggi tekshiruv: {stamp(d['checked'])} (Toshkent)\nOxirgi ma’lum CJ narxi: {cur.get('usd') or '—'} USD · {cur.get('grams') or '—'} g{change}"


def summary(shop):
    grouped=active(shop)
    rows=[e for group in grouped.values() for e in group]
    states=[e["watch"] for e in rows]
    checked=sum(bool(d.get("checked")) for d in states)
    warning=sum(d.get("current",{}).get("status","found")!="found" for d in states)
    different=sum(bool(d.get("current",{}).get("usd")) and bool(decimal(e["old"].get("usd"))) and d["current"]["usd"]!=decimal(e["old"].get("usd")) for e,d in zip(rows,states))
    latest=max((d.get("checked",0) for d in states),default=0)
    status="Yoqilgan" if shop.setting("cj:enabled","on")=="on" else "Import o‘chirilgan"
    fault=int(shop.setting("cj:watch:last_error","0"))
    failure=("\nOxirgi urinishda CJ javobi noaniq: "+stamp(fault)) if fault else ""
    return shop.send(shop.admin,f"🔔 CJ nazorati\n\n{status}\nFaol CJ mahsulotlari: {len(grouped)} · variantlar: {len(rows)}\nTekshirilgan variantlar: {checked}\nMavjudlik/ma’lumot ogohlantirishi: {warning}\nE’lon paytidan CJ narxi farqli: {different}\nOxirgi tekshiruv: {stamp(latest)} (Toshkent){failure}\n\nHar qidiruvda 4 tagacha CJ mahsuloti navbat bilan tekshiriladi. Jami so‘rov chegarasi o‘zgarmaydi. Narx yoki mavjudlik o‘zgarsa, sizga xabar keladi. Sotuv narxi va e’lonlar avtomatik o‘zgarmaydi.",
                     reply_markup=shop.keys((shop.button("🛍 Mahsulotlarim","manage:30"),),(shop.button("‹ AI va import","manage:26"),)))
