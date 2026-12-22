"""DonWear: single-instance Telegram long poller with a private SQLite store."""
import json
import logging
import os
import re
import signal
import sqlite3
import sys
import threading
import web_orders
from catalog_web import make_http, CATEGORIES
from urllib.parse import urlsplit
import time
import urllib.error
import urllib.request
from pathlib import Path

LOG = logging.getLogger("donwear")
STATUSES = {"yangi": "Yangi", "qabul": "Tasdiqlandi", "yolda": "Yo‘lda",
            "tayyor": "Yetkazishga tayyor", "bekor": "Bekor qilindi"}
NEXT = {"yangi": {"qabul", "bekor"}, "qabul": {"yolda", "bekor"},
        "yolda": {"tayyor", "bekor"}, "tayyor": set(), "bekor": set()}


class TelegramError(Exception):
    def __init__(self, code=0, retry_after=0):
        self.code = code
        self.retry_after = retry_after
        super().__init__(f"Telegram code: {code}")


class Telegram:
    def __init__(self, token):
        self.base = f"https://api.telegram.org/bot{token}/"
        # Do not follow redirects which could transfer the URL containing the token.
        class NoRedirect(urllib.request.HTTPRedirectHandler):
            def redirect_request(self, *args, **kwargs):
                return None
        self.opener = urllib.request.build_opener(NoRedirect())

    def call(self, method, **fields):
        req = urllib.request.Request(self.base + method,
            data=json.dumps(fields).encode(), headers={"Content-Type": "application/json"})
        try:
            with self.opener.open(req, timeout=35) as res:
                data = json.load(res)
        except urllib.error.HTTPError as exc:
            try:
                obj = json.loads(exc.read(8192))
                retry = obj.get("parameters", {}).get("retry_after", 0)
            except (ValueError, AttributeError):
                retry = 0
            raise TelegramError(exc.code, retry) from None
        except (OSError, ValueError):
            raise TelegramError() from None
        if not data.get("ok"):
            raise TelegramError(data.get("error_code", 0))
        return data["result"]


class Shop:
    def __init__(self, db, api, admin, channel, username, public_url='', trial=False):
        self.db, self.api, self.admin, self.channel = db, api, admin, channel
        self.username = username
        self.public_url = public_url
        self.trial = trial
        db.row_factory = sqlite3.Row
        db.executescript("""
        PRAGMA foreign_keys=ON;
        CREATE TABLE IF NOT EXISTS products (
          id INTEGER PRIMARY KEY, title TEXT NOT NULL, price INTEGER NOT NULL,
          sizes TEXT NOT NULL, colors TEXT NOT NULL, photo TEXT,
          active INTEGER NOT NULL DEFAULT 1, post TEXT NOT NULL DEFAULT 'off',
          post_at INTEGER NOT NULL DEFAULT 0, post_id INTEGER, source INTEGER UNIQUE
        );
        CREATE TABLE IF NOT EXISTS drafts (
          uid INTEGER PRIMARY KEY, product INTEGER NOT NULL, step TEXT NOT NULL,
          size TEXT, color TEXT, nonce INTEGER NOT NULL
        );
        CREATE TABLE IF NOT EXISTS orders (
          id INTEGER PRIMARY KEY, uid INTEGER NOT NULL, product INTEGER NOT NULL,
          title TEXT NOT NULL, price INTEGER NOT NULL, size TEXT NOT NULL,
          color TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'yangi',
          nonce INTEGER NOT NULL, UNIQUE(uid, nonce)
        );
        CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
        UPDATE products SET post='check' WHERE post='sending';
        """)
        web_orders.migrate(db)

    def send(self, chat, message, **args):
        if self.trial:
            message = "🧪 SINOV · Vaqtinchalik ma’lumotlar.\n\n" + message
        return self.api.call("sendMessage", chat_id=chat, text=message, **args)

    def best_effort(self, chat, message, **args):
        try:
            self.send(chat, message, **args)
        except TelegramError as exc:
            LOG.warning("A private notification failed (code %s).", exc.code)

    @staticmethod
    def keys(*rows):
        return {"inline_keyboard": [list(r) for r in rows]}

    @staticmethod
    def button(label, data):
        return {"text": label, "callback_data": data}

    def product(self, pid):
        return self.db.execute("SELECT * FROM products WHERE id=? AND active=1", (pid,)).fetchone()

    @staticmethod
    def money(price):
        return f"{price:,}".replace(",", " ") + " so‘m"

    def card(self, chat, product, *, channel=False):
        p = product
        text = (f"{p['title']}\n{self.money(p['price'])}\n"
                f"O‘lcham: {', '.join(json.loads(p['sizes']))}\n"
                f"Rang: {', '.join(json.loads(p['colors']))}\n"
                "Oldindan buyurtma. Yetkazish muddatini do‘kon tasdiqlaydi.")
        if channel:
            btn = {"text": "Buyurtma berish",
                   "url": f"https://t.me/{self.username}?start=p_{p['id']}"}
        else:
            btn = self.button("Buyurtma berish", f"buy:{p['id']}")
        args = {"reply_markup": self.keys((btn,))}
        if p["photo"]:
            return self.api.call("sendPhoto", chat_id=chat, photo=p["photo"], caption=text, **args)
        return self.send(chat, text, **args)

    def catalog(self, uid, page=0):
        if not 0 <= page <= 10000:
            return
        rows = self.db.execute("SELECT id,title,price FROM products WHERE active=1 "
            "ORDER BY id DESC LIMIT 11 OFFSET ?", (page * 10,)).fetchall()
        if not rows:
            self.send(uid, "Hozircha bu sahifada mahsulot yo‘q.")
            return
        buttons = [(self.button(p["title"][:35] + " · " + self.money(p["price"]), f"view:{p['id']}"),)
                   for p in rows[:10]]
        nav = []
        if page:
            nav.append(self.button("‹ Oldingi", f"page:{page-1}"))
        if len(rows) > 10:
            nav.append(self.button("Keyingi ›", f"page:{page+1}"))
        if nav:
            buttons.append(tuple(nav))
        self.send(uid, "🛍 DON WEAR katalogi", reply_markup=self.keys(*buttons))

    def show_choices(self, uid, draft, p):
        nonce = draft["nonce"]
        step = draft["step"]
        if step in ("size", "color"):
            field = "sizes" if step == "size" else "colors"
            choices = json.loads(p[field])
            label = "O‘lchamni" if step == "size" else "Rangni"
            return self.send(uid, f"{label} tanlang:", reply_markup=self.keys(*[
                (self.button(item, f"{step}:{nonce}:{i}"),) for i, item in enumerate(choices)
            ], (self.button("Bekor qilish", f"stop:{nonce}"),)))
        summary = (f"{p['title']} · {self.money(p['price'])}\n"
                   f"O‘lcham: {draft['size']}\nRang: {draft['color']}\n"
                   "Yuborsangiz, do‘kon buyurtmani ko‘radi. Bot to‘lov olmaydi.")
        self.send(uid, summary, reply_markup=self.keys(
            (self.button("Buyurtmani yuborish", f"ok:{nonce}"),
             self.button("Bekor qilish", f"stop:{nonce}")),))

    def callback(self, update):
        q = update["callback_query"]
        uid = q.get("from", {}).get("id")
        msg = q.get("message", {})
        chat = msg.get("chat", {})
        if chat.get("type") != "private" or chat.get("id") != uid:
            return
        try:
            self.api.call("answerCallbackQuery", callback_query_id=q["id"])
        except TelegramError:
            pass
        if self.trial and uid != self.admin:
            return self.send(uid, "Do‘kon hozir sinovda. Haqiqiy buyurtmalar hali qabul qilinmaydi.")
        data = q.get("data", "")
        if not re.fullmatch(r"[a-z]+:[0-9]{1,18}(?::[0-9]{1,2})?", data):
            return
        action, value, *extras = data.split(":")
        num = int(value)
        if action in ("webok", "webstop") and not extras:
            return web_orders.confirm(self, uid, num, cancel=action == "webstop")
        if action == "page":
            return self.catalog(uid, num)
        if action in ("view", "buy"):
            p = self.product(num)
            if not p:
                return self.send(uid, "Bu mahsulot hozir buyurtma uchun ochiq emas.")
            if action == "view":
                return self.card(uid, p)
            with self.db:
                self.db.execute("INSERT OR REPLACE INTO drafts VALUES(?,?,'size',NULL,NULL,?)",
                                (uid, num, update["update_id"]))
            draft = self.db.execute("SELECT * FROM drafts WHERE uid=?", (uid,)).fetchone()
            return self.show_choices(uid, draft, p)
        if action == "ok":
            existing = self.db.execute("SELECT id FROM orders WHERE uid=? AND nonce=?",
                                       (uid, num)).fetchone()
            if existing:
                return self.send(uid, f"Buyurtma #{existing['id']} avval qabul qilingan.")
        draft = self.db.execute("SELECT * FROM drafts WHERE uid=? AND nonce=?", (uid, num)).fetchone()
        if not draft:
            return self.send(uid, "Bu tanlov eskirgan. /catalog orqali qayta oching.")
        if action == "stop":
            with self.db:
                self.db.execute("DELETE FROM drafts WHERE uid=?", (uid,))
            return self.send(uid, "Tanlov bekor qilindi.")
        p = self.product(draft["product"])
        if not p:
            return self.send(uid, "Mahsulot buyurtma uchun yopilgan.")
        if action == draft["step"] and action in ("size", "color") and len(extras) == 1:
            choices = json.loads(p["sizes"] if action == "size" else p["colors"])
            i = int(extras[0])
            if i >= len(choices):
                return
            with self.db:
                if action == "size":
                    self.db.execute("UPDATE drafts SET size=?,step='color' WHERE uid=?", (choices[i], uid))
                else:
                    self.db.execute("UPDATE drafts SET color=?,step='confirm' WHERE uid=?", (choices[i], uid))
            new = self.db.execute("SELECT * FROM drafts WHERE uid=?", (uid,)).fetchone()
            return self.show_choices(uid, new, p)
        if action == "ok" and draft["step"] == "confirm":
            with self.db:
                cur = self.db.execute("INSERT INTO orders(uid,product,title,price,size,color,nonce)"
                    " VALUES(?,?,?,?,?,?,?)", (uid, p["id"], p["title"], p["price"],
                    draft["size"], draft["color"], num))
                oid = cur.lastrowid
                self.db.execute("DELETE FROM drafts WHERE uid=?", (uid,))
            self.best_effort(self.admin, (f"🛍 Yangi buyurtma #{oid}\n{p['title']} · {self.money(p['price'])}\n"
                                         f"{draft['size']} / {draft['color']}\n/orders"),
                reply_markup=self.keys(({"text": "Mijoz profili", "url": f"tg://user?id={uid}"},)))
            self.send(uid, f"✅ Buyurtma #{oid} saqlandi. Holati: /myorders")

    def setting(self, key, default=""):
        row = self.db.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
        return row[0] if row else default

    def set_setting(self, key, value):
        with self.db:
            self.db.execute("INSERT OR REPLACE INTO settings VALUES(?,?)", (key, str(value)))

    def validate_channel(self):
        me = self.api.call("getMe")
        chat = self.api.call("getChat", chat_id=self.channel)
        member = self.api.call("getChatMember", chat_id=chat["id"], user_id=me["id"])
        if chat.get("type") != "channel" or member.get("status") != "administrator" or not member.get("can_post_messages"):
            return None
        return chat["id"]

    def admin_command(self, cmd, arg, msg, source):
        if cmd == "/panel":
            return self.send(self.admin, ("DON WEAR boshqaruvi\n"
                "/add, /orders, /status, /hide, /posts, /retry, /markposted, /shop\n"
                "/autopost on yoki /autopost off\n"
                "Mahsulot qo‘shish: xabar yoki surat izohiga yozing:\n"
                "/add\nMahsulot nomi\n250000\nM,L,XL\nQora,Oq\n"
                "Ixtiyoriy 5-qator: ustki, pastki, oyoq, look yoki boshqa.\n"
                "Avtomatik post: " + ("yoqilgan" if self.setting("autopost") == "on" else "o‘chirilgan")))
        if cmd == "/autopost":
            if self.trial and arg == "on":
                return self.send(self.admin, "Sinov rejimida haqiqiy kanalga avtomatik post chiqarilmaydi.")
            if arg == "off":
                self.set_setting("autopost", "off")
                with self.db:
                    self.db.execute("UPDATE products SET post='off' WHERE post='queued'")
                return self.send(self.admin, "Avtomatik postlar to‘xtatildi; navbat bekor qilindi.")
            if arg != "on":
                return self.send(self.admin, "Ishlatish: /autopost on yoki /autopost off")
            try:
                cid = self.validate_channel()
            except TelegramError:
                cid = None
            if not cid:
                return self.send(self.admin, "Kanal tekshirilmadi: botda «Post joylash» huquqi bo‘lsin.")
            self.set_setting("channel_id", cid)
            self.set_setting("autopost", "on")
            return self.send(self.admin, "Yoqildi. Endi faqat /add orqali yangi qo‘shgan mahsulotlaringiz chiqadi.")
        if cmd == "/add":
            parts = [line.strip() for line in arg.splitlines() if line.strip()]
            if (len(parts) not in (4, 5) or not 1 <= len(parts[0]) <= 85
                or not re.fullmatch(r"[0-9]{1,9}", parts[1]) or int(parts[1]) < 1):
                return self.send(self.admin, "To‘rt qator kiriting: nomi, raqamda narxi, o‘lchamlari, ranglari. /panel")
            category = parts[4].lower() if len(parts) == 5 else "boshqa"
            if category not in CATEGORIES:
                return self.send(self.admin, "Kategoriya: ustki, pastki, oyoq, look yoki boshqa.")
            options = [[s.strip() for s in raw.split(",")] for raw in parts[2:4]]
            if any(not 1 <= len(xs) <= 10 or any(not 1 <= len(x) <= 20 for x in xs) for xs in options):
                return self.send(self.admin, "Har biri 20 belgigacha; 1–10 ta variantni vergul bilan ajrating.")
            photo = msg["photo"][-1]["file_id"] if msg.get("photo") else None
            queued = self.setting("autopost") == "on"
            with self.db:
                self.db.execute("INSERT OR IGNORE INTO products(title,price,sizes,colors,photo,post,source,category)"
                    " VALUES(?,?,?,?,?,?,?,?)", (parts[0], int(parts[1]), json.dumps(options[0]),
                    json.dumps(options[1]), photo, "queued" if queued else "off", source, category))
                pid = self.db.execute("SELECT id FROM products WHERE source=?", (source,)).fetchone()[0]
            return self.send(self.admin, f"Mahsulot #{pid} katalogda." + (" Kanal navbatiga qo‘shildi." if queued else ""))
        if cmd == "/hide":
            if not re.fullmatch(r"[0-9]{1,18}", arg):
                return self.send(self.admin, "Ishlatish: /hide 12")
            with self.db:
                self.db.execute("UPDATE products SET active=0,post=CASE WHEN post='queued' THEN 'off' ELSE post END WHERE id=?",
                                (arg,))
            return self.send(self.admin, "Mahsulot mavjud bo‘lsa katalogdan yashirildi. Eski kanal posti o‘chirilmaydi.")
        if cmd == "/orders":
            return self.orders(self.admin, admin=True)
        if cmd == "/posts":
            rows = self.db.execute("SELECT id,title,post FROM products ORDER BY id DESC LIMIT 15").fetchall()
            return self.send(self.admin, "\n".join(f"#{p['id']} {p['title']}: {p['post']}" for p in rows)
                             or "Hali mahsulot yo‘q.")
        if cmd in ("/retry", "/markposted"):
            if not re.fullmatch(r"[0-9]{1,18}", arg):
                return self.send(self.admin, f"Ishlatish: {cmd} 12")
            if cmd == "/retry" and self.setting("autopost") != "on":
                return self.send(self.admin, "Avval /autopost on.")
            target = "queued" if cmd == "/retry" else "sent"
            with self.db:
                cur = self.db.execute("UPDATE products SET post=?,post_at=0 WHERE id=? AND active=1 AND post='check'",
                                      (target, arg))
            return self.send(self.admin, "Yangilandi." if cur.rowcount else "Tekshiriladigan post topilmadi.")
        if cmd == "/status":
            match = re.fullmatch(r"([0-9]{1,18}) (qabul|yolda|tayyor|bekor)", arg)
            if not match:
                return self.send(self.admin, "Ishlatish: /status 12 qabul (yoki yolda, tayyor, bekor)")
            oid, status = match.groups()
            row = self.db.execute("SELECT * FROM orders WHERE id=?", (oid,)).fetchone()
            if not row or status not in NEXT[row["status"]]:
                return self.send(self.admin, "Buyurtma topilmadi yoki bu holatga o‘tib bo‘lmaydi.")
            with self.db:
                self.db.execute("UPDATE orders SET status=? WHERE id=?", (status, oid))
            try:
                self.send(row["uid"], f"Buyurtma #{oid}: {STATUSES[status]}.")
            except TelegramError:
                return self.send(self.admin, "Holat saqlandi, lekin mijozga xabar yetkazilmadi.")
            return self.send(self.admin, f"Buyurtma #{oid} yangilandi.")

    def orders(self, uid, admin=False):
        fields = "SELECT * FROM orders"
        rows = (self.db.execute(fields + " ORDER BY id DESC LIMIT 15").fetchall()
                if admin else self.db.execute(fields + " WHERE uid=? ORDER BY id DESC LIMIT 15", (uid,)).fetchall())
        self.send(uid, "\n".join(f"#{o['id']} {o['title']} · {self.money(o['price'])} · "
            f"{o['size']}/{o['color']} ×{o['quantity']} · {STATUSES[o['status']]}" for o in rows) or "Hali buyurtma yo‘q.")

    def handle(self, update):
        if "callback_query" in update:
            return self.callback(update)
        msg = update.get("message", {})
        user, chat = msg.get("from", {}), msg.get("chat", {})
        uid = user.get("id")
        if not uid or user.get("is_bot") or chat.get("type") != "private" or chat.get("id") != uid:
            return
        body = (msg.get("text") or msg.get("caption") or "").strip()
        match = re.match(r"^(/\w+)(?:@(\w+))?(?:\s+|$)([\s\S]*)$", body)
        if not match:
            return
        cmd, mention, arg = match.groups()
        if mention and mention.lower() != self.username.lower():
            return
        if self.trial and uid != self.admin:
            return self.send(uid, "Do‘kon hozir sinovda. Haqiqiy buyurtmalar hali qabul qilinmaydi.")
        if cmd == "/start" and arg.startswith("w1_"):
            return web_orders.show(self, uid, arg, update["update_id"])
        if cmd == "/shop" or (cmd == "/start" and not arg.strip() and self.public_url):
            if not self.public_url:
                return self.send(uid, "Onlayn sayt hali ulanmagan. Telegram katalogi: /catalog")
            markup = {"keyboard": [[{"text": "🛍 Do‘kon sayti", "web_app": {"url": self.public_url}}]],
                      "resize_keyboard": True}
            return self.send(uid, "Pastdagi tugma katalog saytini ochadi.", reply_markup=markup)
        if cmd == "/start" and re.fullmatch(r"p_[0-9]{1,18}", arg):
            p = self.product(int(arg[2:]))
            return self.card(uid, p) if p else self.send(uid, "Bu mahsulot yopilgan. /catalog")
        if cmd in ("/start", "/catalog"):
            return self.catalog(uid)
        if cmd == "/myorders":
            return self.orders(uid)
        if uid == self.admin:
            return self.admin_command(cmd, arg.strip(), msg, update["update_id"])

    def publish_one(self, now=None):
        now = int(time.time()) if now is None else now
        if self.trial or self.setting("autopost") != "on":
            return
        row = self.db.execute("SELECT * FROM products WHERE active=1 AND post='queued' AND post_at<=? "
                              "ORDER BY id LIMIT 1", (now,)).fetchone()
        if not row:
            return
        # A numeric channel pinned when the owner enabled posting prevents username reassignment.
        cid = self.setting("channel_id")
        if not re.fullmatch(r"-[0-9]{1,20}", cid):
            return
        with self.db:
            self.db.execute("UPDATE products SET post='sending' WHERE id=?", (row["id"],))
        try:
            result = self.card(int(cid), row, channel=True)
        except TelegramError as exc:
            with self.db:
                if exc.code == 429:
                    self.db.execute("UPDATE products SET post='queued',post_at=? WHERE id=?",
                                    (now + max(60, int(exc.retry_after or 0)), row["id"]))
                else:
                    self.db.execute("UPDATE products SET post='check' WHERE id=?", (row["id"],))
            if exc.code != 429:
                self.best_effort(self.admin, f"Kanal posti #{row['id']} tasdiqlanmadi. /posts orqali ko‘ring. "
                    f"Kanalda bo‘lmasa /retry {row['id']}, chiqqan bo‘lsa /markposted {row['id']}.")
            return
        with self.db:
            self.db.execute("UPDATE products SET post='sent',post_id=? WHERE id=?",
                            (result["message_id"], row["id"]))


def main():
    if sys.argv[1:] not in ([], ["--check"]):
        raise SystemExit("Usage: python main.py [--check]")
    check = sys.argv[1:] == ["--check"]
    trial = os.environ.get("DONWEAR_TRIAL") == "1"
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    token = os.environ.get("BOT_TOKEN", "")
    admin = os.environ.get("ADMIN_ID", "")
    channel = os.environ.get("CHANNEL_ID", "")
    if not re.fullmatch(r"[0-9]{5,16}:[A-Za-z0-9_-]{25,100}", token):
        raise SystemExit("Set a valid BOT_TOKEN in the host's secret environment settings.")
    if not re.fullmatch(r"[1-9][0-9]{1,17}", admin):
        raise SystemExit("Set ADMIN_ID to your numeric Telegram user ID.")
    if not re.fullmatch(r"(?:@[A-Za-z0-9_]{5,32}|-100[0-9]{3,16})", channel):
        raise SystemExit("Set CHANNEL_ID to @channel or its numeric -100… ID.")
    os.umask(0o077)
    path = Path(os.environ.get("DB_PATH", "data/donwear.sqlite3")).expanduser()
    path.parent.mkdir(parents=True, exist_ok=True)
    api = Telegram(token)
    try:
        me = api.call("getMe")
        if trial and me.get("username", "").lower() != "donwear_shop_bot":
            raise SystemExit("Configured token is not for @donwear_shop_bot. No messages sent.")
        if trial and api.call("getWebhookInfo").get("url"):
            raise SystemExit("Existing webhook is active. Stop the old integration before testing.")
        if check:
            chat = api.call("getChat", chat_id=channel)
            membership = api.call("getChatMember", chat_id=chat["id"], user_id=me["id"])
            hook = api.call("getWebhookInfo")
            if chat.get("type") != "channel" or not membership.get("can_post_messages"):
                raise SystemExit("Channel is not reachable with Post Messages permission.")
            if hook.get("url"):
                raise SystemExit("Bot and channel verified, but the old webhook is still active.")
            print(f"@{me['username']}: channel and Post Messages verified. No message was sent.")
            return
    except TelegramError as exc:
        raise SystemExit(str(exc)) from None
    shutting_down = False
    def stop(*_):
        nonlocal shutting_down
        shutting_down = True
    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    db = sqlite3.connect(path)
    server = None
    try:
        public_url = os.environ.get("WEB_PUBLIC_URL", "").strip()
        if public_url:
            parsed = urlsplit(public_url)
            if (parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password
                or parsed.path not in ("", "/") or parsed.query or parsed.fragment):
                raise SystemExit("WEB_PUBLIC_URL must be a bare public HTTPS site origin.")
        shop = Shop(db, api, int(admin), channel, me["username"], public_url, trial=trial)
        server = None
        port = os.environ.get("PORT") or os.environ.get("DONWEAR_WEB_PORT")
        if port:
            host = "0.0.0.0" if os.environ.get("PORT") else "127.0.0.1"
            public_channel = channel if channel.startswith("@") else None
            server = make_http(path, host, int(port), me["username"], public_channel, api, trial=trial)
            threading.Thread(target=server.serve_forever, daemon=True).start()
            LOG.info("Storefront listening on %s:%s.", host, port)
        offset = int(shop.setting("offset", "0"))
        LOG.info("DonWear started. Press Ctrl+C to stop.")
        while not shutting_down:
            try:
                shop.publish_one()
                updates = api.call("getUpdates", offset=offset, timeout=20,
                                   allowed_updates=["message", "callback_query"])
            except TelegramError as exc:
                if exc.code == 409:
                    raise SystemExit("Polling conflict: stop the old process or remove the old webhook before running.")
                LOG.warning("Telegram temporarily unavailable (code %s).", exc.code)
                time.sleep(min(60, max(3, int(exc.retry_after or 0))))
                continue
            for update in updates:
                if shutting_down:
                    break
                try:
                    shop.handle(update)
                except TelegramError as exc:
                    LOG.warning("A response failed (code %s).", exc.code)
                offset = update["update_id"] + 1
                shop.set_setting("offset", offset)
    finally:
        if server:
            server.shutdown()
            server.server_close()
        db.close()


if __name__ == "__main__":
    main()
