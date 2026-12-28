"""Owner-approved, exact-variant three or four piece outfits; no supplier ordering or payment."""
import itertools
import json
from decimal import Decimal
import cj_ai
import cj_import as cj
import cj_approval as ap
import cj_safety as safety
import cj_freight as freight

NEUTRAL={'Qora','Oq','Bej','Jigarrang','Qahvarang','Kulrang','To‘q kulrang','Och kulrang','To‘q ko‘k','Krem','Tuya rang','Sutrang'}
TYPES=('ustki','pastki','oyoq')

def proposals(shop,rows):
    """Offer at most 3 outfits, never invent variants or combine audiences."""
    groups=[]
    for group in ('men','women'):
        results=[]
        pools={c:[] for c in (*TYPES,'boshqa')}
        for d in rows:
            if d.get('audience','men')!=group: continue
            cat=ap.category(d['title'])
            if cat not in pools: continue
            vs=[]
            for v in ap.eligible(shop,d):
                _,size,color=ap.options(v,d['title'])
                if color in NEUTRAL or (cat=='boshqa' and color in ('Kumush','Oltin')):
                    vs.append((v,size,color))
            if vs: pools[cat].append((d,vs[:32]))
        # Each proposed outfit uses distinct products with at least one explicitly compatible size.
        for trio in itertools.product(*(pools[c][:6] for c in TYPES)):
            if len(results)>=4: break
            tops,bottoms,shoes=trio
            variants=next(((t,b,s) for t in tops[1] for b in bottoms[1] for s in shoes[1] if t[1]==b[1] and (s[1].startswith('EU') or s[1].isdigit())),None)
            if not variants: continue
            if pools['boshqa']:
                palette={v[2] for v in variants}
                options=[(d,v) for d,vs in pools['boshqa'] for v in vs]
                def match(pair):
                    color=pair[1][2]
                    return (color==variants[2][2],color in palette,color in ('Kumush','Oltin'))
                accessory,choice=max(options,key=match)
                extra=(accessory,[choice])
                trio=(*trio,extra)
                variants=(*variants,extra[1][0])
            items=[]
            for (d,_),(v,size,color),cat in zip(trio,variants,(*TYPES,'boshqa')):
                items.append({'pid':d['pid'],'vid':v['vid'],'fingerprint':d['ai']['fingerprint'],'audience':group,'category':cat,'size':size,'color':color})
            results.append(items)
        groups.append(results)
    return [v for pair in itertools.zip_longest(*groups) for v in pair if v is not None][:3]

def prices(items,config,fx):
    """True 5% off combined standalone selling prices, but never at or below cost."""
    costs=Decimal(0); singles=[]
    for item in items:
        v=item['variant']
        calc=safety.safe_quote(v,freight.config_for(config,item['freight']) if 'freight' in item else config,fx)
        singles.append(calc['sale'])
        costs+=calc['high']
    total=sum(singles); discount=total*95//100
    if discount<costs+max(costs*Decimal('0.10'),Decimal(30000)) or discount>999999999 or total>999999999:
        raise cj.CJError('5% chegirma tannarxni qoplamaydi yoki narx chegaradan oshdi. Ustamani oshiring va qayta tekshiring.')
    return singles,total,discount

def resolve(shop,items,client,config,fx):
    if len(items) not in (3,4) or [x['category'] for x in items]!=list((*TYPES,'boshqa')[:len(items)]) or len({x['pid'] for x in items})!=len(items):
        raise cj.CJError('To‘plam tarkibi yaroqsiz.')
    current=[]
    for item in items:
        d=ap.candidate(shop,item['pid'])
        if d['ai']['fingerprint']!=item['fingerprint'] or d.get('audience','men')!=item['audience']:
            raise cj.CJError('To‘plam ma’lumoti yangilandi. Qayta oching.')
        fresh=client.detail(d['pid']); fresh['season']=d['season']; fresh['audience']=d.get('audience','men')
        if cj_ai.fingerprint(fresh)!=item['fingerprint']: raise cj.CJError('CJ ma’lumoti o‘zgardi.')
        v=next((v for v in fresh['variants'] if v['vid']==item['vid']),None)
        if not v or not v.get('photo') or ap.options(v,fresh['title'])!=(item['category'],item['size'],item['color']) or shop.setting('cj:published:'+item['vid']):
            raise cj.CJError('Aniq variant o‘zgardi yoki e’lon qilingan. Qayta tanlang.')
        current.append({**item,'variant':v,'freight':freight.get(shop,client,v,config),'supplier_name':fresh['title'],'supplier_sku':fresh.get('sku',''),'title':d['ai']['title'][:48]+' · '+item['color']+' '+item['size'],'description':d['ai']['description'],'season':d['season']})
    if len({x['audience'] for x in current})!=1: raise cj.CJError('To‘plam mos emas.')
    singles,total,discount=prices(current,config,fx)
    for i,p in zip(current,singles): i['price']=p
    return current,total,discount

def quote(shop,ident,client):
    q=ap.get_token(shop,ident,'look'); config=ap.tariff(shop); fx=cj.usd_rate()
    items,total,discount=resolve(shop,q['items'],client,config,fx)
    temporary=[]
    try:
        for item in items:
            response=shop.api.call('sendPhoto',chat_id=shop.admin,photo=item['variant']['photo'],
                caption=item['title']+'\nCJ ichki: $'+item['freight']['usd']+' · '+item['freight']['method']+'\nAlohida: '+shop.money(item['price']))
            if response.get('message_id'): temporary.append(response['message_id'])
            photos=response.get('photo') or []
            if not photos or not photos[-1].get('file_id'): raise cj.CJError('Rasm saqlanmadi.')
            item['photo']=photos[-1]['file_id']
    finally:
        for message_id in temporary: shop.remove_admin_message(message_id)
    t=ap.token(shop,{'kind':'lookquote','items':items,'tariff':config,'fx':fx,'total':total,'price':discount})
    return shop.send(shop.admin,'✨ To‘liq obraz · '+str(len(items))+' aniq variant\n'+ '\n'.join(x['title']+' — '+shop.money(x['price']) for x in items)+
        '\n\nDonalab: '+shop.money(total)+'\nKomplekt (−5%): '+shop.money(discount)+'\nO‘lchamlar va narxlarni tekshiring. Tasdiqlasangiz to‘plam hamda tarkibidagi alohida mahsulot sayt va kanalga chiqadi. Hech qanday xarid/to‘lov bajarilmaydi.',
        reply_markup=shop.keys((shop.button('✅ To‘plam va qismlarini e’lon qilish',f'cjlookok:{t}'),),(shop.button('‹ Tavsiyalar','manage:14'),)))

def insert(shop,source,title,price,sizes,colors,photo,cat):
    vals=(title,price,json.dumps([sizes],ensure_ascii=False),json.dumps([colors],ensure_ascii=False),photo,cat,'queued')
    if shop.relay:
        return shop.db.execute('INSERT INTO products(id,title,price,sizes,colors,photo,category,post,source) VALUES(?,?,?,?,?,?,?,?,?) RETURNING id',(source,*vals,source)).fetchone()['id']
    return shop.db.execute('INSERT INTO products(title,price,sizes,colors,photo,category,post) VALUES(?,?,?,?,?,?,?) RETURNING id',vals).fetchone()['id']

def put(shop,key,val):
    shop.db.execute('INSERT INTO settings VALUES(?,?)',(key,str(val)))

def approve(shop,ident,source,client):
    q=ap.get_token(shop,ident,'lookquote')
    if ap.tariff(shop)!=q['tariff'] or cj.number(cj.usd_rate())!=cj.number(q['fx']):
        raise cj.CJError('Tarif, ustama yoki kurs o‘zgardi. Qayta tekshiring.')
    if not shop.sync or shop.setting('autopost')!='on' or not shop.setting('channel_id').startswith('-'):
        raise cj.CJError('Kanalga avtomatik post yoqilmagan.')
    criteria=[{k:v for k,v in item.items() if k in ('pid','vid','fingerprint','audience','category','size','color')} for item in q['items']]
    fresh,total,discount=resolve(shop,criteria,client,q['tariff'],q['fx'])
    if total!=q['total'] or discount!=q['price'] or any(a['variant']!=b['variant'] or a['freight']!=b.get('freight') for a,b in zip(fresh,q['items'])):
        raise cj.CJError('Narx yoki CJ varianti o‘zgardi. Qayta tekshiring.')
    with shop.db:
        if any(shop.setting('cj:published:'+x['vid']) for x in q['items']):
            raise cj.CJError('Variant avval e’lon qilingan.')
        ids=[]
        for pos,item in enumerate(q['items'],1):
            pid=insert(shop,source*10+pos,item['title'],item['price'],item['size'],item['color'],item['photo'],item['category'])
            ids.append(pid)
            put(shop,'cj:published:'+item['vid'],pid)
            put(shop,'description:'+str(pid),item['description'])
            put(shop,'cj:product:'+str(pid),json.dumps({'pid':item['pid'],'vid':item['vid'],'supplier':item['variant'],'name':item['supplier_name'],'sku':item['supplier_sku'],'exchange':q['fx'],**q['tariff'],'domestic':item['freight']['usd'],'shipping':{item['vid']:item['freight']}}))
        season=cj_ai.SEASONS[q['items'][0]['season']][0]
        title=season+' · '+('Erkaklar' if q['items'][0]['audience']=='men' else 'Ayollar')+' to‘liq obrazi'
        sizes=' / '.join(x['size'] for x in q['items'])
        colors=' / '.join(x['color'] for x in q['items'])
        pid=insert(shop,source*10+len(ids)+1,title,discount,sizes,colors,q['items'][0]['photo'],'look')
        description='Tarkib (aniq variantlar):\n'+'\n'.join(x['title']+' — '+shop.money(x['price']) for x in q['items'])
        for member in ids: put(shop,'cj:bundle-member:'+str(member),pid)
        put(shop,'description:'+str(pid),description)
        put(shop,'gallery:'+str(pid),json.dumps([x['photo'] for x in q['items'][1:]]))
        put(shop,'sale:'+str(pid),total)
        put(shop,'cj:bundle:'+str(pid),json.dumps({'single_total':total,'component_ids':ids,'items':q['items'],'price':discount,'discount':5},ensure_ascii=False))
        shop.db.execute('DELETE FROM settings WHERE key=?',('cj:approval:'+str(ident),))
    return shop.send(shop.admin,'✅ To‘plam #'+str(pid)+' va tarkibidagi alohida mahsulot saqlandi. Kanal navbati: /posts',reply_markup=shop.post_product_keys(pid),screen=True)

