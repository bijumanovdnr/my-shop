"""Integration test on a disposable local Postgres instance only."""
import importlib.util
import json
import tempfile
import subprocess
import socket
from pathlib import Path
import threading
import unittest
import urllib.request
from storage import Postgres
from main import Shop
from catalog_web import make_http
from test_main import FakeTelegram

@unittest.skipUnless(importlib.util.find_spec("pgserver"), "install pgserver for integration test")
class Restart(unittest.TestCase):
    def test_reopen(self):
        import pgserver
        with tempfile.TemporaryDirectory() as d:
            bin_dir = Path(pgserver.__file__).parent / "pginstall" / "bin"
            with socket.socket() as sock:
                sock.bind(("127.0.0.1",0))
                port = sock.getsockname()[1]
            subprocess.run([bin_dir/"initdb","-D",d,"-U","postgres","-A","trust","-E","UTF8"],check=True,stdout=subprocess.DEVNULL)
            ctl = [bin_dir/"pg_ctl","-D",d,"-w","-l",d+"/log"]
            subprocess.run(ctl+["-o",f"-h 127.0.0.1 -p {port} -c unix_socket_directories=''","start"],check=True)
            url = f"postgresql://postgres@127.0.0.1:{port}/postgres"
            api = FakeTelegram()
            db = Postgres(url)
            try:
                shop = Shop(db,api,1,"@test_channel","TestBot")
                shop.relay = True
                shop.admin_command("/add","Shirt\n250000\nM,L\nOq\nustki",{},45)
                shop.set_setting("autopost","off")
                shop.handle({"update_id":46,"message":{"from":{"id":9876543210},
                     "chat":{"id":9876543210,"type":"private"},"text":"/start w1_19-0-0-1"}})
                event={"update_id":47,"callback_query":{"id":"47","from":{"id":9876543210},
                       "message":{"chat":{"id":9876543210,"type":"private"}},"data":"webok:46"}}
                shop.handle(event)
                db.close()
                db = Postgres(url)
                shop = Shop(db,api,1,"@test_channel","TestBot")
                shop.relay = True
                shop.handle(event)
                self.assertEqual(shop.setting("autopost"),"off")
                self.assertEqual(shop.product(45)["title"],"Shirt")
                orders = db.execute("SELECT * FROM orders").fetchall()
                self.assertEqual(len(orders),1)
                self.assertEqual(orders[0]["uid"],9876543210)
                server=make_http(d,"127.0.0.1",0,"TestBot",database_url=url)
                threading.Thread(target=server.serve_forever,daemon=True).start()
                try:
                    with urllib.request.urlopen(f"http://127.0.0.1:{server.server_port}/api/catalog") as res:
                        self.assertEqual(json.load(res)["products"][0]["title"],"Shirt")
                finally:
                    server.shutdown()
                    server.server_close()
            finally:
                db.close()
                subprocess.run(ctl+["stop"],check=True)
