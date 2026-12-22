"""Interactive local start; keep credentials out of disk, shell history and chat."""
import getpass
import os
import subprocess
import sys
import warnings
from pathlib import Path

from main import Telegram, TelegramError


def run():
    if sys.version_info < (3, 11):
        print("Python 3.11 yoki undan yangisini o‘rnating.")
        return 1
    print("DON WEAR — maxfiy mahalliy sozlash")
    print("Yangi token faqat shu oynaga yoziladi va faylga saqlanmaydi.")
    warnings.filterwarnings("error", category=getpass.GetPassWarning)
    try:
        token = getpass.getpass("BotFather yangi tokeni: ").strip()
    except getpass.GetPassWarning:
        print("Bu terminal tokenni yashira olmaydi. Windows CMD yoki PowerShell oynasini ishlating.")
        return 1
    if not token:
        return 1
    admin = input("O‘zingizning Telegram raqamli ID’ingiz: ").strip()
    channel = input("Kanal @username yoki ID [@DON_WEAR_17]: ").strip() or "@DON_WEAR_17"
    env = dict(os.environ, BOT_TOKEN=token, ADMIN_ID=admin, CHANNEL_ID=channel)
    root = Path(__file__).resolve().parent
    data_root = Path(os.getenv("LOCALAPPDATA") or Path.home()) / "DonWear"
    env["DB_PATH"] = str(data_root / "donwear.sqlite3")
    env["DONWEAR_WEB_PORT"] = "8765"
    import re
    if not re.fullmatch(r"[0-9]{5,16}:[A-Za-z0-9_-]{25,100}", token):
        print("Token formati noto‘g‘ri.")
        return 1
    try:
        me = Telegram(token).call("getMe")
    except TelegramError as exc:
        print(f"Bot tekshirilmadi: Telegram kodi {exc.code}.")
        return 1
    if me.get("username", "").lower() != "donwear_shop_bot":
        print("Bu token @donwear_shop_bot botiga tegishli emas. Hech qanday xabar yuborilmadi.")
        return 1
    check = subprocess.run([sys.executable, str(root / "main.py"), "--check"], env=env, cwd=root)
    if check.returncode:
        return check.returncode
    print("Tekshiruv o‘tdi. Bu oynani ochiq qoldiring.", flush=True)
    print("Mahalliy katalog: http://127.0.0.1:8765/ (faqat shu kompyuterda).", flush=True)
    return subprocess.call([sys.executable, str(root / "main.py")], env=env, cwd=root)


if __name__ == "__main__":
    try:
        raise SystemExit(run())
    except (KeyboardInterrupt, EOFError):
        raise SystemExit(1) from None
