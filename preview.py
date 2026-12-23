"""Local preview; on Render, hosted orders require PostgreSQL."""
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
        if not os.environ.get("DONWEAR_DATABASE_URL", "").strip():
            raise SystemExit("DONWEAR_DATABASE_URL required. Refusing to start with an empty local store.")
        # The existing Render service has a test-only build command.
        # Skip this bootstrap when dependencies were installed at build time.
        import importlib.util
        if importlib.util.find_spec("psycopg") is None:
            import subprocess
            subprocess.run([sys.executable, "-m", "pip", "install", "--disable-pip-version-check",
                            "--only-binary=:all:", "-r", str(Path(__file__).with_name("requirements.txt"))],
                           check=True, env={k:v for k,v in os.environ.items()
                                            if k in ("PATH","HOME","VIRTUAL_ENV","LANG","LD_LIBRARY_PATH")})
        from main import main as bot_main
        sys.argv[:] = [sys.argv[0]]
        bot_main()
    else:
        main()
