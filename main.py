"""DonWear: authenticated webhook on hosted PostgreSQL; local SQLite polling."""
import json
import logging
import os
import re
import signal
import sqlite3
import sys
import threading
import web_orders
import cj_import
import customer_profile
import admin_ui
import simple_admin
import fulfillment
import delivery
import payments
import payment_receipts
import loyalty
import telegram_webhook
from storage import Postgres
from catalog_web import make_http, CATEGORIES
from urllib.parse import urlsplit
import time
import urllib.error
import urllib.request
from pathlib import Path
from datetime import datetime, timedelta, timezone

LOG = logging.getLogger("donwear")
POST_HOURS = (12, 17, 20)
POST_TZ = timezone(timedelta(hours=5))  # Asia/Tashkent


def channel_post_slot(now):
    """One product per local hourly slot, never catch up missed slots."""
    local = datetime.fromtimestamp(now, POST_TZ)
    if local.hour not in POST_HOURS:
        return None
    return local.strftime("channel:slot:%Y-%m-%d:%H")
STATUSES = {"yangi": "Yangi", "qabul": "Tasdiqlandi", "yolda": "Yo‘lda",
            "tayyor": "Yetkazishga tayyor", "yetkazildi": "Yetkazildi", "bekor": "Bekor qilindi"}
NEXT = {"yangi": {"qabul", "bekor"}, "qabul": {"yolda", "bekor"},
        "yolda": {"tayyor", "bekor"}, "tayyor": {"yetkazildi"}, "yetkazildi": set(), "bekor": set()}


CUSTOMER_COMMANDS = [
    ("start", "Xush kelibsiz va bosh menyu"),
    ("menu", "Chat ichidagi menyuni ochish"),
    ("shop", "Onlayn do‘konni ochish"),
    ("catalog", "Mahsulotlar katalogi"),
    ("myorders", "Buyurtmalarim va ularning holati"),
    ("bonus", "DON COIN bonuslari va taklif havolasi"),
    ("ask", "Do‘kon bilan bog‘lanish"),
    ("delivery", "Yetkazish ma’lumotlarini yuborish"),
    ("cancel", "Yangi buyurtmani bekor qilish"),
    ("help", "Yordam va buyurtma berish tartibi"),
]
ADMIN_COMMANDS = [
    ("price", "Narxni yangilash"),
    ("sale", "Chegirma: mahsulot ID va yangi narx"),
    ("panel", "Admin boshqaruv paneli"),
    ("add", "Yangi mahsulot qo‘shish"),
    ("stats", "Savdo, xarajat va mashhur mahsulotlar"),
    ("cost", "Buyurtmaning haqiqiy xarajatini kiritish"),
    ("orders", "Barcha buyurtmalarni ko‘rish"),
    ("status", "Buyurtma holatini yangilash"),
    ("hide", "Mahsulotni katalogdan yashirish"),
    ("autopost", "Kanalga avtomatik post sozlamasi"),
    ("posts", "Kanal postlari holatini ko‘rish"),
    ("retry", "Tasdiqlanmagan postni qayta urinish"),
    ("markposted", "Postni chiqdi deb belgilash"),
    ("cjauto", "CJ avtomatik import va tariflar"),
    ("cjreview", "AI tavsiyalarini rasmli ko‘rish va tasdiqlash"),
    ("cjmargin", "Ustamani foizda belgilash"),
    ("cjseason", "Qish, bahor, yoz yoki kuzni tanlash"),
    ("adminhelp", "Admin buyruqlari va vazifalari"),
    ("cjtest", "CJ API va maxfiy import sinovi"),
    ("cjquote", "CJ variant va yetkazish narxi sinovi"),
    ("cjsearch", "CJ mahsulot qidirish"),
    ("cjimport", "CJ mahsulotni xomaki yuklash"),
    ("cjpublish", "CJ variantini narx bilan e’lon qilish"),
]
MENU_ACTIONS = {"🛍 Katalog": "/catalog", "📦 Buyurtmalarim": "/myorders",
                "ℹ️ Yordam": "/help", "⚙️ Admin panel": "/panel",
                "🛍 Do‘kon sayti": "/shop"}

def configure_bot(api, admin, trial=False, simple=False):
    """Set public and owner-specific Telegram slash menus; no messages are sent."""
    def update(method, **params):
        try:
            api.call(method, **params)
            LOG.info("Telegram %s configured.", method)
        except TelegramError as exc:
            LOG.warning("Telegram %s could not be configured (code %s).", method, exc.code)
    def commands(items):
        return [{"command": name, "description": description} for name, description in items]
    public_commands = [x for x in CUSTOMER_COMMANDS if x[0] in ("start","shop","myorders","help")] if simple else CUSTOMER_COMMANDS
    update("setMyCommands", commands=commands(public_commands), scope={"type": "default"})
    update("setMyCommands", commands=commands(public_commands + [("panel", "Tugmali admin boshqaruvi")]),
           scope={"type": "chat", "chat_id": admin})
    update("setChatMenuButton", menu_button={"type": "commands"})
    update("setChatMenuButton", chat_id=admin, menu_button={"type": "commands"})
    description = ("Assalomu alaykum va rahmatullohi va barokatuh! 🤍\n\n"
                   "DON WEAR oilasiga xush kelibsiz! Classic, Old Money, Oversize va Casual uslubidagi liboslarni kashf eting.\n\n"
                   "🛍 Boshlash tugmasini bosing: katalogni ko‘ring, yoqqan libosingizni tanlang va buyurtmangizni kuzating.\n\n"
                   "⏳ Ilk javob ba’zan bir daqiqagacha yoki biroz ko‘proq vaqt olishi mumkin. Sabringiz uchun tashakkur!\n\n"
                   "Alloh kuningizga va rizqingizga baraka bersin!")
    if trial:
        description += "\nBuyurtma shartlarini do‘kon bilan Telegram’da kelishing."
    update("setMyDescription", description=description)
    update("setMyShortDescription", short_description="DON WEAR • Liboslar va qulay onlayn katalog")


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
    def __init__(self, db, api, admin, channel, username, public_url='', trial=False, simple=False):
        self.db, self.api, self.admin, self.channel = db, api, admin, channel
        self.username = username
        self.public_url = public_url
        self.trial = trial
        self.simple = simple
        self.panel_step = None
        self.ask_pending = set()
        self.add_wizard = None
        self.relay = False
        self.sync = False
        self.persistent = isinstance(db, Postgres)
        if self.persistent:
            db.initialize()
            loyalty.initialize(db)
            admin_ui.restore_wizard(self)
            if simple: self.manual_only()
            return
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
        loyalty.initialize(db)
        admin_ui.restore_wizard(self)
        if simple: self.manual_only()

    def manual_only(self):
        """Keep historic records; disable all scheduled/external acquisition paths."""
        if self.add_wizard and not self.add_wizard.get("stage","").startswith("simple_"):
            self.add_wizard=None; self.panel_step=None
        with self.db:
            for key in ("autopost","look:auto","cj:enabled","cj:ai:enabled"):
                self.db.execute("INSERT INTO settings VALUES(?,'off') ON CONFLICT(key) DO UPDATE SET value=excluded.value",(key,))
            self.db.execute("UPDATE products SET post='off' WHERE post='queued'")
            # Historic supplier listings remain in the database; stop new purchase of them.
            if not self.setting("simple:migrated:v1"):
                self.db.execute("UPDATE products SET paused=1 WHERE id IN (SELECT id FROM products p WHERE EXISTS (SELECT 1 FROM settings s WHERE s.key='cj:product:'||CAST(p.id AS TEXT) OR s.key='cj:bundle:'||CAST(p.id AS TEXT) OR (s.key='manual:supplier:'||CAST(p.id AS TEXT) AND s.value NOT LIKE ? AND (s.value LIKE ? OR s.value LIKE ? OR s.value LIKE ? OR s.value LIKE ?))))", ('%"mode": "free"%', '%CJdropshipping%', '%EPROLO%', '%Pinduoduo%', '%Panda Market%'))
                self.db.execute("INSERT INTO settings VALUES('simple:migrated:v1','1') ON CONFLICT(key) DO NOTHING")

    def remove_admin_message(self,message_id):
        if type(message_id) is not int or message_id<=0: return
        try: self.api.call("deleteMessage",chat_id=self.admin,message_id=message_id)
        except TelegramError:
            # Telegram may refuse deletion of old messages. Navigation still works.
            pass

    def screen(self,method,**args):
        if args.get("chat_id")!=self.admin: return self.api.call(method,**args)
        previous=self.setting("admin:screen")
        clicked=getattr(self,"_admin_screen_origin",None)
        if previous.isdigit(): self.remove_admin_message(int(previous))
        if type(clicked) is int and str(clicked)!=previous: self.remove_admin_message(clicked)
        self._admin_screen_origin=None
        result=self.api.call(method,**args)
        if isinstance(result,dict) and type(result.get("message_id")) is int:
            self.set_setting("admin:screen",result["message_id"])
        return result

    def send(self, chat, message, screen=None, **args):
        if screen is None:
            actions=[b.get("callback_data","").split(":")[0] for row in args.get("reply_markup",{}).get("inline_keyboard",[]) for b in row]
            screen=bool(actions) and all(a=="manage" or a.startswith("cj") or a.startswith("aw") or a in ("aprods","aprod","aorders","apostlist","apostnow","menu","acolors","acolor","acolorpage","acolorsave") for a in actions)
        if chat == self.admin and "reply_markup" not in args:
            args["reply_markup"] = self.keys((self.button("⚙️ Boshqaruv", "manage:0"),))
        return (self.screen if screen and chat==self.admin else self.api.call)("sendMessage", chat_id=chat, text=message, **args)

    def best_effort(self, chat, message, **args):
        try:
            self.send(chat, message, screen=False, **args)
        except TelegramError as exc:
            LOG.warning("A private notification failed (code %s).", exc.code)

    @staticmethod
    def keys(*rows):
        return {"inline_keyboard": [list(r) for r in rows]}

    @staticmethod
    def button(label, data):
        return {"text": label, "callback_data": data}

    def post_product_keys(self, pid):
        row = self.product(pid)
        rows = []
        if row and not row["paused"] and row["post"] in ("off", "queued") and not row["post_id"]:
            rows.append((self.button("📣 Hozir kanalga chiqarish", f"apostnow:{pid}"),))
        rows.append((self.button("🛍 Mahsulot", f"aprod:{pid}"),))
        rows.append((self.button("‹ Mahsulotlar", "manage:24"),))
        return self.keys(*rows)

    def clear_legacy_keyboard(self, uid):
        """Telegram requires a separate message to remove an old reply keyboard."""
        key = "ui:inline:v1:" + str(uid)
        if not self.setting(key):
            self.send(uid, "🤍 Yozish oynasi ochiq. Menyu endi xabar ichida.", reply_markup={"remove_keyboard": True})
            self.set_setting(key, "1")

    def main_menu(self, uid):
        rows = []
        if self.public_url:
            rows.append(({"text": "🛍 Do‘kon sayti", "web_app": {"url": self.public_url}},))
        rows.extend([(self.button("🛍 Katalog", "menu:1"), self.button("📦 Buyurtmalarim", "menu:2")),
                     (self.button("💬 Bog‘lanish", "menu:4"), self.button("ℹ️ Yordam", "menu:3"))])
        rows.append((self.button("🪙 Bonuslarim", "coin:0"),))
        if loyalty.url(self):
            rows.append(({"text":"⭐ Mijozlar fikri","url":loyalty.url(self)},))
        if uid == self.admin:
            rows.append((self.button("⚙️ Admin panel", "manage:0"),))
        return self.keys(*rows)

    def show_menu(self, uid):
        self.clear_legacy_keyboard(uid)
        return self.send(uid, "🤍 DON WEAR · Menyu\nNimani ko‘rishni xohlaysiz?", reply_markup=self.main_menu(uid))

    def welcome(self, uid, first_name=""):
        self.clear_legacy_keyboard(uid)
        name = " ".join(str(first_name).split())[:50]
        greeting = ("Assalomu alaykum va rahmatullohi va barokatuh! 🤍"
                    + (f"\n{name}, DON WEAR oilasiga xush kelibsiz!" if name else
                       "\nDON WEAR oilasiga xush kelibsiz!"))
        text = (greeting + "\n\n"
                "Sizga mos, did bilan tanlangan liboslarni topishga yordam berishdan mamnunmiz. "
                "Bemalol katalogimizni tomosha qiling, yoqqan libosingizni tanlang. ✨\n\n"
                "Alloh kuningizga va ishlaringizga baraka bersin!\n\n"
                "Quyidagi tugmalardan foydalanishingiz mumkin.")
        if self.trial and not self.relay and uid != self.admin:
            text += "\n\nDo‘kon hozir tanishuv rejimida. Haqiqiy buyurtmalar hali ochilmagan."
        return self.send(uid, text, reply_markup=self.main_menu(uid))

    def help(self, uid):
        self.clear_legacy_keyboard(uid)
        text = ("🤍 DON WEAR · Sizga yordam beramiz\n\n"
                "1. Katalog yoki Do‘kon sayti orqali libos tanlang.\n"
                "2. O‘lcham va rangni belgilang.\n"
                "3. Buyurtmani tasdiqlang va uning holatini kuzating.\n\n"
                + "\n".join(f"/{cmd} — {desc}" for cmd, desc in CUSTOMER_COMMANDS if not self.simple or cmd in ("start","shop","myorders","help")))
        if uid == self.admin:
            text += "\n\n⚙️ Admin buyruqlari: /panel"
        text += "\n\nSavolingiz bo‘lsa, Bog‘lanish tugmasini bosing. Alloh ishlaringizga baraka bersin!"
        return self.send(uid, text, reply_markup=self.main_menu(uid))

    def product(self, pid, lock=False):
        return self.db.execute("SELECT * FROM products WHERE id=? AND active=1 AND paused=0"+(" FOR UPDATE" if lock and self.persistent and isinstance(self.db,Postgres) else ""), (pid,)).fetchone()

    @staticmethod
    def money(price):
        return f"{price:,}".replace(",", " ") + " so‘m"

    def channel_buttons(self, pid=None):
        base=f"https://t.me/{self.username}?start="
        catalog={"text":"✨ Kolleksiyani ko‘rish","url":base+"catalog"}
        if pid is None: return self.keys((catalog,))
        rows=[({"text":"🛍 Buyurtma berish","url":base+f"p_{pid}"},), ({"text":"Katalog","url":base+"catalog"},{"text":"💬 Savol","url":base+"ask"})]
        review=loyalty.url(self)
        if review: rows[-1]+=({"text":"⭐ Fikrlar","url":review},)
        return self.keys(*rows)

    def link_channel_post(self, post, pid=None):
        # Only add buttons to the configured channel. Preserve unrelated existing buttons.
        if not self.sync or str(post.get("chat",{}).get("id")) != self.setting("channel_id"): return
        old=post.get("reply_markup",{}).get("inline_keyboard",[])
        wanted=self.channel_buttons(pid)["inline_keyboard"]
        # Product links are added to manual product posts; generic posts retain their custom keyboards.
        if pid is None and (old or self.db.execute("SELECT id FROM products WHERE post_id=?", (post["message_id"],)).fetchone()): return
        urls={b.get("url") for row in old for b in row}
        add=[missing for row in wanted if (missing:=[b for b in row if b.get("url") not in urls])]
        if not add:return
        try:
            self.api.call("editMessageReplyMarkup",chat_id=post["chat"]["id"],message_id=post["message_id"],reply_markup={"inline_keyboard":old+add})
        except TelegramError as exc:
            if pid is not None and exc.code!=400:
                self.best_effort(self.admin,f"Kanal posti #{post['message_id']} uchun tugma qo‘shilmadi. Bot huquqini tekshiring.")

    def card(self, chat, product, *, channel=False, edit=False, photo_index=0, photo_message=None):
        p = product
        text = (f"✨ {p['title']}\n"
                f"━━━━━━━━━━━━━━━\n"
                f"💰 Narxi: {self.money(p['price'])}\n"
                f"📏 O‘lchamlar: {', '.join(json.loads(p['sizes']))}\n"
                f"🎨 Ranglar: {', '.join(json.loads(p['colors']))}\n\n"
                "✈️ Taxminiy yetkazish: 10–15 kun\n"
                "💳 Avans, qolgani kelganda · tasdiqdan so‘ng.")
        if self.simple: text=text.replace("✈️ Taxminiy yetkazish: 10–15 kun","🚚 Yetkazish muddati buyurtma tasdiqlanganda aniqlanadi.")
        description=self.setting("description:"+str(p["id"]))[:400]
        if description:
            text += "\n\n"+description
        bundle=self.setting("cj:bundle:"+str(p["id"]))
        if bundle or self.setting("cj:product:"+str(p["id"])) or self.setting("manual:supplier:"+str(p["id"])):
            text += "\nTasdiqlanmaguncha pul yubormang."
        if bundle:
            info=json.loads(bundle)
            text += "\n\nDonalab e’lon narxi: "+self.money(info["single_total"])+"\nTo‘plam chegirmasi: 5%"
            # The product description identifies exact individual sizes and colours.

        gallery=[p["photo"],*json.loads(self.setting("gallery:"+str(p["id"]),"[]"))]
        gallery=[x for x in gallery if x][:10]
        cjmeta=json.loads(self.setting("cj:product:"+str(p["id"]),"{}"))
        album=channel and (cjmeta.get("manual_link") or self.setting("variantpairs:"+str(p["id"]))) and len(gallery)>1
        if channel:
            if bundle or self.setting("cj:product:"+str(p["id"])):
                lines=["✨ "+p["title"],"💰 "+self.money(p["price"])]
                if bundle:
                    lines.extend(x["title"] for x in info["items"])
                    lines.append("To‘plam chegirmasi: 5%")
                else:
                    if description and len(description)<=80: lines.append(description)
                    if cjmeta.get("estimated"): lines.append("Narx taxminiy · yakuniy xarajat tasdiqlanadi.")
                    sizes,colors=json.loads(p["sizes"]),json.loads(p["colors"])
                    pairs=json.loads(self.setting("variantpairs:"+str(p["id"]),"[]"))
                    lines.extend(["📏 "+", ".join(sizes)+(" (rangga qarab)" if pairs and len(pairs)<len(sizes)*len(colors) else ""),
                                  "🎨 "+", ".join(colors)])
                lines.extend(["✈️ Taxminiy yetkazish: 10–15 kun","💳 Avans, qolgani kelganda · tasdiqdan so‘ng."])
                text="\n".join(lines)
            args={"reply_markup":self.channel_buttons(p["id"])}
            if album:
                # Telegram albums cannot have inline keyboards; keep a tappable order URL in the first caption.
                text+="\n🛍 Buyurtma: https://t.me/"+self.username+"?start=p_"+str(p["id"])
                text+="\n💬 Savol: https://t.me/"+self.username+"?start=ask"
                if loyalty.url(self): text+="\n⭐ Fikrlar: "+loyalty.url(self)
                args={}
        else:
            rows=[]
            if len(gallery)>1:
                photo_index%=len(gallery)
                rows.append((self.button("◀",f"photo:{p['id']}:{(photo_index-1)%len(gallery)}"),self.button(f"{photo_index+1}/{len(gallery)}",f"photo:{p['id']}:{photo_index}"),self.button("▶",f"photo:{p['id']}:{(photo_index+1)%len(gallery)}")))
            rows.append((self.button("🛍 Buyurtma berish", f"buy:{p['id']}"),self.button("💬 Savol","menu:4")))
            args={"reply_markup":self.keys(*rows)}
        if self.trial and not self.relay and not channel and chat != self.admin:
            text += "\n\nHaqiqiy buyurtma hali ochilmagan."
            args = {}
        if edit:
            method, field = ("editMessageCaption","caption") if p["photo"] else ("editMessageText","text")
            return self.api.call(method, chat_id=chat, message_id=p["post_id"], **{field:text}, **args)
        if album:
            media=[{"type":"photo","media":f,**({"caption":text[:1024]} if i==0 else {})} for i,f in enumerate(gallery)]
            result=self.api.call("sendMediaGroup",chat_id=chat,media=media)
            if not isinstance(result,list) or not result or not result[0].get("message_id"): raise TelegramError()
            return result[0]
        if gallery:
            if photo_message is not None:
                return self.api.call("editMessageMedia",chat_id=chat,message_id=photo_message,media={"type":"photo","media":gallery[photo_index],"caption":text[:1024]},**args)
            return self.api.call("sendPhoto", chat_id=chat, photo=gallery[photo_index], caption=text, **args)
        return self.send(chat, text, **args)

    def catalog(self, uid, page=0):
        if not 0 <= page <= 10000:
            return
        rows = self.db.execute("SELECT id,title,price FROM products WHERE active=1 AND paused=0 "
            "ORDER BY id DESC LIMIT 11 OFFSET ?", (page * 10,)).fetchall()
        if not rows:
            self.send(uid, "🤍 Katalogimiz hozircha bo‘sh. Inshaalloh, tez orada yangi liboslar qo‘shamiz.", reply_markup=self.keys((self.button("‹ Menyu","menu:0"),)))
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
        buttons.append((self.button("‹ Menyu","menu:0"),))
        self.send(uid, "🛍 DON WEAR · Katalog\n\nKo‘nglingizga yoqqan libosni tanlang. ✨", reply_markup=self.keys(*buttons))

    def show_choices(self, uid, draft, p):
        nonce = draft["nonce"]
        step = draft["step"]
        if step in ("size", "color"):
            field = "sizes" if step == "size" else "colors"
            choices = json.loads(p[field])
            label = "O‘lchamni" if step == "size" else "Rangni"
            return self.send(uid, f"✨ {p['title']}\n\nIltimos, o‘zingizga mos {label.lower()} tanlang:", reply_markup=self.keys(*[
                (self.button(item, f"{step}:{nonce}:{i}"),) for i, item in enumerate(choices)
                if step=="size" or fulfillment.valid_pair(self,p["id"],draft["size"],item)
            ], (self.button("Bekor qilish", f"stop:{nonce}"),)))
        self.set_setting(f"draft:quote:{uid}", json.dumps({"nonce":nonce,"id":p["id"],"title":p["title"],"price":p["price"],"size":draft["size"],"color":draft["color"],"at":int(time.time())},ensure_ascii=False))
        summary = (f"🤍 Tanlovingizni tekshirib oling!\n\n"
                   f"🛍 {p['title']}\n📏 O‘lcham: {draft['size']}\n🎨 Rang: {draft['color']}\n"
                   f"💰 Jami: {self.money(p['price'])}\n\n"
                   "Hammasi to‘g‘ri bo‘lsa, buyurtmangizni yuboring. "
                   "Do‘kon uni ko‘rib chiqadi. Hozir to‘lov olinmaydi.")
        keys=self.keys((self.button("✅ Buyurtmani yuborish", f"ok:{nonce}"),
                        self.button("Bekor qilish", f"stop:{nonce}")),)
        try:
            mapping=json.loads(self.setting("colorphotos:"+str(p["id"]),"{}"))
            index=mapping.get(str(json.loads(p["colors"]).index(draft["color"])))
            photos=[p["photo"],*json.loads(self.setting("gallery:"+str(p["id"]),"[]"))]
            if type(index) is int and 0<=index<len(photos) and photos[index]:
                try:
                    return self.api.call("sendPhoto",chat_id=uid,photo=photos[index],caption=summary,reply_markup=keys)
                except TelegramError:
                    pass
        except (ValueError,TypeError,AttributeError):
            pass
        return self.send(uid,summary,reply_markup=keys)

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
        data = q.get("data", "")
        if not re.fullmatch(r"[a-z]+:[0-9]{1,18}(?::[0-9]{1,2})?", data):
            return
        action, value, *extras = data.split(":")
        n=int(value)
        if self.simple:
            if action in ("simplepreview","simpleconfirm","simpleedit","simplebuy","simplefree","simpleskip","simplecargo","simplereset"):
                if uid==self.admin and not extras: return simple_admin.callback(self,action,n)
                return
            if action.startswith("cj") or action in ("smm", "awcat","awskip","awphotos","awreset","awconfirm","awweight","awauto","awweightback","awcostedit"):
                if uid==self.admin: return self.send(uid,"Bu eski bo‘lim yopilgan. /panel")
                return
            if action=="manage" and uid==self.admin:
                if n in (0,24,25,27,28): return simple_admin.menu(self,n)
                if n in (59,1,43,56): return simple_admin.start(self,update["update_id"])
                if n in (70,71):
                    self.panel_step=("simple_setting",n);self.add_wizard=None
                    return self.send(uid,"Ustamani foizda yozing (0–500)." if n==70 else "BuyChina kargo tarifini so‘m/kg yozing (tasdiqlangan kurs bo‘yicha).",reply_markup=self.keys((self.button("Bekor qilish","manage:27"),)))
                if n not in (3,16,30,31,47,48,51,52,55):
                    return self.send(uid,"Bu eski bo‘lim yopilgan. /panel")
        if uid==self.admin and (action.startswith("cj") or action=="manage"):
            old_markup=msg.get("reply_markup",{}).get("inline_keyboard",[])
            old_actions=[b.get("callback_data","").split(":")[0] for row in old_markup for b in row]
            if old_actions and all(a=="manage" or a=="menu" or a.startswith("cj") for a in old_actions):
                self._admin_screen_origin=msg.get("message_id")
        if action=="areply" and not extras:
            if uid!=self.admin or n<=0: return
            self.panel_step=("replycustomer",n)
            self.add_wizard=None
            return self.send(self.admin,"💬 Mijozga javobingizni yozing.",reply_markup=self.keys((self.button("‹ Bekor qilish","manage:0"),)))
        if action in ("paycard","payenable","payreview","payaccept","payreject"):
            if uid!=self.admin or extras: return
            if action=="paycard": return payment_receipts.admin_action(self,n)
            if action=="payenable": return payment_receipts.enable(self,n)
            if action=="payreview": return payment_receipts.review(self,n)
            return payment_receipts.decide(self,n,action=="payaccept")
        if action in ("payorder","paysend") and not extras:
            if self.trial and not self.relay and uid!=self.admin: return
            loyalty.clear(self,uid)
            delivery.clear(self,uid)
            self.ask_pending.discard(uid)
            if uid==self.admin: self.panel_step=None
            return (payment_receipts.instructions if action=="payorder" else payment_receipts.begin)(self,uid,n)
        if action=="coin" and not extras:
            loyalty.clear(self,uid)
            return loyalty.customer(self,uid)
        if action=="review" and not extras: return loyalty.review_start(self,uid,n)
        if action=="rate" and len(extras)==1: return loyalty.review_rate(self,uid,n,int(extras[0]))
        if action=="consent" and len(extras)==1: return loyalty.review_submit(self,uid,n,int(extras[0]))
        if action=="coinuse" and not extras: return loyalty.request_discount(self,uid,n)
        if action in ("revadmin","revpost","revhold","smm","finplan","finok"):
            if uid!=self.admin or extras: return
            self.panel_step=None
            return {"revadmin":loyalty.review_admin,"revpost":loyalty.review_post,"revhold":loyalty.review_hold,"smm":loyalty.smm_draft,
                    "finplan":loyalty.finance_begin,"finok":loyalty.finance_confirm}[action](self,n)
        if action in ("deliv","delivstop") and not extras:
            loyalty.clear(self,uid)
            payment_receipts.clear(self,uid)
            self.ask_pending.discard(uid)
            if action=="deliv": return delivery.begin(self,uid,int(value))
            d=delivery.pending(self,uid)
            if d and d.get("anchor")==int(value): delivery.clear(self,uid)
            return self.send(uid,"Manzilni keyin Buyurtmalarim bo‘limidan kiritishingiz mumkin.",reply_markup=self.main_menu(uid))
        if action == "menu" and not extras:
            loyalty.clear(self,uid)
            delivery.clear(self,uid)
            payment_receipts.clear(self,uid)
            self.ask_pending.discard(uid)
            if uid == self.admin:
                self.panel_step = None
                self.add_wizard = None
            if value == "0": return self.show_menu(uid)
            if value == "1": return self.catalog(uid)
            if value == "2":
                if self.trial and not self.relay and uid != self.admin:
                    return self.send(uid, "Haqiqiy buyurtmalar hali ochilmagan.")
                return self.orders(uid)
            if value == "3": return self.help(uid)
            if value == "4":
                self.ask_pending.add(uid)
                return self.send(uid, "Savolingizni yozib yuboring. Inshaalloh, do‘konimiz imkon qadar tez javob beradi. 🤍", reply_markup=self.keys((self.button("‹ Menyu", "menu:0"),)))
            return
        if action in ("awcat","awskip","awphotos","awreset","awconfirm","awweight","awauto","awweightback","awcostedit"):
            if uid != self.admin: return
            return admin_ui.wizard_callback(self,action,int(value),extras,update["update_id"])
        if self.simple and action in ("aresume","aresumeok"):
            meta=self.setting("manual:supplier:"+str(n))
            if self.setting("cj:product:"+str(n)) or self.setting("cj:bundle:"+str(n)) or (not simple_admin.is_free_meta(meta) and any(x in meta for x in ("CJdropshipping","EPROLO","Pinduoduo","Panda Market"))):
                if uid==self.admin: return self.send(uid,"Eski manba arxivlangan. Yangi mahsulotni qo‘lda qo‘shing.")
                return
        if action.startswith("a") and action in ("aprods","aorders","aprod","apostlist","apostnow","aorder","astatus","acost","aprice","asale","aphoto","ahide","ahideok","acjref","acjtrack","acjcost","apay","apayok","aresume","aresumeok","acolors","acolor","acolorpage","acolorsave"):
            if uid != self.admin: return
            self.panel_step = None
            self.add_wizard = None
            return admin_ui.item(self,action,int(value),extras,update["update_id"],STATUSES,NEXT)
        if action == "manage" and uid != self.admin: return
        if self.trial and not self.relay and uid != self.admin and action not in ("page", "view"):
            return self.send(uid, "🤍 Qiziqishingiz uchun rahmat! Haqiqiy buyurtmalar hali ochilmagan.")
        num = int(value)
        if uid == self.admin and action == "manage":
            self.panel_step = None
            self.add_wizard = None
            if num == 47: return loyalty.reviews(self)
            if num == 48:
                self.panel_step=48
                return self.send(uid,"Otziv kanalining @username yoki https://t.me/... havolasini yuboring.")
            if num == 49: return loyalty.smm_menu(self)
            if num == 51: return loyalty.finance_switch(self)
            if num in (52,55):
                self.set_setting("finance:enabled","on" if num==52 else "off")
                if num==55: self.set_setting(payment_receipts.ENABLE_KEY,"off")
                return loyalty.finance_switch(self)
            if num == 53:
                self.panel_step=53
                return self.send(uid,"SMM qoralamasi uchun yangi matn yuboring.")
            if num == 54: return loyalty.smm_post(self)
            if num == 43: return admin_ui.wizard_start(self,update["update_id"])
            if num == 56: return admin_ui.wizard_start(self,update["update_id"],calculated=True)
            if num == 67:
                self.set_setting("look:auto","off" if self.setting("look:auto","on")=="on" else "on")
                return admin_ui.menu(self,28)
            if num in (65,66):
                import daily_look
                return (daily_look.prompt if num==65 else daily_look.confirm)(self,int(time.time()))
            if num == 59:
                import supplier_modes
                return self.send(uid,"Mahsulot manbasini tanlang. Har biri o‘z narxlash tartibida.",reply_markup=self.keys(*((self.button(name,f"manage:{60+i}"),) for i,name in enumerate(supplier_modes.SOURCES)),(self.button("‹ Orqaga","manage:24"),)))
            if 60<=num<=64:
                import supplier_modes
                return admin_ui.wizard_start(self,update["update_id"],calculated=True,provider=supplier_modes.SOURCES[num-60])
            if num == 44: return cj_import.request_refresh(self)
            if num == 45:
                import cj_watch
                return cj_watch.summary(self)
            if num in admin_ui.SECTIONS: return admin_ui.menu(self,num)
            if num in (30,31): return admin_ui.listing(self,num==31)
            if num in (32,33,34,35):
                return cj_import.auto_settings(self,{32:"on",33:"off",34:"ai on",35:"ai off"}[num],compact=True)
            if num == 36:
                self.panel_step=36
                prompt=(cj_import.cargo_label(self)+"\n"+cj_import.cargo_notice(self)+
                        "\n\nCJ Xitoy ichki yetkazish narxini har bir variant uchun o‘zi oladi. Qo‘lda umumiy ichki narx kiritilmaydi. \nFaqat DTD kargo $/kg ni o‘zgartirish kerak bo‘lsa yangi tarifni bitta raqam qilib yuboring (masalan, 9.49). Ustama alohida tugmada.")
                return self.send(uid,prompt,reply_markup=self.keys((self.button("‹ Orqaga","manage:26"),)))
            if num == 37:
                address=self.setting("cj:warehouse:address")
                return self.send(uid,"🏠 Xitoy kargo ombori (faqat admin)\n"+(address or "Manzil kiritilmagan.")+"\nCJ buyurtma oynasida manzil qabul qilinishini va ichki jo‘natma mavjudligini tekshirgandan keyin tasdiqlang.",reply_markup=self.keys((self.button("✏️ Manzil kiritish","manage:46"),),(self.button("Haqiqatan tasdiqlandi","manage:38"),),(self.button("Tasdiqni bekor qilish","manage:42"),),(self.button("‹ Orqaga","manage:26"),)))
            if num == 46:
                self.panel_step=46
                return self.send(uid,"Kargo bergan haqiqiy Xitoy ombori manzilini (qabul qiluvchi, telefon, mijoz kodi bilan) yozing. Faqat siz ko‘rasiz.",reply_markup=self.keys((self.button("‹ Bekor qilish","manage:37"),)))

            if num in (38,42):
                if num==38 and not self.setting("cj:warehouse:address"):
                    return self.send(uid,"Avval haqiqiy ombor manzilini kiriting.",reply_markup=self.keys((self.button("🏠 Ombor sozlamasi","manage:37"),)))
                return cj_import.auto_settings(self,"warehouse ok" if num==38 else "warehouse off",compact=True)
            if num == 39: return self.admin_command("/autopost","on",{},update["update_id"])
            if num == 40:
                return self.send(uid,"Avtopost o‘chsa navbatdagi e’lonlar ham bekor qilinadi. Davom etasizmi?",reply_markup=self.keys((self.button("Ha, to‘xtatish","manage:41"),),(self.button("‹ Orqaga","manage:28"),)))
            if num == 41: return self.admin_command("/autopost","off",{},update["update_id"])
            cmds = {0:"/panel", 2:"/orders", 3:"/posts", 8:"/cjseason", 9:"/adminhelp", 14:"/cjreview",15:"/cjauto",16:"/stats"}
            seasons={10:"qish",11:"bahor",12:"yoz",13:"kuz"}
            if num == 22:
                self.panel_step=22
                return self.admin_command("/cjmargin","",{},update["update_id"])
            if num == 23:
                import cj_approval
                return cj_approval.list_reviews(self)
            if num == 18:
                import cj_ai
                return self.send(self.admin,"Kimlar uchun saralaymiz? Hozir: "+cj_ai.AUDIENCES[cj_ai.audience(self)],reply_markup=self.keys((self.button("Erkaklar","manage:19"),self.button("Ayollar","manage:20")),(self.button("Ikkalasi","manage:21"),),(self.button("‹ Orqaga","manage:0"),)))
            if num in (19,20,21):
                return cj_import.auto_settings(self,"audience "+{19:"men",20:"women",21:"both"}[num],compact=True)
            if num == 17:
                import cj_approval
                return cj_approval.group_view(self)
            if num in seasons:
                return cj_import.auto_settings(self,seasons[num],compact=True)
            if num in cmds:
                return self.admin_command(cmds[num],"",{},update["update_id"])
            prompts = {
                1: "Rasm izohiga yoki xabarga 5 qator yozing. Saqlanganda kanalga ham chiqishi mumkin.\n\nKlassik ko‘ylak\n250000\nM,L,XL\nQora,Oq\nustki\n\nToifalar: ustki, pastki, oyoq, look, boshqa.",
                4: "Mahsulot raqami va yangi narxini kiriting. Masalan, 12 180000",
                5: "Qo‘shimcha rasmni yuboring. Rasm izohiga faqat mahsulot raqamini yozing.",
                6: "Buyurtma raqami va holatini yozing. Masalan, 12 qabul. Holatlar: qabul, yolda, tayyor, yetkazildi, bekor.",
                7: "Yashiriladigan mahsulot raqamini yuboring. Kanal posti saqlanadi."}
            if num in prompts:
                self.panel_step = num
                return self.send(uid,prompts[num],reply_markup=self.keys((self.button("‹ Orqaga","manage:0"),)))
            return
        if action == "cjlist" and not extras:
            if uid != self.admin: return
            import cj_approval
            return cj_approval.list_reviews(self,num)
        if action in ("cjview", "cjvariant", "cjretry", "cjestimate", "cjwaitcancel", "cjqueue", "cjapprove", "cjreject", "cjrestore", "cjcancel", "cjsave", "cjgroup", "cjclear", "cjlook", "cjlookok"):
            if uid != self.admin: return
            import cj_approval
            return cj_approval.callback(self,action,num,extras,update["update_id"])
        if action in ("webok", "webstop") and not extras:
            return web_orders.confirm(self, uid, num, cancel=action == "webstop")
        if action == "page":
            return self.catalog(uid, num)
        if action=="photo" and len(extras)==1 and msg.get("message_id"):
            p=self.product(num)
            if p:
                try: return self.card(uid,p,photo_index=int(extras[0]),photo_message=msg["message_id"])
                except TelegramError as exc:
                    if exc.code!=400: raise
            return
        if action in ("view", "buy"):
            p = self.product(num)
            if not p:
                return self.send(uid, "Bu mahsulot hozir buyurtma uchun ochiq emas.")
            if action == "view":
                return self.card(uid, p)
            with self.db:
                self.db.execute("DELETE FROM settings WHERE key=?",(f"draft:quote:{uid}",))
                self.db.execute("INSERT INTO drafts VALUES(?,?,'size',NULL,NULL,?) ON CONFLICT(uid) DO UPDATE SET product=excluded.product,step='size',size=NULL,color=NULL,nonce=excluded.nonce",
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
                self.db.execute("DELETE FROM settings WHERE key=?",(f"draft:quote:{uid}",))
            return self.send(uid, "Tanlov bekor qilindi.")
        p = self.product(draft["product"])
        if not p:
            return self.send(uid, "Mahsulot buyurtma uchun yopilgan.")
        if action == draft["step"] and action in ("size", "color") and len(extras) == 1:
            choices = json.loads(p["sizes"] if action == "size" else p["colors"])
            i = int(extras[0])
            if i >= len(choices):
                return
            if action=="color" and not fulfillment.valid_pair(self,p["id"],draft["size"],choices[i]):
                return self.show_choices(uid,draft,p)
            with self.db:
                if action == "size":
                    self.db.execute("UPDATE drafts SET size=?,step='color' WHERE uid=?", (choices[i], uid))
                else:
                    self.db.execute("UPDATE drafts SET color=?,step='confirm' WHERE uid=?", (choices[i], uid))
            new = self.db.execute("SELECT * FROM drafts WHERE uid=?", (uid,)).fetchone()
            return self.show_choices(uid, new, p)
        if action == "ok" and draft["step"] == "confirm":
            quote=fulfillment.obj(self,f"draft:quote:{uid}")
            if (not quote or any(quote.get(k)!=v for k,v in {"nonce":num,"id":p["id"],"title":p["title"],"price":p["price"],"size":draft["size"],"color":draft["color"]}.items())
                or not 0<=int(time.time())-quote.get("at",0)<=1800):
                with self.db:
                    self.db.execute("DELETE FROM drafts WHERE uid=? AND nonce=?",(uid,num))
                    self.db.execute("DELETE FROM settings WHERE key=?",(f"draft:quote:{uid}",))
                return self.send(uid,"Narx yoki tanlov o‘zgardi yoki eskirdi. Katalogdan qayta tanlang.",reply_markup=self.keys((self.button("Qayta tanlash",f"buy:{p['id']}"),)))
            if not fulfillment.valid_pair(self,p["id"],draft["size"],draft["color"]):
                return self.send(uid,"Bu rang va o‘lcham birgalikda mavjud emas. Katalogdan qayta tanlang.")
            ref = num * 10 if self.relay else None
            if ref and not self.persistent and not self.forward_request(uid, f"#{ref} {p['title']} · {draft['size']}/{draft['color']} · {self.money(p['price'])}",[ref]):
                return
            with self.db:
                current=self.product(draft["product"],lock=True)
                if not current or current["price"]!=p["price"] or current["title"]!=p["title"] or draft["size"] not in json.loads(current["sizes"]) or draft["color"] not in json.loads(current["colors"]) or not fulfillment.valid_pair(self,current["id"],draft["size"],draft["color"]):
                    return self.send(uid,"Mahsulot yoki narx o‘zgardi. Katalogdan qayta tanlang.")
                cur = self.db.execute("INSERT INTO orders(id,uid,product,title,price,size,color,nonce,created)"
                    " VALUES(?,?,?,?,?,?,?,?,?) RETURNING id", (ref, uid, p["id"], p["title"], p["price"],
                    draft["size"], draft["color"], num,int(time.time())))
                oid = cur.fetchone()["id"]
                fulfillment.snapshot(self,oid,p["id"],draft["size"],draft["color"])
                self.db.execute("DELETE FROM drafts WHERE uid=?", (uid,))
                self.db.execute("DELETE FROM settings WHERE key=?",(f"draft:quote:{uid}",))
            if not self.relay or self.persistent:
                self.best_effort(self.admin, (f"🛍 Yangi buyurtma #{oid}\n{p['title']} · {self.money(p['price'])}\n"
                                         f"{draft['size']} / {draft['color']}\n/orders"),
                reply_markup=fulfillment.notice_keys(self,uid,[oid]))
            self.receipt(uid, f"✅ Buyurtmangiz qabul qilindi!\n\n"
                f"📋 Buyurtma raqami: #{oid}\n"
                f"🛍 {p['title']}\n📏 {draft['size']}  ·  🎨 {draft['color']}\n"
                f"💰 Jami: {self.money(p['price'])}\n"
                "📦 Holati: Ko‘rib chiqilmoqda\n\n"
                "DON WEAR’ni tanlaganingiz uchun chin dildan rahmat! 🤍\n"
                "Do‘kon buyurtmangizni ko‘rib chiqadi. Holatini /myorders orqali kuzatishingiz mumkin.\n"
                "Xaridingiz barakali bo‘lsin!",
                oid)

    def setting(self, key, default=""):
        row = self.db.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
        return row["value"] if row else default

    def set_setting(self, key, value):
        with self.db:
            self.db.execute("INSERT INTO settings VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (key, str(value)))

    def validate_channel(self):
        me = self.api.call("getMe")
        chat = self.api.call("getChat", chat_id=self.channel)
        member = self.api.call("getChatMember", chat_id=chat["id"], user_id=me["id"])
        if chat.get("type") != "channel" or member.get("status") != "administrator" or not member.get("can_post_messages"):
            return None
        return chat["id"]

    def admin_command(self, cmd, arg, msg, source, manual_supplier=None, product_photos=None):
        if self.simple:
            if cmd=="/panel":
                self.clear_legacy_keyboard(self.admin)
                return simple_admin.menu(self)
            if cmd=="/add":
                simple_admin.start(self,source)
                if arg: return simple_admin.input_message(self,source,arg,msg)
                return
            if cmd.startswith("/cj") or cmd in ("/autopost","/adminhelp","_channel"):
                return self.send(self.admin,"Eski import va avtopost yopilgan. /panel")
        if cmd == "/cjmargin":
            try:
                if not arg: self.panel_step=22
                return cj_import.set_margin(self,arg)
            except cj_import.CJError as exc:
                self.panel_step=22
                return self.send(self.admin,str(exc))
        if cmd == "/stats": return customer_profile.stats(self)
        if cmd == "/cost": return customer_profile.set_cost(self,arg)
        if cmd == "/cjreview":
            import cj_approval
            return cj_approval.list_reviews(self)
        if cmd == "/cjseason":
            import cj_ai
            self.panel_step=None
            current=cj_ai.SEASONS[cj_ai.season(self)][0]
            return self.send(self.admin,"🗓 Mavsum: "+current+"\nTanlangan mavsum uchun yangi qoralamalar saralanadi. Eski e’lonlar o‘chirilmaydi.",reply_markup=self.keys((self.button("❄️ Qish","manage:10"),self.button("🌷 Bahor","manage:11")),(self.button("☀️ Yoz","manage:12"),self.button("🍂 Kuz","manage:13")),(self.button("🤖 Tavsiyalar","manage:14"),self.button("‹ Orqaga","manage:0"))))
        if cmd == "/adminhelp":
            self.panel_step=None
            return self.send(self.admin,"⚙️ Admin buyruqlari\n"+"\n".join("/"+name+" — "+description for name,description in ADMIN_COMMANDS)+"\n/photo ID — mahsulotga qo‘shimcha rasm\n/reply ID matn — mijozga javob\n/cjauto qish, /cjauto bahor, /cjauto yoz, /cjauto kuz — mavsumni almashtirish\n/cjauto ai on yoki off — AI ni yoqish yoki o‘chirish\n/cjauto on yoki off — avtomatik importni boshqarish",reply_markup=self.keys((self.button("‹ Orqaga","manage:0"),)))
        if cmd in ("/cjauto", "/cjtest", "/cjsearch", "/cjimport", "/cjpublish", "/cjquote"):
            return cj_import.admin_command(self, cmd, arg, source)
        if cmd == "/reply":
            target, _, body = arg.partition(" ")
            if re.fullmatch(r"[1-9][0-9]{0,17}",target) and body:
                try: self.send(int(target), "🤍 DON WEAR · " + body[:2000],reply_markup=self.keys((self.button("💬 Javob yozish","menu:4"),)))
                except TelegramError: return self.send(self.admin,"Javob yetkazilmadi. Mijoz botni bloklagan bo‘lishi mumkin.")
                return self.send(self.admin,"✅ Javob yuborildi.")
            return self.send(self.admin,"/reply TelegramID javob")
        if cmd in ("/price","/sale"):
            match = re.fullmatch(r"([1-9][0-9]{0,17}) ([1-9][0-9]{0,8})",arg)
            row = self.db.execute("SELECT * FROM products WHERE id=? AND active=1",(int(match[1]),)).fetchone() if match else None
            if not row:
                return self.send(self.admin,cmd+" mahsulotID yangi_narx")
            bundle=self.setting("cj:bundle-member:"+str(row["id"]))
            if self.setting("cj:bundle:"+str(row["id"])) or (bundle and self.product(int(bundle))):
                return self.send(self.admin,"To‘plam narxi va 5% chegirmasi bog‘langan. Avval to‘plamni yashiring: /hide "+(bundle or str(row["id"])))
            if cmd=="/sale" and int(match[2])>=row["price"]:
                return self.send(self.admin,"Chegirma narxi joriy narxdan past bo‘lishi kerak.")
            try:
                import cj_safety
                minimum=cj_safety.minimum_for_product(self,row["id"])
                if int(match[2])<minimum:
                    return self.send(self.admin,"⛔ Narx xavfsiz chegaradan past. Eng kam: "+self.money(minimum))
            except (cj_import.CJError, KeyError, ValueError):
                return self.send(self.admin,"CJ xarajati noaniq. Narx o‘zgartirilmadi.")
            if row["post_id"]:
                if not self.sync:
                    return self.send(self.admin,"Kanalga ulanishni tekshiring.")
                if self.setting("manual:"+str(row["post_id"])):
                    return self.send(self.admin,"Narxni kanal postining o‘zida o‘zgartiring.")
                updated = dict(row, price=int(match[2]))
                try:
                    self.card(int(self.setting("channel_id")), updated, channel=True, edit=True)
                except TelegramError:
                    return self.send(self.admin,"Kanal yangilanmadi. Narx saqlanmadi.")
            with self.db:
                self.db.execute("UPDATE products SET price=? WHERE id=?", (int(match[2]),row["id"]))
                self.db.execute("DELETE FROM drafts WHERE product=?", (row["id"],))
                key="sale:"+str(row["id"])
                if cmd=="/sale": self.db.execute("INSERT INTO settings VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",(key,str(row["price"])))
                else: self.db.execute("DELETE FROM settings WHERE key=?",(key,))
            return self.send(self.admin,"Narx yangilandi.")
        if cmd == "/panel":
            self.clear_legacy_keyboard(self.admin)
            return admin_ui.menu(self)
        if cmd == "/photo":
            if not msg.get("photo") or not re.fullmatch(r"[1-9][0-9]{0,17}",arg) or not self.product(int(arg)):
                return self.send(self.admin,"Rasm izohiga /photo va mahsulot raqamini yozing.")
            key = "gallery:" + arg
            gallery = json.loads(self.setting(key,"[]"))
            image = msg["photo"][-1]["file_id"]
            if image in gallery or len(gallery) >= 9:
                return self.send(self.admin,"Rasm bor yoki 9 ta qo‘shimcha rasm limiti to‘lgan.")
            self.set_setting(key,json.dumps(gallery+[image]))
            return self.send(self.admin,f"✅ #{arg} uchun rasm saytda saqlandi.")
        if cmd == "/autopost":
            if self.trial and not self.relay and arg == "on":
                return self.send(self.admin, "Kanalga yuborish yopiq.")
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
            self.sync = True
            self.set_setting("channel_id", cid)
            self.set_setting("autopost", "on")
            return self.send(self.admin, "Yoqildi. Tasdiqlangan mahsulotlar navbat bilan 12:00, 17:00 va 20:00 (Toshkent) da chiqadi. Kuniga ko‘pi bilan 3 ta; qolgani ertaga.")
        if cmd in ("/add", "_channel"):
            parts = [line.strip() for line in arg.splitlines() if line.strip()]
            if (len(parts) not in (4, 5) or not 1 <= len(parts[0]) <= 85
                or not re.fullmatch(r"[0-9]{1,9}", parts[1]) or int(parts[1]) < 1):
                return self.send(self.admin, "📦 Mahsulot qo‘shish\n\n"
                    "Quyidagi namunani ko‘chirib, o‘zingizning mahsulotingizga moslang. "
                    "Rasm bilan qo‘shish uchun shu yozuvni surat izohiga joylang.\n\n"
                    "/add\nQora futbolka\n120000\nS,M,L,XL\nQora,Oq\nustki\n\n"
                    "Toifa: ustki, pastki, oyoq, look yoki boshqa.")
            category = parts[4].lower() if len(parts) == 5 else "boshqa"
            if category not in CATEGORIES:
                return self.send(self.admin, "Kategoriya: ustki, pastki, oyoq, look yoki boshqa.")
            options = [[s.strip() for s in raw.split(",")] for raw in parts[2:4]]
            if any(not 1 <= len(xs) <= 10 or any(not 1 <= len(x) <= 20 for x in xs) for xs in options):
                return self.send(self.admin, "Har biri 20 belgigacha; 1–10 ta variantni vergul bilan ajrating.")
            photo = msg["photo"][-1]["file_id"] if msg.get("photo") else None
            if cmd == "_channel":
                mid = msg["message_id"]
                old = self.db.execute("SELECT * FROM products WHERE post_id=?", (mid,)).fetchone()
                values = (parts[0], int(parts[1]), json.dumps(options[0]), json.dumps(options[1]), photo, category)
                with self.db:
                    if old:
                        if tuple(old[k] for k in ("title","price","sizes","colors","photo","category")) == values:
                            return
                        self.db.execute("UPDATE products SET title=?,price=?,sizes=?,colors=?,photo=?,category=? WHERE id=?",
                                        (*values,old["id"]))
                        self.db.execute("DELETE FROM drafts WHERE product=?", (old["id"],))
                    else:
                        self.db.execute("INSERT INTO products(id,title,price,sizes,colors,photo,category,post,post_id,source)"
                                        " VALUES(?,?,?,?,?,?,?,'sent',?,?)", (source,*values,mid,source))
                self.set_setting("manual:"+str(mid),1)
                if not old: self.link_channel_post(msg,source)
                return self.best_effort(self.admin, f"✅ Kanal posti #{mid} katalogda yangilandi. /shop")
            queued = self.setting("autopost") == "on"
            ep_key = ""
            if manual_supplier and manual_supplier.get("source","").startswith("EPROLO | "):
                ep_key=admin_ui.eprolo_key(manual_supplier["source"].split(" | ",1)[1])
            with self.db:
                if ep_key:
                    # Cross-restart/concurrent protection; lock the source key
                    # on Postgres. SQLite transactions are serialized by the bot.
                    lock="eprolo:published:"+ep_key
                    self.db.execute("INSERT INTO settings VALUES(?,?) ON CONFLICT(key) DO NOTHING",(lock,""))
                    select="SELECT value FROM settings WHERE key=?"+(" FOR UPDATE" if self.persistent else "")
                    old=self.db.execute(select,(lock,)).fetchone()["value"]
                    if old:
                        return self.send(self.admin,"Bu EPROLO mahsuloti avval katalogga qo‘shilgan: #"+old+". Takrorlanmadi.",reply_markup=self.post_product_keys(int(old)),screen=True)
                self.db.execute("INSERT INTO products(id,title,price,sizes,colors,photo,post,source,category)"
                    " VALUES(?,?,?,?,?,?,?,?,?) ON CONFLICT(source) DO NOTHING", (source if self.relay else None, parts[0], int(parts[1]), json.dumps(options[0]),
                    json.dumps(options[1]), photo, "queued" if queued else "off", source, category))
                pid = self.db.execute("SELECT id FROM products WHERE source=?", (source,)).fetchone()["id"]
                if product_photos:
                    gallery, mapping=product_photos
                    for key,value in (("gallery:",gallery),("colorphotos:",mapping)):
                        self.db.execute("INSERT INTO settings VALUES(?,?) ON CONFLICT(key) DO NOTHING",(key+str(pid),json.dumps(value)))
                if manual_supplier:
                    self.db.execute("INSERT INTO settings VALUES(?,?) ON CONFLICT(key) DO NOTHING",
                        (f"manual:supplier:{pid}",json.dumps(manual_supplier,ensure_ascii=False)))
                if ep_key:
                    self.db.execute("UPDATE settings SET value=? WHERE key=?",(str(pid),lock))
            return self.send(self.admin, f"✅ Mahsulot #{pid} muvaffaqiyatli qo‘shildi!\n\n"
                f"🛍 {parts[0]}\n💰 {self.money(int(parts[1]))}\n"
                "Katalog va saytda ko‘rishingiz mumkin. /shop"
                + (" Kanal navbatiga qo‘shildi." if queued else ""), reply_markup=self.post_product_keys(pid), screen=True)
        if cmd == "/hide":
            if not re.fullmatch(r"[0-9]{1,18}", arg):
                return self.send(self.admin, "Ishlatish: /hide 12")
            bundle=self.setting("cj:bundle-member:"+arg)
            if bundle and self.product(int(bundle)):
                return self.send(self.admin,"Bu mahsulot faol to‘plamda. Avval /hide "+bundle+" orqali to‘plamni yashiring.")
            with self.db:
                self.db.execute("UPDATE products SET active=0,post=CASE WHEN post='queued' THEN 'off' ELSE post END WHERE id=?",
                                (arg,))
            return self.send(self.admin, "Mahsulot mavjud bo‘lsa katalogdan yashirildi. Eski kanal posti o‘chirilmaydi.")
        if cmd == "/orders":
            return self.orders(self.admin, admin=True)
        if cmd == "/posts":
            rows = self.db.execute("SELECT id,title,post FROM products ORDER BY id DESC LIMIT 15").fetchall()
            return self.send(self.admin, ("Kanal e’lonlari · faqat qo‘lda tasdiqlanadi.\n\n" if self.simple else "📅 12:00 · 17:00 · 20:00 (Toshkent)\nAvtomatik: kuniga 3 tagacha, ortig‘i ertangi navbatga. Qo‘lda chiqarish alohida.\n\n")+("\n".join(f"#{p['id']} {p['title']}: {p['post']}" for p in rows)
                             or "Hali mahsulot yo‘q."), reply_markup=self.keys((self.button("📣 Hozir kanalga chiqarish","apostlist:0"),),(self.button("‹ Kanal","manage:28"),)))
        if cmd in ("/retry", "/markposted"):
            if not re.fullmatch(r"[0-9]{1,18}", arg):
                return self.send(self.admin, f"Ishlatish: {cmd} 12")
            target = ("queued" if self.setting("autopost") == "on" else "off") if cmd == "/retry" else "sent"
            with self.db:
                cur = self.db.execute("UPDATE products SET post=?,post_at=0 WHERE id=? AND active=1 AND post='check'",
                                      (target, arg))
            return self.send(self.admin, "Yangilandi." if cur.rowcount else "Tekshiriladigan post topilmadi.",reply_markup=self.post_product_keys(int(arg)) if cur.rowcount else self.keys((self.button("‹ Kanal","manage:28"),)))
        if cmd == "/status":
            match = re.fullmatch(r"([0-9]{1,18}) (qabul|yolda|tayyor|yetkazildi|bekor)", arg)
            if not match:
                return self.send(self.admin, "Ishlatish: /status 12 qabul (yoki yolda, tayyor, yetkazildi, bekor)")
            oid, status = match.groups()
            row = self.db.execute("SELECT * FROM orders WHERE id=?", (oid,)).fetchone()
            if not row or status not in NEXT[row["status"]]:
                return self.send(self.admin, "Buyurtma topilmadi yoki bu holatga o‘tib bo‘lmaydi.")
            if status=="qabul" and not fulfillment.quote_ok(self,row):
                return self.send(self.admin,"⛔ Avval buyurtma oynasida «Xarid oldi jami xarajat»ni kiriting. Zaxirali foyda tekshirilmaguncha qabul qilinmaydi.")
            if status=="bekor" and payment_receipts.pending_proof(self,row):
                return self.send(self.admin,"⛔ Avval yuborilgan chekni bankdan tekshirib, tasdiqlang yoki rad eting.")
            payment_plan=loyalty.plan(self,row["id"])
            if payment_plan and ((status=="yolda" and row["payment"] not in ("partial","paid")) or
                                 (status=="yetkazildi" and row["payment"]!="paid")):
                return self.send(self.admin,"Avval kerakli to‘lov haqiqatan olinganini tasdiqlang.")
            with self.db:
                self.db.execute("UPDATE orders SET status=?,completed=? WHERE id=?", (status,int(time.time()) if status=="yetkazildi" else 0,oid))
            updated=self.db.execute("SELECT * FROM orders WHERE id=?",(oid,)).fetchone()
            if status=="bekor" and updated["payment"] in ("pending","refunded"):
                loyalty.release_discount(self,updated)
            loyalty.settle(self,int(oid))
            if status=="yetkazildi": loyalty.invite(self,updated)
            try:
                btn=payment_receipts.order_button(self,updated)
                self.send(row["uid"], f"Buyurtma #{oid}: {STATUSES[status]}. Xaridingiz barakali bo‘lsin! 🤍",
                    **({"reply_markup":self.keys(btn)} if btn else {}))
            except TelegramError:
                return self.send(self.admin, "Holat saqlandi, lekin mijozga xabar yetkazilmadi.")
            return self.send(self.admin, f"Buyurtma #{oid} yangilandi.")

    def forward_request(self, uid, detail, ids=()):
        try:
            self.send(self.admin, f"🛍 Yangi buyurtma\n{detail}",reply_markup=fulfillment.notice_keys(self,uid,ids))
            return True
        except TelegramError:
            self.send(uid, "Yetkazilganini tasdiqlay olmadik. /ask orqali aniqlashtiring.")
            return False

    def contact(self, uid, text):
        try:
            latest=self.db.execute("SELECT id FROM orders WHERE uid=? ORDER BY id DESC LIMIT 1",(uid,)).fetchone()
            self.send(self.admin, f"💬 Mijoz xabari\n{text[:1200]}",reply_markup=fulfillment.notice_keys(self,uid,[latest["id"]] if latest else []))
        except TelegramError:
            return self.send(uid,"Xabar yetkazilmadi. Qayta urinib ko‘ring.")
        return self.send(uid,"Xabaringiz do‘konga yetkazildi. Jazakallohu xayran! 🤍")

    def receipt(self, uid, text, oid):
        self.clear_legacy_keyboard(uid)
        text += f"\n\n✈️ Taxminiy yetkazish: 10–15 kun.\n💳 Avans va qoldiqni do‘kon tasdiqlaydi.\n📍 Telefon va manzilni kiriting.\nBekor qilish: /cancel {oid}"
        if self.simple: text=text.replace("✈️ Taxminiy yetkazish: 10–15 kun.","🚚 Yetkazish muddati tasdiqlanganda aniqlanadi.")
        if self.relay and not self.persistent:
            text += "\nTarix vaqtincha saqlanadi. Ushbu xabarni saqlab qo‘ying."
        try:
            return self.send(uid, text, message_effect_id="5159385139981059251", reply_markup=self.keys((self.button("📍 Telefon va manzil",f"deliv:{oid}"),),(self.button("📦 Buyurtmalarim","menu:2"),)))
        except TelegramError as exc:
            if exc.code != 400:
                raise
            return self.send(uid, text, reply_markup=self.keys((self.button("📍 Telefon va manzil",f"deliv:{oid}"),),(self.button("📦 Buyurtmalarim","menu:2"),)))

    def orders(self, uid, admin=False):
        fields = "SELECT * FROM orders"
        rows = (self.db.execute(fields + " ORDER BY id DESC LIMIT 15").fetchall()
                if admin else self.db.execute(fields + " WHERE uid=? ORDER BY id DESC LIMIT 15", (uid,)).fetchall())
        keys=[(self.button(f"📍 #{o['id']} telefon/manzil",f"deliv:{o['id']}"),) for o in rows if o["status"] in ("yangi","qabul")][:5]
        lines=[]
        for o in rows:
            text=f"#{o['id']} {o['title']} · {self.money(o['price']*o['quantity'])} · {o['size']}/{o['color']} ×{o['quantity']} · {STATUSES[o['status']]} · 💳 {payments.LABELS[o['payment']]}"
            p=loyalty.plan(self,o["id"])
            if p: text+="\n"+loyalty.plan_text(self,o)
            if not admin:
                pay_button=payment_receipts.order_button(self,o)
                if pay_button: keys.append(pay_button)
            if not admin and o["status"]=="yetkazildi" and o["payment"]=="paid" and not self.db.execute("SELECT 1 FROM reviews WHERE oid=?",(o["id"],)).fetchone():
                keys.append((self.button(f"⭐ #{o['id']} Fikr bildirish",f"review:{o['id']}"),))
            if not admin and not p and o["status"] in ("yangi","qabul") and o["payment"]=="pending" and loyalty.balance(self.db,uid)>0:
                keys.append((self.button(f"🪙 #{o['id']} Bonus ishlatish",f"coinuse:{o['id']}"),))
            lines.append(text)
        keys.append((self.button("🪙 Bonuslarim","coin:0"),self.button("‹ Menyu","menu:0")))
        # Telegram message length; preserve the newest entries and corresponding buttons.
        text="\n\n".join(lines) or "Hali buyurtma yo‘q."
        self.send(uid,text[:4000],reply_markup=self.keys(*keys))


    def handle(self, update):
        event=update.get("callback_query") or update.get("message") or {}
        is_owner=event.get("from",{}).get("id")==self.admin
        try:
            return self._handle(update)
        finally:
            if is_owner: admin_ui.persist_wizard(self)

    def _handle(self, update):
        self._admin_screen_origin=None
        post = update.get("channel_post") or update.get("edited_channel_post")
        if post:
            if not self.sync or str(post.get("chat", {}).get("id")) != self.setting("channel_id"):
                return
            lines = (post.get("caption") or post.get("text") or "").strip().splitlines()
            if lines and lines[0].strip().lower() == "#donwear":
                if self.relay:
                    return self.admin_command("_channel", "\n".join(lines[1:]), post, update["update_id"])
            # New ordinary text or single-photo posts can open the catalog without importing a product.
            if "channel_post" in update and lines and not post.get("media_group_id") and (post.get("text") or post.get("photo")):
                if not post.get("is_automatic_forward"): self.link_channel_post(post)
            return
        if "callback_query" in update:
            return self.callback(update)
        msg = update.get("message", {})
        user, chat = msg.get("from", {}), msg.get("chat", {})
        uid = user.get("id")
        if not uid or user.get("is_bot") or chat.get("type") != "private" or chat.get("id") != uid:
            return
        body = (msg.get("text") or msg.get("caption") or "").strip()
        old_button = body in MENU_ACTIONS
        body = MENU_ACTIONS.get(body, body)
        if old_button: self.clear_legacy_keyboard(uid)
        if uid==self.admin and isinstance(self.panel_step,tuple) and self.panel_step[0]=="replycustomer" and not body.startswith("/"):
            target=self.panel_step[1]
            if not msg.get("text") or not body:
                return self.send(uid,"Javobingizni matn qilib yozing yoki /panel bilan bekor qiling.")
            self.panel_step=None
            return self.admin_command("/reply",str(target)+" "+body,msg,update["update_id"])
        if not self.simple and uid == self.admin and msg.get("text"):
            # A new standalone EPROLO product link can replace a finished
            # preview, or restart its own wizard. Never consume a card,
            # customer reply, CJ link, or other active admin input.
            if admin_ui.eprolo_key(body) and (not self.panel_step or
                    (self.add_wizard and self.add_wizard.get("provider")=="EPROLO" and
                     self.panel_step==("wizard",self.add_wizard["nonce"]))):
                return admin_ui.wizard_start(self,update["update_id"],calculated=True,provider="EPROLO",url=body)
            cj_pid=cj_import.link_pid(body)
            if cj_pid and not self.panel_step and not self.add_wizard:
                self.panel_step=None
                import cj_approval
                return cj_approval.start_manual(self,cj_pid)
        if not self.simple and uid==self.admin and msg.get("text") and not self.panel_step and not self.add_wizard:
            import supplier_modes
            url=supplier_modes.link(body)
            provider=supplier_modes.identify(url)
            if url and provider in (supplier_modes.SOURCES[1],supplier_modes.SOURCES[2],supplier_modes.SOURCES[3]):
                return admin_ui.wizard_start(self,update["update_id"],calculated=True,provider=provider,url=url)
        if uid == self.admin and self.panel_step:
            step, self.panel_step = self.panel_step, None
            if not body.startswith("/"):
                if isinstance(step,tuple):
                    action,ident=step
                    if action=="simple": return simple_admin.input_message(self,ident,body,msg)
                    if action=="simple_setting":
                        try:
                            val=simple_admin.positive(body,"Qiymat",zero=ident==70)
                            if ident==70 and val>500: raise ValueError("Ustama 500% dan oshmasin.")
                            self.set_setting("simple:margin" if ident==70 else "simple:cargo_kg",val)
                        except ValueError as exc:
                            self.panel_step=step
                            return self.send(uid,str(exc))
                        return simple_admin.menu(self,27)
                    if action=="paycard": return payment_receipts.save_card(self,body,msg)
                    if action=="finprice": return loyalty.finance_input(self,ident,body)
                    if action=="wizard": return admin_ui.wizard_input(self,ident,body,msg)
                    if action=="cjcost": return fulfillment.save_quote(self,ident,body,STATUSES,NEXT)
                    if action in ("cjref","cjtrack"): return fulfillment.input_reference(self,ident,action,body,STATUSES,NEXT)
                    if action=="cost":
                        customer_profile.set_cost(self,str(ident)+" "+body)
                        row=self.db.execute("SELECT * FROM orders WHERE id=?",(ident,)).fetchone()
                        if row: return fulfillment.card(self,row,STATUSES,NEXT)
                        return
                    return self.admin_command("/"+action,str(ident) + (" "+body if action!="photo" else ""),msg,update["update_id"])
                if step==48: return loyalty.connect_channel(self,body)
                if step==53: return loyalty.smm_edit(self,body)
                if step==46:
                    if not 15<=len(body)<=600:
                        self.panel_step=46
                        return self.send(uid,"Omborning to‘liq manzilini 15–600 belgida yozing.")
                    with self.db:
                        self.set_setting("cj:warehouse:address",body)
                        self.set_setting("cj:warehouse","off")
                    return self.send(uid,"Manzil saqlandi. CJ va kargo qabul qilishini tekshirgach tasdiqlang.",reply_markup=self.keys((self.button("🏠 Ombor sozlamasi","manage:37"),)))
                if step==36:
                    try: return cj_import.auto_settings(self,"cargo "+body,compact=True)
                    except cj_import.CJError as exc:
                        self.panel_step=36
                        return self.send(uid,"DTD kargo $/kg uchun bitta raqam kiriting. "+str(exc))
                cmd = {1:"/add",4:"/price",5:"/photo",6:"/status",7:"/hide",22:"/cjmargin"}[step]
                return self.admin_command(cmd,body,msg,update["update_id"])
        if body == "/":
            return self.help(uid)
        match = re.match(r"^(/\w+)(?:@(\w+))?(?:\s+|$)([\s\S]*)$", body)
        if not match:
            if payment_receipts.receive(self,uid,msg,update["update_id"]): return
            if loyalty.review_input(self,uid,msg,body): return
            if body and delivery.handle_text(self,uid,body): return
            if uid in self.ask_pending and body:
                self.ask_pending.discard(uid)
                return self.contact(uid,"💬 "+body[:1200])
            if body and re.match(r"(?i)^(assalomu|asalomu|salom|assalom)",body):
                return self.welcome(uid,user.get("first_name",""))
            if body and uid!=self.admin: return self.contact(uid,body)
            return
        self.ask_pending.discard(uid)
        delivery.clear(self,uid)
        payment_receipts.clear(self,uid)
        loyalty.clear(self,uid)
        if uid == self.admin: self.add_wizard = None
        cmd, mention, arg = match.groups()
        if mention and mention.lower() != self.username.lower():
            return
        if cmd in ("/start", "/shop", "/catalog", "/myorders"):
            self.clear_legacy_keyboard(uid)
        if cmd == "/bonus" or cmd == "/start" and arg.strip()=="bonus": return loyalty.customer(self,uid)
        if cmd == "/start" and arg.startswith("ref_"):
            loyalty.attribute(self,uid,arg.strip())
            return self.welcome(uid,user.get("first_name",""))
        if cmd == "/start" and arg.strip()=="ask":
            self.ask_pending.add(uid)
            return self.send(uid,"💬 Savolingizni yozing. Inshaalloh, tez orada javob beramiz.",reply_markup=self.keys((self.button("‹ Menyu","menu:0"),)))
        if cmd == "/start" and not arg.strip():
            return self.welcome(uid, user.get("first_name", ""))
        if cmd == "/menu":
            return self.show_menu(uid)
        if cmd == "/ask":
            if not arg.strip():
                self.ask_pending.add(uid)
                return self.send(uid,"Savolingizni bir xabarda yuboring. Inshaalloh, javob beramiz. 🤍",reply_markup=self.keys((self.button("‹ Menyu","menu:0"),)))
            return self.contact(uid, "💬 " + arg[:1200])
        if cmd in ("/cancel", "/delivery"):
            oid, _, info = arg.strip().partition(" ")
            if not re.fullmatch(r"[1-9][0-9]{0,17}",oid):
                return self.send(uid, "/cancel 12" if cmd == "/cancel" else "/delivery 12 telefon, manzil va ixtiyoriy izoh")
            order = self.db.execute("SELECT * FROM orders WHERE id=? AND uid=?", (oid,uid)).fetchone()
            if not order or order["status"] not in ("yangi", "qabul"):
                return self.send(uid,"Buyurtmani tekshiring. /myorders")
            if cmd == "/delivery":
                if len(info)<10 or len(re.findall(r"[0-9]",info))<7:
                    return self.send(uid,"/delivery " + oid + " telefon, manzil va ixtiyoriy izoh")
                delivery.apply(self,uid,int(oid),info)
                return self.send(uid,"Yetkazish ma’lumotingiz saqlandi. Jazakallohu xayran! 🤍")
            if order["status"] != "yangi" or order["payment"] in ("partial","paid"):
                return self.send(uid,"Tasdiqlangan buyurtma uchun /ask orqali bog‘laning.")
            if payment_receipts.pending_proof(self,order) or payment_receipts.obj(self,f"payment:issued:{oid}:partial"):
                return self.send(uid,"To‘lov rekvizitlari ochilgan. Pul yuborilgan bo‘lishi mumkin; bekor qilish uchun /ask orqali do‘kon bilan bog‘laning.")
            with self.db:
                self.db.execute("UPDATE orders SET status='bekor' WHERE id=?", (oid,))
            loyalty.release_discount(self,order)
            loyalty.settle(self,int(oid))
            self.best_effort(self.admin,f"Buyurtma #{oid} mijoz tomonidan bekor qilindi.")
            return self.send(uid,f"Buyurtma #{oid} bekor qilindi.")
        if cmd == "/help":
            return self.help(uid)
        if cmd == "/start" and arg.startswith("w1_"):
            if self.trial and not self.relay and uid != self.admin:
                return self.send(uid, "🤍 Qiziqishingiz uchun rahmat! Haqiqiy buyurtmalar hali ochilmagan.")
            return web_orders.show(self, uid, arg, update["update_id"])
        if cmd == "/shop":
            if not self.public_url:
                return self.send(uid, "Onlayn sayt hali ulanmagan. /catalog orqali katalogni ko‘rishingiz mumkin.")
            text="🛍 DON WEAR · Onlayn do‘kon\n\nSizga yoqqan libosni topishingizni tilaymiz. Pastdagi tugma orqali katalogni oching. 🤍"
            keys=self.keys(({"text":"🛍 Do‘konni ochish","web_app":{"url":self.public_url}},))
            if self.persistent and self.public_url.startswith("https://"):
                import cj_ai
                season=cj_ai.season(self)
                if season=="custom": season="winter"
                try:
                    return self.api.call("sendPhoto",chat_id=uid,photo=self.public_url.rstrip("/")+"/season/"+season+".jpg",caption=text,reply_markup=keys)
                except TelegramError:
                    pass
            return self.send(uid,text,reply_markup=keys)
        if cmd == "/start" and arg.strip()=="catalog":
            return self.catalog(uid)
        if cmd == "/start" and re.fullmatch(r"p_[0-9]{1,18}", arg):
            p = self.product(int(arg[2:]))
            return self.card(uid, p) if p else self.send(uid, "Bu mahsulot hozir mavjud emas. /catalog")
        if cmd == "/myorders" or cmd == "/start" and arg.strip()=="orders":
            if self.trial and not self.relay and uid != self.admin:
                return self.send(uid, "Haqiqiy buyurtmalar hali ochilmagan.")
            return self.orders(uid)
        if cmd in ("/start", "/catalog"):
            return self.catalog(uid)
        if uid == self.admin:
            return self.admin_command(cmd, arg.strip(), msg, update["update_id"])

    def refresh_first_polo_notice(self):
        key="ui:polo-notice:20261227"
        if not self.sync or self.setting(key): return
        cid=self.setting("channel_id")
        if not re.fullmatch(r"-[0-9]{1,20}",cid): return
        rows=self.db.execute("SELECT * FROM products WHERE title=? AND active=1 AND paused=0 AND post='sent' AND post_id IS NOT NULL",("Erkaklar uchun keng polo sviter",)).fetchall()
        if len(rows)!=1: return
        row=rows[0]
        try:
            supplier=json.loads(self.setting("manual:supplier:"+str(row["id"]),"{}"))
            if supplier.get("source","").strip().casefold()!="cjdropshipping": return
            self.card(int(cid),row,channel=True,edit=True)
        except (ValueError,TypeError,AttributeError): return
        except TelegramError as exc:
            LOG.warning("Existing polo post notice could not be edited: %s",exc.code)
            return
        self.set_setting(key,str(row["id"]))
        LOG.info("Existing polo channel post notice updated without reposting.")

    def publish_now(self, pid, now=None):
        """Owner-requested post. Does not enable autopost or spend a scheduled slot."""
        now = int(time.time()) if now is None else now
        row = self.product(pid)
        if not row or row["paused"]:
            return "⛔ Mahsulot faol emas."
        if row["post"] == "sent" or row["post_id"]:
            return "✅ Mahsulot avval kanalga chiqarilgan. Takrorlanmadi."
        if row["post"] in ("sending", "check"):
            return "⏳ Post yuborilmoqda yoki tasdiqlanishi kerak. Takrorlanmadi. /posts"
        if row["post"] not in ("queued", "off"):
            return "⛔ Post holatini tekshiring. /posts"
        if row["post_at"] > now:
            return "⏳ Telegram kutishni so‘radi. Keyinroq urinib ko‘ring."
        if self.trial and not self.relay:
            return "⛔ Sinov rejimida kanalga yuborish yopiq."
        cid = self.setting("channel_id")
        if not self.sync or not re.fullmatch(r"-[0-9]{1,20}", cid):
            try:
                validated = self.validate_channel()
            except TelegramError:
                validated = None
            if not validated or (cid and cid != str(validated)):
                return "⛔ Kanal tekshirilmadi. Botda post joylash huquqi bo‘lsin."
            self.set_setting("channel_id", validated)
            self.sync = True
            cid = str(validated)
        with self.db:
            claimed = self.db.execute(
                "UPDATE products SET post='sending',post_at=? WHERE id=? AND active=1 AND paused=0 "
                "AND post=? AND post_id IS NULL AND post_at<=? RETURNING *",
                (now, pid, row["post"], now)).fetchone()
        if not claimed:
            return "⏳ Mahsulot holati o‘zgargan. Takrorlanmadi; qayta ochib tekshiring."
        result = self._publish_claimed(claimed, now, int(cid), retry_state=row["post"])
        if result == "sent":
            return "✅ Mahsulot kanalga chiqarildi. Takrorlanmaydi." if self.simple else "✅ Mahsulot kanalga chiqarildi. Avtomatik navbatda takrorlanmaydi."
        if result == "retry":
            return "⏳ Telegram vaqtincha chekladi. Keyinroq urinib ko‘ring."
        return "⚠️ Yuborish tasdiqlanmadi. Kanalni tekshiring; avtomatik takrorlanmaydi. Kanalda yo‘q bo‘lsa /retry "+str(pid)+", chiqqan bo‘lsa /markposted "+str(pid)+". "

    def _publish_claimed(self, row, now, cid, slot=None, retry_state="queued"):
        """Shared sending state machine; uncertainty is never silently retried."""
        try:
            result = self.card(cid, row, channel=True)
            if not isinstance(result, dict) or not result.get("message_id"):
                raise TelegramError()
        except TelegramError as exc:
            with self.db:
                if exc.code == 429:
                    self.db.execute("UPDATE products SET post=?,post_at=? WHERE id=? AND post='sending'",
                                    (retry_state, now + max(60, int(exc.retry_after or 0)), row["id"]))
                    if slot:
                        self.db.execute("DELETE FROM settings WHERE key=? AND value=?", (slot,str(row["id"])))
                else:
                    self.db.execute("UPDATE products SET post='check' WHERE id=? AND post='sending'", (row["id"],))
            if exc.code != 429 and slot:
                self.best_effort(self.admin, f"Kanal posti #{row['id']} tasdiqlanmadi. /posts orqali ko‘ring. "
                    f"Kanalda bo‘lmasa /retry {row['id']}, chiqqan bo‘lsa /markposted {row['id']}.")
            return "retry" if exc.code == 429 else "check"
        with self.db:
            self.db.execute("UPDATE products SET post='sent',post_id=? WHERE id=?",
                            (result["message_id"], row["id"]))
        return "sent"

    def publish_one(self, now=None):
        now = int(time.time()) if now is None else now
        # A crashed hosted worker must not leave an uncertain send permanently stuck.
        # Never retry it automatically: Telegram may already have accepted the post.
        stale=self.db.execute("SELECT id FROM products WHERE post='sending' AND post_at<=? LIMIT 10",(now-300,)).fetchall()
        for old in stale:
            with self.db:
                changed=self.db.execute("UPDATE products SET post='check' WHERE id=? AND post='sending' AND post_at<=?",(old["id"],now-300))
            if changed.rowcount:
                self.best_effort(self.admin,f"Kanal posti #{old['id']} uzilib qolgan. /posts orqali tekshiring; avtomatik qayta yuborilmadi.")
        if self.simple or (self.relay and not self.sync) or (self.trial and not self.sync) or self.setting("autopost") != "on":
            return
        slot = channel_post_slot(now)
        if not slot or self.setting(slot):
            return
        import daily_look
        plan=daily_look.selected(self,now)
        row=None
        if plan:
            ids,hour=plan
            if hour==20:
                cid=self.setting("channel_id")
                if not re.fullmatch(r"-[0-9]{1,20}",cid): return
                if all(self.product(i) and self.product(i)["post"]=="sent" for i in ids):
                    with self.db:
                        if self.db.execute("INSERT INTO settings VALUES(?,?) ON CONFLICT(key) DO NOTHING",(slot,"look")).rowcount!=1:return
                    try: daily_look.post(self,ids,int(cid))
                    except TelegramError: self.best_effort(self.admin,"LOOK posti tasdiqlanmadi; kanalni tekshiring.")
                    return
            else: row=self.db.execute("SELECT * FROM products WHERE id=? AND active=1 AND paused=0 AND post='queued' AND post_at<=?",(ids[0 if hour==12 else 1],now)).fetchone()
        if not row:
            row = self.db.execute("SELECT * FROM products WHERE active=1 AND paused=0 AND post='queued' AND post_at<=? "
                                  "ORDER BY id LIMIT 1", (now,)).fetchone()
        if not row:
            return
        # A numeric channel pinned when the owner enabled posting prevents username reassignment.
        cid = self.setting("channel_id")
        if not re.fullmatch(r"-[0-9]{1,20}", cid):
            return
        with self.db:
            # The unique persisted slot claim is atomic across workers and restarts.
            reservation=self.db.execute("INSERT INTO settings(key,value) VALUES(?,?) ON CONFLICT(key) DO NOTHING",
                                        (slot,str(row["id"])))
            if reservation.rowcount!=1: return
            claimed=self.db.execute("UPDATE products SET post='sending',post_at=? WHERE id=? AND active=1 AND paused=0 AND post='queued' AND post_id IS NULL AND post_at<=? RETURNING *", (now,row["id"],now)).fetchone()
            if not claimed:
                self.db.execute("DELETE FROM settings WHERE key=? AND value=?", (slot,str(row["id"])))
                return
        self._publish_claimed(claimed, now, int(cid), slot=slot)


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
        if (trial or os.environ.get("DONWEAR_DATABASE_URL")) and me.get("username", "").lower() != "donwear_shop_bot":
            raise SystemExit("Configured token is not for @donwear_shop_bot. No messages sent.")
        configured_origin=os.environ.get("WEB_PUBLIC_URL","").strip().rstrip("/")
        hosted_hook=bool(os.environ.get("DONWEAR_DATABASE_URL") and os.environ.get("PORT") and configured_origin)
        existing_hook=api.call("getWebhookInfo").get("url")
        if existing_hook and (not hosted_hook or existing_hook!=configured_origin+telegram_webhook.PATH):
            raise SystemExit("Unrecognized Telegram webhook is active; no changes made.")
        if check:
            chat = api.call("getChat", chat_id=channel)
            membership = api.call("getChatMember", chat_id=chat["id"], user_id=me["id"])
            hook = api.call("getWebhookInfo")
            if chat.get("type") != "channel" or not membership.get("can_post_messages"):
                raise SystemExit("Channel is not reachable with Post Messages permission.")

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
    url = os.environ.get("DONWEAR_DATABASE_URL")
    if url:
        from psycopg.conninfo import conninfo_to_dict
        try:
            options = conninfo_to_dict(url)
            if options.get("sslmode") not in ("require", "verify-ca", "verify-full"):
                raise ValueError()
        except Exception:
            raise SystemExit("Check the PostgreSQL URL and TLS mode.") from None
    db = Postgres(url) if url else sqlite3.connect(path)
    server = None
    try:
        public_url = os.environ.get("WEB_PUBLIC_URL", "").strip()
        if public_url:
            parsed = urlsplit(public_url)
            if (parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password
                or parsed.path not in ("", "/") or parsed.query or parsed.fragment):
                raise SystemExit("WEB_PUBLIC_URL must be a bare public HTTPS site origin.")
        shop = Shop(db, api, int(admin), channel, me["username"], public_url, trial=trial, simple=True)
        if admin_ui.repair_first_polo_colors(shop):
            LOG.info("Corrected manual polo black and gray photo mapping.")
        if not shop.simple and cj_import.configure_cargo(shop, os.environ.get("DONWEAR_CARGO_WAREHOUSE_ADDRESS", "")):
            LOG.info("Cargo warehouse configured; CJ checkout and tariff confirmation pending.")
        if not shop.simple and cj_import.configure_pricing_v2(shop):
            LOG.info("Pricing launch default applied: 12 percent reserve, 20 percent markup.")
        inbox=telegram_webhook.Inbox(url,token) if hosted_hook else None
        if url:
            LOG.info("PostgreSQL ready. Products=%s Orders=%s",
                     db.execute("SELECT count(*) AS n FROM products").fetchone()["n"],
                     db.execute("SELECT count(*) AS n FROM orders").fetchone()["n"])
        server = None
        port = os.environ.get("PORT") or os.environ.get("DONWEAR_WEB_PORT")
        if port:
            host = "0.0.0.0" if os.environ.get("PORT") else "127.0.0.1"
            public_channel = channel if channel.startswith("@") else None
            def publish_from_web(writer_db,pid):
                pub=Shop.__new__(Shop)
                pub.db,pub.api,pub.admin,pub.channel=writer_db,api,int(admin),channel
                pub.username,pub.public_url,pub.trial=me["username"],public_url,trial
                pub.simple,pub.persistent,pub.relay=True,bool(url),shop.relay
                pub.sync=bool(pub.setting("channel_id")) and shop.sync
                return pub.publish_now(pid)
            server = make_http(path, host, int(port), me["username"], public_channel, api, trial=trial, database_url=url, bot_token=token, inbox=inbox, admin_id=int(admin), simple=True, publish=publish_from_web)
            threading.Thread(target=server.serve_forever, daemon=True).start()
            LOG.info("Storefront listening on %s:%s.", host, port)
        shop.relay = bool(url) or trial and os.environ.get("DONWEAR_RELAY") == "1"
        if shop.relay:
            try:
                cid = shop.validate_channel()
            except TelegramError:
                cid = None
            if cid and shop.setting("channel_id",str(cid)) == str(cid):
                shop.sync = True
                shop.set_setting("channel_id", cid)
                if not shop.simple and not shop.setting("autopost"):
                    shop.set_setting("autopost","on")
            LOG.info("Channel sync: %s", "ready" if shop.sync else "permission unavailable")
        loyalty.configure(shop)
        if inbox:
            telegram_webhook.register(api,public_url,inbox.secret)
            inbox.ready.set()
        if not shop.simple: shop.refresh_first_polo_notice()
        if shop.setting("ui:commands:version")!="2027-01-manual-v1":
            configure_bot(api, int(admin), trial=trial, simple=shop.simple)
            shop.set_setting("ui:commands:version","2027-01-manual-v1")
        if not shop.simple and url and os.environ.get("CJ_API_KEY"):
            threading.Thread(target=cj_import.startup_probe, args=(url,api,int(admin)), daemon=True).start()
        offset = int(shop.setting("offset", "0"))
        LOG.info("DonWear started. Press Ctrl+C to stop.")
        if inbox:
            LOG.info("DonWear webhook mode ready.")
            # Process persisted updates after a cold start, and wake immediately on new HTTP traffic.
            # Periodic checks are only while Render is awake; no self-pings or paid cron.
            next_maintenance=0
            while not shutting_down:
                inbox.wake.clear()
                try:
                    more=inbox.process(shop,TelegramError)
                    now=int(time.time())
                    if now>=next_maintenance:
                        next_maintenance=now+300
                        db.execute("DELETE FROM telegram_inbox WHERE payload IS NULL AND received<?",(now-telegram_webhook.MAX_AGE,))
                        fulfillment.remind(shop,now)
                    shop.publish_one()
                    # Future-slot queues must not cause a busy loop or repeated DB requests.
                except Exception as exc:
                    LOG.warning("Webhook worker temporarily unavailable: %s",type(exc).__name__)
                    more=False
                finally:
                    db.close()
                if not more:
                    inbox.wake.wait(120)
            return
        pending = True
        poll_conflicts = 0
        next_reminder_check = 0
        while not shutting_down:
            try:
                if not url or pending:
                    shop.publish_one()
                    if url:
                        pending = shop.sync and db.execute("SELECT 1 FROM products WHERE post='queued' AND active=1 LIMIT 1").fetchone()
                        db.close()
                updates = api.call("getUpdates", offset=offset, timeout=20,
                                   allowed_updates=["message", "callback_query", "channel_post", "edited_channel_post"])
                poll_conflicts = 0
                now = int(time.time())
                if now >= next_reminder_check:
                    next_reminder_check = now + 1800
                    try:
                        fulfillment.remind(shop,now)
                    except Exception as exc:
                        LOG.warning("Order reminder check failed: %s",type(exc).__name__)
                    finally:
                        if url: db.close()
            except TelegramError as exc:
                if exc.code == 409:
                    poll_conflicts += 1
                    if poll_conflicts > 8:
                        raise SystemExit("Polling conflict: stop the old process or remove the old webhook before running.")
                    LOG.warning("Temporary polling conflict; waiting for the previous deploy to stop.")
                    time.sleep(5)
                    continue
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
                pending = True
    finally:
        if server:
            server.shutdown()
            server.server_close()
        db.close()


if __name__ == "__main__":
    main()


