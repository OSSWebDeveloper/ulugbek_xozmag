# BizaroPOS SMS — telefon ilovasi

Bitta manbadan ikki do'kon ilovasi yig'iladi (`app/build.gradle.kts`, productFlavors). Imzo kaliti va belgisi bitta:

| Do'kon | Nomi | Paketi | Sayti |
|---|---|---|---|
| `xozmag` | BizaroPOS Xozmag | `uz.xozmag.sms` | xozmag.pythonanywhere.com |
| `aeq` | BizaroPOS AEQ | `uz.aeq.sms` | mrclaydsmasterpiece.pythonanywhere.com |

**Paket nomi o'zgarmasin:** o'zgarsa Android uni boshqa ilova deb biladi va telefondagisi yangilanmaydi.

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

**O'zini yangilash (1.5.0 dan):** sayt har javobida eng yangi versiyani aytadi (`qarz/sms_ilova.py`). Ilova eskirgan
bo'lsa ekranida faqat «Yangilash» turadi: APK saytdan yuklanadi, sha256, paketi va versiyasi tekshiriladi, tizimning
o'rnatish oynasi ochiladi. Ilova ochilmasa, kuniga bir marta (09:00–21:00) bildirishnoma chiqadi. **Fondagi SMS jo'natish
eski versiyada ham to'xtamaydi.** Saytdagi «SMS xabarnoma» → telefon qatoridagi «Yangilash» bildirishnomani darrov
chiqaradi (telefon saytga keyingi ulanganda, odatda 15 daqiqa ichida). O'rnatishni telefonda odam tasdiqlaydi. 1.4.0 va undan eskisi buni bilmaydi: unga 1.5.0 bir marta qo'lda o'rnatiladi.

## O'rnatish

1. APK ni telefonga o'tkazing (USB: `adb install -r …apk`, yoki telefonda saytdagi «SMS xabarnoma» → «APK faylni yuklab olish»).
2. Ilovani oching, saytda «SMS xabarnoma» → o'sha telefon qatorida «Shundan yuborish» (belgisi mosligini qarang).
   SMS ni butunlay to'xtatish: `py -3 sms_ilova/telefon_tanla.py --ochir`.
3. Ruxsatlarni bering, qizil ogohlantirishlar qolmasin. «Ruxsat» tugmasi ishlamasa:
   Sozlamalar → Ilovalar → BizaroPOS Xozmag → ⋮ → «Allow restricted settings».
   TECNO/Infinix/Xiaomi da qo'shimcha: ilova uchun «Autostart» ni yoqing.
4. «Sinov SMS» bilan o'z raqamingizga jo'natib ko'ring.

## Yig'ish, sinash va chiqarish

    qur.bat assembleRelease        ikkala do'kon: D:\android\build\xozmag_sms\outputs\apk\<do'kon>\release\

Imzo kaliti ombordan tashqarida: `D:\android\kalitlar\xozmag_sms.*`. **Yo'qolsa ilovani yangilab bo'lmaydi** —
zaxirasini saqlang. Versiya: `versiya.txt` (saytnikidan alohida).

Yangi versiyani telefonlarga chiqarish (sayt kodida `qarz/sms_ilova.py` bo'lishi kerak):

    py -3 sms_ilova/chiqar.py xozmag        yoki aeq; --holat: saytda hozir qaysi versiya turibdi

APK `~/xozmag_malumot/sms_apk/` ga boradi, saytni joylash unga tegmaydi. Qaytarib olish: o'sha papkadagi `ilova.json` ni
o'chirish, shunda telefonlar yangilashni so'ramay qo'yadi.

    py -3 sms_ilova/sinov_server.py                                   (alohida oynada)
    set XOZMAG_SINOV=http://127.0.0.1:8123 && qur.bat testXozmagReleaseUnitTest

Jo'natish vaqti ikki joyda yozilgan, birga o'zgartiring: `qarz/sms.py`, `qarz/sms_qoldiq.py` va `Vaqt.kt`.
