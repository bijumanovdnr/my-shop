"""Conservative, deterministic estimates and evidence ranking; zero API calls."""
from decimal import Decimal, ROUND_CEILING
import re
from html import unescape
import cj_import as cj

D = Decimal
RESERVE_PERCENT = D('12')
QUOTE_TTL = 1800

def ceil_to(n, unit):
    return int((n / unit).to_integral_value(rounding=ROUND_CEILING) * unit)

def safe_quote(v, config, fx):
    cost, grams, domestic, cargo, rate, margin = map(cj.number, (
        v['usd'], v['grams'], config['domestic'], config['cargo'], fx, config['margin']))
    if not cost or not grams or not cargo or not rate or margin > 500:
        raise cj.CJError('Tarif, kurs, narx yoki vazn yetishmaydi.')
    # CJ already supplies the upper packed-weight bound. Round once to a gram,
    # use the actual selected tariff, and apply ONE reserve to total cost.
    billable = D(ceil_to(grams,D(1)))
    fee = cj.number(config.get('fee_percent','0'))
    if fee>100: raise cj.CJError('Konvertatsiya foizini tekshiring.')
    conversion = (cost+domestic)*rate*fee/100
    normal = (cost+domestic+billable/1000*cargo)*rate+conversion
    high = normal*(1+RESERVE_PERCENT/100)
    minimum = ceil_to(high+D(1),D(1000))
    sale = max(minimum, ceil_to(high*(1+margin/100), D(1000)))
    if sale>999999999: raise cj.CJError('Hisoblangan narx chegaradan tashqarida.')
    return {'normal':ceil_to(normal,D(1)), 'high':ceil_to(high,D(1)), 'billable':int(billable),
            'cargo':str(cargo), 'domestic':str(domestic), 'minimum':minimum,
            'sale':sale, 'profit':sale-ceil_to(high,D(1)),
            'reserve_percent':str(RESERVE_PERCENT),'fee_percent':str(fee),'fee_uzs':ceil_to(conversion,D(1))}


def sale_price(v, config, fx): return safe_quote(v,config,fx)['sale']

# Local estimates are for prioritization only; exact supplier freight still
# controls prices and publishing. The budget is a preference, never a cutoff.
TARGET_MIN, TARGET_MAX = 150000, 350000

def estimated_grams(title):
    n=title.casefold()
    for pattern,grams in (
        (r'palto|puffer jacket|wool coat|trench|overcoat|\bcoat\b',2000),
        (r'kurtka|jacket|bomber|blazer|plash',1300),
        (r'komplekt|kostyum|tracksuit|\bset\b',1600),
        (r'oyoq kiyim|krossov|etik|boots?|sneakers?|shoes?|loafers?',1400),
        (r'shim|jins|jeans?|trousers?|pants?',900),
        (r'sviter|svitshot|hudi|hoodie|sweater|cardigan|kardigan|knit|pullover',800),
        (r'futbolka|polo|t-shirt|shirt|ko[‘’ʻ\x27]ylak|shorts?',500),
        (r'kepka|shapka|beanie|scarf|belt|watch|soat',400)):
        if re.search(pattern,n): return grams
    return 1000

def budget_config(shop):
    import json
    old=json.loads(shop.setting('cj:tariff','{}'))
    return {'cargo':shop.setting('cj:cargo:rate') or old.get('cargo') or '9.49',
            'margin':shop.setting('cj:margin') or old.get('margin') or '20',
            'domestic':old.get('domestic') or '2.50'}

def budget_estimate(data,config=None,fx=None):
    cfg=config or {'cargo':'9.49','margin':'20','domestic':'2.50'}
    prices=[]
    for v in data.get('variants',[]):
        try: prices.append(safe_quote(v,cfg,fx or '12500')['sale'])
        except (cj.CJError,KeyError): continue
    # Common price for a group is based on its highest-cost variant.
    return max(prices) if prices else None

def budget_band(price):
    if price is None: return (3,0)
    if TARGET_MIN<=price<=TARGET_MAX: return (0,0)
    if price<TARGET_MIN: return (1, TARGET_MIN-price)
    return (2,price-TARGET_MAX)

def budget_rank(data,config=None,fx=None):
    price=budget_estimate(data,config,fx)
    band,distance=budget_band(price)
    return (band, -evidence_rank(data), distance, price or 10**12)

def clean(value, limit):
    if not isinstance(value,str): return ''
    return cj.text(unescape(re.sub(r'<[^>]*>', ' ', value[:16000])),limit)

def evidence(data):
    """Only explicit supplier catalogue descriptions; not independent verification."""
    material=clean(data.get('materialNameEn'),160)
    desc=clean(data.get('description'),700)
    return {k:v for k,v in {'material':material,'description':desc}.items() if v}

def evidence_rank(data):
    blob=' '.join([data.get('title',''),*data.get('evidence',{}).values()]).lower()
    material=bool(re.search(r'\b(cotton|wool|linen|cashmere|polyester|viscose|nylon|denim|rayon|elastane|acrylic|leather|fleece)\b',blob))
    construction=bool(re.search(r'\b(lined|lining|stitched|seam|seams|knit|knitted|woven|gsm|thickened|fabric weight|reinforced|fleece)\b',blob))
    return int(material)+int(construction)

def rank(data, config=None, fx=None):
    """Prefer more evidence, a competitive conservative cost, then seasonal/style fit."""
    prices=[]
    if config and fx:
        for v in data['variants']:
            try: prices.append(safe_quote(v,config,fx)['high'])
            except (cj.CJError, KeyError): pass
    if not prices:
        for v in data['variants']:
            try: prices.append(int((cj.number(v['usd'])+cj.number(v['grams'])/1000*D('9.49'))*D(12500)))
            except (cj.CJError, KeyError): pass
    return (-evidence_rank(data), min(prices, default=10**12),
            -data.get('ai',{}).get('score',0),str(data.get('pid','')))

def published_config(shop, meta):
    """Never replace a saved product-specific freight quote with a lower flat tariff."""
    import json
    legacy=json.loads(shop.setting('cj:tariff','{}'))
    cargo=shop.setting('cj:cargo:rate') or legacy.get('cargo') or meta.get('cargo')
    margin=shop.setting('cj:margin') or legacy.get('margin') or meta.get('margin')
    domestic=meta.get('domestic',legacy.get('domestic'))
    if domestic is None or cargo is None or margin is None:
        raise cj.CJError('CJ tarifini tekshiring.')
    # Keep prior delivery costs as the floor; old published listings retain their
    # saved quote and final checkout is still mandatory.
    domestic=max(cj.number(domestic),cj.number(legacy.get('domestic',domestic))) if not meta.get('shipping') else cj.number(domestic)
    return {'cargo':str(max(cj.number(cargo),cj.number(meta.get('cargo',cargo)))), 'margin':str(margin),'domestic':str(domestic)}

def latest_calc(shop,ident):
    """Recompute locally from last observed supplier values, not an API call."""
    import json
    m=json.loads(shop.setting('cj:product:'+str(ident),'{}'))
    if not m: return None
    watch=json.loads(shop.setting('cj:watch:'+str(ident),'{}')).get('current',{})
    v={**m['supplier']}
    for k in ('usd','grams'):
        for x in m.get('choices',[]): v[k]=str(max(cj.number(v[k]),cj.number(x['variant'][k])))
        if watch.get(k): v[k]=str(max(cj.number(v[k]),cj.number(watch[k])))
    config=published_config(shop,m)
    rate=max(cj.number(m.get('exchange')),cj.number(json.loads(shop.setting('cj:watch:'+str(ident),'{}')).get('exchange',m.get('exchange'))))
    if not rate: raise cj.CJError('CJ kursini tekshiring.')
    return safe_quote(v,config,rate)


def minimum_for_product(shop,ident):
    import json
    bundle=json.loads(shop.setting('cj:bundle:'+str(ident),'{}'))
    if bundle:
        ids=bundle.get('component_ids',[])
        if len(ids) not in (3,4): raise cj.CJError('Komplekt tarkibi noaniq.')
        components=[latest_calc(shop,i) for i in ids]
        if not all(components): raise cj.CJError('Komplekt tannarxi noaniq.')
        high=sum(c['high'] for c in components)
        return high+max((high*10+99)//100,30000)
    calc=latest_calc(shop,ident)
    if calc: return calc['minimum']
    manual=json.loads(shop.setting('manual:supplier:'+str(ident),'{}')).get('quote',{})
    # Manual calculated listings also cannot be edited below their saved reserve.
    return int(manual.get('minimum',0))

