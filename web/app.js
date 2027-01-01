"use strict";
const by = id => document.getElementById(id);
const doc = document;
const tg = window.Telegram?.WebApp;
tg?.ready?.();
const STORE = "donwear.store.v3.";
let scope="guest";
let identity=null;
const scoped = key => STORE + (key === "sound" ? key : scope + "." + key);
const read = (key, fallback) => { try { return JSON.parse(localStorage.getItem(scoped(key))) ?? fallback; } catch { return fallback; } };
const store = (key, value) => { try { localStorage.setItem(scoped(key), JSON.stringify(value)); } catch {} };
const isId = id => typeof id === "string" && /^[1-9][0-9]{0,17}$/.test(id);
let favorites = new Set();
let cart = [];
let products = [], config = {}, category = "all", selected = null, loaded = false, toastTimer;
const money = v => String(v).replace(/\B(?=(\d{3})+(?!\d))/g, " ") + " so‘m";
function make(tag, text, cls) {
  const x = doc.createElement(tag);
  if (text !== undefined) x.textContent = text;
  if (cls) x.className = cls;
  return x;
}
function button(text, cls, onClick) {
  const b = make("button", text, cls);
  b.type = "button";
  b.addEventListener("click", onClick);
  return b;
}
function persist() {
  store("favorites", [...favorites]); store("cart", cart);
  by("fav-count").hidden = !favorites.size; by("cart-count").hidden = !cart.length;
  by("fav-count").textContent = favorites.size;
  const qty=cart.reduce((n,x)=>n+x.qty,0);
  by("cart-count").textContent=qty;
  by("cart-short").textContent=qty ? "Savat · "+qty : "Savat";
}
function toast(msg) {
  const node = by("toast");
  node.textContent = msg; node.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { node.hidden = true; }, 2400);
}
function find(id) { return products.find(p => p.id === id); }
function open(id) {
  const target = by(id);
  for (const d of doc.querySelectorAll("dialog[open]")) if (d !== target) d.close();
  if (!target.open) target.showModal();
}
let seen = [];
function filters() {
  const all = [["all", "Barchasi"], ["new","Yangi kelganlar"],["recommended","Siz uchun"],["seen","Ko‘rilganlar"],...Object.entries(config.categories ?? {})];
  by("filters").replaceChildren(...all.map(([key, label]) => {
    const b = button(label, "quiet", () => { category = key;
      for (const el of by("filters").children) el.setAttribute("aria-pressed",String(el===b));
      render(); });
    b.setAttribute("aria-pressed", String(category === key)); return b;
  }));
}
function productView(p) {
  const card = make("article", undefined, "card");
  const pic = make("div", undefined, "pic");
  const img = make("img");
  img.onclick = () => select(p);
  img.src = p.photo || p.gallery?.[0] || "/placeholder.svg";
  img.alt = p.photo ? p.title : "";
  img.loading = "lazy";
  img.addEventListener("error", () => { if (!img.src.endsWith("/placeholder.svg")) img.src = "/placeholder.svg"; });
  const fav = button(favorites.has(p.id) ? "♥" : "♡", "quiet favorite", () => {
    if (favorites.has(p.id)) favorites.delete(p.id); else favorites.add(p.id);
    persist();
    fav.textContent = favorites.has(p.id) ? "♥" : "♡";
    fav.setAttribute("aria-pressed",String(favorites.has(p.id)));
  });
  fav.setAttribute("aria-pressed", String(favorites.has(p.id)));
  fav.setAttribute("aria-label", p.title + " · sevimlilarga");
  pic.append(img, fav);
  const info = make("div", undefined, "card-body");
  info.append(make("h3", p.title), make("p", money(p.price), "price"));
  if (p.old_price>p.price) info.append(make("s",money(p.old_price),"muted"));
  info.append(
    make("p", p.sizes.join(" · "), "muted"), button("Variant tanlash", "primary", () => select(p)));
  card.append(pic, info); return card;
}
function render() {
  if (!loaded) return;
  const q = by("search").value.trim().toLocaleLowerCase("uz");
  const preferred=new Set([...favorites,...seen].map(find).filter(Boolean).map(p=>p.category));
  const pool = category==="recommended" ? products.filter(p=>!favorites.has(p.id) && (!preferred.size || preferred.has(p.category))) : category==="seen" ? seen.map(find).filter(Boolean) :
    category==="new" ? products.slice(0,8) : products.filter(p => category==="all" || p.category===category);
  const visible = pool.filter(p =>
    [p.title, config.categories?.[p.category] || "", ...p.colors, ...p.sizes].join(" ").toLocaleLowerCase("uz").includes(q));
  if (by("sort").value==="low") visible.sort((a,b)=>a.price-b.price);
  if (by("sort").value==="high") visible.sort((a,b)=>b.price-a.price);
  by("catalog-state").textContent = visible.length ? visible.length + " ta mahsulot" :
    category==="seen" && !pool.length ? "Ko‘rgan liboslaringiz shu yerda saqlanadi." : products.length ? "Bu qidiruvda mahsulot topilmadi." : "Yangi liboslar tez orada. Yangiliklarni Telegram kanalimizda kuzating.";
  by("grid").replaceChildren(...visible.map(productView));
}
function select(p) {
  selected = p;
  seen = [p.id,...seen.filter(id => id!==p.id)].slice(0,16);
  store("seen",seen);
  const pictures = [p.photo,...(p.gallery || [])].filter(Boolean);
  const gallery = by("gallery"), pages = by("pages");
  gallery.replaceChildren(); pages.replaceChildren();
  pictures.forEach((src,i)=>{
    const img = make("img");
    img.src = src; img.alt = p.title+" "+(i+1); img.loading = i ? "lazy" : "eager";
    gallery.append(img);
    if (pictures.length>1) {
      const dot = button("", "page",()=>gallery.scrollTo({left:i*gallery.clientWidth,behavior:motion()?"smooth":"auto"}));
      dot.setAttribute("aria-label",(i+1)+"-rasm"); pages.append(dot);
    }
  });
  gallery.onscroll = () => Array.from(pages.children).forEach((dot,i) =>
    dot.setAttribute("aria-pressed",String(Math.round(gallery.scrollLeft/gallery.clientWidth)===i)));
  by("share").hidden = !config.bot;
  by("product-title").textContent = p.title;
  by("product-price").textContent = money(p.price);
  by("old-price").hidden=!(p.old_price>p.price); by("old-price").textContent=p.old_price>p.price?(p.category==="look"?"Donalab: ":"Oldingi narx: ")+money(p.old_price):"";
  by("product-description").textContent = p.description || "";
  by("product-description").hidden = !p.description;
  let notice=by("product-delivery-note");
  if (!notice) { notice=make("p",undefined,"muted"); notice.id="product-delivery-note"; by("product-description").after(notice); }
  notice.textContent="🚚 Yetkazish muddati va avans buyurtma tasdiqlanganda aniqlanadi.";
  if (config.bot && /^[A-Za-z0-9_]{5,32}$/.test(config.bot)) {
    const ask=make("a"," Savol berish ↗"); ask.href="https://t.me/"+config.bot+"?start=ask";
    ask.onclick=e=>{if(tg?.initData && tg.openTelegramLink){try{tg.openTelegramLink(ask.href);e.preventDefault();}catch{}}};
    notice.append(ask);
  }
  [[by("size"), p.sizes], [by("color"), p.colors]].forEach(([node, options]) => {
    node.replaceChildren(...options.map((v, i) => { const opt = make("option", v); opt.value = i; return opt; }));
  });
  by("usual-size").closest(".size-assist").hidden=p.category==="look";
  by("usual-size").replaceChildren(new Option("Tanlang",""),...Array.from(new Set([...p.sizes,"XS","S","M","L","XL","XXL"])).map(v=>new Option(v,v)));
  by("size-advice").textContent="O‘lchamlar modelga qarab farq qiladi. Do‘kondan aniq jadval so‘rang.";
  open("product-dialog");
  gallery.scrollLeft=0; gallery.onscroll();
  by("product-dialog").scrollTop=0;
  by("swatches").replaceChildren(...p.colors.map((name,i)=>{
    const swatch=button(name,"quiet",()=>{by("color").value=i; syncColors();});
    const code=palette[name.trim().toLowerCase()];
    if (code) {const chip=make("i");chip.style.backgroundColor=code;swatch.prepend(chip);}
    return swatch;
  }));
  syncColors(false);
}
function favoritesView() {
  const rows = [...favorites].map(find).filter(Boolean);
  const node = by("favorites");
  if (!rows.length) return node.replaceChildren(make("p", "Libosni saqlash uchun rasmdagi ♡ belgisini bosing.", "muted"));
  node.replaceChildren(...rows.map(p => {
    const row = make("div", undefined, "row");
    row.append(make("strong", p.title), button("Tanlash", "quiet", () => select(p)),
      button("Olib tashlash", "quiet", () => { favorites.delete(p.id); persist(); render(); favoritesView(); }));
    return row;
  }));
}
function cartLink(items) {
  const ref = "w1_" + items.map(x => [BigInt(x.id).toString(36), x.size, x.color, x.qty].join("-")).join("_");
  return ref.length <= 64 && /^[A-Za-z0-9_]{5,32}$/.test(config.bot ?? "") ?
    "https://t.me/" + config.bot + "?start=" + ref : null;
}
function validPair(p,s,c) {
  return Boolean(p && p.sizes[s] && p.colors[c] &&
    (!Array.isArray(p.variant_pairs) || p.variant_pairs.some(pair=>pair[0]===p.sizes[s] && pair[1]===p.colors[c])));
}
function cartView() {
  const rows = cart.map(c => ({ c, p: find(c.id) })).filter(({c,p}) => validPair(p,c.size,c.color));
  const node = by("cart");
  const submit = by("checkout");
  const total = rows.reduce((n, {c,p}) => n + c.qty * p.price, 0);
  by("price-total").textContent = rows.length ? "Jami: " + money(total) : "";
  if (!rows.length) node.replaceChildren(make("p", "Katalogdan libos tanlang, o‘lcham va rangni belgilang.", "muted"));
  else node.replaceChildren(...rows.map(({c,p}) => {
    const row = make("div", undefined, "row"), meta = make("div"), actions = make("div", undefined, "row-actions");
    meta.append(make("strong", p.title), make("p", p.sizes[c.size] + " / " + p.colors[c.color] + " · " + money(p.price)));
    const minus = button("−", "quiet", () => {
      if (c.qty === 1) cart = cart.filter(x => x !== c); else c.qty--;
      persist(); cartView();
    });
    minus.setAttribute("aria-label", "Soni kamaytirish");
    const plus = button("+", "quiet", () => { if (c.qty < 5) { c.qty++; persist(); cartView(); } });
    plus.setAttribute("aria-label", "Soni oshirish"); plus.disabled = c.qty === 5;
    actions.append(minus, make("span", String(c.qty)), plus);
    row.append(meta, actions); return row;
  }));
  const href = rows.length ? cartLink(rows.map(x => x.c)) : null;
  by("checkout-note").textContent = config.demo ? "Namunalarga buyurtma berib bo‘lmaydi." :
    config.trial ? "So‘rovni Telegram’da tasdiqlang. Narx va yetkazish muddatini do‘kon bilan kelishasiz." :
    rows.length && !href ? "Savat havolasi juda uzun. Variantlar sonini kamaytiring." :
    "Buyurtma faqat Telegram’da tasdiqlagandan keyin yuboriladi.";
  submit.hidden = config.demo || !href;
  if (href) submit.href = href; else submit.removeAttribute("href");
}
by("checkout").addEventListener("click", e => {
  // When launched as a Telegram Mini App, return to the same bot with a normal deep link.
  if (tg?.initData && typeof tg.openTelegramLink === "function") {
    try { tg.openTelegramLink(e.currentTarget.href); e.preventDefault(); }
    catch { /* fall back to normal navigation */ }
  }
});
by("add").addEventListener("click", () => {
  if (!selected) return;
  const line = { id: selected.id, size: Number(by("size").value), color: Number(by("color").value), qty: 1 };
  if (!validPair(selected,line.size,line.color)) return toast("Bu rang va o‘lcham mavjud emas.");
  const same = cart.find(x => x.id === line.id && x.size === line.size && x.color === line.color);
  if (same && same.qty === 5) return toast("Bir variantdan ko‘pi bilan 5 dona.");
  if (!same && cart.length === 4) return toast("Bir savatda ko‘pi bilan 4 ta variant.");
  if (same) same.qty++; else cart.push(line);
  const origin = by("add").getBoundingClientRect();
  persist(); by("product-dialog").close(); turn(3); fly(origin); toast("Savatga qo‘shildi.");
});
for (const d of doc.querySelectorAll("dialog")) {
  d.querySelector(".close").addEventListener("click", () => d.close());
}
by("size-open").addEventListener("click", () => open("size-dialog"));
let renderFrame;
by("search").addEventListener("input",()=>{cancelAnimationFrame(renderFrame); renderFrame=requestAnimationFrame(render);});
by("sort").addEventListener("change",render);
by("usual-size").onchange=()=>{
  if(!selected)return;const value=by("usual-size").value;const index=selected.sizes.indexOf(value);
  if(index>=0 && !by("size").options[index].disabled){by("size").value=String(index);by("size-advice").textContent=value+" mavjud. Bu tanlov, moslik kafolati emas; aniq o‘lcham jadvalini tekshiring.";}
  else by("size-advice").textContent=value?"Bu o‘lcham mavjud emas. Taxminiy almashtirish tavsiya qilinmaydi.":"Odatdagi o‘lchamingizni tanlang." ;
};
by("search-form").addEventListener("submit", e => e.preventDefault());
by("load-again").addEventListener("click", load);
async function load() {
  by("skeleton").hidden = false; by("load-again").hidden = true;
  try {
    const response = await fetch("/api/catalog", {cache:"no-store"});
    if (!response.ok) throw Error("catalog");
    config = await response.json();
    if (!Array.isArray(config.products)) throw Error("catalog");
    const seasons={winter:["QISH","Qorli tog‘larda qishki klassik liboslar"],spring:["BAHOR","Sakura bog‘ida bahorgi liboslar"],summer:["YOZ","Dengiz bo‘yida yozgi liboslar"],autumn:["KUZ","Oltin barglar orasida kuzgi liboslar"]};
    const sk=Object.hasOwn(seasons,config.season)?config.season:"winter";
    by("season-cover").src="/season/"+sk+".jpg";
    by("season-cover").alt=seasons[sk][1];
    by("season-label").textContent="DON WEAR · "+seasons[sk][0];
    products = config.products.filter(p => isId(p.id));
    cart = cart.filter(c => { const p = find(c.id); return validPair(p,c.size,c.color); });
    favorites = new Set([...favorites].filter(id => find(id)));
    by("demo-note").hidden = !config.demo;
    if (typeof config.channel === "string" && /^@[A-Za-z0-9_]{5,32}$/.test(config.channel)) {
      by("channel").href = "https://t.me/" + config.channel.slice(1);
      by("channel").hidden = false;
    }
    loaded = true; persist(); filters(); render();
  } catch {
    by("catalog-state").textContent = "Katalog yuklanmadi. Aloqani tekshirib qayta urinib ko‘ring.";
    by("load-again").hidden = false;
  } finally { by("skeleton").hidden = true; }
}
async function getProfile() {
  if (!tg?.initData) return null;
  try {
    const res=await fetch("/api/me",{cache:"no-store",credentials:"omit",headers:{Authorization:"tma "+tg.initData}});
    if (!res.ok) return null;
    const data=await res.json();
    return isId(data.user?.id) && Array.isArray(data.orders) ? data : null;
  } catch { return null; }
}
const statusText={yangi:"Ko‘rib chiqilmoqda",qabul:"Tasdiqlandi",yolda:"Yo‘lda",tayyor:"Olib ketishga tayyor",yetkazildi:"Yetkazildi",bekor:"Bekor qilindi"};
let profileMode="active";
function renderProfile(data){
  const node=by("profile-body");
  if(!data){
    node.replaceChildren(make("h3","Shaxsiy kabinetingiz"),make("p","Profilni xavfsiz ochish uchun Telegram’dagi DON WEAR botidan Do‘kon saytini qayta oching.","muted"));
    const link=/^[A-Za-z0-9_]{5,32}$/.test(config.bot ?? "") ? "https://t.me/"+config.bot+"?start=catalog" : null; if(link){const a=make("a","Botni ochish ↗","primary");a.href=link;node.append(a);} return;
  }
  const hero=make("section",undefined,"profile-hero"), head=make("div",undefined,"profile-card");
  const avatar=make("span",data.user.name.slice(0,1).toUpperCase(),"profile-avatar");
  const name=make("div",undefined,"profile-name");
  name.append(make("p","DON WEAR · Shaxsiy kabinet","profile-kicker"),make("h3",data.user.name),make("p",data.user.username?"@"+data.user.username:"Telegram a’zosi","muted"));
  head.append(avatar,name);hero.append(head,make("span","✓ Telegram orqali tasdiqlangan","profile-verified"));
  const finished=o=>["yetkazildi","bekor"].includes(o.status);
  const counts=data.summary||{total:data.orders.length,active:data.orders.filter(o=>!finished(o)).length,delivered:data.points};
  const metrics=make("div",undefined,"profile-metrics");
  const actions=make("section",undefined,"profile-actions");
  actions.append(button("♡ Sevimlilar · "+favorites.size,"quiet",()=>turn(2)),button("Savat · "+cart.reduce((n,x)=>n+x.qty,0),"quiet",()=>turn(3)),button("O‘lcham qo‘llanmasi","quiet",()=>open("size-dialog")));
  const section=make("section",undefined,"profile-section");
  section.id="profile-detail";
  const title=make("h3","Buyurtmalarim"), tabs=make("div",undefined,"profile-tabs"), list=make("div",undefined,"profile-orders");
  const coin=make("div",undefined,"profile-coin");
  const coinAmount=v=>String(v||0).replace(/\B(?=(\d{3})+(?!\d))/g," ")+" DON COIN";
  coin.append(make("p","Mavjud balans","muted"),make("strong",coinAmount(data.coin_balance),"coin-total"),make("p","1 DON COIN = 1 so‘mlik chegirma.","muted"));
  if(data.coin_summary){
    const breakdown=make("div",undefined,"coin-breakdown");
    for(const [label,amount] of [["Hisoblangan bonus",data.coin_summary.earned],["Chegirmaga ajratilgan",data.coin_summary.used]]){
      const item=make("div");item.append(make("span",label,"muted"),make("strong",coinAmount(amount)));breakdown.append(item);
    }
    coin.append(breakdown);
  }
  coin.append(make("p","Bonus faqat to‘langan, yetkazilgan va tannarxi tasdiqlangan xariddan hisoblanadi. Chegirma keyingi buyurtmada, to‘lov rejasi tuzilishidan oldin ishlatiladi.","profile-note"));
  const botLink=(label,query,cls)=>{
    if(!/^[A-Za-z0-9_]{5,32}$/.test(config.bot??""))return;
    const a=make("a",label,cls);a.href="https://t.me/"+config.bot+"?start="+query;
    a.onclick=e=>{if(tg?.initData && tg.openTelegramLink){try{tg.openTelegramLink(a.href);e.preventDefault();}catch{}}};coin.append(a);
  };
  if(data.coin_balance>0)botLink("Bonus ishlatish","orders","primary");
  botLink("Botda bonuslarim","bonus",data.coin_balance>0?"quiet":"primary");
  const buttons=[];
  const draw=(mode,scroll=false)=>{
    profileMode=mode;
    for(const b of buttons)b.setAttribute("aria-pressed",String(b.dataset.mode===mode));
    for(const b of tabs.children)b.setAttribute("aria-pressed",String(b.dataset.mode===mode));
    const showCoin=mode==="coin";
    title.textContent=showCoin?"DON COIN":"Buyurtmalarim";
    tabs.hidden=showCoin;list.hidden=showCoin;coin.hidden=!showCoin;
    if(!showCoin){
      const orders=data.orders.filter(o=>mode==="all"||(mode==="active"?!finished(o):finished(o)));
      list.replaceChildren();
      if(!orders.length){
        const empty=make("div",undefined,"profile-empty");
        const message=mode==="active"?"Hozir faol buyurtmangiz yo‘q":mode==="history"?"Buyurtmalar tarixi bo‘sh":"Hali buyurtmangiz yo‘q";
        empty.append(make("strong",message),make("p",mode==="history"?"Yakunlangan yoki bekor qilingan buyurtmalar shu yerda ko‘rinadi.":"Yoqtirgan libosingizni katalogdan tanlang.","muted"));
        if(mode!=="history")empty.append(button("Katalogga o‘tish","primary",()=>turn(1)));list.append(empty);
      }
      for(const o of orders){
        const row=make("article",undefined,"order-card"), top=make("div",undefined,"profile-order-top");
        top.append(make("span","#"+o.id,"muted"),make("span",statusText[o.status]||"Holat tekshirilmoqda","order-status"));
        row.append(top,make("strong",o.title),make("p",o.size+" / "+o.color+" × "+o.quantity,"muted"),make("p",money(o.price*o.quantity),"profile-order-price"));
        row.append(make("p","To‘lov: "+({pending:"Kutilmoqda",partial:"Avans to‘landi",paid:"To‘landi",refunded:"Qaytarildi"}[o.payment]||"Kutilmoqda"),"muted"));
        const step=["yangi","qabul","yolda","tayyor","yetkazildi"].indexOf(o.status);
        if(step>=0){const progress=make("div",undefined,"profile-progress");progress.setAttribute("aria-label",statusText[o.status]);for(let i=0;i<5;i++)progress.append(make("span",undefined,i<=step?"reached":""));row.append(progress);}
        list.append(row);
      }
      if(counts.total>data.orders.length)list.append(make("p","Oxirgi "+data.orders.length+" ta buyurtma ko‘rsatilgan.","profile-note"));
    }
    if(scroll)section.scrollIntoView({block:"start",behavior:"smooth"});
  };
  for(const [v,l,mode] of [[counts.total,"Buyurtma","all"],[counts.active,"Jarayonda","active"],[data.coin_balance||0,"DON COIN","coin"]]){
    const m=button("","profile-metric",()=>draw(mode,true));
    m.append(make("strong",v),make("span",l));m.dataset.mode=mode;m.setAttribute("aria-controls","profile-detail");metrics.append(m);buttons.push(m);
  }
  for(const [label,mode] of [["Barchasi","all"],["Jarayonda","active"],["Tarix","history"]]){
    const b=button(label,"quiet",()=>draw(mode));b.dataset.mode=mode;tabs.append(b);
  }
  section.append(title,tabs,list,coin);
  node.replaceChildren(hero,metrics,actions,section);
  draw(profileMode);
}
let opening=false;
async function profileView(){
  if(opening)return;opening=true;
  by("profile-body").replaceChildren(make("p","Yangilanmoqda…","muted"));
  const data=await getProfile();
  if(data?.user.id!==identity?.user.id){renderProfile(null);opening=false;return;}
  renderProfile(data);opening=false;
}
by("profile-open").onclick=()=>{open("profile-dialog");profileView();};
by("profile-refresh").onclick=profileView;
async function start(){
  identity=await getProfile();
  if(identity){
    scope="tg."+identity.user.id;
    by("profile-initial").textContent=identity.user.name.slice(0,1).toUpperCase();
    by("profile-initial").hidden=false;
  }
  const f=read("favorites",[]),c=read("cart",[]);
  favorites=new Set((Array.isArray(f)?f:[]).filter(isId));
  cart=(Array.isArray(c)?c:[]).filter(x=>x&&isId(x.id)&&Number.isInteger(x.size)&&x.size>=0&&x.size<=9&&Number.isInteger(x.color)&&x.color>=0&&x.color<=9&&Number.isInteger(x.qty)&&x.qty>=1&&x.qty<=5).slice(0,4);
  seen=read("seen",[]);if(!Array.isArray(seen))seen=[];
  persist();await load();
}
start();

const dial = by("orbit"), tabs = Array.from(dial.children);
let current = 1, audio, audible = read("sound", true), startX;
function soundLabel() {
  by("sound").textContent = audible ? "♪ Ovoz yoqilgan" : "Ovoz o‘chiq";
  by("sound").setAttribute("aria-pressed", String(audible));
}
soundLabel();
by("sound").onclick = () => {
  audible = !audible;
  store("sound", audible); soundLabel();
  if (audible) tick();
};
function tick(nav = false) {
  if (!audible) return;
  try {
    audio ??= new AudioContext();
    if (audio.state === "suspended") audio.resume().catch(() => {});
    const tone = audio.createOscillator(), gain = audio.createGain(), t = audio.currentTime;
    tone.frequency.setValueAtTime(nav ? 540 : 780, t);
    tone.frequency.exponentialRampToValueAtTime(nav ? 930 : 460, t + .085);
    gain.gain.setValueAtTime(0, t);
    gain.gain.linearRampToValueAtTime(.046, t + .006);
    gain.gain.exponentialRampToValueAtTime(.0001, t + .12);
    tone.connect(gain).connect(audio.destination); tone.start(t); tone.stop(t + .13);
  } catch {}
}
doc.addEventListener("click", e => {
  if (e.target.closest("button:not(#sound), a") && !dial.contains(e.target)) tick();
}, true);
function positionTabs(delta=0) {
  by("cart-short").hidden = current!==1 || !!delta;
  tabs.forEach((tab, i) => {
    const d = (i-current+5)%4-1;
    const last = Number(tab.dataset.angle ?? d);
    const step = ((d - last) % 4 + 6) % 4 - 2;
    const angle = last + step;
    tab.dataset.angle = angle;
    tab.inert = d === 2;
    tab.setAttribute("aria-current", String(!d));
    const t = (angle + delta)*90;
    const depth = Math.cos(t*Math.PI/180);
    tab.style.opacity = String(Math.max(0, .79+depth*(depth < 0 ? .98 : .21)));
    tab.style.transform = 'scaleY(.37) rotate('+t+'deg) translateY(-103px) rotate('+(-t)+'deg) scaleY(2.7027) scale('+(.84+.16*depth)+')';
  });
}
function turn(i) {
  current = (i+4)%4;
  positionTabs();
  for (const d of doc.querySelectorAll("dialog[open]")) d.close();
  if (current < 2) {
    if (!current) by("search").focus({preventScroll:true});
    else { by("search").blur(); by("search").value=""; category="all"; filters(); render(); }
    by("catalog").scrollIntoView({block:"start"});
  } else {
    if (current === 2) favoritesView(); else cartView();
    by(current === 2 ? "fav-dialog" : "cart-dialog").show();
  }
}
function rotateTo(i) {
  tick(true);
  try { if (tg?.isVersionAtLeast?.("6.1")) tg.HapticFeedback.selectionChanged(); } catch {}
  turn(i);
}
by("cart-short").onclick=()=>turn(3);
tabs.forEach((tab,i) => tab.onclick = () => rotateTo(i));
dial.onpointerdown = e => {
  startX = e.clientX;
  (e.target.closest("button") || dial).setPointerCapture(e.pointerId);
  dial.classList.add("drag");
};
dial.onpointermove = e => {
  if (startX!==undefined) positionTabs(Math.min(1, Math.max(-1,(e.clientX-startX)/112)));
};
dial.onpointercancel = () => { startX = undefined; dial.classList.remove("drag");positionTabs(); };
dial.onpointerup = e => {
  dial.classList.remove("drag");
  const dx = e.clientX - startX;
  startX = undefined;
  if (Math.abs(dx) > 28) {
    const block = e => e.stopImmediatePropagation();
    dial.addEventListener("click", block, {once:true,capture:true});
    setTimeout(() => dial.removeEventListener("click", block, true), 250);
    rotateTo(current + (dx < 0 ? 1 : -1));
  } else positionTabs();
};
dial.onkeydown = e => {
  if (["ArrowRight","ArrowLeft"].includes(e.key)) {
    e.preventDefault(); rotateTo(current + (e.key === "ArrowRight" ? 1 : -1)); tabs[current].focus();
  }
};
for (const d of doc.querySelectorAll("#fav-dialog,#cart-dialog")) d.onclose = () => {
  if (!by("fav-dialog").open && !by("cart-dialog").open) { current = 1; positionTabs(); }
};
positionTabs();

const palette={qora:"#101010",oq:"#fff",kulrang:"#888",yashil:"#36824b",qizil:"#c33134","ko‘k":"#26539b","ko'k":"#26539b",kok:"#26539b",moviy:"#64bfe7",sariq:"#f5d248",bejeviy:"#d6c6a9",qumrang:"#ceac83",jigarrang:"#754125",pushti:"#e99eba",binafsha:"#8241b3",krem:"#ede1cb"};
function syncColors(animate=true){
  const color=by("color").selectedIndex, gallery=by("gallery");
  if (selected) {
    const sizes=by("size");
    Array.from(sizes.options).forEach((opt,i)=>{ opt.disabled=!validPair(selected,i,color); });
    if (sizes.selectedIndex<0 || sizes.options[sizes.selectedIndex].disabled) {
      sizes.selectedIndex=Array.from(sizes.options).findIndex(opt=>!opt.disabled);
    }
    by("add").disabled=sizes.selectedIndex<0;
  }
  Array.from(by("swatches").children).forEach((x,i)=>x.setAttribute("aria-pressed",String(i===color)));
  const index=selected?.color_photos?.[String(color)];
  if (Number.isInteger(index) && index>=0 && index<gallery.children.length) {
    gallery.scrollTo({left:index*gallery.clientWidth,behavior:animate && motion()?"smooth":"auto"});
  }
}
by("color").onchange=syncColors;
by("share").onclick=()=>{
  const item="https://t.me/"+config.bot+"?start=p_"+selected.id;
  const url="https://t.me/share/url?url="+encodeURIComponent(item)+"&text="+encodeURIComponent(selected.title+" · "+money(selected.price));
  if(tg?.initData && tg.openTelegramLink) tg.openTelegramLink(url);
  else window.open(url,"_blank","noopener,noreferrer");
};
function motion(){return !matchMedia("(prefers-reduced-motion: reduce)").matches;}
function fly(r){
  if(!motion())return;
  const item=make("img");
  const pictures=[selected.photo,...(selected.gallery || [])].filter(Boolean);
  item.src=pictures[selected.color_photos?.[String(by("color").selectedIndex)]] || pictures[0] || "/placeholder.svg";
  item.className="flying";doc.body.append(item);
  const x=r.left+r.width/2-22,y=r.top;
  const anim=item.animate([{transform:"translate("+x+"px,"+y+"px)"},{transform:"translate("+(innerWidth/2-22)+"px,"+(innerHeight-92)+"px) scale(.3)",opacity:.2}],{duration:390,easing:"ease-in"});
  anim.onfinish=()=>item.remove();
}

