"""Owner-only CJ review, frozen quote, exact supplier variant and public-post queue."""
import json
import hashlib
import re
import secrets
import time
import cj_ai
import cj_import as cj
import cj_safety as safety
import cj_freight as freight

COLORS={'black':'Qora','white':'Oq','beige':'Bej','brown':'Jigarrang','coffee':'Qahvarang','gray':'Kulrang','grey':'Kulrang','dark gray':'To‘q kulrang','dark grey':'To‘q kulrang','light gray':'Och kulrang','navy':'To‘q ko‘k','navy blue':'To‘q ko‘k','blue':'Ko‘k','green':'Yashil','khaki':'Xaki','cream':'Krem','apricot':'O‘rik rang','red':'Qizil','burgundy':'Bordo','pink':'Pushti','yellow':'Sariq','camel':'Tuya rang','off white':'Sutrang','ivory':'Sutrang','black color':'Qora'}
COLORS.update(**{'dark brown':'To‘q jigarrang','light brown':'Och jigarrang','light beige':'Och bej','dark coffee':'To‘q qahvarang','coffee color':'Qahvarang','brown color':'Jigarrang','gray color':'Kulrang','grey color':'Kulrang','beige color':'Bej'})
COLORS.update(silver='Kumush',gold='Oltin',**{'rose gold':'Pushti oltin'})
TTL=1800

def category(name):
    n=name.casefold()
    if re.search(r'\b(boots?|shoes?|loafers?|sneakers?|sandals?|slides?|slippers?|flip[ -]flops?|moccasins?|derbies|trainers?)\b',n): return 'oyoq'
    if re.search(r'\b(trousers?|pants?|jeans?|shorts?|skirts?)\b',n): return 'pastki'
    if re.search(r'\b(dresses|dress|blouses?|blazers?|coats?|jackets?|sweaters?|hoodies?|shirts?|t-shirts?|polo|cardigans?|pullovers?|knitwear|vests?|trench|sweatshirts?)\b',n): return 'ustki'
    if re.search(r'\b(handbags?|watches|watch|wristwatches|wristwatch|necklaces?|chains?|bracelets?|pendants?|earrings?|bags?|belts?|scarves|scarf|hats?|caps?|beanies?|gloves?|socks?|sunglasses|crossbody bags?)\b',n): return 'boshqa'
    return None

def options(variant, name):
    cat=category(name)
    if not cat: return None
    # Only exact, explicitly supplied size/color pairs; do not guess.
    value=variant.get('option','').strip().casefold()
    # Accept exact size/color labels separated by whitespace or common CJ delimiters.
    # Reject ambiguous or compound variants; never infer a missing color or size.
    if cat=='boshqa' and value in COLORS and re.search(r'watch|sunglasses|necklace|chain|bracelet|bag|pendant|earring',name.casefold()):
        return cat,'O‘lcham ko‘rsatilmagan',COLORS[value]
    matches=set()
    for split in re.finditer(r'[-,;/|_]+|\s+',value):
        left=value[:split.start()].strip(' -_,;/|')
        right=value[split.end():].strip(' -_,;/|')
        for size,color in ((left,right),(right,left)):
            size=re.sub(r'\s+',' ',size)
            color=re.sub(r'[-_\s]+',' ',color)
            if (re.fullmatch(r'(?:xxs|xs|s|m|l|xl|xxl|xxxl|[2-8]xl)',size) or
                (cat in ('pastki','oyoq') and re.fullmatch(r'[2-5][0-9]',size) or cat=='oyoq' and re.fullmatch(r'eu ?[2-5][0-9](?:[.]5)?',size) or cat=='boshqa' and re.fullmatch(r'\d{1,3} ?(?:cm|mm)',size) or cat=='boshqa' and size in ('one size','onesize','free size','one-size','one size fits all','universal'))) and color in COLORS:
                matches.add((cat,size.upper(),COLORS[color]))
    return next(iter(matches)) if len(matches)==1 else None

def reject_key(pid): return 'cj:rejected:'+pid

def manual_fingerprint(data):
    body=[data["pid"],data["title"],sorted(data.get("variants",[]),key=lambda v:v["vid"]),sorted(data.get("photos",[]))]
    return hashlib.sha256(json.dumps(body,sort_keys=True,ensure_ascii=False).encode()).hexdigest()

def review(d):
    return d.get("manual_review") or d["ai"]

def manual_draft(shop,pid):
    raw=shop.setting("cj:manual:draft:"+pid) or shop.setting("cj:manual","{}")
    return json.loads(raw)

def select_client(shop,pid=None):
    client=getattr(shop,'_cj',None)
    if client is None: client=shop._cj=cj.Client()
    if isinstance(client,cj.Client):
        client.background=False
        client.owner_link=pid
    return client

def candidate(shop,pid,manual=False,owner=False):
    if shop.setting(reject_key(pid)): raise cj.CJError('Bu mahsulot rad etilgan. Qayta tavsiya qilinmaydi.')
    if manual:
        d=manual_draft(shop,pid)
        if d.get("pid")!=pid or d.get("expires",0)<time.time() or d.get("manual_review",{}).get("fingerprint")!=manual_fingerprint(d):
            raise cj.CJError("CJ link qoralamasi eskirgan. Mahsulot havolasini qayta yuboring.")
        return d
    data=json.loads(shop.setting('cj:draft:'+pid,'{}'))
    if owner:
        if not data or data.get('season')!=cj_ai.season(shop) or not cj_ai.matches(data,shop) or (data.get('updated') and data['updated']<time.time()-cj.DRAFT_RETENTION):
            raise cj.CJError('Qoralama eskirgan. Tavsiyalarni qayta oching.')
        if data.get('ai',{}).get('fingerprint')!=cj_ai.fingerprint(data):
            data['manual_review']={'title':manual_title(data['title']),'description':'CJ katalogidan tanlangan mahsulot. Mavjudligi buyurtmadan oldin tekshiriladi.','fingerprint':cj_ai.fingerprint(data)}
        return data
    if not data or cj_ai.conflict(data) or data.get('season')!=cj_ai.season(shop) or data.get('ai',{}).get('score',0)<70 or not cj_ai.matches(data,shop) or data.get('ai',{}).get('fingerprint')!=cj_ai.fingerprint(data) or shop.setting(reject_key(pid)):
        raise cj.CJError('Tavsiya eskirgan yoki rad etilgan. AI tavsiyalarini qayta oching.')
    return data

def token(shop, payload,ttl=TTL):
    ident=str(secrets.randbelow(9*10**16)+10**16)
    shop.set_setting('cj:approval:'+ident,json.dumps({**payload,'expires':int(time.time())+ttl},ensure_ascii=False))
    return ident

def get_token(shop,ident,kind):
    value=json.loads(shop.setting('cj:approval:'+str(ident),'{}'))
    if value.get('kind')!=kind or value.get('expires',0)<int(time.time()):
        raise cj.CJError('Tugma eskirgan. /cjreview orqali yangidan oching.')
    return value

def eligible(shop,d):
    return [v for v in d.get('variants',[]) if v.get('photo') and options(v,d['title']) and not shop.setting('cj:published:'+v['vid'])]

def visible_drafts(shop):
    report=json.loads(shop.setting('cj:batch','{}'))
    rows=[]
    if report.get('season')==cj_ai.season(shop):
        for pid in report.get('products',{}):
            try: rows.append(candidate(shop,pid,owner=True))
            except cj.CJError: continue
    return rows

def draft_status(shop,d):
    r=review(d)
    score=r.get('score')
    if shop.setting(reject_key(d['pid'])): return '🚫 Siz rad etgansiz'
    if not eligible(shop,d):
        if d.get('variants') and all(shop.setting('cj:published:'+v['vid']) for v in d['variants']): return '📦 Katalogda'
        return '⚠️ Variant tekshiruvi'
    if score is None: return '⏳ AI baholanmagan'
    if score<70 or cj_ai.conflict(d): return f'⚠️ {score}/100 · AI saralashidan o‘tmadi'
    return f'✅ {score}/100 · Tavsiya'

def product_token(shop,d,order=None):
    return token(shop,{'kind':'product','pid':d['pid'],'fingerprint':review(d)['fingerprint'],'owner':True,'order':order or []})

def ordered_drafts(shop):
    all_rows=visible_drafts(shop)
    ready=[d for d in all_rows if draft_status(shop,d).startswith('✅')]
    report=json.loads(shop.setting('cj:batch','{}'))
    config=safety.budget_config(shop)
    def priority(d):
        price=safety.budget_estimate(d,config,report.get('fx'))
        return (safety.budget_band(price)[0], category(d['title'])=='boshqa',
                shop.setting(reject_key(d['pid']))=='yes', not bool(eligible(shop,d)),
                not draft_status(shop,d).startswith('✅'),
                safety.budget_rank(d,config,report.get('fx')),cj_ai.preference(shop,d))
    all_rows.sort(key=priority)
    ready.sort(key=priority)
    return all_rows,ready

def list_reviews(shop,page=0):
    now=int(time.time())
    cj.prune_drafts(shop,now)
    rows,ready=ordered_drafts(shop)
    report=json.loads(shop.setting('cj:batch','{}'))
    scored=sum('score' in review(d) for d in rows)
    pending=len(rows)-scored
    limit=7 if any(category(d['title'])=='boshqa' for d in ready) else 6
    pages=max(1,(len(rows)+limit-1)//limit)
    page=max(0,min(page,pages-1))
    buttons=[]
    from cj_bundle import proposals
    looks=proposals(shop,ready)
    if page==0:
        for n,look in enumerate(looks,1):
            t=token(shop,{'kind':'look','items':look})
            buttons.append((shop.button('✨ Obraz '+str(n)+' · '+('Erkaklar' if look[0]['audience']=='men' else 'Ayollar')+' · '+look[0]['size']+'/'+look[2]['size'],f'cjlook:{t}'),))
    order=[d['pid'] for d in rows]
    for d in rows[page*limit:(page+1)*limit]:
        status=draft_status(shop,d)
        estimate=safety.budget_estimate(d,safety.budget_config(shop),report.get('fx'))
        price_label=f'~{estimate//1000} ming · ' if estimate else ''
        buttons.append((shop.button(f"{price_label}{status} · {review(d)['title']}"[:63],f'cjview:{product_token(shop,d,order)}'),))
    nav=[]
    if page: nav.append(shop.button('‹ Oldingi',f'cjlist:{page-1}'))
    if page+1<pages: nav.append(shop.button('Keyingi ›',f'cjlist:{page+1}'))
    if nav: buttons.append(tuple(nav))
    buttons.append((shop.button('🔎 Yangi qidiruv','manage:44'),))
    buttons.append((shop.button('📋 Birgalikda tasdiqlash','manage:17'),))
    buttons.append((shop.button('‹ AI va import','manage:26'),))
    filtered=len(rows)-len(ready)
    summary=f"Topilgan: {len(rows)} · AI baholagan: {scored}\nTavsiya: {len(ready)} · Komplekt: {len(looks)}\nAI baholanmagan: {pending} · Boshqa holatlar: {filtered}\nAI limiti: {cj_ai.budget_status(shop,now)}"
    if report.get('searched') is not None: summary+=f"\nOxirgi CJ qidiruv ro‘yxati: {report['searched']} ta natija; yuklangan qoralamalarning hammasi ko‘rsatiladi."
    summary+='\n'+cj_ai.status_line(shop,now)+"\n\n📊 Bepul limitlar\n"+cj.limit_status(shop,now)
    if not ready: summary+='\nAI bo‘yicha tayyor tavsiya yo‘q.'
    if rows:
        summary+=f"\nSahifa {page+1}/{pages} · Har bir mahsulotni ochib, keyingisiga o‘ting. 150–350 ming so‘mlik taxminiy narx ustuvor; qimmatlari ham ko‘rinadi. Ko‘rish bepul API limitini sarflamaydi."
    else: summary+='\nHozir saqlangan qoralama yo‘q.'
    return shop.send(shop.admin,'🤖 AI tavsiyalari · '+cj_ai.SEASONS[cj_ai.season(shop)][0]+'\n\n'+summary,reply_markup=shop.keys(*buttons))

def remaining_calls(shop,manual=True):
    now=int(time.time())
    return max(0,(cj.MAX_CJ_CALLS if manual else cj.MAX_CJ_BACKGROUND)-len(cj.call_history(shop,now)))

def whole_variants(shop,d):
    vs=eligible(shop,d)
    if not vs: raise cj.CJError("Aniq rang, o‘lcham va rasmli yangi variant topilmadi.")
    pairs=[options(v,d['title'])[1:] for v in vs]
    sizes=list(dict.fromkeys(s for s,c in pairs))
    colors=list(dict.fromkeys(c for s,c in pairs))
    if len(vs)>cj.MAX_CJ_CALLS-5 or len(colors)>10 or len(sizes)>10:
        raise cj.CJError("Bu mahsulot bitta e’lon uchun amaldagi bepul so‘rov yoki 10 rang/10 razmer chegarasidan katta. Bo‘lib e’lon qilinmaydi.")
    if len(set(pairs))!=len(vs):
        raise cj.CJError("CJ bir xil rang/razmer uchun bir nechta turli variant qaytardi. Aniq variantlarni tekshiring.")
    return vs,sizes,colors

def missing_calls(shop,vs):
    config=tariff(shop)
    return sum(freight.cached(shop,v,config) is None for v in vs)

def wait_whole(shop,d,vs,sizes,colors,manual=True,owner=False):
    count=len(vs)
    remaining=remaining_calls(shop,manual)
    now=int(time.time())
    used=sorted(t for t in json.loads(shop.setting("cj:all:calls","[]")) if t>now-86400)
    required=max(0,len(used)+missing_calls(shop,vs)+5-(cj.MAX_CJ_CALLS if manual else cj.MAX_CJ_BACKGROUND))
    eta=""
    if 0<required<=len(used):
        from datetime import datetime,timezone,timedelta
        when=datetime.fromtimestamp(used[required-1]+86401,tz=timezone(timedelta(hours=5)))
        eta="\nTaxminiy qayta urinish: "+when.strftime("%d.%m %H:%M")+" (Toshkent vaqti)."
    ident=token(shop,{'kind':'wholewait','pid':d['pid'],'fingerprint':review(d)['fingerprint'],'manual':manual,'owner':owner},ttl=7*86400)
    if manual: shop.set_setting('cj:manual:wait:'+d['pid'],ident)
    caption=f"🔗 {review(d)['title']}\n📏 {', '.join(sizes)}\n🎨 {', '.join(colors)}\n{count} ta variant · bitta e’lon\nCJ bepul limitida {remaining} ta so‘rov qoldi. Barchasini narxlash uchun yetarli zaxira kerak. Qoralama saqlandi; variantlar bo‘linmaydi. Limit bo‘shagach qayta hisoblang."+eta
    return shop.screen('sendPhoto',chat_id=shop.admin,photo=vs[0]['photo'],caption=caption[:1000],reply_markup=shop.keys((shop.button('🔄 Hammasini narxlash',f'cjretry:{ident}'),),(shop.button('‹ Boshqaruv' if manual else '‹ Tavsiyalar','manage:0' if manual else 'manage:14'),)))

def retry_whole(shop,ident,client):
    item=get_token(shop,ident,'wholewait')
    manual=item.get('manual',True); owner=item.get('owner',False)
    if manual:
        d=manual_draft(shop,item['pid'])
        if (shop.setting('cj:manual:wait:'+item['pid']) or shop.setting('cj:manual:waiting'))!=str(ident) or d.get('pid')!=item['pid'] or d.get('manual_review',{}).get('fingerprint')!=item['fingerprint']:
            raise cj.CJError("Qoralama almashtirilgan. Havolani qayta yuboring.")
    else:
        d=candidate(shop,item['pid'],owner=owner)
        if review(d)['fingerprint']!=item['fingerprint']:
            raise cj.CJError("Qoralama yangilangan. /cjreview")
    vs,sizes,colors=whole_variants(shop,d)
    # No supplier requests on repeated clicks while the limit is low.
    if remaining_calls(shop,manual)<missing_calls(shop,vs)+5:
        return shop.send(shop.admin,"CJ limiti hali yetarli emas. Qoralama saqlangan, limit bo‘shagach shu tugmani qayta bosing.",reply_markup=shop.keys((shop.button("🔄 Hammasini narxlash",f"cjretry:{ident}"),),(shop.button("‹ Tavsiyalar","manage:14"),)))
    if manual: return start_manual(shop,d['pid'],refresh=True)
    t=whole_token(shop,d,manual=False,owner=owner)
    return quote(shop,t,client)

def whole_token(shop,d,manual=False,owner=False):
    vs,_,_=whole_variants(shop,d)
    return token(shop,{'kind':'variant','pid':d['pid'],'vid':vs[0]['vid'],'ids':[v['vid'] for v in vs],
                       'fingerprint':review(d)['fingerprint'],'manual':manual,'owner':owner})

def whole_button(shop,d,owner=False):
    try:
        ident=whole_token(shop,d,owner=owner)
    except cj.CJError:
        return None
    return shop.button(f"✅ Barcha {len(eligible(shop,d))} variantni narxlash",f'cjvariant:{ident}')

def variant_summary(vs,title):
    by_color={}
    for v in vs:
        _,size,color=options(v,title)
        if size not in by_color.setdefault(color,[]): by_color[color].append(size)
    return "\n".join(c+": "+", ".join(sizes) for c,sizes in by_color.items())

def manual_title(title):
    n=title.casefold()
    gender="Ayollar uchun" if re.search(r"\b(women|womens|women's|female|ladies)\b",n) else "Erkaklar uchun" if re.search(r"\b(men|mens|men's|male)\b",n) else ""
    for pattern,label in [(r'\bpolo\b','polo sviter' if re.search(r'sweater|knit',n) else 'polo'),(r'\b(sweaters?|pullovers?|knitwear)\b','sviter'),(r'\b(coats?|trench)\b','palto'),(r'\b(jackets?|blazers?)\b','kurtka'),(r'\b(trousers?|pants?|jeans?)\b','shim'),(r'\b(hoodies?|sweatshirts?)\b','svitshot'),(r'\b(cardigans?)\b','kardigan'),(r'\b(shirts?|blouses?)\b','ko‘ylak'),(r'\b(dress|dresses)\b','ko‘ylak'),(r'\b(shoes?|sneakers?|loafers?|boots?)\b','oyoq kiyim')]:
        if re.search(pattern,n):
            style="keng " if re.search(r"loose|oversize",n) else ""
            return (" ".join(x for x in (gender,style+label) if x)).capitalize()
    return title[:58]

def start_manual(shop,pid,refresh=False):
    try:
        if shop.setting(reject_key(pid)): raise cj.CJError('Bu mahsulot avval rad etilgan.')
        pending=shop.setting('cj:manual:wait:'+pid) or shop.setting('cj:manual:waiting')
        if pending and not refresh:
            saved=manual_draft(shop,pid)
            if saved.get('pid')==pid:
                try: return retry_whole(shop,pending,getattr(shop,'_cj',None))
                except cj.CJError as exc:
                    if 'eskirgan' not in str(exc): raise
        shop.set_setting('cj:manual:wait:'+pid,'')
        client=select_client(shop,pid)
        shop.send(shop.admin,"🔗 CJ havolasi qabul qilindi. Rasm, rang, o‘lcham va narxlar tekshirilmoqda. AI ishlatilmaydi.",screen=True)
        data=client.detail(pid)
        data.update(season=cj_ai.season(shop),audience='women' if re.search(r"\b(women|womens|women's|female|ladies)\b",data['title'].casefold()) else 'men',expires=int(time.time())+TTL)
        data['manual_review']={'title':manual_title(data['title']),'description':'CJ katalogidan tanlangan libos. Mavjudligi buyurtmadan oldin tekshiriladi.','fingerprint':manual_fingerprint(data)}
        shop.set_setting("cj:manual:draft:"+pid,json.dumps(data,ensure_ascii=False))
        vs,sizes,colors=whole_variants(shop,data)
        if remaining_calls(shop)<missing_calls(shop,vs)+3:
            return wait_whole(shop,data,vs,sizes,colors)
        ident=token(shop,{'kind':'variant','pid':pid,'vid':vs[0]['vid'],'ids':[v['vid'] for v in vs],'fingerprint':review(data)['fingerprint'],'manual':True})
        return quote(shop,ident,client,fresh=data)
    except (cj.CJError,OSError,ValueError,KeyError,StopIteration) as exc:
        return shop.send(shop.admin,str(exc) if isinstance(exc,cj.CJError) else "CJ ma’lumotini tekshirib bo‘lmadi. Hech narsa e’lon qilinmadi.",screen=True)

def view(shop,ident,page=0,prepared=None):
    item=get_token(shop,ident,'product'); manual=item.get('manual',False); owner=item.get('owner',False); d=candidate(shop,item['pid'],manual,owner)
    r=review(d)
    if r['fingerprint']!=item['fingerprint']: raise cj.CJError('Ma’lumot yangilangan. Mahsulotni qayta oching.')
    if owner:
        vs=eligible(shop,d)
        status=draft_status(shop,d)
        rows=[]
        button=whole_button(shop,d,owner=True) if vs else None
        if button:
            rows.append((button,))
        elif not status.startswith('📦'):
            rows.append((shop.button('✍️ Ma’lumotni qo‘lda kiritish','manage:56'),))
        if not status.startswith('📦'):
            rows.append((shop.button('❌ Rad etish',f'cjreject:{ident}'),shop.button('‹ Tavsiyalar','manage:14')))
        else:
            rows.append((shop.button('‹ Tavsiyalar','manage:14'),))
        all_rows,_=ordered_drafts(shop)
        if item.get('order'):
            by_pid={x['pid']:x for x in all_rows}
            all_rows=[by_pid[pid] for pid in item['order'] if pid in by_pid]
        order=[x['pid'] for x in all_rows]
        pos=next((i for i,x in enumerate(all_rows) if x['pid']==d['pid']),None)
        nav=[]
        if pos is not None:
            if pos: nav.append(shop.button('‹ Oldingi',f'cjview:{product_token(shop,all_rows[pos-1],order)}'))
            if pos+1<len(all_rows): nav.append(shop.button('Keyingi ›',f'cjview:{product_token(shop,all_rows[pos+1],order)}'))
            if nav: rows.append(tuple(nav))
        caption=f"{r['title']} · {status}\n{r['description']}\n"
        if 'score' in r:
            caption+=r['reason']+'\n'+('AI rasm va katalog matnini baholadi.' if r.get('visual') else 'AI faqat katalog matnini baholadi; rasmni o‘zingiz tekshiring.')+'\n'
        else: caption+='AI bahosi mavjud emas. O‘zingiz baholashingiz mumkin.\n'
        if cj_ai.conflict(d): caption+='Mavsum yoki uslub filtri mos kelmadi.\n'
        report=json.loads(shop.setting('cj:batch','{}'))
        estimate=safety.budget_estimate(d,safety.budget_config(shop),report.get('fx'))
        if estimate: caption+=f"Taxminiy sotuv: {shop.money(estimate)} (CJ ichki kargosi tasdiqlanmagan).\n"
        caption+=f"CJ: {d.get('sku') or d['pid']} · {len(vs)} ta tekshirish mumkin bo‘lgan variant.\nSifat: faqat katalog dalili; real namuna hali sinalmagan.\n"
        if button: caption+='\n'+variant_summary(vs,d['title'])+'\nBarcha variantlar bitta e’lon bo‘ladi.'
        elif vs: caption+='Bu mahsulotni bir e’lon sifatida xavfsiz avtomatik hisoblab bo‘lmadi.'
        elif not vs and not status.startswith('📦'): caption+='Aniq variant yo‘q: rasmlar, rang, o‘lcham va narxni qo‘lda tekshirib kiriting.'
        if pos is not None: caption+=f"\nMahsulot {pos+1}/{len(all_rows)}"
        photo=next((u for u in [*(v.get('photo') for v in vs),*d.get('photos',[]),*(v.get('photo') for v in d.get('variants',[]))] if u and cj.valid_photo(u)),None)
        if photo: return shop.screen('sendPhoto',chat_id=shop.admin,photo=photo,caption=caption[:1000],reply_markup=shop.keys(*rows))
        return shop.send(shop.admin,caption,reply_markup=shop.keys(*rows))
    vs=eligible(shop,d)
    if not vs: raise cj.CJError('Rasmli va aniq rang/o‘lchamli yangi variant yo‘q.')
    if manual: raise cj.CJError('Bitta to‘liq e’lon uchun CJ havolasini qayta yuboring.')
    button=whole_button(shop,d)
    rows=[(button,)] if button else []
    rows.append((shop.button('❌ Rad etish',f'cjreject:{ident}'),shop.button('‹ Tavsiyalar','manage:14')))
    caption=f"{r['title']} · {r['score']}/100\n{r['description']}\n{variant_summary(vs,d['title'])}\nBarcha variantlar bitta e’lon bo‘ladi." if button else "To‘liq e’lonni xavfsiz narxlab bo‘lmadi."
    return shop.screen('sendPhoto',chat_id=shop.admin,photo=vs[0]['photo'],caption=caption[:1000],reply_markup=shop.keys(*rows))


def tariff(shop):
    return freight.tariff(shop)

def quote(shop,ident,client,fresh=None):
    item=get_token(shop,ident,'variant'); manual=item.get('manual',False); owner=item.get('owner',False); d=candidate(shop,item['pid'],manual,owner); r=review(d)
    if r['fingerprint']!=item['fingerprint']: raise cj.CJError('Tavsiya yangilandi. /cjreview orqali qayta oching.')
    config=tariff(shop)
    vs,sz,cl=whole_variants(shop,d)
    if set(item.get('ids',[item['vid']]))!={v['vid'] for v in vs}:
        raise cj.CJError("Eski qisman narxlash tugmasi. /cjreview orqali barcha variantlarni oching.")
    if remaining_calls(shop,manual)<missing_calls(shop,vs)+(3 if fresh is not None else 5):
        return wait_whole(shop,d,vs,sz,cl,manual=manual,owner=owner)
    fresh=fresh if fresh is not None else client.detail(d['pid'])
    fresh['season']=d['season']; fresh['audience']=d.get('audience','men')
    if (manual_fingerprint(fresh) if manual else cj_ai.fingerprint(fresh))!=r['fingerprint']:
        if manual: raise cj.CJError('CJ ma’lumotlari o‘zgardi. Havolani qayta yuboring; e’lon qilinmadi.')
        fresh['updated']=int(time.time())
        cj.save_draft(shop,fresh)
        raise cj.CJError('CJ variantlari yangilandi. Qoralama saqlandi; AI bepul navbatda yana baholaydi. /cjreview')
    choices=[]
    available={x['vid']:x for x in whole_variants(shop,fresh)[0]}
    if set(available)!=set(item.get("ids",[item["vid"]])): raise cj.CJError("CJ variantlari o‘zgardi. /cjreview")
    for vid in item.get('ids',[item['vid']]):
        if vid not in available: raise cj.CJError('Variant o‘zgardi. /cjreview')
        x=available[vid]
        cat,size,color=options(x,fresh['title'])
        choices.append(dict(size=size,color=color,variant=x))
    sizes=list(dict.fromkeys(x['size'] for x in choices))
    colors=list(dict.fromkeys(x['color'] for x in choices))
    if len({(x['size'],x['color']) for x in choices})!=len(choices):
        raise cj.CJError('Rang va o‘lchamlar o‘zgardi. /cjreview')
    fx=cj.usd_rate()
    # Price each exact variant independently and use the highest safe price.
    # A missing or failed quote blocks this entire group.
    for choice in choices:
        choice['freight']=freight.get(shop,client,choice['variant'],config)
    def calculate(choice):
        return safety.safe_quote(choice['variant'],freight.config_for(config,choice['freight']),fx)
    highest=max(choices,key=lambda x:calculate(x)['sale'])
    v=highest['variant']
    cat,size,color=options(v,fresh['title'])
    calc=calculate(highest)
    price=calc['sale']
    title=r['title'][:58]
    details=', '.join(colors)+' · '+', '.join(sizes)
    temporary=[]
    def upload(method,**params):
        result=shop.api.call(method,**params)
        if result.get('message_id'): temporary.append(result['message_id'])
        return result
    try:
        result=upload('sendPhoto',chat_id=shop.admin,photo=v['photo'],caption=f"🧾 E’lon oldidan tekshirish\n{title}\n{details}\nEng yuqori hisob bo‘yicha yagona narx\nOddiy tannarx: {shop.money(calc['normal'])}\n12% yagona zaxira bilan: {shop.money(calc['high'])}\nQadoq vazni: {calc['billable']} g · kargo ${calc['cargo']}/kg\nXitoy ichki: ${highest['freight']['usd']} · {highest['freight']['method']} (CJ hisoboti)\nUstama: {config['margin']}%\nSotuv narxi: {shop.money(price)}\nTaxminiy zaxirali foyda: {shop.money(calc['profit'])}\nAniq xarajat xariddan oldin tasdiqlanadi.\nMijozga mavjudligi va muddat tasdiqlanishi aytiladi."[:1000])
        photos=result.get('photo') or []
        if not photos or not photos[-1].get('file_id'): raise cj.CJError('Rasm saqlanmadi. E’lon berilmadi.')
        files={v['photo']:photos[-1]['file_id']}
        mapping={}
        for i,c in enumerate(colors):
            url=next(x['variant']['photo'] for x in choices if x['color']==c)
            if url not in files:
                response=upload('sendPhoto',chat_id=shop.admin,photo=url,caption=c)
                if not response.get('photo'): raise cj.CJError('Rasm saqlanmadi.')
                files[url]=response['photo'][-1]['file_id']
            mapping[str(i)]=list(files).index(url)
        if manual:
            # Keep the exact colour photo mapping, then fill the remaining gallery.
            for url in fresh.get('photos',[]):
                if len(files)>=10: break
                if url in files or not cj.valid_photo(url): continue
                response=upload('sendPhoto',chat_id=shop.admin,photo=url,caption='CJ katalog rasmi')
                if not response.get('photo') or not response['photo'][-1].get('file_id'): raise cj.CJError('Rasm saqlanmadi. E’lon berilmadi.')
                files[url]=response['photo'][-1]['file_id']
    finally:
        for message_id in temporary: shop.remove_admin_message(message_id)
    t=token(shop,{'kind':'quote','manual':manual,'owner':owner,'choices':choices,'mapping':mapping,'gallery':list(files.values())[1:],'pid':d['pid'],'vid':v['vid'],'variant':v,'fingerprint':item['fingerprint'],'season':d['season'],'audience':d.get('audience','men'),'title':title,'description':r['description'],'category':cat,'size':size,'color':color,'fx':fx,'tariff':config,'price':price,'safety':calc,'photo':photos[-1]['file_id']})
    if manual:
        nav=((shop.button('‹ Boshqaruv','manage:0'),),)
    else:
        nav=((shop.button('＋ Guruhga saqlash',f'cjsave:{t}'),),(shop.button('‹ Tavsiyalar','manage:14'),))
    skipped=len(fresh.get("variants",[]))-len(choices)
    caption=(f"🧾 {title}\n💰 Barcha variantlar uchun: {shop.money(price)}\n"
             f"Tannarx (zaxira bilan): {shop.money(calc['high'])} · Foyda: {shop.money(calc['profit'])}\n"
             f"{len(choices)} variant · bitta e’lon\n"+(f"{skipped} ta noaniq yoki oldin e’lon qilingan variant kiritilmadi.\n" if skipped else "")+
             "Tasdiqlash e’lon navbatiga qo‘yadi; CJ xaridi qilinmaydi.\n\n"+
             variant_summary([x['variant'] for x in choices],fresh['title']))
    return shop.screen('sendPhoto',chat_id=shop.admin,photo=photos[-1]['file_id'],caption=caption[:1000],
                       reply_markup=shop.keys((shop.button('✅ Tasdiqlash',f'cjapprove:{t}'),shop.button('❌ Bekor qilish',f'cjcancel:{t}')),*nav))


def approve(shop,ident,source,client):
    q=get_token(shop,ident,'quote')
    key='cj:published:'+q['vid']
    if shop.setting(key): return shop.send(shop.admin,'Bu variant avval e’lon qilingan. Takrorlanmadi.')
    manual=q.get('manual',False); owner=q.get('owner',False); d=candidate(shop,q['pid'],manual,owner)
    if review(d)['fingerprint']!=q['fingerprint'] or tariff(shop)!=q['tariff']:
        raise cj.CJError('Tarif yoki tavsiya o‘zgardi, yangi narxni tekshiring. /cjreview')
    if {x['variant']['vid'] for x in q.get('choices',[])}!={v['vid'] for v in whole_variants(shop,d)[0]}:
        raise cj.CJError("Eski qisman e’lon. Barcha variantlarni olish uchun havolani qayta yuboring.")
    if not shop.sync or shop.setting('autopost')!='on' or not re.fullmatch(r'-[0-9]{1,20}',shop.setting('channel_id')): raise cj.CJError('Kanalga avtomatik post yoqilmagan. /autopost on orqali tekshiring.')
    fresh=client.detail(q['pid']); fresh['season']=q['season']; fresh['audience']=q.get('audience','men')
    variant=next((v for v in fresh['variants'] if v['vid']==q['vid']),None)
    # A changed supplier option, cost, image or weight invalidates the approved quote.
    fx=cj.usd_rate()
    if variant!=q['variant'] or (manual_fingerprint(fresh) if manual else cj_ai.fingerprint(fresh))!=q['fingerprint'] or cj.number(fx)!=cj.number(q['fx']) :
        raise cj.CJError('CJ narxi, kursi yoki variant ma’lumoti o‘zgargan. Qayta tekshiring. /cjreview')
    choices=q.get('choices') or [dict(size=q['size'],color=q['color'],variant=variant)]
    live={v['vid']:v for v in fresh['variants']}
    if any(live.get(x['variant']['vid'])!=x['variant'] for x in choices): raise cj.CJError('CJ variantlari o‘zgardi. /cjreview')
    if {x['variant']['vid'] for x in choices}!={v['vid'] for v in whole_variants(shop,fresh)[0]}: raise cj.CJError('CJ variantlari o‘zgardi. /cjreview')
    calculations=[]
    for x in choices:
        shipping=freight.get(shop,client,x['variant'],q['tariff'])
        if shipping!=x.get('freight'):
            raise cj.CJError('CJ ichki yetkazish narxi yoki usuli o‘zgargan. Qayta hisoblang. /cjreview')
        calculations.append(safety.safe_quote(x['variant'],freight.config_for(q['tariff'],shipping),fx))
    if max(c['sale'] for c in calculations)!=q['price'] or calculations[next(i for i,x in enumerate(choices) if x['variant']['vid']==q['vid'])]!=q.get('safety'):
        raise cj.CJError('Narx hisob-kitobi o‘zgargan. Qayta tekshiring.')

    sizes=list(dict.fromkeys(x['size'] for x in choices))
    colors=list(dict.fromkeys(x['color'] for x in choices))
    keys=['cj:published:'+x['variant']['vid'] for x in choices]
    with shop.db:
        if any(shop.setting(k) for k in keys): return shop.send(shop.admin,'Bu variant avval e’lon qilingan.')
        vals=(q['title'],q['price'],json.dumps(sizes),json.dumps(colors),q['photo'],q['category'],'queued')
        if shop.relay:
            cur=shop.db.execute('INSERT INTO products(id,title,price,sizes,colors,photo,category,post,source) VALUES(?,?,?,?,?,?,?,?,?) RETURNING id',(source,*vals,source))
        else:
            cur=shop.db.execute('INSERT INTO products(title,price,sizes,colors,photo,category,post) VALUES(?,?,?,?,?,?,?) RETURNING id',vals)
        pid=cur.fetchone()['id']
        for k in keys: shop.db.execute('INSERT INTO settings VALUES(?,?)',(k,str(pid)))
        for prefix,data in [('gallery:',q.get('gallery')),('colorphotos:',q.get('mapping')),('variantpairs:',[[x['size'],x['color']] for x in choices])]:
            if data: shop.db.execute('INSERT INTO settings VALUES(?,?)',(prefix+str(pid),json.dumps(data)))
        shop.db.execute('INSERT INTO settings VALUES(?,?)',('description:'+str(pid),q['description']))
        shop.db.execute('INSERT INTO settings VALUES(?,?)',('cj:product:'+str(pid),json.dumps({'pid':q['pid'],'vid':q['vid'],'manual_link':manual,'supplier':variant,'choices':choices,'name':fresh['title'],'sku':fresh.get('sku',''),'exchange':q['fx'],**q['tariff'],'domestic':str(max(cj.number(x['freight']['usd']) for x in choices)),'shipping':{x['variant']['vid']:x['freight'] for x in choices}})))
        shop.db.execute('DELETE FROM settings WHERE key=?',('cj:approval:'+str(ident),))
    return shop.send(shop.admin,f'✅ Mahsulot #{pid} sayt va bot katalogiga qo‘shildi. Kanalga yuborish navbatida. /posts orqali tekshiring.',screen=True)

def grouped(shop):
    items=[]
    for ident in json.loads(shop.setting('cj:group','[]')):
        try: q=get_token(shop,ident,'quote')
        except cj.CJError: continue
        if not shop.setting(reject_key(q['pid'])) and not shop.setting('cj:published:'+q['vid']) and not any(x[1]['pid']==q['pid'] for x in items):
            items.append((ident,q))
    return items[:3]

def group_view(shop):
    items=grouped(shop)
    if not items:
        return shop.send(shop.admin,'Guruh bo‘sh. Har bir variant narxini tekshirib, «Guruhga saqlash» tugmasini bosing.',reply_markup=shop.keys((shop.button('‹ Tavsiyalar','manage:14'),)))
    t=token(shop,{'kind':'group','quotes':[i for i,_ in items]})
    summary='\n'.join(q['title']+' · '+shop.money(q['price']) for _,q in items)
    return shop.send(shop.admin,'📋 Guruh · '+str(len(items))+' ta variant\n'+summary+'\n\nHar biri qayta tekshiriladi. O‘zgargan variant e’lon qilinmaydi. E’lonlar alohida yuboriladi.',reply_markup=shop.keys((shop.button('✅ Barchasini tasdiqlash',f'cjgroup:{t}'),),(shop.button('Tozalash',f'cjclear:{t}'),shop.button('‹ Tavsiyalar','manage:14'))))

def callback(shop,action,ident,extras,source):
    client=select_client(shop)
    try:
        if action in ('cjretry','cjvariant','cjapprove'):
            kind={'cjretry':'wholewait','cjvariant':'variant','cjapprove':'quote'}[action]
            item=get_token(shop,ident,kind)
            if item.get('manual'): client=select_client(shop,item['pid'])
        if action=='cjview': return view(shop,ident,int(extras[0]) if extras else 0)
        if extras: return
        if action in ('cjlook','cjlookok'):
            import cj_bundle
            return cj_bundle.quote(shop,ident,client) if action=='cjlook' else cj_bundle.approve(shop,ident,source,client)
        if action=='cjretry': return retry_whole(shop,ident,client)
        if action=='cjvariant': return quote(shop,ident,client)
        if action=='cjapprove': return approve(shop,ident,source,client)
        if action=='cjsave':
            q=get_token(shop,ident,'quote'); items=grouped(shop)
            if q.get('manual'): raise cj.CJError('Bu CJ link e’lonini alohida tasdiqlang.')
            if len(items)>=3 and not any(x[1]['pid']==q['pid'] for x in items):
                raise cj.CJError('Guruhda ko‘pi bilan 3 ta variant. Avval guruhni tasdiqlang.')
            ids=[i for i,v in items if v['pid']!=q['pid']]+[str(ident)]
            shop.set_setting('cj:group',json.dumps(ids))
            return group_view(shop)
        if action in ('cjgroup','cjclear'):
            group=get_token(shop,ident,'group')
            if action=='cjclear':
                shop.set_setting('cj:group','[]')
                shop.set_setting('cj:approval:'+str(ident),'{}')
                return group_view(shop)
            if group['quotes']!=[i for i,_ in grouped(shop)]:
                raise cj.CJError('Guruh o‘zgargan yoki eskirgan. Qayta oching.')
            shop.set_setting('cj:group','[]')
            shop.set_setting('cj:approval:'+str(ident),'{}')
            for pos,quote_id in enumerate(group['quotes'],1):
                try: approve(shop,quote_id,source*10+pos,client)
                except (cj.CJError,OSError,ValueError,KeyError,StopIteration) as exc:
                    shop.send(shop.admin,'Variant e’lon qilinmadi: '+(str(exc) if isinstance(exc,cj.CJError) else 'ma’lumot xatosi'))
            return shop.send(shop.admin,'Guruh tekshirildi. Yuqoridagi natijalar va /posts orqali holatini ko‘ring.')
        if action=='cjrestore':
            raise cj.CJError('Rad etilgan mahsulotlar qayta tavsiya qilinmaydi.')
        if action=='cjreject':
            item=get_token(shop,ident,'product'); d=candidate(shop,item['pid'],owner=item.get('owner',False))
            if review(d)['fingerprint']!=item['fingerprint']: raise cj.CJError('Mahsulot yangilangan. Qayta oching.')
            cj_ai.remember_rejection(shop,d)
            shop.set_setting(reject_key(d['pid']),'yes')
            cj.prune_drafts(shop,int(time.time()))
            return list_reviews(shop)
        if action=='cjcancel':
            q=get_token(shop,ident,'quote')
            shop.set_setting('cj:approval:'+str(ident),'{}')
            return shop.send(shop.admin,'Bekor qilindi. Mahsulot e’lon qilinmadi.'+(' CJ havolasini qayta yuborishingiz mumkin.' if q.get('manual') else ' /cjreview'),screen=True)
    except (cj.CJError, OSError, ValueError, KeyError, StopIteration) as exc:
        return shop.send(shop.admin,str(exc) if isinstance(exc,cj.CJError) else 'Ma’lumotni tekshirishda xatolik. Hech narsa e’lon qilinmadi.',reply_markup=shop.keys((shop.button("‹ Tavsiyalar","manage:14"),)))

