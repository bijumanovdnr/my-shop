import telebot
from telebot.types import ReplyKeyboardMarkup, KeyboardButton, WebAppInfo
import json

# Bot API Tokeni
TOKEN = "8958622064:AAENDUfYVTuZSQ8PwdFM59jBprHMQe5TOiQ"
bot = telebot.TeleBot(TOKEN)

# Sening shaxsiy Telegram ID raqaming
ADMIN_ID = 7269500185

# GitHub Pages'ga ulangan veb-do'kon havolasi
WEB_APP_URL = "https://bijumanovdnr.github.io/my-shop/" 

@bot.message_handler(commands=['start'])
def start(message):
    markup = ReplyKeyboardMarkup(resize_keyboard=True)
    web_app = WebAppInfo(url=WEB_APP_URL)
    markup.add(KeyboardButton("🛍 DON WEAR Do'konni ochish", web_app=web_app))
    
    bot.send_message(
        message.chat.id,
        f"Assalomu alaykum, {message.from_user.first_name}! 👋\n\n"
        "DON WEAR rasmiy do'koniga xush kelibsiz. Katalog va aqlli razmer tanlash uchun pastdagi tugmani bosing:",
        reply_markup=markup
    )

# Saytdan (WebApp) tushgan buyurtmani ushlab olish
@bot.message_handler(content_types=['web_app_data'])
def web_app_data(message):
    try:
        data = json.loads(message.web_app_data.data)
        items = data.get('items', [])
        total = data.get('total', 0)

        # Buyurtma ro'yxatini matnga aylantirish
        items_text = ""
        for item in items:
            items_text += f"▫️ {item['title']} (x{item['quantity']}) — {item['price']:,} so'm\n"

        # 1. Xaridorga tasdiq xabari
        bot.send_message(
            message.chat.id,
            f"✅ Buyurtmangiz qabul qilindi!\n\n"
            f"📦 Tovarlar:\n{items_text}\n"
            f"💰 Jami summa: {total:,} so'm\n\n"
            "Tez orada menejerimiz siz bilan bog'lanadi!"
        )

        # 2. Senga (Adminga) keladigan zakaz xabari
        user_info = f"@{message.from_user.username}" if message.from_user.username else message.from_user.first_name
        bot.send_message(
            ADMIN_ID,
            f"🔥 YANGI BUYURTMA!\n\n"
            f"👤 Mijoz: {user_info} (ID: {message.from_user.id})\n"
            f"📦 Buyurtma:\n{items_text}\n"
            f"💵 Jami: {total:,} so'm"
        )

    except Exception as e:
        bot.send_message(ADMIN_ID, f"⚠️ Xatolik yuz berdi: {e}")

print("Bot ishga tushdi...")
bot.infinity_polling()
