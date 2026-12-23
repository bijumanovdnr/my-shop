"""Local preview; on Render, orders are relayed to the owner with temporary local history."""
import json
import os
import sqlite3
import sys
import tempfile
import threading
import webbrowser
from pathlib import Path

from catalog_web import make_http
from main import Shop


class NoTelegram:
    def call(self, *_args, **_kwargs):
        raise RuntimeError("Preview must not contact Telegram")


def seed(db):
    Shop(db, NoTelegram(), 0, "", "PreviewBot")
    items = [("Sinov — klassik ko‘ylak", 250000, ["M", "L", "XL"], ["Qora", "Oq"], "ustki"),
             ("Sinov — keng shim", 195000, ["M", "L"], ["Qumrang"], "pastki"),
             ("Sinov — kundalik krossovka", 290000, ["40", "41", "42"], ["Oq", "Qora"], "oyoq"),
             ("Sinov — kundalik to‘plam", 360000, ["S", "M", "L"], ["Qora", "Jigarrang"], "look")]
    with db:
        for title, price, sizes, colors, category in items:
            db.execute("INSERT INTO products(title,price,sizes,colors,category) VALUES(?,?,?,?,?)",
                       (title, price, json.dumps(sizes), json.dumps(colors), category))


def main():
    with tempfile.TemporaryDirectory(prefix="donwear-preview-") as folder:
        path = Path(folder) / "demo.sqlite3"
        db = sqlite3.connect(path)
        seed(db)
        db.close()
        port = os.environ.get("PORT")
        server = make_http(path, "0.0.0.0" if port else "127.0.0.1", int(port) if port else 0)
        url = f"http://127.0.0.1:{server.server_address[1]}/"
        print(url, flush=True)
        if not port and "--no-browser" not in sys.argv:
            threading.Timer(0.4, lambda: webbrowser.open(url)).start()
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            server.server_close()


if __name__ == "__main__":
    if os.environ.get("PORT") and os.environ.get("BOT_TOKEN"):
        # Free Render has no durable disk; never use an existing production DB here.
        with tempfile.TemporaryDirectory(prefix="donwear-trial-") as folder:
            os.environ["DB_PATH"] = str(Path(folder) / "trial.sqlite3")
            os.environ["DONWEAR_TRIAL"] = "1"
            os.environ["DONWEAR_RELAY"] = "1"
            sys.argv[:] = [sys.argv[0]]
            from main import main as bot_main
            bot_main()
    else:
        main()
