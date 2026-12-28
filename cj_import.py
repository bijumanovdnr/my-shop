"""CJ supplier read-only integration. No supplier orders, payments, or automatic public posts."""
import json
import hashlib
import logging
import os
import re
import time
import urllib.request
import urllib.error
import urllib.parse
from decimal import Decimal, InvalidOperation, ROUND_CEILING

LOG = logging.getLogger("donwear")
BASE = "https://developers.cjdropshipping.com/api2.0/v1/"
PID = re.compile(r"[A-Za-z0-9-]{1,80}")
CATEGORIES = {"ustki", "pastki", "oyoq", "look", "boshqa"}
MAX_SEARCH_RUNS = 4  # rolling 24h, no more than the normal 6-hour schedule
MIN_SEARCH_INTERVAL = 1800
MAX_DETAILS = 12
MAX_LIST_RESULTS = 20  # larger page, same single search request
MAX_CJ_BACKGROUND = 36  # reserve 28 calls for owner link pricing and confirmation
MAX_CJ_CALLS = 64  # rolling 24h, including manual reads and auth; never create paid resources
MIN_BACKGROUND_CALLS = 3  # auth + one search list + one detail
DRAFT_RETENTION = 7 * 86400
MAX_RETAINED_DRAFTS = 72

class CJError(Exception):
    pass

class CJQuotaError(CJError):
    pass

def reserve_cj_call(db_url,now=None,background=False,owner_link=None):
    """One shared persistent limit across all automatic and owner-triggered CJ requests."""
    from storage import Postgres
    now=int(time.time()) if now is None else now
    db=Postgres(db_url)
    try:
        with db:
            # On upgrade, conservatively account for previous batches rather than reset quota.
            last=db.execute("SELECT value FROM settings WHERE key='cj:search:runs'").fetchone()
            runs=json.loads(last["value"]) if last else []
            seed=[t for t in runs if t>now-86400 for _ in range(17)]
            db.execute("INSERT INTO settings VALUES(?,?) ON CONFLICT(key) DO NOTHING",("cj:all:calls",json.dumps(seed)))
            row=db.execute("SELECT value FROM settings WHERE key=? FOR UPDATE",("cj:all:calls",)).fetchone()
            used=[t for t in json.loads(row["value"]) if t>now-86400]
            if len(used)>=(MAX_CJ_BACKGROUND if background else MAX_CJ_CALLS): return False
            if owner_link:
                # The same global ledger lock serializes both direct-link slots.
                row=db.execute("SELECT value FROM settings WHERE key='cj:owner:links'").fetchone()
                links={k:v for k,v in json.loads(row["value"] if row else "{}").items() if v>now-86400}
                if owner_link not in links and len(links)>=2: return False
                links.setdefault(owner_link,now)
                db.execute("INSERT INTO settings VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",("cj:owner:links",json.dumps(links)))
            db.execute("UPDATE settings SET value=? WHERE key=?",(json.dumps(used+[now]),"cj:all:calls"))
            return True
    finally:
        db.close()

class CJUnavailable(CJError):
    """Explicit supplier response, not inferred from a network error."""
    def __init__(self,reason):
        self.reason=reason
        super().__init__("CJ mahsuloti topilmadi yoki sotuvdan olingan.")

class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None

def number(value):
    try:
        n = Decimal(str(value))
        if not n.is_finite() or n < 0 or n > 100000000:
            raise ValueError()
        return n
    except (InvalidOperation, ValueError, TypeError):
        raise CJError("Narx yoki og‘irlik ma’lumoti yaroqsiz.") from None

def price_usz(cost, grams, domestic, cargo, exchange, margin):
    cost, grams, domestic, cargo, exchange, margin = map(number, (cost, grams, domestic, cargo, exchange, margin))
    if not cost or not grams or not cargo or not exchange or margin > 500:
        raise CJError("Tarif, kurs, og‘irlik va tannarxni tekshiring.")
    total = (cost + domestic + grams / 1000 * cargo) * exchange * (1 + margin / 100)
    result = int((total / 1000).to_integral_value(rounding=ROUND_CEILING) * 1000)
    if not 0 < result <= 999999999:
        raise CJError("Hisoblangan narx chegaradan tashqarida.")
    return result

def text(value, limit=100):
    return " ".join(str(value or "").split())[:limit]

def link_pid(url):
    """Only official CJ product links; never fetch or follow user-supplied URLs."""
    if not isinstance(url,str) or len(url)>2000 or any(c.isspace() for c in url): return None
    try:
        p=urllib.parse.urlsplit(url)
        if p.scheme!="https" or p.hostname not in ("cjdropshipping.com","www.cjdropshipping.com") or p.username or p.password or p.port not in (None,443): return None
        match=re.fullmatch(r"/product/[^/]+-p-([A-Za-z0-9-]{1,80})\.html/?",p.path)
        return match.group(1) if match else None
    except ValueError:
        return None

def valid_photo(url):
    try:
        p = urllib.parse.urlsplit(url)
        # Only CJ's image hosts and documented public OSS image host families.
        return p.scheme == "https" and not p.username and not p.password and p.port in (None,443) and (
            p.hostname in ("cf.cjdropshipping.com","cdn.cjdropshipping.com","cc-west-usa.oss-us-west-1.aliyuncs.com")
            or (p.hostname or "").endswith(".cjdropshipping.com"))
    except (ValueError, TypeError):
        return False

def cn_unavailable(variant):
    """Honor explicit China stock evidence; factory stock counts even if CJ stock is zero."""
    rows=variant.get("inventories")
    if not isinstance(rows,list) or not rows: return False
    cn=[r for r in rows if isinstance(r,dict) and r.get("countryCode")=="CN"]
    if not cn: return any(isinstance(r,dict) and r.get("countryCode") for r in rows)
    def quantity(value):
        return int(value) if type(value) in (str,int) and str(value).isdigit() else None
    def counts(row):
        values=[quantity(row.get(k)) for k in ("totalInventory","cjInventory","factoryInventory")]
        stock=row.get("stock")
        if isinstance(stock,list):
            values.extend(quantity(r.get(k)) for r in stock if isinstance(r,dict) for k in ("inventory","factoryInventory"))
        return values
    if any(n is not None and n>0 for r in cn for n in counts(r)): return False
    # Only explicit, known zero inventory is a negative observation.
    return all(quantity(r.get("totalInventory"))==0 or
               (quantity(r.get("cjInventory"))==0 and quantity(r.get("factoryInventory"))==0)
               for r in cn)

def packed_grams(variant,product):
    """Use documented grams, including the conservative upper end of a CJ weight range.

    CJ returns product-level packWeight as e.g. "1073.00-1220.00".
    Keep the exact variant weight and use the largest valid supplied packed bound.
    A malformed optional field cannot erase otherwise valid supplier weight data.
    """
    values=[]
    for value in (variant.get("packingWeight"),variant.get("variantWeight"),product.get("packingWeight"),product.get("packWeight")):
        if value is None or value=="": continue
        try:
            match=re.fullmatch(r"\s*(\d+(?:\.\d+)?)\s*[-–]\s*(\d+(?:\.\d+)?)\s*",str(value))
            if match:
                lo,hi=map(number,match.groups())
                if not 0<lo<=hi: continue
                weight=hi
            else:
                weight=number(value)
            if weight>0: values.append(weight)
        except CJError: continue
    return max(values,default=Decimal(0))

def parse_variants(data, rows):
    result=[]
    for v in rows:
        if not isinstance(v,dict) or not PID.fullmatch(str(v.get("vid",""))) or (v.get("pid") and str(v["pid"])!=str(data["pid"])) or cn_unavailable(v):
            continue
        try:
            cost=number(v.get("variantSellPrice"))
            grams=packed_grams(v,data)
            if not cost or not grams: continue
        except (CJError,ValueError): continue
        photo=v.get("variantImage") or data.get("bigImage") or ""
        result.append({"vid":str(v["vid"]),"option":text(v.get("variantKey") or v.get("variantNameEn"),100),
            "usd":str(cost),"grams":str(grams),"photo":photo if valid_photo(photo) else ""})
        if v.get("variantSku"): result[-1]["sku"]=text(v["variantSku"],100)
    return result

class Client:
    def __init__(self, key=None, background=False):
        self.background = background
        self.owner_link = None
        self.owner_review = False  # explicit admin-selected catalogue draft
        self.key = key if key is not None else os.environ.get("CJ_API_KEY", "")
        self.token = None
        self.token_at = 0
        self.last = 0
        self.opener = urllib.request.build_opener(NoRedirect())

    def request(self, route, params=None, body=None, auth=True):
        if not self.key:
            raise CJError("CJ API kaliti sozlanmagan.")
        if auth and (not self.token or (self.token_at and time.monotonic()-self.token_at>86400)):
            self.authenticate()
        db_url=os.environ.get("DONWEAR_DATABASE_URL")
        if db_url:
            try:
                allowed=reserve_cj_call(db_url,background=self.background or not (self.owner_link or self.owner_review),owner_link=self.owner_link)
            except Exception:
                raise CJQuotaError("CJ limitini tekshirib bo‘lmadi; xavfsizlik uchun so‘rov yuborilmadi.") from None
            if not allowed:
                raise CJQuotaError("CJ so‘rov yoki 2 ta havola uchun 24 soatlik chegarasi tugadi. Limit yangilanishini kuting.")
        delay = 1.1 - (time.monotonic() - self.last)
        if delay > 0:
            time.sleep(delay)
        headers = {"Content-Type": "application/json", "Accept":"application/json"}
        if auth:
            headers["CJ-Access-Token"] = self.token
        url = BASE + route + ("?" + urllib.parse.urlencode(params) if params else "")
        req = urllib.request.Request(url, data=json.dumps(body).encode() if body is not None else None, headers=headers)
        self.last = time.monotonic()
        try:
            with self.opener.open(req, timeout=12) as response:
                obj = json.loads(response.read(4_000_001))
        except urllib.error.HTTPError as err:
            if err.code in (401,403): self.token=None
            # Only an explicit documented product error, never HTTP 404 alone.
            if route=="product/query" and err.code in (400,404):
                try: code=json.loads(err.read(8192)).get("code")
                except (ValueError,AttributeError,OSError): code=None
                if code in (1602001,1602002):
                    raise CJUnavailable("removed" if code==1602002 else "not_found") from None
            raise CJError("CJ serveriga ulanishda xatolik.") from None
        except Exception:
            raise CJError("CJ serveriga ulanishda xatolik.") from None
        if not isinstance(obj,dict) or obj.get("code") != 200 or obj.get("result") is not True:
            code = obj.get("code") if isinstance(obj,dict) else None
            if route=="product/query" and code in (1602001,1602002):
                raise CJUnavailable("removed" if code==1602002 else "not_found")
            raise CJError("CJ so‘rovi rad etildi (kod " + (str(code) if isinstance(code,int) else "?") + ").")
        return obj.get("data")

    def authenticate(self):
        data = self.request("authentication/getAccessToken", body={"apiKey":self.key}, auth=False)
        if not isinstance(data,dict) or not isinstance(data.get("accessToken"),str) or not data["accessToken"]:
            raise CJError("CJ access token olinmadi.")
        self.token = data["accessToken"]
        self.token_at = time.monotonic()

    def search(self, query, page=1):
        if not isinstance(page,int) or not 1<=page<=4: raise CJError("Qidiruv sahifasi noto‘g‘ri.")
        size=MAX_LIST_RESULTS if self.background else 5
        # Country filters can hide factory-only China stock that is visible on CJ's website.
        # Search broadly in the background; detail() and CN freight still validate every exact SKU.
        params={"keyWord":query,"page":page,"size":size}
        if not self.background: params["countryCode"]="CN"
        response = self.request("product/listV2", params)
        if not isinstance(response,dict) or not isinstance(response.get("content"),list):
            raise CJError("CJ katalog javobi tushunarsiz.")
        return [p for group in response["content"] if isinstance(group,dict)
                for p in group.get("productList",[]) if isinstance(p,dict) and PID.fullmatch(str(p.get("id","")))][:size]

    def domestic_freight(self,vid):
        if not PID.fullmatch(vid): raise CJError("CJ variant ID noto‘g‘ri.")
        from cj_freight import parse
        return parse(self.request("logistic/freightCalculate",body={"startCountryCode":"CN","endCountryCode":"CN","products":[{"vid":vid,"quantity":1}]}))

    def detail(self,pid):
        if not PID.fullmatch(pid):
            raise CJError("CJ mahsulot ID noto‘g‘ri.")
        # CJ's countryCode filter may hide factory-stock variants. Request the full
        # catalogue once; reject explicit China stock failures and require CN freight
        # before publishing. A catalogue entry alone is not proof of purchasability.
        data = self.request("product/query", {"pid":pid})
        if not isinstance(data,dict) or str(data.get("pid")) != pid:
            raise CJError("Mahsulot topilmadi.")
        status=data.get("status")
        if type(status) in (int,str) and str(status).isdigit() and str(status)!="3":
            raise CJUnavailable("not_listed")
        from cj_safety import evidence
        title=text(data.get("productNameEn"),160)
        if not title: raise CJError("CJ mahsulot nomini qaytarmadi. E’lon berilmadi.")
        raw=data.get("variants")
        rows=raw if isinstance(raw,list) else []
        variants=parse_variants(data,rows)
        blocked={str(v["vid"]) for v in rows if isinstance(v,dict) and v.get("vid") and cn_unavailable(v)}
        original={str(v["vid"]):v for v in rows if isinstance(v,dict) and v.get("vid")}
        extra=None
        # One extra read only on demand, not in the periodic scan, and only when
        # variant details are incomplete. Never revive known unavailable variants.
        if not variants and not self.background and (not original or set(original)-blocked):
            extra=self.request("product/variant/query",{"pid":pid})
            if isinstance(extra,list):
                merged=[]
                for v in extra:
                    if not isinstance(v,dict) or str(v.get("pid",""))!=pid: continue
                    vid=str(v.get("vid",""))
                    if vid in blocked or (original and vid not in original): continue
                    old=original.get(vid,{})
                    combined={**old,**{k:x for k,x in v.items() if x is not None and x!=""}}
                    if cn_unavailable(old): continue
                    merged.append(combined)
                variants=parse_variants(data,merged)
        if not variants:
            if not self.background:
                LOG.info("CJ variant data incomplete: primary=%d fallback=%d",len(rows),len(extra) if isinstance(extra,list) else 0)
            if original and set(original)<=blocked:
                raise CJError("CJ Xitoyda sotish uchun mavjud variant qaytarmadi. Boshqa mahsulotni tanlang.")
            raise CJError("CJ aniq variant narxi yoki vaznini qaytarmadi. E’lon berilmadi; boshqa mahsulotni tanlang.")
        images=data.get("productImageSet") or []
        if isinstance(images,str):
            try: images=json.loads(images)
            except ValueError: images=[images]
        if not isinstance(images,list): images=[]
        photos=list(dict.fromkeys(u for u in [data.get("bigImage"),*images,*[v["photo"] for v in variants]] if isinstance(u,str) and valid_photo(u)))[:40]
        return {"pid":pid,"title":title,"sku":text(data.get("productSku"),100),"variants":variants,"evidence":evidence(data),"photos":photos}

    def inspect(self,pid):
        """Same product/query route as detail, preserve availability evidence."""
        if not PID.fullmatch(pid): raise CJError("CJ mahsulot ID noto‘g‘ri.")
        data=self.request("product/query",{"pid":pid})
        if not isinstance(data,dict) or str(data.get("pid"))!=pid:
            raise CJError("CJ nazorati: javob noaniq.")
        status=data.get("status")
        if type(status) in (int,str) and str(status).isdigit() and str(status)!="3":
            return {"availability":"not_listed","variants":{}}
        rows=data.get("variants")
        if not isinstance(rows,list): raise CJError("CJ nazorati: variant javobi noaniq.")
        from cj_watch import decimal
        result={}
        for v in rows:
            if not isinstance(v,dict) or not PID.fullmatch(str(v.get("vid",""))):
                raise CJError("CJ nazorati: variant javobi noaniq.")
            zero=cn_unavailable(v)
            result[str(v["vid"])]={"usd":decimal(v.get("variantSellPrice")),
                "grams":decimal(packed_grams(v,data)),
                "option":text(v.get("variantKey") or v.get("variantNameEn"),100),"cn_zero":zero}
        return {"availability":"found","variants":result}

def prune_drafts(shop,now):
    """Discard expired/rejected temporary state, preserving rejection markers and sales."""
    report=json.loads(shop.setting("cj:batch","{}"))
    removed=set()
    with shop.db:
        for row in shop.db.execute("SELECT key,value FROM settings WHERE key LIKE 'cj:draft:%'").fetchall():
            pid=row["key"][len("cj:draft:"):]
            d=json.loads(row["value"])
            if shop.setting("cj:rejected:"+pid) or (d.get("updated") and d["updated"]<=now-DRAFT_RETENTION):
                shop.db.execute("DELETE FROM settings WHERE key=?",(row["key"],))
                removed.add(pid)
        for row in shop.db.execute("SELECT key,value FROM settings WHERE key LIKE 'cj:manual:draft:%'").fetchall():
            if json.loads(row["value"]).get("expires",0)<now-DRAFT_RETENTION:
                pid=row["key"][len("cj:manual:draft:"):]
                shop.db.execute("DELETE FROM settings WHERE key IN (?,?)",(row["key"],"cj:manual:wait:"+pid))
        products=report.get("products",{})
        keep={pid:n for pid,n in products.items() if pid not in removed and not shop.setting("cj:rejected:"+pid)}
        if keep!=products:
            report["products"]=keep
            shop.db.execute("UPDATE settings SET value=? WHERE key='cj:batch'",(json.dumps(report),))
        for row in shop.db.execute("SELECT key,value FROM settings WHERE key LIKE 'cj:approval:%'").fetchall():
            q=json.loads(row["value"])
            if q.get("expires",0)<now or (q.get("pid") and shop.setting("cj:rejected:"+q["pid"])) or any(x.get("pid") and shop.setting("cj:rejected:"+x["pid"]) for x in q.get("items",[])):
                shop.db.execute("DELETE FROM settings WHERE key=?",(row["key"],))
        group=json.loads(shop.setting("cj:group","[]"))
        valid=[x for x in group if shop.setting("cj:approval:"+str(x))]
        if valid!=group:
            shop.db.execute("UPDATE settings SET value=? WHERE key='cj:group'",(json.dumps(valid),))

def save_draft(shop,data):
    if shop.setting("cj:rejected:"+data["pid"]): return
    shop.set_setting("cj:draft:"+data["pid"],json.dumps(data,ensure_ascii=False))
    shop.set_setting("cj:last",data["pid"])

def run_probe(shop,client=None):
    """Test real auth/search/detail and persist one private draft; no public side effects."""
    client=client or Client()
    items=client.search("hoodie")
    if not items: raise CJError("CJ kiyim qidiruvida natija yo‘q.")
    for item in items[:3]:
        try:
            data=client.detail(str(item["id"]))
            save_draft(shop,data)
            LOG.info("CJ probe OK: real product imported privately; variants=%s",len(data["variants"]))
            return data
        except CJError:
            continue
    raise CJError("Mahsulot varianti sinovdan o‘tmadi.")

def usd_rate():
    url = "https://cbu.uz/uz/arkhiv-kursov-valyut/json/"
    with urllib.request.urlopen(url, timeout=10) as reply:
        rows = json.loads(reply.read(500000))
    row = next(r for r in rows if r["Ccy"] == "USD")
    rate = number(row["Rate"]) / number(row["Nominal"])
    if not 1000 < rate < 100000:
        raise CJError("USD kursini tekshiring.")
    return str(rate)

def search_runs(store,now):
    stored=store.setting("cj:search:runs","")
    if stored:
        runs=json.loads(stored)
    else:
        # Retain the last production run when upgrading from the old version.
        last=json.loads(store.setting("cj:batch","{}")).get("time",0)
        runs=[last] if last else []
    return sorted(t for t in runs if t>now-86400)


def next_search_allowed(runs,now):
    return max(now, runs[-1]+MIN_SEARCH_INTERVAL if runs else now,
               runs[-MAX_SEARCH_RUNS]+86400 if len(runs)>=MAX_SEARCH_RUNS else now)


def call_history(store,now):
    raw=store.setting("cj:all:calls","")
    # Match the conservative bootstrap used by reserve_cj_call, without creating/resetting data.
    calls=json.loads(raw) if raw else [t for t in search_runs(store,now) for _ in range(17)]
    return sorted(t for t in calls if t>now-86400)


def release_at(history,cap,now,needed=1):
    """When enough rolling-window reservations expire, not a midnight reset."""
    live=sorted(t for t in history if t>now-86400)
    required=len(live)+needed-cap
    return max(now,live[required-1]+86400) if 0<required<=len(live) else now


def background_ready_at(store,now):
    return release_at(call_history(store,now),MAX_CJ_BACKGROUND,now,MIN_BACKGROUND_CALLS)


def background_remaining(store,now):
    return max(0,MAX_CJ_BACKGROUND-len(call_history(store,now)))


def local_when(ts):
    from datetime import datetime,timezone,timedelta
    return datetime.fromtimestamp(((int(ts)+59)//60)*60,timezone(timedelta(hours=5))).strftime("%d.%m %H:%M")


def limit_status(store,now):
    import cj_ai
    calls=call_history(store,now)
    runs=search_runs(store,now)
    ai=cj_ai.used_requests(store,now)
    def line(label,history,cap,extra=""):
        left=max(0,cap-len(history))
        next_one=release_at(history,cap,now)
        return f"{label}: {left}/{cap} qoldi"+(f" · 1 joy ochiladi {local_when(next_one)}" if next_one>now else "")+extra
    lines=[line("CJ jami",calls,MAX_CJ_CALLS),
           line("CJ avtomatik",calls,MAX_CJ_BACKGROUND),
           line("CJ qidiruv",runs,MAX_SEARCH_RUNS),
           line("AI",ai,cj_ai.DAILY_CAP)]
    cj_due=max(int(store.setting("cj:next","0")),next_search_allowed(runs,now),background_ready_at(store,now))
    ai_due=max(release_at(ai,cj_ai.DAILY_CAP,now),int(store.setting("cj:ai:pause","0")))
    if store.setting("cj:enabled","on")!="on":
        lines.append("CJ qidiruv: o‘chirilgan.")
    else:
        lines.append("Keyingi CJ qidiruvi: "+(local_when(cj_due) if cj_due>now else "navbatdagi faol tekshiruvda"))
        if background_ready_at(store,now)>now:
            lines.append("Sabab: yangi kiyim uchun kamida 3 ta avtomatik CJ so‘rovi kerak.")
        elif next_search_allowed(runs,now)>now:
            lines.append("Sabab: qidiruv soni yoki oralig‘i cheklovi.")
        elif cj_due>now:
            lines.append("Sabab: navbatdagi qidiruv vaqti kutilmoqda.")
    if store.setting("cj:ai:enabled","on")!="on" or store.setting("cj:enabled","on")!="on":
        lines.append("AI baholash: o‘chirilgan.")
    elif not cj_ai.configured():
        lines.append("AI baholash: kalit sozlanmagan.")
    elif ai_due>now:
        lines.append("Keyingi AI tekshiruvi: "+local_when(ai_due)+
                     (" · AI provayderi kutish rejimida" if int(store.setting("cj:ai:pause","0"))>now else " · mahalliy limit"))
    else:
        lines.append("AI baholash: mos baholanmagan mahsulot bo‘lsa, navbatdagi faol tekshiruvda.")
    links={k:v for k,v in json.loads(store.setting("cj:owner:links","{}")).items() if v>now-86400}
    lines.append(f"CJ maxsus havola: {2-len(links)}/2 yangi havola (24 soat). Qayta tekshiruv ham umumiy 64 so‘rovdan olinadi.")
    if len(links)==2: lines.append("Keyingi yangi havola: "+local_when(min(links.values())+86400))
    queued=store.db.execute("SELECT count(*) AS n FROM settings WHERE key LIKE 'cj:pricing:%'").fetchone()["n"] if hasattr(store,"db") else 0
    if queued: lines.append(f"CJ narxlash navbati: {queued} ta qoralama. Admin tanlagan qoralamalar jami chegaradan foydalanadi.")
    lines.append("EPROLO: qo‘lda qo‘shish faol; avtomatik API limiti va Shenzhen yetkazishi tasdiqlanmaguncha o‘chiq.")
    if store.setting("cj:search:status"):
        lines.append("Oxirgi CJ holati: "+store.setting("cj:search:status"))
    lines.append("Vaqtlar Toshkent bo‘yicha; Render uxlagan bo‘lsa, keyingi uyg‘onishda davom etadi.")
    return "\n".join(lines)


def request_refresh(shop,now=None):
    now=int(time.time()) if now is None else now
    back=shop.keys((shop.button("✨ Tavsiyalar","manage:14"),),(shop.button("‹ AI va import","manage:26"),))
    if shop.setting("cj:enabled","on")!="on":
        return shop.send(shop.admin,"Import o‘chirilgan. Avval importni yoqing.",reply_markup=back)
    allowed=max(next_search_allowed(search_runs(shop,now),now),background_ready_at(shop,now))
    if allowed>now:
        shop.set_setting("cj:next",allowed)
        return shop.send(shop.admin,"🔎 Qidiruv avtomatik navbatda.\n"+limit_status(shop,now),reply_markup=back)
    shop.set_setting("cj:next",0)
    return shop.send(shop.admin,"🔎 Yangi qidiruv navbatga qo‘yildi. Server faol bo‘lsa odatda 5 daqiqa ichida boshlanadi. Kunlik AI va CJ chegaralari saqlanadi. Faqat qoralamalar.",reply_markup=back)


def reserve_search(store,now):
    if hasattr(store,"reserve_search"):
        return store.reserve_search(now)
    runs=search_runs(store,now)
    allowed=next_search_allowed(runs,now)
    if allowed>now:
        store.set_setting("cj:next",allowed)
        return False
    store.set_setting("cj:search:runs",json.dumps(runs+[now]))
    store.set_setting("cj:next",now+MIN_SEARCH_INTERVAL)
    return True


def rank_search_hits(items,term,selected,previous,config=None,fx=None):
    """Cheap local shortlist: relevant category/style, unseen products, and supplier price.
    These list fields are only hints; exact variant cost/availability is checked by detail/freight.
    """
    import cj_approval
    import cj_ai
    import cj_safety
    def words(value):
        return {w.rstrip('s') for w in re.findall(r'[a-z0-9]+',value.casefold()) if w not in ('men','women','mens','womens','for','the','a','and')}
    query=words(term)
    target=cj_approval.category(term)
    def rank(p):
        title=text(p.get('nameEn'),200)
        cat=cj_approval.category(title)
        raw=str(p.get('sellPrice','')).strip()
        parts=re.fullmatch(r'(\d+(?:\.\d+)?)(?:\s*[-~–]\s*(\d+(?:\.\d+)?))?',raw)
        try: price=max(number(x) for x in parts.groups() if x is not None) if parts else Decimal('100000000')
        except CJError: price=Decimal('100000000')
        if config:
            estimate=None
            if price<Decimal('100000000'):
                known=packed_grams({},p)
                estimate=cj_safety.budget_estimate({'variants':[{'usd':price,'grams':known or cj_safety.estimated_grams(title)}]},config,fx)
            budget=cj_safety.budget_band(estimate)
        else: budget=(0,0)
        return (bool(title and cj_ai.conflict({'title':title,'season':selected})),
                bool(target and cat and target!=cat),
                str(p.get('id','')) in previous,
                budget, -len(query & words(title)), price)
    return sorted(items[:MAX_LIST_RESULTS],key=rank)

def batch(store, client, now):
    prune_drafts(store,now)
    if store.setting("cj:enabled","on") != "on":
        return
    if int(store.setting("cj:next","0")) > now:
        return
    allowed=max(next_search_allowed(search_runs(store,now),now),background_ready_at(store,now))
    if allowed>now:
        store.set_setting("cj:next",allowed)
        store.set_setting("cj:search:status","CJ ichki limit yoki qidiruv oralig‘i kutilmoqda")
        LOG.info("CJ search waiting until=%s remaining_background=%s",allowed,background_remaining(store,now))
        return
    initial_remaining=background_remaining(store,now)
    if not reserve_search(store,now):
        return
    try:
        fx = usd_rate()
    except Exception:
        fx = ""
    import cj_ai
    import cj_approval
    import cj_watch
    import cj_safety
    exhausted=False
    try:
        monitored=cj_watch.run(store,client,now,min(cj_watch.MAX_WATCH,MAX_DETAILS,max(0,initial_remaining-MIN_BACKGROUND_CALLS)),fx=fx)
    except CJQuotaError:
        monitored=set()
        exhausted=True
    selected=cj_ai.season(store)
    audience=cj_ai.audience(store)
    terms=cj_ai.search_terms(store,selected,now)
    tariff = {} if store.setting("cj:warehouse:address") else json.loads(store.setting("cj:tariff","{}"))
    previous=json.loads(store.setting("cj:batch","{}"))
    hits=[]
    # Reserve room for authentication and a detail; avoid spending the final calls on lists alone.
    remaining=background_remaining(store,now) if store.setting("cj:all:calls","") else initial_remaining
    reserve_for_detail=1+(0 if getattr(client,"token",None) else 1)
    if remaining<=reserve_for_detail: exhausted=True
    for term,group in (terms[:max(0,remaining-reserve_for_detail)] if not exhausted else []):
        page_key="cj:search:page:"+hashlib.sha256((term.strip()+"|"+group).encode()).hexdigest()[:20]
        page=int(store.setting(page_key,"1"))
        if not 1<=page<=4: page=1
        # Stop on supplier request errors instead of spending more quota.
        try: items=client.search(term.strip(),page=page)[:MAX_LIST_RESULTS]
        except CJQuotaError:
            exhausted=True
            break
        # Empty pages cycle back to the first page next time; do not issue extra queries.
        store.set_setting(page_key, page+1 if items and page<4 else 1)
        hits.append((group,rank_search_hits(items,term,selected,previous.get("products",{}),cj_safety.budget_config(store),fx)))
    if hits and selected in cj_ai.POOLS:
        key="cj:mix:"+selected+":"+audience
        store.set_setting(key,int(store.setting(key,"0"))+1)
    fresh={}; attempted=set(monitored)
    # Already retrieved lists may still be useful if there is budget; a refusal ends the batch.
    for index in range(MAX_LIST_RESULTS):
        for group,items in hits:
            if exhausted or index >= len(items) or len(attempted)>=MAX_DETAILS: continue
            pid=str(items[index]["id"])
            if pid in attempted or store.setting("cj:rejected:"+pid): continue
            attempted.add(pid)
            try:
                data=client.detail(pid)
            except CJError as err:
                if isinstance(err,CJQuotaError):
                    exhausted=True; break
                if str(err).startswith(("CJ serveriga", "CJ so‘rovi rad", "CJ access token")):
                    raise
                continue
            data.update(season=selected,audience=group,updated=now,exchange=fx)
            if tariff and fx:
                for v in data["variants"]:
                    try: v["estimate"]=cj_safety.sale_price(v,tariff,fx)
                    except (CJError,KeyError): continue
            fresh[pid]=data
    if cj_ai.season(store)!=selected or cj_ai.audience(store)!=audience:
        return
    # Keep still relevant previously reviewed products instead of replacing the list every six hours.
    retained={}
    if previous.get("season")==selected:
        for pid in previous.get("products",{}):
            if pid in fresh or store.setting("cj:rejected:"+pid): continue
            d=json.loads(store.setting("cj:draft:"+pid,"{}"))
            if d.get("updated",0)>now-DRAFT_RETENTION and d.get("season")==selected and cj_ai.matches(d,store):
                retained[pid]=d
    drafts={**fresh,**retained}
    def schedule_result():
        if exhausted or (not fresh and background_ready_at(store,now)>now):
            retry=max(now+MIN_SEARCH_INTERVAL,next_search_allowed(search_runs(store,now),now),background_ready_at(store,now))
            status="CJ limit sabab qidiruv to‘xtadi; avtomatik qayta urinadi"
        else:
            retry=now+6*3600
            status=("Yangi mahsulot topildi" if fresh else "Yangi aniq variant topilmadi")
        store.set_setting("cj:next",retry)
        store.set_setting("cj:search:status",status)
        return retry
    if not drafts:
        schedule_result()
        LOG.info("CJ search finished new=0 quota_blocked=%s searched=%s next=%s",exhausted,sum(len(items) for _,items in hits),store.setting("cj:next"))
        return
    # Avoid wasting a limited AI call on rejected products or variants with no exact size/color/photo.
    candidates=[d for d in drafts.values() if not store.setting("cj:rejected:"+d["pid"]) and cj_approval.eligible(store,d)]
    candidates.sort(key=lambda d:cj_safety.budget_rank(d,cj_safety.budget_config(store),fx))
    reviewed=cj_ai.review_drafts(store,candidates,now)
    for d in fresh.values():
        # Preserve compatible cached review even when AI is off or a limit was reached.
        old=json.loads(store.setting("cj:draft:"+d["pid"],"{}"))
        if "ai" not in d and old.get("ai",{}).get("fingerprint")==cj_ai.fingerprint(d):
            d["ai"]=old["ai"]
        save_draft(store,d)
    for d in retained.values():
        if d.get("ai"): save_draft(store,d)
    if cj_ai.season(store)!=selected or cj_ai.audience(store)!=audience: return
    # Prioritize valid, ready reviews; retain unreviewed drafts for later budget slots.
    ordered=sorted(drafts.values(),key=lambda d:(bool(d.get("ai",{}).get("score",0)>=70),d.get("updated",0)),reverse=True)[:MAX_RETAINED_DRAFTS]
    collected={d["pid"]:len(d["variants"]) for d in ordered if not store.setting("cj:rejected:"+d["pid"])}
    store.set_setting("cj:batch",json.dumps({"season":selected,"audience":audience,"time":now,"fx":fx,"tariff":tariff,"products":collected,"reviewed":reviewed,"new_products":len(fresh),"searched":sum(len(items) for _,items in hits),"monitored":len(monitored)}))
    schedule_result()
    LOG.info("CJ batch OK products=%s variants=%s new=%s reviewed=%s monitored=%s searched=%s quota_blocked=%s exchange=%s priced=%s",
             len(collected),sum(collected.values()),len(fresh),reviewed,len(monitored),sum(len(items) for _,items in hits),exhausted,bool(fx),bool(tariff and fx))


def review_queue(store,now,client=None):
    """Review existing drafts independently of the CJ search schedule."""
    prune_drafts(store,now)
    import cj_ai
    import cj_approval
    import cj_safety
    if store.setting("cj:enabled","on")!="on" or store.setting("cj:ai:enabled","on")!="on":
        return 0
    if client is None and not cj_ai.configured(): return 0
    cj_ai.migrate_retry(store)
    if int(store.setting("cj:ai:pause","0"))>now or len(cj_ai.used_requests(store,now))>=cj_ai.DAILY_CAP:
        return 0
    report=json.loads(store.setting("cj:batch","{}"))
    if report.get("season")!=cj_ai.season(store):
        return 0
    candidates=[]
    for pid in report.get("products",{}):
        d=json.loads(store.setting("cj:draft:"+pid,"{}"))
        if not d or d.get("updated",0)<=now-DRAFT_RETENTION or d.get("season")!=cj_ai.season(store) or not cj_ai.matches(d,store):
            continue
        if store.setting("cj:rejected:"+pid) or not cj_approval.eligible(store,d):
            continue
        if d.get("ai",{}).get("fingerprint")==cj_ai.fingerprint(d): continue
        candidates.append(d)
    candidates.sort(key=lambda d:cj_safety.budget_rank(d,cj_safety.budget_config(store),report.get("fx")))
    reviewed=cj_ai.review_drafts(store,candidates,now,client)
    for d in candidates:
        if d.get("ai",{}).get("fingerprint")==cj_ai.fingerprint(d):
            # Do not overwrite a concurrent manual draft refresh.
            current=json.loads(store.setting("cj:draft:"+d["pid"],"{}"))
            if current and not store.setting("cj:rejected:"+d["pid"]) and cj_ai.fingerprint(current)==cj_ai.fingerprint(d):
                current["ai"]=d["ai"]
                save_draft(store,current)
    return reviewed


RESULT_NOTICE_KEY = "cj:results:pending"


def notify_results(store, api, admin, found=0, reviewed=0, now=None):
    """Persist owner-only results until Telegram acknowledges delivery."""
    now=int(time.time()) if now is None else now
    pending=json.loads(store.setting(RESULT_NOTICE_KEY,"{}"))
    if found or reviewed:
        pending["found"]=int(pending.get("found",0))+int(found)
        pending["reviewed"]=int(pending.get("reviewed",0))+int(reviewed)
        store.set_setting(RESULT_NOTICE_KEY,json.dumps(pending))
    if not api or not admin or not (pending.get("found") or pending.get("reviewed")):
        return False
    if int(pending.get("retry_at",0))>now:
        return False
    try:
        result=api.call("sendMessage",chat_id=admin,
                 text=f"🤖 DON WEAR: {pending.get('found',0)} ta yangi mahsulot topildi, {pending.get('reviewed',0)} ta AI bahosini oldi. Barcha saqlangan mahsulotlarni ko‘ring va o‘zingiz tanlang. Hech narsa e’lon qilinmadi.",
                 reply_markup={"inline_keyboard":[[{"text":"✨ AI tavsiyalari","callback_data":"manage:14"}]]})
    except Exception as exc:
        # A failed delivery must not discard results. Respect Telegram retry_after.
        delay=max(900,int(getattr(exc,"retry_after",0) or 0))
        if getattr(exc,"code",0) in (400,403):
            delay=max(delay,6*3600)
        pending["retry_at"]=now+delay
        store.set_setting(RESULT_NOTICE_KEY,json.dumps(pending))
        LOG.warning("CJ results notification pending: %s",type(exc).__name__)
        return False
    if isinstance(result,dict) and type(result.get("message_id")) is int:
        previous=store.setting("cj:results:message")
        store.set_setting("cj:results:message",result["message_id"])
        if previous.isdigit() and int(previous)!=result["message_id"]:
            try: api.call("deleteMessage",chat_id=admin,message_id=int(previous))
            except Exception: pass
    store.set_setting(RESULT_NOTICE_KEY,"{}")
    LOG.info("CJ results notification sent found=%s reviewed=%s",pending.get("found",0),pending.get("reviewed",0))
    return True


def startup_probe(db_url, api=None, admin=None):
    if not os.environ.get("CJ_API_KEY") or not db_url: return
    from storage import Postgres
    db=Postgres(db_url)
    class Store:
        def __init__(self): self.db=db
        def setting(self,k,default=""):
            row=db.execute("SELECT value FROM settings WHERE key=?",(k,)).fetchone()
            return row["value"] if row else default
        def set_setting(self,k,v):
            with db:
                db.execute("INSERT INTO settings VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",(k,str(v)))
        def reserve_ai_request(self,now,cap):
            # Persist a reservation under a row lock before the external API call.
            now=int(time.time())
            with db:
                db.execute("INSERT INTO settings VALUES(?,?) ON CONFLICT(key) DO NOTHING",("cj:ai:requests","[]"))
                row=db.execute("SELECT value FROM settings WHERE key=? FOR UPDATE",("cj:ai:requests",)).fetchone()
                if int(self.setting("cj:ai:pause","0"))>now or self.setting("cj:ai:enabled","on")!="on":
                    return False
                used=[x for x in json.loads(row["value"]) if x>now-86400]
                if len(used)>=cap: return False
                db.execute("UPDATE settings SET value=? WHERE key=?",(json.dumps(used+[now]),"cj:ai:requests"))
                return True
        def reserve_search(self,now):
            with db:
                # Create the guard row without forgetting the most recent pre-upgrade run.
                seed=json.dumps(search_runs(self,now))
                db.execute("INSERT INTO settings VALUES(?,?) ON CONFLICT(key) DO NOTHING",("cj:search:runs",seed))
                row=db.execute("SELECT value FROM settings WHERE key=? FOR UPDATE",("cj:search:runs",)).fetchone()
                if self.setting("cj:enabled","on")!="on": return False
                if int(self.setting("cj:next","0"))>now: return False
                runs=sorted(t for t in json.loads(row["value"]) if t>now-86400)
                allowed=next_search_allowed(runs,now)
                if allowed>now:
                    db.execute("INSERT INTO settings VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",("cj:next",str(allowed)))
                    return False
                db.execute("UPDATE settings SET value=? WHERE key=?",(json.dumps(runs+[now]),"cj:search:runs"))
                db.execute("INSERT INTO settings VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",("cj:next",str(now+MIN_SEARCH_INTERVAL)))
                return True
    background_client=Client(background=True)
    pricing_client=Client(background=False)
    pricing_client.owner_review=True
    while True:
        try:
            store=Store()
            prune_drafts(store,int(time.time()))
            import cj_approval
            cj_approval.process_pricing_queue(store,pricing_client,api,admin)
            previous=store.setting("cj:batch")
            LOG.info("CJ scheduled check enabled=%s next=%s",store.setting("cj:enabled","on")=="on",
                     store.setting("cj:next","0"))
            try:
                batch(store,background_client,int(time.time()))
            except Exception as exc:
                LOG.warning("CJ search failed: %s",type(exc).__name__)
            current=store.setting("cj:batch")
            reviewed=json.loads(current or "{}").get("reviewed",0) if current!=previous else review_queue(store,int(time.time()))
            found=json.loads(current or "{}").get("new_products",0) if current!=previous else 0
            notify_results(store,api,admin,found,reviewed)
        except Exception as exc:
            LOG.warning("CJ batch failed: %s", type(exc).__name__)
        finally:
            try:
                import cj_watch
                cj_watch.notify_pending(store,api,admin)
            except Exception as exc:
                LOG.warning("CJ monitor notification failed: %s",type(exc).__name__)
            db.close()
        # While awake, recheck due times every five minutes; no extra provider requests
        # unless the persisted quota/schedule permits them.
        time.sleep(300)

def configure_cargo(shop, address):
    """Apply the authorized warehouse once; never expose it or reuse stale prices."""
    address = address.strip()
    if not address:
        return False
    if not 15 <= len(address) <= 600:
        raise ValueError("Invalid cargo warehouse configuration")
    revision = hashlib.sha256(("dtd-avia-v1\n" + address).encode()).hexdigest()
    with shop.db:
        # Atomic claim also prevents later restarts from undoing owner changes.
        claim = shop.db.execute("INSERT INTO settings VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value WHERE settings.value<>excluded.value", ("cj:cargo:revision", revision))
        if claim.rowcount != 1:
            return False
        old = json.loads(shop.setting("cj:tariff", "{}"))
        if "margin" in old and not shop.setting("cj:margin"):
            shop.set_setting("cj:margin", old["margin"])
        for key, value in {
            "cj:cargo:provider": "DTD Cargo · AVIA",
            "cj:cargo:rate": "9.49",
            "cj:cargo:sample": "500 g kiyim, Xitoy → Xitoy: YTO $1.43 / S.F $4.83 (2–3 kun). Bu misol; SKU/manzil bo‘yicha aniq narxni CJ’da tekshiring.",
            "cj:warehouse:address": address,
            "cj:warehouse": "off",
            "cj:tariff": "{}",
        }.items():
            shop.set_setting(key, value)
    return True


def cargo_label(shop):
    provider = shop.setting("cj:cargo:provider")
    rate = shop.setting("cj:cargo:rate")
    return f"{provider or 'Kargo'} · ${rate}/kg (oddiy yuk)" if rate else "Kargo tarifi belgilanmagan"


def cargo_notice(shop):
    if not shop.setting("cj:cargo:provider"):
        return ""
    return "DTD: 4–7 kun Xitoy omboriga kelganidan boshlab. Bir xil mahsulot 6+ ta: $11.5/kg; brend: $13/kg. CJ ichki jo‘natmasi alohida; har bir SKU va jo‘natma narxini tekshiring."


def configure_pricing_v2(shop):
    """One-time launch default authorized by owner. Never reset later edits or trigger scans."""
    with shop.db:
        claim=shop.db.execute("INSERT INTO settings VALUES(?,?) ON CONFLICT(key) DO NOTHING",
                              ("pricing:reserve12:default20","done"))
        if claim.rowcount!=1: return False
        config=json.loads(shop.setting("cj:tariff","{}"))
        shop.set_setting("cj:margin","20")
        if config:
            config["margin"]="20"
            shop.set_setting("cj:tariff",json.dumps(config))
    return True


def set_margin(shop,arg):
    """Owner-selected markup on total landed estimate, not revenue margin."""
    config=json.loads(shop.setting("cj:tariff","{}"))
    if not arg:
        current=config.get("margin",shop.setting("cj:margin",""))
        return shop.send(shop.admin,"Ustama: "+(str(current)+"%" if current else "belgilanmagan")+"\nUstamani kiriting. Masalan: 20 (yoki /cjmargin 20). Narx = haqiqiy tannarx × 1.12 × (1 + ustama/100).",reply_markup=shop.keys((shop.button("‹ Orqaga","manage:0"),)))
    if not re.fullmatch(r"[0-9]{1,3}(?:[.,][0-9]{1,2})?%?",arg.strip()):
        raise CJError("Foizni raqam bilan kiriting: masalan, 30.")
    value=number(arg.strip().rstrip("%").replace(",","."))
    if value>500: raise CJError("Ustama 0–500% oralig‘ida bo‘lsin.")
    margin=str(value)
    with shop.db:
        shop.db.execute("INSERT INTO settings VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",("cj:margin",margin))
        if config:
            config["margin"]=margin
            shop.db.execute("UPDATE settings SET value=? WHERE key='cj:tariff'",(json.dumps(config),))
    return shop.send(shop.admin,"✅ Ustama "+margin+"% saqlandi. Yangi hisoblarda 12% yagona zaxira va shu ustama qo‘llanadi. Avvalgi e’lon narxlari o‘zgarmadi.")

def auto_settings(shop,arg,compact=False):
    import cj_ai
    if arg.startswith("margin "): return set_margin(shop,arg[7:])
    if arg.startswith("audience "):
        a=arg.split()[1] if len(arg.split())==2 else ""
        if a not in cj_ai.AUDIENCES: raise CJError("/cjauto audience men | women | both")
        shop.set_setting("cj:audience",a)
        shop.set_setting("cj:next",0)
    elif arg in ("warehouse ok","warehouse off"):
        if arg=="warehouse ok" and not shop.setting("cj:warehouse:address"):
            raise CJError("Avval Admin → AI va import → Ombor sozlamasi orqali haqiqiy ombor manzilini kiriting.")
        shop.set_setting("cj:warehouse",arg.split()[1])
    elif arg in ("ai on","ai off"):
        shop.set_setting("cj:ai:enabled",arg.split()[1])
        if arg=="ai on":
            shop.set_setting("cj:next",0)
    elif cj_ai.ALIASES.get(arg,arg) in ("winter","spring","summer","autumn"):
        selected=cj_ai.ALIASES.get(arg,arg)
        shop.set_setting("cj:season",selected)
        shop.set_setting("cj:terms",cj_ai.SEASONS[selected][1])
        shop.set_setting("cj:next",0)
    if arg in ("on","off"):
        shop.set_setting("cj:enabled",arg)
        if arg=="on": shop.set_setting("cj:next",0)
    elif arg.startswith("search "):
        terms=arg[7:].strip()
        if not re.fullmatch(r"[A-Za-z0-9 -]{1,45}(,[A-Za-z0-9 -]{1,45}){0,3}",terms):
            raise CJError("/cjauto search hoodie,t-shirt")
        shop.set_setting("cj:season","custom")
        shop.set_setting("cj:terms",terms)
        shop.set_setting("cj:next",0)
    elif arg.startswith("cargo "):
        value=number(arg[6:].strip())
        if not value: raise CJError("Kargo $/kg musbat bo‘lishi kerak.")
        shop.set_setting("cj:cargo:rate",str(value))
    elif arg.startswith("price "):
        parts=arg.split()
        if len(parts)!=4: raise CJError("/cjauto price KARGO_USD_KG XITOY_USD USTAMA_FOIZ")
        _,cargo,domestic,margin=parts
        price_usz(1,500,domestic,cargo,12000,margin)
        # Legacy command; CJ approval no longer uses its flat domestic value.
        shop.set_setting("cj:tariff",json.dumps(dict(cargo=cargo,domestic=domestic,margin=margin)))
        shop.set_setting("cj:cargo:rate",cargo)
        shop.set_setting("cj:margin",margin)
        shop.set_setting("cj:next",0)
    if compact:
        import admin_ui
        return admin_ui.menu(shop,26)
    report=json.loads(shop.setting("cj:batch","{}"))
    selected=cj_ai.season(shop)
    lines=["CJ avtomatik import · "+shop.setting("cj:enabled","on"),"Mavsum: "+cj_ai.SEASONS[selected][0],"Kimlar uchun: "+cj_ai.AUDIENCES[cj_ai.audience(shop)],
           "AI: "+(shop.setting("cj:ai:enabled","on")+" · "+shop.setting("cj:ai:status","sinov kutilmoqda") if cj_ai.configured() else "kalit kiritilmagan"),
           "Ombor: "+("tasdiqlangan" if shop.setting("cj:warehouse")=="ok" else "tasdiqlanmagan"),
           "Ustama: "+str(json.loads(shop.setting("cj:tariff","{}")).get("margin",shop.setting("cj:margin","belgilanmagan")))+"%","Kurs: "+(report.get("fx") or "olinmadi"),"Har 6 soatda, server ishlaganda. Faqat qoralama."]
    lines.append(limit_status(shop,int(time.time())))
    if report.get("season")!=selected or report.get("audience","men")!=cj_ai.audience(shop):
        lines.append("Tanlangan mavsum bo‘yicha yangi saralash kutilmoqda.")
        report={}
    drafts=[(pid,json.loads(shop.setting("cj:draft:"+pid,"{}"))) for pid in report.get("products",{})]
    omitted=0
    for pid,data in sorted(drafts,key=lambda pair:pair[1].get("ai",{}).get("score",-1),reverse=True):
        variants=data.get("variants",[])
        if variants:
            prices=[]
            config={} if shop.setting("cj:warehouse:address") else json.loads(shop.setting("cj:tariff","{}"))
            if config and report.get("fx"):
                for v in variants:
                    try: prices.append(__import__("cj_safety").sale_price(v,config,report["fx"]))
                    except (CJError,KeyError): continue
            ai=data.get("ai",{})
            if shop.setting("cj:rejected:"+pid) or data.get("season")!=selected or not cj_ai.matches(data,shop) or not ai or ai.get("score",0)<70 or ai.get("fingerprint")!=cj_ai.fingerprint(data):
                omitted+=1
                continue
            lines.append((f"🤖 {ai['score']}/100 · " if ai else "")+(ai.get("title") or data["title"])[:55]+" · "+str(len(variants))+" variant"+
                         (" · "+shop.money(min(prices))+" dan" if prices else "")+"\n/cjimport "+pid)
    if omitted: lines.append(f"{omitted} ta mahsulot AI tekshiruvi kutilmoqda yoki mavsumga mos emas; tavsiya qilinmadi.")
    lines.extend(["/cjauto on yoki /cjauto off","/cjauto qish · bahor · yoz · kuz — mavsum tanlash","/cjauto audience men | women | both — kimlar uchun","/cjauto ai on yoki /cjauto ai off","/cjauto search hoodie,t-shirt",
                  "/cjreview — rasmli tavsiya va tasdiqlash",
                  "/cjauto cargo USD_KG — kargo tarifi; CJ ichki narxi avtomatik", "/cjauto warehouse ok — ombor tasdiqlanganidan keyin"] )
    return shop.send(shop.admin,"\n".join(lines)[:4000])

def draft_message(data):
    rows=[f'{v["vid"]} · {v["option"]} · ${v["usd"]} · {v["grams"]} g' for v in data["variants"][:12]]
    ai=data.get("ai")
    review=(f"\n🤖 {ai['score']}/100 · {ai['title']}\n{ai['description']}\n{ai['reason']}\n"+("Rasm tahlil qilingan." if ai["visual"] else "Faqat matn tahlil qilingan.")) if ai else ""
    return ("CJ xomaki mahsulot (mijozga ko‘rinmaydi)\n"+data["title"]+review+"\nPID: "+data["pid"]+"\n"+"\n".join(rows)
            +"\n\nE’lon qilishdan oldin DTD tarifi va ombor qabulini tasdiqlang. /cjpublish")

def quote_probe(shop,client,pid):
    """Private one-variant diagnostic: no publication, purchase, AI or draft creation."""
    import cj_approval
    import cj_freight
    import cj_safety
    config=cj_freight.tariff(shop)
    data=client.detail(pid)
    variants=[v for v in data["variants"] if cj_approval.options(v,data["title"])]
    if not variants: raise CJError("CJ aniq rang va o‘lchamni qaytarmadi. Boshqa mahsulotda sinang.")
    v=min(variants,key=lambda x:(number(x["usd"])+number(x["grams"])/1000*number(config["cargo"]),x["vid"]))
    shipping=cj_freight.get(shop,client,v,config)
    calculation=cj_safety.safe_quote(v,cj_freight.config_for(config,shipping),usd_rate())
    _,size,color=cj_approval.options(v,data["title"])
    return shop.send(shop.admin,"🧪 CJ narx sinovi (maxfiy)\n"+data["title"]+
        "\n"+color+" · "+size+" · "+v.get("sku",v["vid"])+
        "\nMahsulot: $"+v["usd"]+" · "+v["grams"]+" g (CJ qadoq chegarasi bilan)"+
        "\nXitoy ichki: $"+shipping["usd"]+" · "+shipping["method"]+
        "\nDTD AVIA: $"+config["cargo"]+"/kg · ustama "+config["margin"]+"% · zaxira 12%"+
        "\nOddiy tannarx: "+shop.money(calculation["normal"])+
        "\nZaxirali tannarx: "+shop.money(calculation["high"])+
        "\nTavsiya sotuv narxi: "+shop.money(calculation["sale"])+
        "\nMavjudlik va aniq manzil xariddan oldin tekshiriladi. E’lon, buyurtma va to‘lov qilinmadi.")

def admin_command(shop, cmd, arg, source):
    client=getattr(shop,"_cj",None)
    if client is None: client=shop._cj=Client()
    if isinstance(client,Client): client.background=False; client.owner_link=None
    try:
        if cmd=="/cjauto": return auto_settings(shop,arg)
        if cmd=="/cjquote":
            if not PID.fullmatch(arg): return shop.send(shop.admin,"/cjquote CJ_ID")
            return quote_probe(shop,client,arg)
        if cmd=="/cjtest":
            return shop.send(shop.admin,draft_message(run_probe(shop,client)))
        if cmd=="/cjsearch":
            if not arg or len(arg)>100: return shop.send(shop.admin,"/cjsearch hoodie")
            items=client.search(arg)
            return shop.send(shop.admin, "\n".join(f'{p["id"]} · {text(p.get("nameEn"),85)} · ${text(p.get("sellPrice"),40)}' for p in items)
                             +"\n\n/cjimport CJ_ID" if items else "Mahsulot topilmadi.")
        if cmd=="/cjimport":
            if not PID.fullmatch(arg): return shop.send(shop.admin,"/cjimport CJ_ID")
            import cj_ai
            previous=json.loads(shop.setting("cj:draft:"+arg,"{}"))
            data=client.detail(arg)
            data["season"]=previous.get("season",cj_ai.season(shop))
            data["audience"]=previous.get("audience",cj_ai.audience(shop))
            if previous.get("ai",{}).get("fingerprint")==cj_ai.fingerprint(data):
                data["ai"]=previous["ai"]
            save_draft(shop,data)
            return shop.send(shop.admin,draft_message(data))
        if cmd=="/cjpublish":
            parts=[x.strip() for x in arg.split("|")]
            if len(parts)!=10:
                return shop.send(shop.admin,"/cjpublish PID | VID | O‘zbekcha nom | toifa | o‘lcham | rang | USD kursi | DTD $/kg | Xitoy ichki $ | foyda %\nFaqat tasdiqlangan tariflar bilan.")
            pid,vid,title,category,size,color,fx,cargo,domestic,margin=parts
            if not PID.fullmatch(pid) or not PID.fullmatch(vid) or not 1<=len(title)<=85 or category not in CATEGORIES or not 1<=len(size)<=30 or not 1<=len(color)<=30:
                raise CJError("ID, nom, toifa, o‘lcham va rangni tekshiring.")
            import cj_approval
            config=cj_approval.tariff(shop)
            if any(number(a)!=number(b) for a,b in ((cargo,config['cargo']),(margin,config['margin']),(fx,usd_rate()))):
                raise CJError("Tasdiqlangan tarif yoki joriy USD kursi mos emas. /cjreview")
            key="cj:published:"+vid
            if shop.setting(key): return shop.send(shop.admin,"Bu CJ varianti avval e’lon qilingan.")
            data=client.detail(pid)
            variant=next((v for v in data["variants"] if v["vid"]==vid),None)
            if not variant: raise CJError("Xitoy omboridagi variant topilmadi.")
            exact=cj_approval.options(variant,data["title"])
            if exact != (category,size.upper(),color):
                raise CJError("CJ variantining aniq rangi va o‘lchami mos emas.")
            import cj_freight
            freight=cj_freight.get(shop,client,variant,config)
            if number(domestic)!=number(freight["usd"]): raise CJError("CJ ichki narxi o‘zgargan: $"+freight["usd"]+". /cjreview orqali avtomatik hisoblang.")
            price=__import__("cj_safety").sale_price(variant,cj_freight.config_for(config,freight),fx)
            photo=None
            if variant["photo"]:
                response=shop.api.call("sendPhoto",chat_id=shop.admin,photo=variant["photo"],caption="CJ rasmi · "+title)
                photos=response.get("photo") or []
                if photos: photo=photos[-1].get("file_id")
            if not photo: raise CJError("Rasm Telegram orqali olinmadi. Mahsulot e’lon qilinmadi.")
            # Use explicit ID on hosted instance, just like /add. No duplicate source IDs.
            product_id=source if shop.relay else None
            post="queued" if shop.setting("autopost")=="on" and shop.sync else "off"
            with shop.db:
                if shop.setting(key): return shop.send(shop.admin,"Bu variant avval e’lon qilingan.")
                if product_id is None:
                    cur=shop.db.execute("INSERT INTO products(title,price,sizes,colors,photo,category,post) VALUES(?,?,?,?,?,?,?) RETURNING id",
                        (title,price,json.dumps([size]),json.dumps([color]),photo,category,post))
                else:
                    cur=shop.db.execute("INSERT INTO products(id,title,price,sizes,colors,photo,category,post,source) VALUES(?,?,?,?,?,?,?,?,?) RETURNING id",
                        (product_id,title,price,json.dumps([size]),json.dumps([color]),photo,category,post,source))
                ident=cur.fetchone()["id"]
                shop.db.execute("INSERT INTO settings VALUES(?,?)",(key,str(ident)))
                shop.db.execute("INSERT INTO settings VALUES(?,?)",("cj:product:"+str(ident),json.dumps({"pid":pid,"vid":vid,"supplier":variant,"name":data["title"],"sku":data.get("sku",""),"exchange":fx,"cargo":cargo,"domestic":freight["usd"],"margin":margin,"shipping":{vid:freight}})))
            return shop.send(shop.admin,f"Mahsulot #{ident} katalogga qo‘shildi: {shop.money(price)}. Kanal: "+("navbatda" if post=="queued" else "o‘chiq")+".",reply_markup=shop.post_product_keys(ident),screen=True)
    except CJError as exc:
        return shop.send(shop.admin,str(exc))

