"""Turn a compact public cart reference into a server-priced private order draft."""
import json
import re
import time
import fulfillment
import delivery


def migrate(db):
    with db:
        p = {r[1] for r in db.execute("PRAGMA table_info(products)")}
        if "paused" not in p: db.execute("ALTER TABLE products ADD COLUMN paused INTEGER NOT NULL DEFAULT 0")
        if "category" not in p:
            db.execute("ALTER TABLE products ADD COLUMN category TEXT NOT NULL DEFAULT 'boshqa'")
        o = {r[1] for r in db.execute("PRAGMA table_info(orders)")}
        if "quantity" not in o:
            db.execute("ALTER TABLE orders ADD COLUMN quantity INTEGER NOT NULL DEFAULT 1")
        for name, definition in (("created","INTEGER NOT NULL DEFAULT 0"),("completed","INTEGER NOT NULL DEFAULT 0"),("actual_cost","INTEGER"),("payment","TEXT NOT NULL DEFAULT 'pending'"),("payment_at","INTEGER NOT NULL DEFAULT 0")):
            if name not in o: db.execute("ALTER TABLE orders ADD COLUMN "+name+" "+definition)
        db.execute("CREATE INDEX IF NOT EXISTS orders_uid_id ON orders(uid,id)")
        db.execute("CREATE TABLE IF NOT EXISTS telegram_inbox(update_id INTEGER PRIMARY KEY,payload TEXT,received INTEGER NOT NULL,attempts INTEGER NOT NULL DEFAULT 0,retry_at INTEGER NOT NULL DEFAULT 0)")
        db.execute("CREATE TABLE IF NOT EXISTS web_drafts(uid INTEGER PRIMARY KEY,"
                   "nonce INTEGER NOT NULL, items TEXT NOT NULL, created INTEGER NOT NULL)")
        db.execute("CREATE TABLE IF NOT EXISTS web_receipts(uid INTEGER NOT NULL,"
                   "nonce INTEGER NOT NULL, ids TEXT NOT NULL, PRIMARY KEY(uid,nonce))")


def parse_cart(ref):
    if len(ref) > 64 or not re.fullmatch(r"w1_(?:[0-9a-z]{1,12}-[0-9]-[0-9]-[1-5])"
                                         r"(?:_[0-9a-z]{1,12}-[0-9]-[0-9]-[1-5]){0,3}", ref):
        raise ValueError("invalid cart")
    result = []
    seen = set()
    for line in ref[3:].split("_"):
        n, s, c, q = line.split("-")
        key = (int(n, 36), int(s), int(c))
        if not 0 < key[0] <= 10**18 or key in seen:
            raise ValueError("invalid or repeated product")
        seen.add(key)
        result.append((*key, int(q)))
    return result


def get_items(shop, choices, lock=False):
    result = []
    for pid, si, ci, qty in choices:
        p = shop.product(pid, lock=lock)
        if p is None:
            raise ValueError("product not available")
        sizes, colors = json.loads(p["sizes"]), json.loads(p["colors"])
        if not 0 <= si < len(sizes) or not 0 <= ci < len(colors):
            raise ValueError("no such variant")
        if not fulfillment.valid_pair(shop,pid,sizes[si],colors[ci]): raise ValueError("no such variant")
        result.append({"id": pid, "size": sizes[si], "color": colors[ci],
                       "title": p["title"], "price": p["price"], "quantity": qty})
    return result


def show(shop, uid, ref, nonce):
    try:
        choices = parse_cart(ref)
        items = get_items(shop, choices)
    except ValueError:
        return shop.send(uid, "Savatdagi mahsulot yoki variant mavjud emas. Saytni yangilab, qayta tanlang.")
    now = int(time.time())
    with shop.db:
        shop.db.execute("DELETE FROM web_drafts WHERE created<?", (now - 1800,))
        shop.db.execute("INSERT INTO web_drafts VALUES(?,?,?,?) ON CONFLICT(uid) DO UPDATE SET nonce=excluded.nonce,items=excluded.items,created=excluded.created",
                        (uid, nonce, json.dumps({"choices": choices, "items": items}), now))
    total = sum(i["price"] * i["quantity"] for i in items)
    labels = [f"{i['title']} · {i['size']}/{i['color']} × {i['quantity']} · "
              f"{shop.money(i['price'] * i['quantity'])}" for i in items]
    shop.send(uid, "🤍 Ajoyib tanlov!\n\n🛍 Sizning savatingiz\n" + "\n".join(labels) +
              f"\n\n💰 Jami: {shop.money(total)}\n\nHammasi to‘g‘ri bo‘lsa, buyurtmani yuboring. To‘lov hozir olinmaydi. Mavjudlik va muddatni do‘kon tasdiqlaydi.",
              reply_markup=shop.keys((shop.button("✅ Buyurtmani yuborish", f"webok:{nonce}"),
                                      shop.button("Bekor qilish", f"webstop:{nonce}")),))


def confirm(shop, uid, nonce, cancel=False):
    prev = shop.db.execute("SELECT ids FROM web_receipts WHERE uid=? AND nonce=?",
                           (uid, nonce)).fetchone()
    if prev:
        return shop.send(uid, "Bu savat avval yuborilgan: " + prev["ids"] + ".")
    draft = shop.db.execute("SELECT items,created FROM web_drafts WHERE uid=? AND nonce=?",
                            (uid, nonce)).fetchone()
    if not draft or time.time() - draft["created"] > 1800:
        return shop.send(uid, "Savat eskirgan. Saytdan qayta oching.")
    if cancel:
        with shop.db:
            shop.db.execute("DELETE FROM web_drafts WHERE uid=? AND nonce=?", (uid, nonce))
        return shop.send(uid, "Savat bekor qilindi.")
    obj = json.loads(draft["items"])
    try:
        items = get_items(shop, obj["choices"])
        if items != obj["items"]:
            raise ValueError("terms changed")
    except ValueError:
        with shop.db:
            shop.db.execute("DELETE FROM web_drafts WHERE uid=? AND nonce=?", (uid, nonce))
        return shop.send(uid, "Mahsulot yoki narx o‘zgardi. Saytni yangilab, savatni yana oching.")
    if shop.relay and not shop.persistent:
        summary = "\n".join(f"#{nonce*10+n} {i['title']} · {i['size']}/{i['color']} × {i['quantity']} · "
                             f"{shop.money(i['price']*i['quantity'])}" for n,i in enumerate(items,1))
        if not shop.forward_request(uid, summary,[nonce*10+n for n in range(1,len(items)+1)]):
            return
    received = []
    with shop.db:
        try:
            if get_items(shop,obj["choices"],lock=True)!=items:
                raise ValueError("terms changed")
        except ValueError:
            return shop.send(uid,"Mahsulot yoki narx o‘zgardi. Saytni yangilab, savatni yana oching.")
        for pos, i in enumerate(items, 1):
            # v2 single-order nonces are positive Telegram update IDs.
            cur = shop.db.execute("INSERT INTO orders(id,uid,product,title,price,size,color,nonce,quantity,created)"
                 " VALUES(?,?,?,?,?,?,?,?,?,?) RETURNING id", (nonce*10+pos if shop.relay else None,uid, i["id"], i["title"], i["price"],
                 i["size"], i["color"], -(nonce * 10 + pos), i["quantity"],int(time.time())))
            oid=cur.fetchone()["id"]
            fulfillment.snapshot(shop,oid,i["id"],i["size"],i["color"])
            received.append(f"#{oid}")
        delivery.group(shop,[int(x[1:]) for x in received])
        ids = ", ".join(received)
        shop.db.execute("INSERT INTO web_receipts VALUES(?,?,?)", (uid, nonce, ids))
        shop.db.execute("DELETE FROM web_drafts WHERE uid=? AND nonce=?", (uid, nonce))
    lines = [f"{oid} {i['title']} · {i['size']}/{i['color']} × {i['quantity']}"
             for oid, i in zip(received, items)]
    if not shop.relay or shop.persistent:
        shop.best_effort(shop.admin, "🛍 Saytdan yangi buyurtma\n" + "\n".join(lines) + "\n/orders",
                     reply_markup=fulfillment.notice_keys(shop,uid,[int(x[1:]) for x in received]))
    total = sum(i["price"] * i["quantity"] for i in items)
    detail = "\n".join(f"{i['title']} · {i['size']}/{i['color']} × {i['quantity']}" for i in items)
    shop.receipt(uid, f"✅ Buyurtmangiz qabul qilindi!\n\n📋 Raqam(lar): {ids}\n"
              f"{detail}\n💰 Jami: {shop.money(total)}\n"
              "📦 Holati: Ko‘rib chiqilmoqda\n\n"
              "DON WEAR’ni tanlaganingiz uchun chin dildan rahmat! 🤍\n"
              "Do‘kon buyurtmangizni ko‘rib chiqadi. Holatini /myorders orqali kuzatishingiz mumkin.\n"
              "Xaridingiz barakali bo‘lsin!",
              int(received[0][1:]))

