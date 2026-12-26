# Xozmag SMS — telefon ilovasi

Har oyning **3-sanasida soat 10:00 dan** qarzi bor har bir qarzdorga «qarzingizni to'lang» mazmunida
bitta SMS jo'natadi. SMS telefonning o'z SIM kartasidan ketadi. Kimga va nima yozilishini sayt aytadi
(`qarz/sms.py`), telefon faqat internet bo'lsa bo'ldi — do'konda turishi shart emas.

- Telefon 3-sanada o'chiq bo'lsa, 4–5-sanada (10:00–20:00) davom etadi. 5-sanadan keyin o'sha oy uchun jo'natmaydi.
- Android bitta ilovaga 30 daqiqada 30 ta SMS ga ruxsat beradi, shuning uchun 16 daqiqada 12 tadan ketadi.
- Summa jo'natish paytida hisoblanadi: shu orada to'lagan odamga SMS bormaydi.
- Ilovada login-parol yo'q. Ilova ochilgan telefon saytdagi «SMS xabarnoma» bo'limida nomi, versiyasi va 16 belgili
  belgisi bilan chiqadi; SMS qaysi telefondan ketishi o'sha yerda tanlanadi. Ilova kuniga bir marta saytga ko'rinib turadi.

**Kam qolgan tovarlar (1.3.0 dan):** tovar qoldig'i o'z chizig'iga yetsa, do'kon egasining raqamiga SMS boradi
(`qarz/sms_qoldiq.py`). Ilova kunduzi (07:00–22:00) har 15 daqiqada saytdan so'raydi; raqam saytdagi «SMS xabarnoma»
bo'limida yoziladi. Egasining o'zi shu telefon bo'lsa ham bo'ladi. Android telefon uxlab yotganda budilnikni biroz
kechiktirishi mumkin.

**SIM karta (1.4.0 dan):** telefonda ikkita SIM bo'lsa, SMS qaysi biridan ketishi saytdagi «SMS xabarnoma» bo'limida
tanlanadi. Sayt SIM ning o'rnini va operatorini biladi, raqamini emas. Tanlangan SIM telefondan olinsa SMS to'xtab turadi
(boshqasidan ketmaydi) va sababi saytda yoziladi. Saytda tanlanmagan bo'lsa ilovadagi sozlama ishlaydi.

## O'rnatish

1. APK ni telefonga o'tkazing (USB: `adb install -r Xozmag-SMS.apk`, yoki o'zingizga Telegram orqali yuborib oching).
2. Ilovani oching, saytda «SMS xabarnoma» → o'sha telefon qatorida «Shundan yuborish» (belgisi mosligini qarang).
   SMS ni butunlay to'xtatish: `py -3 sms_ilova/telefon_tanla.py --ochir`.
3. Ruxsatlarni bering, qizil ogohlantirishlar qolmasin. «Ruxsat» tugmasi ishlamasa:
   Sozlamalar → Ilovalar → Xozmag SMS → ⋮ → «Allow restricted settings».
   TECNO/Infinix/Xiaomi da qo'shimcha: ilova uchun «Autostart» ni yoqing.
4. «Sinov SMS» bilan o'z raqamingizga jo'natib ko'ring.

## Yig'ish va sinash

    qur.bat assembleRelease        APK: D:\android\build\xozmag_sms\outputs\apk\release\

Imzo kaliti ombordan tashqarida: `D:\android\kalitlar\xozmag_sms.*`. **Yo'qolsa ilovani yangilab bo'lmaydi** —
zaxirasini saqlang. Versiya: `versiya.txt` (saytnikidan alohida).

    py -3 sms_ilova/sinov_server.py                                   (alohida oynada)
    set XOZMAG_SINOV=http://127.0.0.1:8123 && qur.bat testReleaseUnitTest

Jo'natish vaqti ikki joyda yozilgan, birga o'zgartiring: `qarz/sms.py`, `qarz/sms_qoldiq.py` va `Vaqt.kt`.
