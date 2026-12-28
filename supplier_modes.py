"""Supplier-specific acquisition and pricing. No supplier or AI API calls here."""
import re
from urllib.parse import urlsplit
from decimal import Decimal
import cj_import as cj
import cj_safety

SOURCES = ('CJdropshipping','EPROLO','Pinduoduo','Panda Market','Erkin')

def identify(text):
    """Recognize only official host families for automatic URL dispatch."""
    t=(text or '').strip().casefold()
    if t.startswith('https://'):
        try:
            p=urlsplit(t)
            if p.username or p.password or p.port not in (None,443): return SOURCES[4]
            h=p.hostname or ''
        except ValueError: return SOURCES[4]
        for domain,source in [('cjdropshipping.com',SOURCES[0]),('eprolo.com',SOURCES[1]),('pinduoduo.com',SOURCES[2]),('yangkeduo.com',SOURCES[2])]:
            if h==domain or h.endswith('.'+domain): return source
        return SOURCES[4]
    for source in SOURCES:
        if t.split('|',1)[0].strip()==source.casefold(): return source
    if t in ('pdd','拼多多'): return SOURCES[2]
    return SOURCES[4]

def link(text):
    for url in re.findall(r'https://[^\s|<>]+',text or ''):
        try:
            p=urlsplit(url)
            if p.hostname and '.' in p.hostname and not p.username and not p.password and p.port in (None,443) and len(url)<=450:
                return url
        except ValueError: pass
    return ''

def category(name):
    n=name.casefold()
    for pattern,cat in (
        (r'komplekt|kostyum|tracksuit|\bset\b|\blook\b','look'),
        (r'shim|jins|jeans?|trousers?|pants?|shorts?|jogger','pastki'),
        (r'oyoq kiyim|krossov|etik|boots?|sneakers?|shoes?|loafers?','oyoq'),
        (r'palto|kurtka|jacket|coat|blazer|bomber|sviter|sweater|hoodie|hudi|xudi|svitshot|polo|futbolka|shirt|ko[‘’ʻ\x27]ylak|cardigan|kardigan|pullover|knit','ustki'),
    ):
        if re.search(pattern,n): return cat
    return 'boshqa'

def source_for_link(source,url):
    actual=identify(url)
    if source in SOURCES[:3] and url and actual!=source:
        raise cj.CJError('Havola tanlangan platformaga tegishli emas.')
    if source in SOURCES[3:] and url and actual in SOURCES[:3]:
        raise cj.CJError('Havola boshqa platformaga tegishli. Manbani to‘g‘ri tanlang.')

def manual(shop, source, body, name):
    import admin_ui
    if source==SOURCES[2]: return admin_ui.pinduoduo_quote(shop,body,name)
    parts=body.replace(',','.').split()
    if source==SOURCES[1] and parts and parts[0].upper() not in ('USD','CNY'):
        # Price in USD; optional actual China shipping and actual weight.
        if len(parts) not in (1,2,3): raise cj.CJError('EPROLO narxi dollarda, masalan: 9.78. Ixtiyoriy: 9.78 1.78 580.')
        cost=cj.number(parts[0])
        domestic=cj.number(parts[1]) if len(parts)>1 else cj.number(shop.setting('supplier:eprolo:domestic','5'))
        grams=cj.number(parts[2]) if len(parts)>2 else admin_ui.pinduoduo_estimated_grams(name)
        q=admin_ui.manual_quote(shop,f'USD {cost} {domestic} {grams}')
        return {**q,'quick_source':source,'weight_estimated':len(parts)<3,'shipping_estimated':len(parts)<2}
    if source==SOURCES[4] and len(parts)==1:
        # Explicit all-in cost in UZS, not a fictitious logistics quote.
        cost=cj.number(parts[0])
        if not cost: raise cj.CJError('Jami tannarx musbat bo‘lsin.')
        margin=cj.number(shop.setting('cj:margin') or '20')
        if margin>500: raise cj.CJError('Ustamani tekshiring.')
        high=cost*(1+cj_safety.RESERVE_PERCENT/100)
        minimum=cj_safety.ceil_to(high+1,Decimal(1000))
        sale=max(minimum,cj_safety.ceil_to(high*(1+margin/100),Decimal(1000)))
        if sale>999999999: raise cj.CJError('Hisoblangan narx chegaradan tashqarida.')
        return {'normal':cj_safety.ceil_to(cost,Decimal(1)),'high':cj_safety.ceil_to(high,Decimal(1)),'sale':sale,'minimum':minimum,'profit':sale-cj_safety.ceil_to(high,Decimal(1)),'reserve_percent':'12','fee_percent':'0','fee_uzs':0,'currency':'UZS','cost':str(cost),'shipping':'0','grams':'0','base_cargo':'0','markup':str(margin),'quick_source':source,'all_in':True}
    if source not in (SOURCES[3],SOURCES[4]): return admin_ui.manual_quote(shop,body)
    quick=source==SOURCES[3] and len(parts) in (1,2,3)
    if quick:
        # Panda uses its own AVIA tariff, not DTD. Domestic allowance is an
        # estimate based on the provided checkout example, never a real quote.
        cost=cj.number(parts[0])
        domestic=cj.number(parts[1]) if len(parts)>1 else cj.number(shop.setting('supplier:panda:domestic','15000'))
        grams=cj.number(parts[2]) if len(parts)>2 else admin_ui.pinduoduo_estimated_grams(name)
        cargo=cj.number(shop.setting('supplier:panda:cargo','8.9'))
    else:
        if len(parts) not in (4,5): raise cj.CJError('Narx, ichki logistika (so‘m), vazn (g), kargo ($/kg). Masalan: 150960 11100 700 8.90')
        cost,domestic,grams,cargo=map(cj.number,parts[:4])
    if not cost or not 1<=grams<=100000 or not cargo: raise cj.CJError('Narx, vazn va kargo musbat bo‘lsin.')
    try: fx=cj.number(parts[4] if len(parts)==5 else admin_ui.currency_rates(shop)['USD'])
    except Exception: raise cj.CJError('Kurs hozir olinmadi. Keyinroq qayta urinib ko‘ring.') from None
    if not 1000<fx<100000: raise cj.CJError('Dollar kursini tekshiring.')
    margin=shop.setting('cj:margin') or '20'
    q=cj_safety.safe_quote({'usd':cost/fx,'grams':grams},{'domestic':domestic/fx,'cargo':cargo,'margin':margin,'fee_percent':0},fx)
    return {**q,'currency':'UZS','cost':str(cost),'shipping':str(domestic),'grams':str(grams),'usd_rate':str(fx),'base_cargo':str(cargo),'markup':str(margin),**({'quick_source':source,'weight_estimated':len(parts)<3,'shipping_estimated':len(parts)<2} if quick else {})}

def prompt(source):
    return {
        SOURCES[1]: 'EPROLO · Faqat kiyim narxini dollarda yozing (9.78). Yetkazish va vazn taxmin qilinadi.',
        SOURCES[2]: 'Pinduoduo · Faqat kiyim narxini yuanda yozing (39.8). Xizmat 2 yuan, DTD kargo avtomatik.',
        SOURCES[3]: 'Panda · Faqat kiyim narxini so‘mda yozing (150960). Panda AVIA va ichki yetkazish taxmini avtomatik.',
        SOURCES[4]: 'Erkin · Yetkazish bilan birga jami tannarxni so‘mda yozing (150000). Ustama avtomatik.',
    }.get(source)

def assumptions(q):
    if q.get('all_in'): return 'Jami tannarx (yetkazish kiritilgan): '+q['cost']+' so‘m.'
    if q.get('pdd_quick'): return f"Xizmat 2 yuan · ichki yetkazish 0 yuan · {q['grams']} g ({'taxminiy' if q['weight_estimated'] else 'kiritilgan'})."
    if q.get('quick_source'):
        return f"Ichki yetkazish: {q['shipping']} {q['currency']}"+(' (taxmin)' if q['shipping_estimated'] else '')+f" · {q['grams']} g"+(' (taxmin)' if q['weight_estimated'] else '')+f" · Kargo ${q['base_cargo']}/kg."
    return ''
