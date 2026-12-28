"""Read-only per-variant domestic CJ quote; no purchases and no AI calls."""
import hashlib
import json
import time
from decimal import Decimal
import cj_import as cj

TTL = 1800
STAGED_TTL = 7 * 86400  # historical draft pricing only, never final checkout

def tariff(shop):
    old = json.loads(shop.setting("cj:tariff", "{}"))
    cargo = shop.setting("cj:cargo:rate") or old.get("cargo")
    margin = shop.setting("cj:margin") or old.get("margin")
    address = shop.setting("cj:warehouse:address")
    if shop.setting("cj:warehouse") != "ok" or not address:
        raise cj.CJError("Avval Xitoy ombori tasdiqlanishi kerak. Admin → AI va import → Ombor sozlamasi.")
    if not cargo or margin is None or margin == "" or not cj.number(cargo) or cj.number(margin)>500:
        raise cj.CJError("Avval kargo $/kg va ustamani belgilang. Admin → AI va import.")
    return {"cargo":str(cj.number(cargo)), "margin":str(cj.number(margin)),
            "warehouse":hashlib.sha256(address.encode()).hexdigest(), "mode":"auto"}

def config_for(config, freight):
    return {**config, "domestic":str(cj.number(freight["usd"]))}

def parse(rows):
    if not isinstance(rows,list):
        raise cj.CJError("CJ ichki yetkazish javobi noaniq. E’lon berilmadi.")
    options=[]
    for row in rows:
        if not isinstance(row,dict): continue
        name=cj.text(row.get("logisticName"),80)
        if not name or row.get("logisticPrice") is None: continue
        if row.get("available") is False or row.get("isAvailable") is False: continue
        try:
            base=cj.number(row["logisticPrice"])
            fees=sum((cj.number(row[k]) for k in ("taxesFee","clearanceOperationFee") if row.get(k) is not None),Decimal(0))
            total=max(base+fees,cj.number(row["totalPostageFee"])) if row.get("totalPostageFee") is not None else base+fees
        except cj.CJError: continue
        options.append((total,name,cj.text(row.get("logisticAging"),40)))
    if not options:
        raise cj.CJError("CJ Xitoy ichida yetkazish narxini qaytarmadi. E’lon berilmadi; keyin qayta urinib ko‘ring.")
    cost,name,days=min(options)
    return {"usd":format(cost.normalize(),"f") if cost else "0","method":name,"days":days}

def cached(shop,variant,config,now=None,max_age=TTL):
    """Read only an unexpired quote for this exact SKU and warehouse."""
    now=int(time.time()) if now is None else now
    vid=variant["vid"]
    if not cj.PID.fullmatch(vid):
        raise cj.CJError("CJ variant ID noto‘g‘ri.")
    identity=[config["warehouse"],vid,str(cj.number(variant["usd"])),str(cj.number(variant["grams"])),variant.get("sku","")]
    key="cj:freight:"+vid
    try: cached=json.loads(shop.setting(key,"{}"))
    except (ValueError,TypeError): cached={}
    if isinstance(cached,dict) and cached.get("identity")==identity and type(cached.get("at")) is int and 0<=now-cached["at"]<max_age:
        freight=cached.get("quote",{})
        if isinstance(freight,dict) and freight.get("method") and freight.get("usd") is not None:
            cj.number(freight["usd"])
            return freight
    return None

def get(shop,client,variant,config,now=None):
    """Fetch only when the exact cached quote is absent or expired."""
    now=int(time.time()) if now is None else now
    hit=cached(shop,variant,config,now)
    if hit is not None: return hit
    vid=variant["vid"]
    identity=[config["warehouse"],vid,str(cj.number(variant["usd"])),str(cj.number(variant["grams"])),variant.get("sku","")]
    key="cj:freight:"+vid
    freight=client.domestic_freight(vid)
    # Validate even if the caller supplies a different implementation of Client.
    if not isinstance(freight,dict) or not freight.get("method") or freight.get("usd") is None:
        raise cj.CJError("CJ ichki jo‘natma ma’lumoti yetishmaydi. E’lon berilmadi.")
    cj.number(freight["usd"])
    # One row per VID; lazily remove expired entries to keep storage bounded.
    with shop.db:
        for row in shop.db.execute("SELECT key,value FROM settings WHERE key LIKE 'cj:freight:%'").fetchall():
            try: expired=now-json.loads(row["value"]).get("at",0)>=STAGED_TTL
            except (TypeError,ValueError,AttributeError): expired=True
            if expired: shop.db.execute("DELETE FROM settings WHERE key=?",(row["key"],))
        shop.set_setting(key,json.dumps({"identity":identity,"at":now,"quote":freight},ensure_ascii=False))
    return freight
