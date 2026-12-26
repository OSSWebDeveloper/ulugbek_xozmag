"""BizaroPOS do'konining o'ziga xos qiymatlari.

Hamma BizaroPOS do'koni bitta kodda ishlaydi, ular faqat shu fayl bilan farq qiladi. Yangi do'kon
ochilganda shu fayl to'ldiriladi. Ishlab turgan do'konda ichki nomlarni (KALIT, MUHIT, guruhlar,
papkalar) o'zgartirmang: bazadagi guruhlar, kassa kompyuteridagi fayllar va host sozlamasi shularga
bog'langan. Ko'rinadigan nomlarni (NOM, QISQA) bemalol o'zgartirsa bo'ladi.
"""

# ---- Ko'rinadigan nomlar ----
NOM = "BizaroPOS Xozmag"            # sayt, kirish sahifasi, brauzer yorlig'i
QISQA = "Xozmag"                    # tor joylar: egasiga SMS boshi, zaxira fayli nomi
SMS_DOKON = "Ulug'bek Xozmag"       # mijozga SMS: «Ulug'bek Xozmagdan qarzingiz …»
DOKON_TURI = "qurilish mollari do'koni"     # AI qidiruviga izoh

# ---- Ichki nomlar (ishlab turgan do'konda o'zgarmaydi) ----
MUHIT = "XOZMAG_"                   # muhit o'zgaruvchilari: XOZMAG_HOST, XOZMAG_MALUMOT, …
MALUMOT_PAPKA = "UlugbekXozmag"     # yig'ilgan dasturda %LOCALAPPDATA% ichidagi papka
IKON = "bizaropos.ico"              # static/img dagi belgi; kassadagi yangilovchi shu nomni kutadi
LOG_PAPKA = "Xozmag_loglar"         # kassa kompyuterida Documents ichida
ZAXIRA_HOST = "xozmag"              # zaxira fayli nomining boshi: host
ZAXIRA_LOKAL = "xozmag"             # … va shu kompyuterning o'zidagi sayt
SMS_ILOVA = "XozmagSms"             # telefondagi ilovaning User-Agent'i

SERVER_GURUH = "BizaroPOS-boshlangich-server"
KASSA_GURUH = "BizaroPOS-boshlangich-kassa"     # "" — alohida kassa hisobi yo'q
ORNATUVCHI_GURUH = ""               # faqat o'rnatuvchi exe uchun nofaol login; "" — yo'q
ORNATUVCHI_LOGIN = ""
MOBIL_GURUH = "Xozmag-mobil"

# ---- Bo'limlar ----
# Rongta tarozisi. False: kod joyida turadi, lekin sahifalari 404, tugmalari yashirin, Excel'da
# ustuni yo'q va «2» bilan boshlangan 13 raqamli zavod shtrixi oddiy kod hisoblanadi.
TAROZI = True
