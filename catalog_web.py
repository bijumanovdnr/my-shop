"""Read-only public storefront. All orders are confirmed inside Telegram."""
import json
import customer_profile
import web_admin
import telegram_webhook
import base64
import logging
import re
import sqlite3
import threading
import urllib.request
from collections import OrderedDict
from storage import catalog_reader
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

WEB = Path(__file__).resolve().parent / "web"
ASSETS = {"/": ("index.html", "text/html; charset=utf-8"),
          "/admin": ("admin.html", "text/html; charset=utf-8"),
          "/admin.js": ("admin.js", "application/javascript; charset=utf-8"),
          "/admin.css": ("admin.css", "text/css; charset=utf-8"),
          "/app.js": ("app.js", "application/javascript; charset=utf-8"),
          "/style.css": ("style.css", "text/css; charset=utf-8"),
          "/placeholder.svg": ("placeholder.svg", "image/svg+xml")}
CATEGORIES = {"ustki": "Ustki kiyim", "pastki": "Pastki kiyim", "oyoq": "Oyoq kiyim",
              "look": "To‘plam", "boshqa": "Boshqa"}
CSP = ("default-src 'self'; script-src 'self' https://telegram.org; "
       "style-src 'self'; img-src 'self'; connect-src 'self'; "
       "form-action 'none'; object-src 'none'; base-uri 'none'")
LOG = logging.getLogger("donwear")


def make_http(path, host="127.0.0.1", port=8765, username=None, channel=None, api=None, trial=False, database_url=None, bot_token=None, inbox=None, admin_id=None, simple=False, publish=None):
    assets = {route: ((WEB / name).read_bytes(), mime) for route, (name, mime) in ASSETS.items()}
    if simple:
        assets["/admin"]=((WEB/"admin-simple.html").read_bytes(),"text/html; charset=utf-8")
        assets["/admin.js"]=((WEB/"admin-simple.js").read_bytes(),"application/javascript; charset=utf-8")
    assets["/cover.webp"] = (base64.b64decode((WEB / "cover.b64").read_bytes()), "image/webp")
    for season in ("winter","spring","summer","autumn"):
        file=WEB/(season+".jpg")
        if file.is_file(): assets["/season/"+season+".jpg"]=(file.read_bytes(),"image/jpeg")
    db_uri = Path(path).resolve().as_uri() + "?mode=ro"
    photo_cache, lock = OrderedDict(), threading.Lock()

    def safe_photo(file_id):
        if not api:
            return None
        with lock:
            if file_id in photo_cache:
                photo_cache.move_to_end(file_id)
                return photo_cache[file_id]
        try:
            address = api.call("getFile", file_id=file_id)
            relative = address.get("file_path", "")
            if not re.fullmatch(r"[A-Za-z0-9_-]+(?:/[A-Za-z0-9_.-]+)+", relative):
                return None
            if any(s in (".", "..") for s in relative.split("/")):
                return None
            # Use the trusted Bot API file host and the existing no-redirect opener.
            url = api.base.replace("https://api.telegram.org/bot", "https://api.telegram.org/file/bot") + relative
            with api.opener.open(urllib.request.Request(url), timeout=8) as response:
                content = response.read(2_000_001)
            if len(content) > 2_000_000:
                return None
            if content.startswith(b"\xff\xd8\xff"):
                mime = "image/jpeg"
            elif content.startswith(b"\x89PNG\r\n\x1a\n"):
                mime = "image/png"
            elif content[:4] == b"RIFF" and content[8:12] == b"WEBP":
                mime = "image/webp"
            else:
                return None
        except Exception:
            # Never log a file URL or provider exception that might contain the bot token.
            return None
        item = content, mime
        with lock:
            photo_cache[file_id] = item
            while len(photo_cache) > 16:
                photo_cache.popitem(last=False)
        return item

    class Handler(BaseHTTPRequestHandler):
        def owner(self):
            try:
                auth=self.headers.get("Authorization","")
                if not admin_id or not auth.startswith("tma "): return False
                return int(customer_profile.verify(auth[4:],bot_token)["id"])==int(admin_id)
            except (ValueError,TypeError,OverflowError): return False

        def admin_json(self,status,payload):
            return self.reply(status,json.dumps(payload,ensure_ascii=False).encode(),"application/json; charset=utf-8")

        server_version = "DonWear"
        # Don't retain visitors' addresses, paths or query parameters in application logs.
        def log_message(self, *_):
            return

        def reply(self, status, content, mime, cache="no-store"):
            self.send_response(status)
            self.send_header("Content-Type", mime)
            self.send_header("Content-Length", str(len(content)))
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("Content-Security-Policy", CSP.replace("img-src 'self'", "img-src 'self' blob: data:") if urlsplit(self.path).path == "/admin" else CSP)
            self.send_header("Cache-Control", cache)
            self.end_headers()
            if self.command != "HEAD":
                try:
                    self.wfile.write(content)
                except (BrokenPipeError, ConnectionResetError):
                    pass

        def do_POST(self):
            route=urlsplit(self.path).path
            if route in ("/api/admin/quote","/api/admin/create"):
                if not self.owner(): return self.admin_json(403,{"error":"Admin kirishi kerak."})
                try:
                    size=int(self.headers.get("Content-Length","0"))
                    if not 0<size<=28_000_000: return self.admin_json(413,{"error":"Fayl hajmi katta."})
                    self.connection.settimeout(20)
                    data=json.loads(self.rfile.read(size))
                    if not isinstance(data,dict): raise ValueError("Ma’lumot.")
                    with web_admin.writer(path,database_url) as db:
                        if simple:
                            result=web_admin.simple_admin.quote(db,data) if route.endswith("/quote") else web_admin.simple_create(db,data,api,int(admin_id),publish)
                        else:
                            result=web_admin.quote(db,data) if route.endswith("/quote") else web_admin.create(db,data,api,int(admin_id))
                    return self.admin_json(200,result)
                except (ValueError,TypeError,ArithmeticError,KeyError,web_admin.cj_import.CJError) as exc:
                    return self.admin_json(400,{"error":str(exc)[:300]})
                except Exception:
                    return self.admin_json(503,{"error":"Vaqtincha ishlamadi."})
            if urlsplit(self.path).path != telegram_webhook.PATH or not inbox:
                return self.reply(404,b"Not found","text/plain")
            secret=self.headers.get("X-Telegram-Bot-Api-Secret-Token","")
            import hmac
            if not secret.isascii() or not hmac.compare_digest(secret,inbox.secret):
                return self.reply(403,b"Forbidden","text/plain")
            try:
                size=int(self.headers.get("Content-Length","0"))
                if not 0<size<=telegram_webhook.MAX_BODY:
                    return self.reply(413,b"Invalid size","text/plain")
                self.connection.settimeout(10)
                raw=self.rfile.read(size)
                if len(raw)!=size:
                    return self.reply(400,b"Invalid body","text/plain")
                status=inbox.accept(secret,raw)
            except (ValueError,OSError):
                status=400
            return self.reply(status,b"ok" if status==200 else b"not accepted","text/plain")

        def do_HEAD(self):
            return self.do_GET()

        def do_GET(self):
            route = urlsplit(self.path).path
            if route in assets:
                return self.reply(200, *assets[route], cache="public, max-age=86400" if route == "/cover.webp" or route.startswith("/season/") else "no-store")
            if route == "/api/admin":
                if not self.owner(): return self.admin_json(403,{"error":"Admin kirishi kerak."})
                try:
                    with catalog_reader(db_uri,database_url) as db:
                        return self.admin_json(200,(web_admin.simple_list(db) if simple else web_admin.list_data(db)))
                except Exception: return self.admin_json(503,{"error":"Vaqtincha ishlamadi."})
            if route == "/api/me":
                try:
                    auth=self.headers.get("Authorization","")
                    if not auth.startswith("tma "): raise ValueError("auth")
                    user=customer_profile.verify(auth[4:],bot_token)
                except (ValueError,TypeError,OverflowError):
                    return self.reply(401,b'{"error":"telegram_auth_required"}',"application/json")
                try:
                    with catalog_reader(db_uri,database_url) as db:
                        payload=customer_profile.profile(db,user)
                except sqlite3.Error:
                    return self.reply(503,b'{}',"application/json")
                return self.reply(200,json.dumps(payload,ensure_ascii=False).encode(),"application/json; charset=utf-8")
            if route == "/healthz" and inbox and not inbox.ready.is_set():
                return self.reply(503,b"not ready","text/plain")
            if route == "/healthz" and database_url:
                return self.reply(200, b"ok", "text/plain")
            if route == "/healthz":
                try:
                    with catalog_reader(db_uri, database_url) as db:
                        db.execute("SELECT id FROM products LIMIT 1").fetchall()
                except sqlite3.Error:
                    return self.reply(503, b"not ready", "text/plain")
                return self.reply(200, b"ok", "text/plain")
            m = re.fullmatch(r"/photo/([1-9][0-9]{0,17})(?:/([1-9]))?", route)
            if route != "/api/catalog" and not m:
                return self.reply(404, b"Not found", "text/plain")
            try:
                with catalog_reader(db_uri, database_url) as db:
                    if m:
                        row = db.execute("SELECT photo, (SELECT value FROM settings WHERE key='gallery:' || CAST(products.id AS TEXT)) AS gallery FROM products WHERE id=? AND active=1 AND paused=0",
                                         (int(m[1]),)).fetchone()
                    else:
                        selected=db.execute("SELECT value FROM settings WHERE key='cj:season'").fetchone()
                        season=selected["value"] if selected and selected["value"] in ("winter","spring","summer","autumn") else "winter"
                        rows = db.execute("SELECT id,title,price,sizes,colors,category,photo, (SELECT value FROM settings WHERE key='description:' || CAST(products.id AS TEXT)) AS description, (SELECT value FROM settings WHERE key='sale:' || CAST(products.id AS TEXT)) AS old_price, (SELECT value FROM settings WHERE key='gallery:' || CAST(products.id AS TEXT)) AS gallery, (SELECT value FROM settings WHERE key='colorphotos:' || CAST(products.id AS TEXT)) AS colorphotos, (SELECT value FROM settings WHERE key='variantpairs:' || CAST(products.id AS TEXT)) AS variantpairs FROM products "
                                          "WHERE active=1 AND paused=0 ORDER BY id DESC").fetchall()
            except sqlite3.Error:
                return self.reply(503, b"{}", "application/json")
            if m:
                photos = [row["photo"], *json.loads(row["gallery"] or "[]")] if row else []
                index = int(m[2] or 0)
                result = safe_photo(photos[index]) if index < len(photos) and photos[index] else None
                return self.reply(200, *result, cache="public, max-age=300") if result else self.reply(404, b"", "text/plain")
            payload = {"categories": CATEGORIES, "bot": username, "channel": channel,
                       "demo": not bool(username), "trial": bool(trial), "season": season,
                       "products": [{"id": str(p["id"]), "title": p["title"], "price": p["price"],
                                     "sizes": json.loads(p["sizes"]), "colors": json.loads(p["colors"]),
                                     "description": p["description"] or "",
                                     "old_price": int(p["old_price"] or 0) if str(p["old_price"] or "").isdigit() else 0,
                                     "gallery": [f"/photo/{p['id']}/{n+1}" for n,_ in enumerate(json.loads(p["gallery"] or "[]"))] if api else [],
                                     "color_photos": json.loads(p["colorphotos"] or "{}") if api and p["photo"] else {},
                                     "variant_pairs": json.loads(p["variantpairs"]) if p["variantpairs"] else None,
                                     "category": p["category"], "photo": f"/photo/{p['id']}" if p["photo"] and api else None}
                                    for p in rows]}
            return self.reply(200, json.dumps(payload, ensure_ascii=False).encode(), "application/json; charset=utf-8")

    class Server(ThreadingHTTPServer):
        daemon_threads = True

    return Server((host, port), Handler)


