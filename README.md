# DonWear v3 · Telegram bot + katalog sayti

## Telegram menyusi va boshqaruv

Menyu endi doimiy yozish klaviaturasi emas: /start yoki /menu orqali xabar ichidagi tugmalarda ochiladi. Eski klaviatura navbatdagi menyu ochilishida olib tashlanadi. Mijoz «Bog‘lanish» tugmasini bosib savolini odatdagidek yozishi mumkin.

Egasi /panel orqali mahsulotlar, buyurtmalar, AI va import, moliya, kanal va yordam bo‘limlarini ochadi. Mahsulot qo‘shish bosqichma-bosqich, saqlashdan oldin tasdiqlanadi. Mavjud mahsulotni yoki buyurtmani tanlab tahrirlash mumkin. Texnik buyruqlar ishlashda davom etadi, ammo asosiy menyuda ko‘rsatilmaydi. Kargo/ombor faqat egasi haqiqatan tasdiqlaganidan keyin belgilanadi.

## Avval xavfsiz ko‘rib chiqish

ZIP’ni yangi papkaga oching va `PREVIEW-WINDOWS.cmd`ni bosing. Brauzerda alohida namuna katalogi ochiladi. Telefon ko‘rinishi, toifalar, qidiruv, sevimlilar va savatni ko‘rish mumkin. Bu rejim token so‘ramaydi, haqiqiy buyurtma yubormaydi va v2 bazasiga tegmaydi. `python preview.py` ham xuddi shu rejim.

## Eski versiya bilan farqi

- Eski ZIP’dagi HTML, CSS va JavaScript’da katalog, sevimlilar, savat va o‘lcham kalkulyatori bor edi. Mahsulotlar kodga yozilgan. Botdagi `/add` ularni saqlamagan yoki saytga uzatmagan; eski bot sayt savatini qabul qiladigan buyruqqa ega emas edi. Brauzer tasdiqlashga ulanamasa ham, xabar buyurtma qabul qilingandek ko‘rinardi.
- v3 katalogi bot SQLite bazasidan bir xil mahsulotlarni oladi. Toifalar, qidiruv, variantlar, sevimlilar va savat telefon/kompyuterga mos. Sevimlilar va savat shu brauzerda qoladi. O‘lcham bo‘limi ishonchsiz bo‘y/vazn hisoblagichi o‘rniga o‘lchash bo‘yicha yo‘l ko‘rsatadi.
- «Telegram’da davom etish» savatni botga ochadi. Mijoz botda variantlar va narxlarni yana ko‘rib tasdiqlaydi. Saytning o‘zi buyurtma yoki to‘lov qabul qildim demaydi. Har xil variantlar alohida buyurtma raqami oladi; miqdor saqlanadi. Bir savatda 4 ta variantgacha, har biridan 5 donagacha.
- Oddiy web-katalog uchun admin paroli yoki bot tokeni kerak emas va ular brauzerga berilmaydi. Mahsulot rasmiga Telegram faylidan server orqali xavfsiz so‘rov qilinadi. Rasm vaqtincha chiqmasa, umumiy DonWear rasmi ko‘rinadi.
- Eski sayt va kanalga hech narsa joylanmagan. Eski ZIP ichida qolgan tokenni ishlatmang. v2 uchun almashtirgan amaldagi tokenni faqat maxfiy sozlama oynasida saqlang; uni qayta almashtirish shart emas, agar yangi token oshkor qilinmagan bo‘lsa.

## v2 dan v3 ga o‘tish

1. Avval namuna rejimini tekshiring. O‘tishga tayyor bo‘lganda Windows botini Ctrl+C bilan yoping. Bir token bilan ikki botni bir vaqtda ishga tushirmang.
2. `%LOCALAPPDATA%/DonWear/donwear.sqlite3` faylidan mahalliy zaxira oling. Zaxirani GitHub yoki chatga yuklamang; unda buyurtmalar bor. v3 Windows ishga tushirgichi shu bazadan foydalanadi va eski mahsulot/buyurtma raqamlarini saqlab qoladi. Ishlayotgan bazani ko‘chirmang. v2 tasodifan to‘xtasa, mavjud faylni almashtirmasdan yoqish mumkin; lekin v3’da olingan buyurtmalarni saqlash uchun v3 bazasining eng so‘nggi nusxasini asrang.
3. v3 papkasidan `START-WINDOWS.cmd`ni bosing va odatdagi ma’lumotlarni kiriting. Bot ishga tushgach, shu kompyuterda `http://127.0.0.1:8765/` haqiqiy katalogni ko‘rsatadi. Birorta faol mahsulot bo‘lmasa katalog bo‘sh bo‘lishi normal. Telefon yoki boshqa mijoz bu manzilni ocholmaydi.
4. Telegram’da avval `/autopost off` holatini tekshiring. Faol mahsulot qo‘shing yoki sinov mahsulotini qo‘shib, katalogda ko‘ring. Sayt savatini Telegram’da tasdiqlang, admin xabarini va `/orders`ni tekshiring. Sinovdan keyin buyurtmani bekor qilib, mahsulotni yashiring.

## Mijozlar uchun ommaviy sayt va Telegram Mini App

DonWear sayti jonli katalog bilan ishlashi uchun ushbu paketdagi Python veb-xizmat va bot birga ishlashi kerak. GitHub Pages faqat statik fayllarni beradi, ushbu jonli katalogni o‘zicha yuritmaydi. HTTPS manzili bo‘lgan doimiy Python web service va doimiy disk ishlating. Faqat bitta nusxa. Render’da doimiy PostgreSQL va WEB_PUBLIC_URL mavjud bo‘lsa, bot xavfsiz Telegram webhook orqali ishlaydi; mahalliy rejimda polling saqlanadi. To‘lov tizimiga ulanmaydi.

- Ishga tushirish: `python main.py`; tashqi serverda `PORT`ni hosting beradi. Sog‘lomlik tekshiruvi: `/healthz`.
- `DB_PATH`ni doimiy diskka, masalan `/var/data/donwear.sqlite3`ga qo‘ying. Windows nusxasi to‘xtagach, zaxirani maxfiy tarzda serverga o‘tkazing. Masalan, Render’da veb-xizmatga doimiy disk ulash uchun pullik hisob talab qilinishi mumkin; tarifni tanlashdan oldin narxni tekshiring.
- `BOT_TOKEN`, `ADMIN_ID`, `CHANNEL_ID`ni xizmat sozlamasida kiriting. `WEB_PUBLIC_URL`ga aynan veb-xizmatning HTTPS asosiy manzilini qo‘ying, masalan `https://your-donwear-service.example`. `/shop` shu manzilni Telegram tugmasi sifatida ochadi. Eski ko‘k «Do‘kon» tugmasi eski GitHub saytini ochayotgan bo‘lsa, faqat yangi HTTPS sayt sinovdan o‘tgach BotFather’dagi Menu Button URL’ini yangilang.
- Avval avtomatik post o‘chiq holatda bitta sinov buyurtmasi yuboring. Jarayonni qayta boshlaganda buyurtma saqlanganini va surat/mahsulot ochilganini tekshiring. Tekshiruvdan keyin kanalga mijozlarni yo‘naltiring.
- O‘ziga yoki boshqa qurilmaga sinov havolasi tarqatishdan oldin sayt narx va variantlarini ko‘rib tekshiring. Buyurtma vebda emas, Telegram chatida tasdiqlanadi. Bot Pinduoduo’da xarid qilmaydi, to‘lov olmaydi va manzil so‘ramaydi.

## Bir martalik ulash

1. Telegram’da faqat rasmiy @BotFather orqali aynan DonWear botining **eski tokenini bekor qiling** va yangilang. Yangi tokenni GitHub, ZIP, chat yoki kodga yozmang. Eski boshqa bot jarayoni ishlayotgan bo‘lsa, avval uni to‘xtating. Telegram polling va webhookni birga ishlatmaydi; eski webhook bo‘lsa, yangi xizmatga o‘tishdan oldin uni xavfsiz sozlama orqali o‘chiring.
2. Kanalda **Administrators → Add Admin** orqali DonWear botini qo‘shing. Faqat **Post Messages** huquqini bering; o‘chirish, tahrirlash yoki admin qo‘shish huquqi shart emas. Shaxsiy akkauntingizni botga bermang. Birinchi sinov uchun xususiy test kanalini ishlating.
3. **Windows’da hozir sinash:** ZIP faylni oching, `START-WINDOWS.cmd`ni ishga tushiring. Terminal yangi tokenni yashirib kiritadi, bot aynan @donwear_shop_bot ekanini tekshiradi va kanal huquqi yetarli bo‘lsa botni yoqadi. Token diskka yozilmaydi, shuning uchun har yangi ishga tushirishda yana kiritiladi. Buyurtmalar `%LOCALAPPDATA%\DonWear` papkasida qoladi.

   **Doimiy server yoki qo‘lda sozlash:** Python 3.11+ bo‘lgan doimiy ishlaydigan kompyuterda yoki bitta doimiy worker’da maxfiy muhit o‘zgaruvchilarini sozlang:

   | Nomi | Qiymati |
   | --- | --- |
   | `BOT_TOKEN` | BotFather bergan yangi maxfiy token |
   | `ADMIN_ID` | DonWear egasining raqamli Telegram foydalanuvchi ID raqami, @username emas |
   | `CHANNEL_ID` | Kanalning @username’i yoki xususiy kanalning raqamli `-100…` ID si |
   | `DB_PATH` | Saqlanadigan diskdagi SQLite fayli, masalan `/var/data/donwear.sqlite3`. Mahalliy kompyuterda ixtiyoriy: standart `data/donwear.sqlite3` |

   Tekshiruv: `python main.py --check` kanalni va post huquqini xabar yubormasdan tekshiradi. Start: `python main.py`. Kutubxona o‘rnatish shart emas. Bir vaqtda faqat bitta nusxani ishlating. Mahalliy kompyuter o‘chsa, bot ham to‘xtaydi. Render’da doimiy disk bilan background worker mos; diskni ulash va hosting tarifini tasdiqlash alohida. Vaqtinchalik diskka jonli buyurtmalarni qo‘ymang.

4. Botga shaxsiy chatda `/start` yozing, keyin `/panel`. `/autopost on` kanal huquqini tekshiradi va faqat keyin qo‘shilgan mahsulotlarni avtomatik chiqaradi. `/autopost off` darhol yangi postlarni to‘xtatadi va kutayotgan navbatni bekor qiladi. Testdan haqiqiy kanalga o‘tishda avval `/autopost off`, so‘ng `CHANNEL_ID`ni yangilang va qayta `/autopost on` yozing.

## Birinchi mahsulot

Botga rasm yuboring va izohiga quyidagi besh qatorni yozing (rasmsiz ham bo‘ladi). Misoldagi narxni haqiqiy narx bilan almashtiring:

```text
/add
Qora klassik ko‘ylak
250000
M,L,XL
Qora,Oq
ustki
```

- Mijoz kanal postidagi tugmani bosib, botni ochadi, o‘lcham va rangni tanlaydi va yuborishdan oldin ma’lumotlarni ko‘radi. Bot buyurtmani saqlaydi va egasiga xabar berishga urinadi. `/orders` va `/myorders` oxirgi 15 ta yozuvni ko‘rsatadi.
- Egasi `/status 12 qabul`, `/status 12 yolda`, `/status 12 tayyor` orqali mijozga holat xabarini yuboradi; `bekor` ochiq buyurtmani bekor qiladi. Mijoz botni bloklagan bo‘lsa, holat bazada qoladi.
- `/hide 12` katalogdan yashiradi va yangi buyurtmani yopadi; eski kanal postini o‘chirmaydi.
- Telegram javobi noaniq bo‘lsa, post takrorlanmasligi uchun avtomatik qayta yuborilmaydi. `/posts` orqali ko‘ring: `check` holatida kanalni tekshiring, topilmasa `/retry 12`, topilsa `/markposted 12`.
- Bot faqat kiritilgan narx va variantlardan foydalanadi. To‘lov olmaydi, Pinduoduo’dan tovar sotib olmaydi, shaxsiy chatlarni o‘qimaydi. Ma’lumotlar bazasini hammaga ochiq joyga qo‘ymang va zaxira nusxasini saqlang.

Toifa qatori ixtiyoriy: ustki, pastki, oyoq, look yoki boshqa. Toifa yo‘q mahsulotlar «Boshqa»da chiqadi.

## Tekshirish

`python -m unittest -v` tarmoqqa yoki Telegram akkauntiga ulanmasdan buyurtmaning to‘liq oqimini sinaydi. Ishga tushgach, test kanalda bitta post chiqarib, boshqa Telegram akkauntidan bitta sinov buyurtmasi berib tekshiring. Haqiqiy kanalga o‘tishdan oldin `/autopost off` yozing; test ma’lumotlarini jonli bazaga ko‘chirmaslik uchun yangi `DB_PATH` ishlating.

Brauzer avtomatik sinovi ixtiyoriy: Playwright va Chromium mavjud muhitda `node browser_check.cjs`ni ishga tushiring. Kerak bo‘lsa Chromium faylini `CHROMIUM_BIN` bilan ko‘rsating. Bu sinov ham haqiqiy Telegram botiga murojaat qilmaydi.

AI va import: 24 soat ichida ko‘pi bilan 8 Gemini so‘rovi, har birida 3 tagacha mustaqil mahsulot bahosi (1 tagacha rasm; qolganlari matn asosida). Qidiruv 24 soatda 4 martagacha, kamida 30 daqiqa oralig‘ida, har safar 4 tagacha kalit so‘z va 12 tagacha mahsulot tafsiloti. Natijalar 7 kun yig‘iladi va sahifalanadi. “Yangi qidiruv” fon navbatiga qo‘yadi. Limitlar qoralamalar uchungina; egasi tasdiqlamaguncha e’lon yoki buyurtma yaratilmaydi. Bu ichki limitlar Gemini loyihasining haqiqiy bepul kvotasi yoki billing holatini kafolatlamaydi.

## Yarim avtomatik buyurtma bajarish

Admin → Buyurtmalar → Buyurtmani ochish. Har yangi buyurtmada xabardan bevosita kartani ochish mumkin. CJ mahsuloti uchun saqlangan PID, VID, SKU (mavjud bo‘lsa), aniq variant, son va CJ sahifasi ko‘rsatiladi; komplektda 3 ta komponent alohida. Havola CJ ID asosida tuziladi, sahifa ochilmasa CJ bosh sahifasida SKU/ID bo‘yicha izlang. Joriy mavjudlik, mahsulot va variant, jami narx, Xitoy omborining to‘liq manzili hamda mijoz to‘lovini CJ saytida xariddan oldin qo‘lda tekshiring. Admin qabul qilgach, CJ’da o‘zi xarid qilib, botda CJ buyurtma raqami va trackingni saqlaydi. Ular mijozga avtomatik yuborilmaydi; buyurtma holati alohida yangilanadi. Mijozdan to‘lov botda olinmaydi, CJ xaridi yoki to‘lovi API orqali amalga oshirilmaydi. Buyurtma kartasida mijoz yuborgan yetkazish ma’lumoti va haqiqiy jami xarajat kiritilganda sotuv-xarajat farqi ko‘rsatiladi. Bu to‘lov tasdiqlangan yoki haqiqiy sof foyda degani emas. Server faol bo‘lganda, ikki soatdan beri yangi holatda qolgan buyurtmalar bo‘yicha ko‘pi bilan 24 soatda bir marta xususiy eslatma yuboriladi. AI/CJ so‘rov limitlari o‘zgarmaydi.

## CJ nazorati

Admin → AI va import → CJ nazorati. Import yoqilgan va server faol bo‘lganda, mavjud 6 soatlik qidiruvda eng uzoq tekshirilmagan faol CJ mahsulotlaridan 4 tagachasi PID bo‘yicha tekshiriladi. Har PIDning barcha e’lon qilingan variantlari bitta CJ product/query so‘rovida tekshiriladi. Tekshiruv va yangi mahsulot tafsilotlari birgalikda har qidiruvda 12 so‘rovdan oshmaydi, 24 soatda 4 ta qidiruv chegarasi saqlanadi. Gemini so‘rovi sarflanmaydi. Narx, vazn, variant, CJ sotuv holati va mavjud bo‘lsa CN inventari o‘zgarganda faqat admin xabar oladi. Vaqtinchalik API xatosi mahsulot o‘chirilgani deb hisoblanmaydi; tekshiruv holati admin menyusida ko‘rinadi. Oldingi xabarga o‘xshash holat takroriy xabar yaratmaydi; sotuv narxi o‘zgarmaydi. CJ aniq mavjud emasligini yoki variant o‘zgarganini bildirsa mahsulot va bog‘langan to‘plam vaqtincha katalogdan yopiladi; admin tekshirgach qayta ochadi. Kanalning eski posti o‘chirilmaydi, buyurtma havolasi yopiq holatni ko‘rsatadi. Mijoz buyurtmasidan oldin CJ saytida yakuniy mavjudlik va narxni tekshiring. Barcha mahsulotlar bir vaqtning o‘zida tekshirilmaydi; katta katalogda navbat ko‘proq vaqt oladi. Ichki limitlar provayder billingini kafolatlamaydi.

## Ishga tushirish: webhook va xavfsiz savdo

- Render bepul Web Service ishlatiladi. Mijoz Telegram orqali yozganda Telegram HTTPS POST yuboradi va uyqudagi Render uyg‘onadi. Birinchi javob taxminan bir daqiqa yoki ko‘proq kutishi mumkin. 24/7 uzluksiz ish kafolatlanmaydi; CJ/AI fon ishlari faqat u faol bo‘lganda yuradi. GitHub Actions (main branch) belgilangan ishlar uchun Toshkent vaqti 05:57, 11:57, 16:57, 17:57, 19:57 va 23:57 da mavjud /healthz manziliga cheklangan uyg‘otish so‘rovi yuboradi. Bu doimiy keep-alive emas; pulli cron yoki yangi resurs ishlatilmaydi. GitHub schedule kechikishi yoki 60 kun faoliyat bo‘lmasa o‘chishi mumkin. CJ/AI chegaralari saqlanadi; natija faqat adminga yuboriladi, Telegram xatosida navbat saqlanadi.
- WEB_PUBLIC_URL + PORT + DONWEAR_DATABASE_URL mavjud bo‘lsa webhook avtomatik ro‘yxatga olinadi. Telegram max_connections=1, secret header majburiy, yangilanishlar PostgreSQL inbox orqali saqlanadi; qo‘llab-quvvatlanmaydigan avvalgi webhook o‘zgartirilmaydi. Xom xabar muvaffaqiyatli ishlovdan keyin o‘chadi; takroriy update ID 7 kun saqlanadi. Mahalliy ishlatishda hosted botni bir vaqtda polling bilan ishlatmang.
- Gemini 8 so‘rov/24 soat, bitta so‘rovda 3 tagacha mahsulot. CJ 4 avtomatik qidiruv/24 soat, 12 detail slot, shuningdek **jami 64 CJ API so‘rovi/24 soat** (avtomatik, admin va token olish umumiy) PostgreSQL'da rezerv qilinadi; limit tugasa yangi tashqi so‘rov yo‘q. Fon ishlari 36 so‘rov bilan cheklangan, kamida 28 tasi admin hisob-kitoblari uchun saqlanadi. Bu ichki chegaralar, provayder billingini avtomatik boshqarmaydi.
- Admin → AI va import → Kargo tarifi: haqiqiy USD/kg ni belgilang; ustama alohida tugmada. CJ Xitoy ichki yetkazish narxi aniq VID (1 dona) uchun CN→CN freightCalculate orqali tanlash vaqtida avtomatik olinadi. 30 daqiqalik, narx/vazn/ombor/variantga bog‘langan joriy kesh. Admin tanlagan AI tavsiyasi umumiy 64 so‘rov chegarasida ishlaydi; avtomatik qidiruv uchun 36 chegara o‘zgarmaydi. Ko‘p variant yoki limit yetishmasligi: alohida saqlangan navbat server faol bo‘lganda 6 ta SKUgacha bosqichma-bosqich narxlaydi, 7 kunlik tarixiy CJ hisobi faqat taxminiy katalog hisobi uchun ishlatiladi. Admin tayyor natija xabarini oladi; o‘zi tasdiqlamaguncha e’lon yo‘q. Kutmasdan taxminiy narxni alohida tasdiqlash mumkin (noma’lum SKU uchun kamida $5 ichki jo‘natma taxmini, real tarif emas). Barcha aniq rang/razmer juftlari bitta e’londa saqlanadi, xarid va to‘lovdan oldin aniq narx/zaxira majburiy tekshiriladi. Faqat mamlakat bo‘yicha jo‘natma taxmini; haqiqiy checkout manzil/narxni tasdiqlash zarur. Ombor sozlamasi → Manzil kiritish → DTD bergan Xitoy manzili, qabul qiluvchi, telefon, mijoz kodi; CJ va kargo qabulini tekshirgach tasdiqlang. Taxminiy tarif ishlatmang.
- Mijoz tasdiqlangan buyurtma xabarida Telefon va manzil tugmasini bosadi. Telefon va to‘liq manzil ketma-ket kiritiladi. Savatdagi ochiq buyurtmalarga birdek saqlanadi; boshqa mijozga ko‘rinmaydi.
- Admin → Buyurtmalar → buyurtmani ochish → to‘lov holatini faqat pulni haqiqatda olganda/qaytarganda belgilang. Bot to‘lov olmaydi, o‘tkazmaydi, qaytarmaydi. CJ buyurtma raqamini kiritishdan oldin to‘lov tasdiqlangan va yetkazish ma’lumoti olingan bo‘lishi kerak. Xitoy ombori ham qo‘lda tekshiriladi.
- CI sinovlari soxta Telegram/CJ orqali katalog, kanal posti, buyurtma, manzil, to‘lov, bekor qilish va webhookni sinaydi; haqiqiy post, to‘lov va CJ xaridi faqat egasi nazorati bilan.

### Ehtiyotkor tannarx va bepul sinov saralashi

AI tarif/limitini oshirmasdan mavjud CJ tafsilotlaridagi material va tavsifni ham hisobga oladi; ko‘proq dalil va arzonroq zaxirali tannarx ustuvor. Tavsiyalar ichida dastlabki 3 ta sinov nomzodi 🧪 belgilanadi. Bu fizik sifatni yoki savdoni kafolatlamaydi, buyurtma avtomatik qilinmaydi.

Yangi CJ e’lonlari: CJ bergan maksimal qadoqlangan vazn × haqiqiy kargo tarifi, mahsulot va aniq ichki jo‘natma narxi + **bitta 12% xarajat zaxirasi**, keyin admin belgilagan ustama (boshlanishida 20%). Sotuv narxi 1000 so‘mgacha yuqoriga yaxlitlanadi. Maxsus brend/seriya tarifi, haqiqiy konvertatsiya va mahalliy xarajatlarni xariddan oldin tekshirish shart. Qo‘lda import uchun CNY 35 0 500 (0 faqat yetkazish bepul bo‘lsa); 2% karta konvertatsiya taxmini qo‘shiladi. FEE=0–20 va CARGO=13 kabi ixtiyoriy qiymatlar orqali komissiya va maxsus tarifni almashtiring. Avvalgi e’lonlar avtomatik o‘zgarmaydi.

Buyurtmalar → buyurtma → Xarid oldi jami xarajat: haqiqiy checkout, yuqori taxminiy yuk vazni, barcha to‘lov/bojxona/yetkazish xarajatlarini **barcha dona uchun** so‘mda kiriting. 30 daqiqa amal qiladi; jami xarajat sotuv summasidan kam bo‘lmasa qabul va to‘langan deb belgilash bloklanadi. Foydani admin nazorat qiladi. Xarid faqat mijoz to‘lovi va yetkazish ma’lumoti tasdiqidan keyin qo‘lda qilinadi.

## DON COIN, qisman to‘lov, otzivlar va SMM (2026-12)

- Mini App shaxsiy kabinetida Buyurtma, Jarayonda va DON COIN kataklari
  bosiladi. Buyurtmalar oxirgi 50 ta yozuvdan filtrlanadi; bonus oynasi
  haqiqiy ledger balansini ko‘rsatadi va botdagi buyurtmaga bonus qo‘llashga
  o‘tish imkonini beradi.
- Mijoz menyusida **Bonuslarim** va ulanish tekshirilgach **Mijozlar fikri** chiqadi.
  Bonuslar haqiqatan topshirilgan, to‘liq to‘langan, tannarxi kiritilgan savdodan
  hisoblanadi (jami ko‘pi bilan haqiqiy foydaning 10%). Xarid uchun 1% gacha,
  matnli fikr uchun 2 000 gacha, rasm/video bilan 5 000 gacha, do‘stning ilk
  yakunlangan xaridi uchun 3 000 gacha. 1 coin = 1 so‘m chegirma; naqdga
  almashtirilmaydi. Fikrning bahosi/ommaviy roziligi bonus miqdoriga ta’sir
  qilmaydi. Qaytarilgan buyurtma va xarajat tuzatishida balans qayta hisoblanadi.
- **Otzivlar**: @donwear_otziv kanalida botga Post Messages huquqi berilgan.
  Ulanish faqat kanal va huquq tekshiruvdan o‘tganda avtomatik saqlanadi.
  Admin Boshqaruv → Otzivlar → Kanalni ulash orqali qayta tekshirishi mumkin.
  Faqat haqiqiy buyurtma egasi 1–5 baho va matn/rasm/video yuboradi. Ommaviy
  ruxsat bo‘lsa ham postni moderator shaxsiy ma’lumot yo‘qligini tekshirib
  tasdiqlaydi. Bonus ijobiylikka bog‘liq emas. Noaniq yuborishda takrorlanmaydi.
- **Qisman to‘lov**: dastlab o‘chiq. Savdo uchun qonuniy hisob, fiskal va qaytarish
  jarayoni, yetarli refund zaxirasi tayyor bo‘lmaguncha yoqmang. Moliya →
  Qisman to‘lov sozlamasi. Har bir buyurtmada xavfsiz jami xarajatni (hamma
  dona, kargo, kurs, komissiya va zaxira bilan) tekshiring. Avans ≥70% va
  ≥xarajat, ≤85%; qolgani topshirishda. Mijoz so‘ragan coin chegirmasi xavfsiz
  marja va balans bilan cheklanadi; reja tasdiqlanganda rezerv qilinadi.
  Hech qanday pul avtomatik olinmaydi/qaytarilmaydi; admin haqiqiy operatsiyani
  belgilaydi. Yetkazildi holati rejadagi to‘lov to‘liq bo‘lgach ochiladi.
- **SMM**: admin Boshqaruv → SMM → 7 kunlik mavzu, tahrirlash, Telegramga
  tasdiqlab joylash. Instagram uchun matnni qo‘lda ishlatish mumkin. Bu mahalliy
  shablonlar, qo‘shimcha Gemini/CJ so‘rovlari yoki pulli scheduler YO‘Q.
- Integratsiya PostgreSQL va SQLite uchun idempotent qo‘shimcha jadvallar
  yaratadi; avvalgi buyurtma va kataloglar saqlanadi. Haqiqiy to‘lov, CJ xaridi,
  kargo tracking, ijtimoiy tarmoq postlari va qaytarish qo‘lda tasdiqlanadi.

### Import qoralamalari va postlar
Telegramdagi qo‘lda import bosqichlari 7 kungacha bazada saqlanadi; server qayta ishga tushganda davom ettirish mumkin. Hisoblangan e’lonlarda har bir rang uchun mos rasm talab qilinadi. LOOK mahsuloti yo‘q yoki vaqtincha yopiq bo‘lsa, bo‘sh post vaqtida navbatdagi tasdiqlangan mahsulot chiqishi mumkin. Free Render uyg‘onishi va tashqi API bepul kvotalari kafolatlanmaydi.

### Buyurtma va to‘lov barqarorligi
Telegram ichidagi buyurtma tasdiqlash summasi 30 daqiqaga saqlanadi; narx yoki tanlov o‘zgarsa qayta tanlash talab qilinadi. Buyurtmadagi platforma manbasi va xarajat tekshiruvi talabi katalogdan mustaqil saqlanadi. Tekshirilmagan chek borida bekor qilish va chetdan to‘lov belgilash bloklanadi. Uzilib qolgan kanal posti 5 daqiqadan keyin tekshiruv holatiga o‘tadi; avtomatik takrorlanmaydi. Qoralama webhook navigatsiya vaqti tugaganida ham 7 kunlik saqlovdan tiklanadi.
`python -m unittest discover -q` testlari mahalliy SQLite va soxta Telegram/CJ bilan to‘liq 42 variant → kanal → buyurtma → avans → tracking → qoldiq → yetkazildi zanjirini hamda imzolangan admin HTTP, to‘rtta qo‘lda ta'minotchi va xaridor savatini tekshiradi. Haqiqiy bank operatsiyasi yoki yetkazib berish sinovda bajarilmaydi. PostgreSQL qayta ochish sinovi uchun alohida mahalliy `pgserver` kerak.
