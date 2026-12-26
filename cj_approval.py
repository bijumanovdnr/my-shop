"""Owner-only CJ review, frozen quote, exact supplier variant and public-post queue."""
import json
import re
import secrets
import time
import cj_ai
import cj_import as cj
import cj_safety as safety
import cj_freight as freight

COLORS={'black':'Qora','white':'Oq','beige':'Bej','brown':'Jigarrang','coffee':'Qahvarang','gray':'Kulrang','grey':'Kulrang','dark gray':'To‘q kulrang','dark grey':'To‘q kulrang','light gray':'Och kulrang','navy':'To‘q ko‘k','navy blue':'To‘q ko‘k','blue':'Ko‘k','green':'Yashil','khaki':'Xaki','cream':'Krem','apricot':'O‘rik rang','red':'Qizil','burgundy':'Bordo','pink':'Pushti','yellow':'Sariq','camel':'Tuya rang','off white':'Sutrang','ivory':'Sutrang','black color':'Qora'}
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

def candidate(shop,pid):
    data=json.loads(shop.setting('cj:draft:'+pid,'{}'))
    if not data or cj_ai.conflict(data) or data.get('season')!=cj_ai.season(shop) or data.get('ai',{}).get('score',0)<70 or not cj_ai.matches(data,shop) or data.get('ai',{}).get('fingerprint')!=cj_ai.fingerprint(data) or shop.setting(reject_key(pid)):
        raise cj.CJError('Tavsiya eskirgan yoki rad etilgan. AI tavsiyalarini qayta oching.')
    return data

def token(shop, payload):
    ident=str(secrets.randbelow(9*10**16)+10**16)
    shop.set_setting('cj:approval:'+ident,json.dumps({**payload,'expires':int(time.time())+TTL},ensure_ascii=False))
    return ident

def get_token(shop,ident,kind):
    value=json.loads(shop.setting('cj:approval:'+str(ident),'{}'))
    if value.get('kind')!=kind or value.get('expires',0)<int(time.time()):
        raise cj.CJError('Tugma eskirgan. /cjreview orqali yangidan oching.')
    return value

def eligible(shop,d):
    return [v for v in d.get('variants',[]) if v.get('photo') and options(v,d['title']) and not shop.setting('cj:published:'+v['vid'])]

def list_reviews(shop,page=0):
    now=int(time.time())
    with shop.db:
        for row in shop.db.execute("SELECT key,value FROM settings WHERE key LIKE 'cj:approval:%'").fetchall():
            if json.loads(row['value']).get('expires',0)<now:
                shop.db.execute("DELETE FROM settings WHERE key=?",(row['key'],))
    report=json.loads(shop.setting('cj:batch','{}'))
    rows=[]; found=0; pending=0; scored=0; filtered=0
    if report.get('season')==cj_ai.season(shop):
        for pid in report.get('products',{}):
            raw=json.loads(shop.setting('cj:draft:'+pid,'{}'))
            if not raw or raw.get('season')!=cj_ai.season(shop) or not cj_ai.matches(raw,shop): continue
            if raw.get('updated') and raw['updated']<now-cj.DRAFT_RETENTION: continue
            found+=1
            if shop.setting(reject_key(pid)) or not eligible(shop,raw):
                filtered+=1; continue
            ai=raw.get('ai',{})
            if ai.get('fingerprint')!=cj_ai.fingerprint(raw):
                pending+=1; continue
            scored+=1
            try: d=candidate(shop,pid)
            except cj.CJError: continue
            rows.append(d)
    config={} if shop.setting('cj:warehouse:address') else json.loads(shop.setting('cj:tariff','{}'))
    rows.sort(key=lambda d:(cj_ai.preference(shop,d),-(d['ai']['score']//10),safety.rank(d,config,report.get('fx'))))
    clothes=[d for d in rows if category(d['title'])!='boshqa']
    extras=[d for d in rows if category(d['title'])=='boshqa']
    limit=7 if extras else 6
    rows=clothes[:5]+extras[:2]+clothes[5:]+extras[2:]
    pages=max(1,(len(rows)+limit-1)//limit)
    page=max(0,min(page,pages-1))
    buttons=[]
    from cj_bundle import proposals
    looks=proposals(shop,rows)
    if page==0:
        for n,look in enumerate(looks,1):
            t=token(shop,{'kind':'look','items':look})
            buttons.append((shop.button('✨ Obraz '+str(n)+' · '+('Erkaklar' if look[0]['audience']=='men' else 'Ayollar')+' · '+look[0]['size']+'/'+look[2]['size'],f'cjlook:{t}'),))
    for i,d in enumerate(rows[page*limit:(page+1)*limit],page*limit):
        t=token(shop,{'kind':'product','pid':d['pid'],'fingerprint':d['ai']['fingerprint']})
        buttons.append((shop.button(f"{'🧪 ' if i<3 else ''}{d['ai']['score']}/100 · {d['ai']['title'][:36]}",f'cjview:{t}'),))
    nav=[]
    if page: nav.append(shop.button('‹ Oldingi',f'cjlist:{page-1}'))
    if page+1<pages: nav.append(shop.button('Keyingi ›',f'cjlist:{page+1}'))
    if nav: buttons.append(tuple(nav))
    buttons.append((shop.button('🔎 Yangi qidiruv','manage:44'),))
    buttons.append((shop.button('📋 Birgalikda tasdiqlash','manage:17'),))
    buttons.append((shop.button('‹ AI va import','manage:26'),))
    summary=f"15–35 yosh · Zamonaviy klassika, Old Money, oversize va streetwear\nTopilgan: {found} · AI baholagan: {scored}\nTavsiya: {len(rows)} · Komplekt: {len(looks)}\nAI navbatida: {pending} · Variant/rad etilgan: {filtered}\nAI limiti: {cj_ai.budget_status(shop,now)}"
    summary+='\n'+cj_ai.status_line(shop,now)
    if rows:
        summary+=f"\nSahifa {page+1}/{pages} · 50% kiyim va oyoq kiyim / 30% komplekt / 20% aksessuar maqsad. Mos variantlar yetarli bo‘lmasa, komplekt majburan tuzilmaydi.\n🧪 Birinchi 3 ta — sinov uchun ustuvor (xarid shart emas). Material dalili va taxminiy tannarx bo‘yicha saralangan. Sifat kafolatlanmagan."
    else:
        summary+='\nHozir tasdiqlashga tayyor tavsiya yo‘q. Navbatdagi mahsulotlar server faol bo‘lsa avtomatik baholanadi.'
    return shop.send(shop.admin,'🤖 AI tavsiyalari · '+cj_ai.SEASONS[cj_ai.season(shop)][0]+'\n\n'+summary,reply_markup=shop.keys(*buttons))

def view(shop,ident,page=0):
    item=get_token(shop,ident,'product'); d=candidate(shop,item['pid'])
    if d['ai']['fingerprint']!=item['fingerprint']: raise cj.CJError('Ma’lumot yangilangan. /cjreview orqali qayta oching.')
    vs=eligible(shop,d)
    if not vs: raise cj.CJError('Rasmli va aniq rang/o‘lchamli yangi variant yo‘q. /cjimport orqali qo‘lda ko‘ring.')
    by_color={}
    for v in vs:
        _,size,color=options(v,d['title'])
        by_color.setdefault(color,{}).setdefault(size,v)
    groups={}
    for color,values in by_color.items():
        groups.setdefault(frozenset(values),[]).append(color)
    rows=[]
    for colors in groups.values():
        sizes=list(by_color[colors[0]])
        # Bound each calculation to 10 exact variants, keeping rectangular
        # color/size groups. Do not spend the whole daily budget on one tap.
        for k in range(0,len(sizes),10):
            size_batch=sizes[k:k+10]
            width=max(1,10//len(size_batch))
            for i in range(0,len(colors),width):
                batch=colors[i:i+width]
                ids=[by_color[c][z]['vid'] for c in batch for z in size_batch]
                t=token(shop,{'kind':'variant','pid':d['pid'],'vid':ids[0],'ids':ids,'fingerprint':d['ai']['fingerprint']})
                label=', '.join(batch)+' · '+', '.join(size_batch)
                rows.append((shop.button('🧾 '+label[:55]+f' ({len(ids)})',f'cjvariant:{t}'),))
    start=0
    rows.append((shop.button('❌ Rad etish',f'cjreject:{ident}'),shop.button('‹ Tavsiyalar','manage:14')))
    evidence="AI rasm va katalog matnini baholadi." if d['ai'].get('visual') else "AI faqat katalog matnini baholadi; rasmni o‘zingiz tekshiring."
    caption=f"{d['ai']['title']} · {d['ai']['score']}/100\n{d['ai']['description']}\n{d['ai']['reason']}\n{evidence}\nSifat: faqat katalog dalili ({safety.evidence_rank(d)}/2 belgi); real namuna hali sinalmagan.\n\nHar tugma — bitta e’lon. Guruhdagi barcha o‘lchamlar uchun umumiy narxni hisoblang."
    return shop.api.call('sendPhoto',chat_id=shop.admin,photo=vs[start]['photo'],caption=caption[:1000],reply_markup=shop.keys(*rows))

def tariff(shop):
    return freight.tariff(shop)

def quote(shop,ident,client):
    item=get_token(shop,ident,'variant'); d=candidate(shop,item['pid'])
    if d['ai']['fingerprint']!=item['fingerprint']: raise cj.CJError('Tavsiya yangilandi. /cjreview orqali qayta oching.')
    config=tariff(shop)
    if not 1<=len(item.get("ids",[item["vid"]]))<=10: raise cj.CJError("Guruh katta. Tavsiyalarni qayta oching.")
    fresh=client.detail(d['pid']); fresh['season']=d['season']; fresh['audience']=d.get('audience','men')
    if cj_ai.fingerprint(fresh)!=d['ai']['fingerprint']:
        fresh['updated']=int(time.time())
        cj.save_draft(shop,fresh)
        raise cj.CJError('CJ variantlari yangilandi. Qoralama saqlandi; AI bepul navbatda yana baholaydi. /cjreview')
    choices=[]
    available={x['vid']:x for x in eligible(shop,fresh)}
    for vid in item.get('ids',[item['vid']]):
        if vid not in available: raise cj.CJError('Variant o‘zgardi. /cjreview')
        x=available[vid]
        cat,size,color=options(x,fresh['title'])
        choices.append(dict(size=size,color=color,variant=x))
    sizes=list(dict.fromkeys(x['size'] for x in choices))
    colors=list(dict.fromkeys(x['color'] for x in choices))
    if len({(x['size'],x['color']) for x in choices})!=len(sizes)*len(colors) or len(choices)!=len(sizes)*len(colors):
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
    title=d['ai']['title'][:58]
    details=', '.join(colors)+' · '+', '.join(sizes)
    result=shop.api.call('sendPhoto',chat_id=shop.admin,photo=v['photo'],caption=f"🧾 E’lon oldidan tekshirish\n{title}\n{details}\nEng yuqori hisob bo‘yicha yagona narx\nOddiy tannarx: {shop.money(calc['normal'])}\nZaxirali tannarx: {shop.money(calc['high'])}\nVazn: {v['grams']} → {calc['billable']} g · kargo zaxira ${calc['cargo']}/kg\nXitoy ichki: ${highest['freight']['usd']} · {highest['freight']['method']} (CJ hisoboti)\nXitoy ichki zaxira: ${calc['domestic']}\nSotuv narxi: {shop.money(price)}\nTaxminiy zaxirali foyda: {shop.money(calc['profit'])}\nAniq xarajat xariddan oldin tasdiqlanadi.\nMijozga mavjudligi va muddat tasdiqlanishi aytiladi."[:1000])
    photos=result.get('photo') or []
    if not photos or not photos[-1].get('file_id'): raise cj.CJError('Rasm saqlanmadi. E’lon berilmadi.')
    files={v['photo']:photos[-1]['file_id']}
    mapping={}
    for i,c in enumerate(colors):
        url=next(x['variant']['photo'] for x in choices if x['color']==c)
        if url not in files:
            response=shop.api.call('sendPhoto',chat_id=shop.admin,photo=url,caption=c)
            if not response.get('photo'): raise cj.CJError('Rasm saqlanmadi.')
            files[url]=response['photo'][-1]['file_id']
        mapping[str(i)]=list(files).index(url)
    t=token(shop,{'kind':'quote','choices':choices,'mapping':mapping,'gallery':list(files.values())[1:],'pid':d['pid'],'vid':v['vid'],'variant':v,'fingerprint':item['fingerprint'],'season':d['season'],'audience':d.get('audience','men'),'title':title,'description':d['ai']['description'],'category':cat,'size':size,'color':color,'fx':fx,'tariff':config,'price':price,'safety':calc,'photo':photos[-1]['file_id']})
    return shop.send(shop.admin,'✅ '+details+' · '+str(len(choices))+' variantni bir e’londa '+shop.money(price)+' narxda kanal hamda saytga e’lon qilasizmi? Hech qanday CJ buyurtma yoki to‘lov amalga oshirilmaydi.',reply_markup=shop.keys((shop.button('✅ Tasdiqlash',f'cjapprove:{t}'),shop.button('❌ Bekor qilish',f'cjcancel:{t}')),(shop.button('＋ Guruhga saqlash',f'cjsave:{t}'),),(shop.button('‹ Tavsiyalar','manage:14'),)))

def approve(shop,ident,source,client):
    q=get_token(shop,ident,'quote')
    key='cj:published:'+q['vid']
    if shop.setting(key): return shop.send(shop.admin,'Bu variant avval e’lon qilingan. Takrorlanmadi.')
    d=candidate(shop,q['pid'])
    if d['ai']['fingerprint']!=q['fingerprint'] or tariff(shop)!=q['tariff']:
        raise cj.CJError('Tarif yoki tavsiya o‘zgardi, yangi narxni tekshiring. /cjreview')
    if not shop.sync or shop.setting('autopost')!='on' or not re.fullmatch(r'-[0-9]{1,20}',shop.setting('channel_id')): raise cj.CJError('Kanalga avtomatik post yoqilmagan. /autopost on orqali tekshiring.')
    fresh=client.detail(q['pid']); fresh['season']=q['season']; fresh['audience']=q.get('audience','men')
    variant=next((v for v in fresh['variants'] if v['vid']==q['vid']),None)
    # A changed supplier option, cost, image or weight invalidates the approved quote.
    fx=cj.usd_rate()
    if variant!=q['variant'] or cj_ai.fingerprint(fresh)!=q['fingerprint'] or cj.number(fx)!=cj.number(q['fx']) :
        raise cj.CJError('CJ narxi, kursi yoki variant ma’lumoti o‘zgargan. Qayta tekshiring. /cjreview')
    choices=q.get('choices') or [dict(size=q['size'],color=q['color'],variant=variant)]
    live={v['vid']:v for v in fresh['variants']}
    if any(live.get(x['variant']['vid'])!=x['variant'] for x in choices): raise cj.CJError('CJ variantlari o‘zgardi. /cjreview')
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
        for prefix,data in [('gallery:',q.get('gallery')),('colorphotos:',q.get('mapping'))]:
            if data: shop.db.execute('INSERT INTO settings VALUES(?,?)',(prefix+str(pid),json.dumps(data)))
        shop.db.execute('INSERT INTO settings VALUES(?,?)',('description:'+str(pid),q['description']))
        shop.db.execute('INSERT INTO settings VALUES(?,?)',('cj:product:'+str(pid),json.dumps({'pid':q['pid'],'vid':q['vid'],'supplier':variant,'choices':choices,'name':fresh['title'],'sku':fresh.get('sku',''),'exchange':q['fx'],**q['tariff'],'domestic':str(max(cj.number(x['freight']['usd']) for x in choices)),'shipping':{x['variant']['vid']:x['freight'] for x in choices}})))
        shop.db.execute('DELETE FROM settings WHERE key=?',('cj:approval:'+str(ident),))
    return shop.send(shop.admin,f'✅ Mahsulot #{pid} sayt va bot katalogiga qo‘shildi. Kanalga yuborish navbatida. /posts orqali tekshiring.')

def grouped(shop):
    items=[]
    for ident in json.loads(shop.setting('cj:group','[]')):
        try: q=get_token(shop,ident,'quote')
        except cj.CJError: continue
        if not shop.setting('cj:published:'+q['vid']) and not any(x[1]['vid']==q['vid'] for x in items):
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
    client=getattr(shop,'_cj',None)
    if client is None: client=shop._cj=cj.Client()
    try:
        if action=='cjview': return view(shop,ident,int(extras[0]) if extras else 0)
        if extras: return
        if action in ('cjlook','cjlookok'):
            import cj_bundle
            return cj_bundle.quote(shop,ident,client) if action=='cjlook' else cj_bundle.approve(shop,ident,source,client)
        if action=='cjvariant': return quote(shop,ident,client)
        if action=='cjapprove': return approve(shop,ident,source,client)
        if action=='cjsave':
            q=get_token(shop,ident,'quote'); items=grouped(shop)
            if len(items)>=3 and not any(x[1]['vid']==q['vid'] for x in items):
                raise cj.CJError('Guruhda ko‘pi bilan 3 ta variant. Avval guruhni tasdiqlang.')
            ids=[i for i,v in items if v['vid']!=q['vid']]+[str(ident)]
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
        if action=='cjreject':
            item=get_token(shop,ident,'product'); rejected=candidate(shop,item['pid'])
            cj_ai.remember_rejection(shop,rejected)
            shop.set_setting(reject_key(item['pid']),'yes')
            return shop.send(shop.admin,'Rad etildi. Mahsulot e’lon qilinmadi. /cjreview')
        if action=='cjcancel':
            get_token(shop,ident,'quote')
            shop.set_setting('cj:approval:'+str(ident),'{}')
            return shop.send(shop.admin,'Bekor qilindi. Mahsulot e’lon qilinmadi. /cjreview')
    except (cj.CJError, OSError, ValueError, KeyError, StopIteration) as exc:
        return shop.send(shop.admin,str(exc) if isinstance(exc,cj.CJError) else 'Ma’lumotni tekshirishda xatolik. Hech narsa e’lon qilinmadi.')

