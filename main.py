import telebot
from telebot import types
import json
import os

# Bot tokening (o'zingning tokeningni shu yerga yozasan)
TOKEN = "8958622064:AAENDUfVTuZSQ8PwdFM59jBprHMqe5T0iQ"
bot = telebot.TeleBot(TOKEN)

# Admin ID raqaming (o'zingning Telegram ID raqaming)
ADMIN_ID = 7269500185

@bot.message_handler(commands=['start'])
def send_welcome(message):
    markup = types.ReplyKeyboardMarkup(resize_keyboard=True)
    web_app = types.WebAppInfo("https://bijumanovdnr.github.io/my-shop/") # GitHub ssilkasi
    markup.add(types.KeyboardButton("🛍 DON WEAR Do'konini ochish", web_app=web_app))
    
    bot.send_message(
        message.chat.id, 
        "Assalomu alaykum, jigar! 👑\n\n**DON WEAR** rasmiy botiga xush kelibsiz. Pastdagi tugmani bosib Old Money va Rich Casual uslubidagi kiyimlarni tanlang:",
        reply_markup=markup,
        parse_mode="Markdown"
    )

# Admin uchun /add buyrug'i (Yangi tovar qo'shish uchun)
@bot.message_handler(commands=['add'])
def add_product_start(message):
    if message.from_user.id != ADMIN_ID:
        bot.send_message(message.chat.id, "Kechirasiz, bu buyruq faqat admin uchun! ❌")
        return
    
    bot.send_message(message.chat.id, "Yangi tovar nomini kiriting:")
    bot.register_next_step_handler(message, process_title)

def process_title(message):
    title = message.text
    bot.send_message(message.chat.id, "Endi tovar narxini kiriting (faqat raqamda, masalan: 250000):")
    bot.register_next_step_handler(message, process_price, title)

def process_price(message, title):
    try:
        price = int(message.text)
        bot.send_message(message.chat.id, "Kategoriya tanlang: (ustki, pastki, oyoq, look)")
        bot.register_next_step_handler(message, process_category, title, price)
    except ValueError:
        bot.send_message(message.chat.id, "Iltimos, narxni faqat raqam bilan yozing! Qaytadan /add buyrug'ini bosing.")

def process_category(message, title, price):
    category = message.text.lower()
    bot.send_message(message.chat.id, "Endi tovarning rasm havolasini (URL) yuboring (Unsplash yoki rasm ssilkasi):")
    bot.register_next_step_handler(message, process_image, title, price, category)

def process_image(message, title, price, category):
    image_url = message.text
    
    # Yangi mahsulot obyektini yasaymiz
    new_product = {
        "id": int(os.urandom(2).hex(), 16),
        "title": title,
        "price": price,
        "category": category,
        "image": image_url
    }
    
    bot.send_message(message.chat.id, f"✅ Tovar muvaffaqiyatli qo'shildi!\n\n<b>{title}</b>\nNarxi: {price} so'm", parse_mode="HTML")

if __name__ == '__main__':
    print("Bot ishga tushdi...")
    bot.infinity_polling()
    