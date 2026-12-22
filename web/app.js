"use strict";
const by = id => document.getElementById(id);
const doc = document;
const tg = window.Telegram?.WebApp;
tg?.ready?.();
const STORE = "donwear.store.v3.";
const read = (key, fallback) => { try { return JSON.parse(localStorage.getItem(STORE + key)) ?? fallback; } catch { return fallback; } };
const store = (key, value) => { try { localStorage.setItem(STORE + key, JSON.stringify(value)); } catch {} };
const isId = id => typeof id === "string" && /^[1-9][0-9]{0,17}$/.test(id);
let favorites = new Set((Array.isArray(read("favorites", [])) ? read("favorites", []) : []).filter(isId));
let cart = (Array.isArray(read("cart", [])) ? read("cart", []) : []).filter(x =>
  x && isId(x.id) && Number.isInteger(x.size) && x.size >= 0 && x.size <= 9 &&
  Number.isInteger(x.color) && x.color >= 0 && x.color <= 9 && Number.isInteger(x.qty) && x.qty >= 1 && x.qty <= 5).slice(0, 4);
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
  by("fav-count").textContent = favorites.size;
  by("cart-count").textContent = cart.reduce((n, x) => n + x.qty, 0);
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
function filters() {
  const all = [["all", "Barchasi"], ...Object.entries(config.categories ?? {})];
  by("filters").replaceChildren(...all.map(([key, label]) => {
    const b = button(label, "quiet", () => { category = key; filters(); render(); });
    b.setAttribute("aria-pressed", String(category === key)); return b;
  }));
}
function productView(p) {
  const card = make("article", undefined, "card");
  const pic = make("div", undefined, "pic");
  const img = make("img");
  img.src = p.photo || "/placeholder.svg";
  img.alt = p.photo ? p.title : "";
  img.loading = "lazy";
  img.addEventListener("error", () => { if (!img.src.endsWith("/placeholder.svg")) img.src = "/placeholder.svg"; });
  const fav = button(favorites.has(p.id) ? "♥" : "♡", "quiet favorite", () => {
    if (favorites.has(p.id)) favorites.delete(p.id); else favorites.add(p.id);
    persist(); render(); favoritesView();
  });
  fav.setAttribute("aria-pressed", String(favorites.has(p.id)));
  fav.setAttribute("aria-label", p.title + " · sevimlilarga");
  pic.append(img, fav);
  const info = make("div", undefined, "card-body");
  info.append(make("h3", p.title), make("p", money(p.price), "price"),
    make("p", p.sizes.join(" · "), "muted"), button("Variant tanlash", "primary", () => select(p)));
  card.append(pic, info); return card;
}
function render() {
  if (!loaded) return;
  const q = by("search").value.trim().toLocaleLowerCase("uz");
  const visible = products.filter(p => (category === "all" || p.category === category) &&
    [p.title, config.categories?.[p.category] || "", ...p.colors].join(" ").toLocaleLowerCase("uz").includes(q));
  by("catalog-state").textContent = visible.length ? visible.length + " ta mahsulot" :
    products.length ? "Bu qidiruvda mahsulot topilmadi." : "Katalog hozircha bo‘sh.";
  by("grid").replaceChildren(...visible.map(productView));
}
function select(p) {
  selected = p;
  by("product-title").textContent = p.title;
  by("product-price").textContent = money(p.price);
  [[by("size"), p.sizes], [by("color"), p.colors]].forEach(([node, options]) => {
    node.replaceChildren(...options.map((v, i) => { const opt = make("option", v); opt.value = i; return opt; }));
  });
  open("product-dialog");
}
function favoritesView() {
  const rows = [...favorites].map(find).filter(Boolean);
  const node = by("favorites");
  if (!rows.length) return node.replaceChildren(make("p", "Hali sevimli mahsulot yo‘q.", "muted"));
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
function cartView() {
  const rows = cart.map(c => ({ c, p: find(c.id) })).filter(({c,p}) => p && p.sizes[c.size] && p.colors[c.color]);
  const node = by("cart");
  const submit = by("checkout");
  const total = rows.reduce((n, {c,p}) => n + c.qty * p.price, 0);
  by("price-total").textContent = rows.length ? "Jami: " + money(total) : "";
  if (!rows.length) node.replaceChildren(make("p", "Savat hozircha bo‘sh.", "muted"));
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
  by("checkout-note").textContent = config.demo ? "Sinov rejimida haqiqiy buyurtma yuborilmaydi." :
    config.trial ? "Vaqtinchalik sinov: faqat do‘kon egasi test buyurtmasini yuborishi mumkin." :
    rows.length && !href ? "Savat havolasi juda uzun. Variantlar sonini kamaytiring." :
    "Buyurtma faqat Telegram’da tasdiqlagandan keyin yuboriladi.";
  submit.hidden = !href;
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
  const same = cart.find(x => x.id === line.id && x.size === line.size && x.color === line.color);
  if (same && same.qty === 5) return toast("Bir variantdan ko‘pi bilan 5 dona.");
  if (!same && cart.length === 4) return toast("Bir savatda ko‘pi bilan 4 ta variant.");
  if (same) same.qty++; else cart.push(line);
  persist(); by("product-dialog").close(); toast("Savatga qo‘shildi.");
});
for (const d of doc.querySelectorAll("dialog")) {
  d.querySelector(".close").addEventListener("click", () => d.close());
}
by("fav-open").addEventListener("click", () => { favoritesView(); open("fav-dialog"); });
by("cart-open").addEventListener("click", () => { cartView(); open("cart-dialog"); });
by("size-open").addEventListener("click", () => open("size-dialog"));
by("search").addEventListener("input", render);
by("search-form").addEventListener("submit", e => e.preventDefault());
by("load-again").addEventListener("click", load);
async function load() {
  by("load-again").hidden = true;
  try {
    const response = await fetch("/api/catalog", {cache:"no-store"});
    if (!response.ok) throw Error("catalog");
    config = await response.json();
    if (!Array.isArray(config.products)) throw Error("catalog");
    products = config.products.filter(p => isId(p.id));
    cart = cart.filter(c => { const p = find(c.id); return p && p.sizes[c.size] && p.colors[c.color]; });
    favorites = new Set([...favorites].filter(id => find(id)));
    by("demo-note").hidden = !(config.demo || config.trial);
    if (config.trial) by("demo-note").textContent = "Sinov rejimi — buyurtmalar vaqtinchalik, faqat do‘kon egasi test qila oladi.";
    if (typeof config.channel === "string" && /^@[A-Za-z0-9_]{5,32}$/.test(config.channel)) {
      by("channel").href = "https://t.me/" + config.channel.slice(1);
      by("channel").hidden = false;
    }
    loaded = true; persist(); filters(); render();
  } catch {
    by("catalog-state").textContent = "Katalog yuklanmadi. Aloqani tekshirib qayta urinib ko‘ring.";
    by("load-again").hidden = false;
  }
}
persist();
load();
