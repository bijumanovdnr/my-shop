"""Authenticated Telegram webhook with a persistent inbox; one worker consumes updates."""
import hashlib
import hmac
import json
import logging
import threading
import time

from storage import Postgres

LOG=logging.getLogger("donwear")
PATH="/telegram/webhook"
ALLOWED=["message","callback_query","channel_post","edited_channel_post"]
MAX_BODY=512*1024
MAX_AGE=7*86400

def secret_for(token):
    return hmac.new(token.encode(),b"donwear-telegram-webhook-v1",hashlib.sha256).hexdigest()

def register(api, origin, secret):
    expected=origin.rstrip("/")+PATH
    current=api.call("getWebhookInfo")
    if current.get("url") and current["url"]!=expected:
        raise RuntimeError("Unrecognized Telegram webhook; refusing to replace it.")
    # Re-registering preserves pending updates and sets the secret header, even after a restart.
    ok=api.call("setWebhook",url=expected,secret_token=secret,max_connections=1,
                allowed_updates=ALLOWED,drop_pending_updates=False)
    if ok is not True:
        raise RuntimeError("Telegram webhook registration failed.")
    verified=api.call("getWebhookInfo")
    if verified.get("url")!=expected:
        raise RuntimeError("Telegram webhook verification failed.")
    LOG.info("Telegram webhook registered (pending=%s).",verified.get("pending_update_count",0))

class Inbox:
    def __init__(self,url,token,db_factory=None):
        self.db_factory=db_factory or (lambda:Postgres(url))
        self.secret=secret_for(token)
        self.wake=threading.Event()
        self.ready=threading.Event()

    def accept(self,header,raw):
        if not isinstance(header,str) or not header.isascii() or not hmac.compare_digest(header,self.secret): return 403
        if not 0<len(raw)<=MAX_BODY: return 413
        try:
            update=json.loads(raw)
            ident=update.get("update_id")
            if type(ident) is not int or not 0<=ident<10**17: raise ValueError()
            if not any(isinstance(update.get(k),dict) for k in ALLOWED): return 200
        except (ValueError,TypeError,AttributeError):
            return 400
        db=self.db_factory()
        try:
            with db:
                db.execute("INSERT INTO telegram_inbox(update_id,payload,received) VALUES(?,?,?) ON CONFLICT(update_id) DO NOTHING",
                           (ident,json.dumps(update,ensure_ascii=False),int(time.time())))
        except Exception as exc:
            LOG.warning("Webhook inbox write failed: %s",type(exc).__name__)
            return 503
        finally:
            db.close()
        self.wake.set()
        return 200

    def process(self,shop,telegram_error,limit=40):
        db=shop.db
        # Atomic lease, not a session advisory lock (works with transaction-pooled PostgreSQL).
        # A second Render instance cannot consume the leased head during a deployment.
        for _ in range(limit):
            now=int(time.time())
            row=db.execute("SELECT * FROM telegram_inbox WHERE payload IS NOT NULL ORDER BY received,update_id LIMIT 1").fetchone()
            if not row or row["retry_at"]>now: return False
            ident=row["update_id"]
            with db:
                claimed=db.execute("UPDATE telegram_inbox SET retry_at=? WHERE update_id=? AND payload IS NOT NULL AND retry_at<=?",(now+300,ident,now))
                if claimed.rowcount!=1: return False
            update=json.loads(row["payload"])
            try:
                load_ui(shop,update)
                shop.handle(update)
                save_ui(shop,update)
                LOG.info("Telegram webhook update handled.")
            except telegram_error as exc:
                # A Telegram send may have been accepted before the network failed. Do not replay it.
                LOG.warning("Webhook response failed (code %s).",exc.code)
            except Exception as exc:
                LOG.warning("Webhook processing error: %s",type(exc).__name__)
                if row["attempts"]<2:
                    with db:
                        db.execute("UPDATE telegram_inbox SET attempts=attempts+1,retry_at=? WHERE update_id=?",(now+30,ident))
                    return False
                LOG.error("Webhook update abandoned after 3 attempts.")
            # Keep only the delivery receipt ID, not personal text or phone/address.
            with db:
                db.execute("UPDATE telegram_inbox SET payload=NULL,retry_at=0 WHERE update_id=?",(ident,))
        return True


def uid_of(update):
    event=update.get("message") or update.get("callback_query") or {}
    return event.get("from",{}).get("id")

def load_ui(shop,update):
    uid=uid_of(update)
    if not uid: return
    if uid==shop.admin:
        try:
            state=json.loads(shop.setting("ui:admin:state","{}"))
            if state.get("time",0)>time.time()-3600:
                step=state.get("step")
                shop.panel_step=tuple(step) if isinstance(step,list) else step
                shop.add_wizard=state.get("wizard")
            else:
                shop.panel_step=shop.add_wizard=None
                # The import draft has a longer explicit TTL than transient navigation.
                import admin_ui
                admin_ui.restore_wizard(shop)
        except (ValueError,TypeError,AttributeError):
            shop.panel_step=shop.add_wizard=None
            import admin_ui
            admin_ui.restore_wizard(shop)
    if int(shop.setting(f"ui:ask:{uid}","0"))>time.time():
        shop.ask_pending.add(uid)
    else:
        shop.ask_pending.discard(uid)

def save_ui(shop,update):
    uid=uid_of(update)
    if not uid: return
    if uid==shop.admin:
        shop.set_setting("ui:admin:state",json.dumps({"step":shop.panel_step,"wizard":shop.add_wizard,"time":int(time.time())},ensure_ascii=False))
    key=f"ui:ask:{uid}"
    if uid in shop.ask_pending:
        shop.set_setting(key,int(time.time())+3600)
    else:
        with shop.db:
            shop.db.execute("DELETE FROM settings WHERE key=?",(key,))
