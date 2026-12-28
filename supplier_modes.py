"""Supplier-specific manual inputs; no external supplier calls or purchases."""
import re
from urllib.parse import urlsplit
from decimal import Decimal, ROUND_CEILING
import cj_import as cj
import cj_safety

SOURCES = ('CJdropshipping','EPROLO','Pinduoduo','Panda Market','Erkin')
def identify(text):
    t=text.casefold()
    if 'cjdropshipping' in t: return SOURCES[0]
    if 'eprolo' in t: return SOURCES[1]
    if 'pinduoduo' in t or 'yangkeduo' in t or '拼多多' in t or t.strip()=='pdd': return SOURCES[2]
    if 'panda' in t: return SOURCES[3]
    return SOURCES[4]

def link(text):
    for url in re.findall(r'https://[^\s|<>]+',text or ''):
        try:
            p=urlsplit(url)
            if p.hostname and '.' in p.hostname and not p.username and not p.password and len(url)<=450:
                return url
        except ValueError: pass
    return ''

def manual(shop, source, body, name):
    import admin_ui
    if source==SOURCES[2]: return admin_ui.pinduoduo_quote(shop,body,name)
    if source not in (SOURCES[3],SOURCES[4]): return admin_ui.manual_quote(shop,body)
    # UZS product + internal logistics + packed grams + USD/kg (explicit).
    parts=body.replace(',','.').split()
    if len(parts) not in (4,5):
        raise cj.CJError("Narx, ichki logistika (so‘m), vazn (g), kargo ($/kg) va ixtiyoriy dollar kursini yozing. Masalan: 150960 11100 700 8.90")
    cost,domestic,grams,cargo=map(cj.number,parts[:4])
    if not cost or not 1<=grams<=100000 or not cargo: raise cj.CJError("Narx, vazn va kargo musbat bo‘lsin.")
    try: fx=cj.number(parts[4] if len(parts)==5 else admin_ui.currency_rates(shop)['USD'])
    except Exception: raise cj.CJError("Dollar kursini 5-raqam qilib kiriting.") from None
    if not 1000<fx<100000: raise cj.CJError('Dollar kursini tekshiring.')
    margin=shop.setting('cj:margin') or '20'
    q=cj_safety.safe_quote({'usd':cost/fx,'grams':grams},{'domestic':domestic/fx,'cargo':cargo,'margin':margin,'fee_percent':0},fx)
    return {**q,'currency':'UZS','cost':str(cost),'shipping':str(domestic),'grams':str(grams),'usd_rate':str(fx),'base_cargo':str(cargo),'markup':str(margin)}

def prompt(source):
    if source==SOURCES[3]:
        return "Panda: narx + ichki logistika (so‘m), vazn (g), Panda kargo ($/kg). Masalan: 150960 11100 700 8.90. AVTO 5.88; amaldagi tarifni tekshiring."
    if source==SOURCES[4]: return "Erkin: mahsulot narxi, ichki logistika (so‘m), vazn (g), kargo ($/kg). Masalan: 100000 0 500 9.49. Dollar kursini ixtiyoriy 5-raqam qilib yozing."
    return None
