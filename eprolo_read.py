"""Read-only EPROLO adapter, disabled until account quotas and permissions are confirmed."""
import hashlib
import json
import os
import time
import urllib.parse
import urllib.request
from cj_import import NoRedirect, number, CJError

BASE = "https://openapi.eprolo.com/"
ROUTES = frozenset(("eprolo_product_list.html", "get_product_shiping_fees.html"))

def config():
    """A missing or invalid confirmed allowance is intentionally a closed gate."""
    if os.environ.get("EPROLO_READ_CONFIRMED") != "1":
        return None
    try:
        daily=int(os.environ["EPROLO_FREE_DAILY"])
        minute=int(os.environ["EPROLO_FREE_MINUTE"])
        monthly=int(os.environ["EPROLO_FREE_MONTHLY"])
        key=os.environ["EPROLO_API_KEY"]
        secret=os.environ["EPROLO_API_SECRET"]
        if not (key and secret and daily>0 and minute>0 and monthly>0): return None
        # Local ceilings are never higher than the confirmed provider allowance.
        return (key,secret,min(daily,12),min(minute,2),min(monthly,180))
    except (KeyError,ValueError):
        return None

def reserve(db,now,caps):
    daily,minute,monthly=caps
    with db:
        db.execute("INSERT INTO settings VALUES(?,?) ON CONFLICT(key) DO NOTHING",("eprolo:reads","[]"))
        row=db.execute("SELECT value FROM settings WHERE key='eprolo:reads' FOR UPDATE").fetchone()
        used=[t for t in json.loads(row["value"]) if t>now-31*86400]
        if len(used)>=monthly or sum(t>now-86400 for t in used)>=daily or sum(t>now-60 for t in used)>=minute:
            return False
        db.execute("UPDATE settings SET value=? WHERE key=?",(json.dumps(used+[now]),"eprolo:reads"))
        return True

class Client:
    def __init__(self,db):
        self.db=db
        self.opener=urllib.request.build_opener(NoRedirect())
    def request(self,route,params):
        if route not in ROUTES: raise CJError("EPROLO: faqat katalog va yetkazish ma’lumotlarini o‘qish mumkin.")
        cfg=config()
        if not cfg: raise CJError("EPROLO: bepul limit tasdiqlanmaguncha API o‘chiq.")
        now=time.time()
        if not reserve(self.db,int(now),cfg[2:]): raise CJError("EPROLO: ichki bepul limit tugadi.")
        key,secret=cfg[:2]
        timestamp=str(int(now*1000))
        sign=hashlib.md5((key+timestamp+secret).encode()).hexdigest()
        query=urllib.parse.urlencode(dict(params,sign=sign,timestamp=timestamp))
        req=urllib.request.Request(BASE+route+"?"+query,headers={"apiKey":key,"Accept":"application/json"})
        try:
            with self.opener.open(req,timeout=12) as response:
                raw=response.read(4_000_001)
                if len(raw)>4_000_000: raise ValueError()
                obj=json.loads(raw)
            if not isinstance(obj,dict) or str(obj.get("code"))!="0": raise ValueError()
        except Exception:
            raise CJError("EPROLO: so‘rov rad etildi yoki javob noaniq.") from None
        return obj.get("data")
    def catalogue(self,page=1):
        if type(page) is not int or not 1<=page<=100000: raise ValueError("Invalid page")
        data=self.request("eprolo_product_list.html",{"page":page})
        if not isinstance(data,list): raise CJError("EPROLO katalog javobi noaniq.")
        return data
    def china_freight(self,pid,vid):
        data=self.request("get_product_shiping_fees.html",{"productid":pid,"variantId":vid,"countrycode":"CN"})
        if not isinstance(data,dict): raise CJError("EPROLO ichki jo‘natma tasdiqlanmadi.")
        options=[]
        for row in data.get("variantlist") or []:
            if str(row.get("id"))!=str(vid) or str(row.get("productid"))!=str(pid): continue
            for group in row.get("logistics_cost_list") or []:
                for cost in group.get("cost_list") or []:
                    if cost.get("countrycode")=="CN" and cost.get("ship_method") and cost.get("cost") is not None:
                        try: options.append((number(cost["cost"]),str(cost["ship_method"])))
                        except CJError: pass
        if not options: raise CJError("EPROLO: Xitoy ichki jo‘natma narxi tasdiqlanmadi.")
        return min(options)
