"""BizaroPOS - Django sozlamalari. Do'konga xos qiymatlar: config/brend.py."""
import os
import sys
from pathlib import Path

from . import brend

BASE_DIR = Path(__file__).resolve().parent.parent


def _muhit(nom, standart=""):
    """Do'konning muhit o'zgaruvchisi: `_muhit("HOST")` = `XOZMAG_HOST` (boshi brend.MUHIT)."""
    return os.environ.get(brend.MUHIT + nom, standart)


# O'rnatuvchi orqali yig'ilgan dastur («muqim» rejim). Dastur fayllari faqat
# o'qish uchun ochiq papkada turishi mumkin, shuning uchun baza va maxfiy
# kalit foydalanuvchining o'z papkasiga yoziladi.
MUQIM = bool(getattr(sys, "frozen", False))
if MUQIM:
    BASE_DIR = Path(sys._MEIPASS)
    MALUMOT_DIR = Path(os.environ.get("LOCALAPPDATA") or Path.home()) / brend.MALUMOT_PAPKA
    MALUMOT_DIR.mkdir(parents=True, exist_ok=True)
else:
    MALUMOT_DIR = BASE_DIR

# Internetdagi host (PythonAnywhere): `…_HOST` = sayt domeni. Bu rejimda
# server kompyuteri yo'q — kassalar saytga IP emas, domen orqali ulanadi.
# Baza kod papkasidan tashqarida turadi (`…_MALUMOT`): kod yangilanganda o'chmaydi.
HOST = _muhit("HOST").strip().lower()
if _muhit("MALUMOT"):
    MALUMOT_DIR = Path(_muhit("MALUMOT"))
    MALUMOT_DIR.mkdir(parents=True, exist_ok=True)

# Lokal o'rnatilgan (lokal_server.py): sayt shu kompyuterdan tashqarida ko'rinmaydi, telefon
# unga ulana olmaydi — «SMS xabarnoma» o'chiq (qarz/urls.py, templates).
LOKAL = _muhit("LOKAL") == "1"

# Maxfiy kalit kodda turmaydi (ombor ochiq). Tartib:
#   1) `…_SECRET_KEY` muhit o'zgaruvchisi bo'lsa — o'sha;
#   2) bo'lmasa `.secret_key` fayli (git'ga tushmaydi) — birinchi ishga
#      tushirishda o'zi yasaladi va shu kompyuterda qoladi.
SECRET_KEY = _muhit("SECRET_KEY").strip()
if not SECRET_KEY:
    _kalit_fayl = MALUMOT_DIR / ".secret_key"
    if _kalit_fayl.exists():
        SECRET_KEY = _kalit_fayl.read_text(encoding="utf-8").strip()
    else:
        from django.core.management.utils import get_random_secret_key

        SECRET_KEY = get_random_secret_key()
        _kalit_fayl.write_text(SECRET_KEY, encoding="utf-8")
# O'rnatilgan dasturda xatolik sahifalari ko'rsatilmaydi (DEBUG = False),
# ishlab chiqishda esa avvalgidek yoniq turadi.
DEBUG = not MUQIM and _muhit('SERVER') != '1'
ALLOWED_HOSTS = ["*"]

# ngrok orqali tashqaridan kirilganda POST so'rovlar (kirish, saqlash) CSRF
# tekshiruvidan o'tishi uchun ngrok domenlari ishonchli deb belgilanadi.
CSRF_TRUSTED_ORIGINS = [
    "https://*.ngrok-free.app",
    "https://*.ngrok-free.dev",
    "https://*.ngrok.app",
    "https://*.ngrok.io",
]
if HOST:
    ALLOWED_HOSTS = [HOST]
    CSRF_TRUSTED_ORIGINS.append(f"https://{HOST}")
    # Host HTTPS ni o'zi tugatadi va so'rovni ichkariga http bilan uzatadi
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
    SESSION_COOKIE_SECURE = True
    CSRF_COOKIE_SECURE = True

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "ombor",
    "qarz",
    "sotuv",
    "mobil",
    "xabar",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    # Django'niki kabi, faqat qo'ng'iroqning fon so'rovi seansni uzaytirmaydi
    "xabar.middleware.SeansMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    # Mobil hisob faqat ruxsat ro'yxatidagi sahifalarni ochadi
    "config.mobil_middleware.MobilMiddleware",
    # Barcha sahifa login talab qiladi (kirish sahifasidan tashqari)
    "django.contrib.auth.middleware.LoginRequiredMiddleware",
    # server/kassa standart parolda qolgan bo'lsa, avval uni almashtiradi
    "config.akkaunt_middleware.StandartParolMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "config.urls"

# Django 6 dan boshlab shablonlar DEBUG rejimida ham keshlanadi. Ishlab
# chiqishda bu xalaqit beradi: shablon o'zgarsa sayt qayta ishga
# tushirilmaguncha eski holat ko'rinaveradi.
_YUKLAGICHLAR = [
    "django.template.loaders.filesystem.Loader",
    "django.template.loaders.app_directories.Loader",
]

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
        "OPTIONS": {
            "loaders": (
                _YUKLAGICHLAR if DEBUG
                else [("django.template.loaders.cached.Loader", _YUKLAGICHLAR)]
            ),
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
                "config.kontekst.versiya",
            ],
        },
    },
]

WSGI_APPLICATION = "config.wsgi.application"

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.sqlite3",
        "NAME": MALUMOT_DIR / "db.sqlite3",
        "OPTIONS": {"timeout": 30, "transaction_mode": "IMMEDIATE"},
    }
}

# Testlarda parol xeshlash vaqtni yeydi (har bir testda xodim yaratiladi).
# Faqat `manage.py test` da tez xeshga o'tamiz — ishlashga ta'sir qilmaydi.
if "test" in sys.argv:
    PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

LANGUAGE_CODE = "uz"
TIME_ZONE = "Asia/Tashkent"
# Tarozining IP manzili; boshqa tarmoqda `…_RONGTA_IP` bilan almashtiriladi.
RONGTA_IP = _muhit("RONGTA_IP", "192.168.1.110")
CHEK_PRINTER = _muhit('CHEK_PRINTER', 'Xprinter XP-80')
CHEK_AUTO_PRINT = 'test' not in sys.argv
# Markaziy bank kursi orqa fonda olinadi (ombor/markaziy_bank.py); sinovlar tarmoqqa chiqmaydi
KURS_OLISH = 'test' not in sys.argv
# Printer ulanmagan paytda navbatga tushgan chek shuncha soniyadan keyin o'zi
# chiqmaydi: printer keyin ulanganda eski cheklar ketma-ket chiqib ketmasin.
# Kerak bo'lsa kassir uni «Chek» tugmasi bilan qo'lda qayta chiqaradi.
CHEK_NAVBAT_MUDDATI = 5 * 60
USE_I18N = True
USE_TZ = True

STATIC_URL = "static/"
STATICFILES_DIRS = [BASE_DIR / "static"]

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# Kirish / chiqish
LOGIN_URL = "kirish"
LOGIN_REDIRECT_URL = "/"
LOGOUT_REDIRECT_URL = "kirish"
# Brauzer yopilguncha seans saqlanadi; 12 soatdan keyin baribir tugaydi
SESSION_COOKIE_AGE = 12 * 60 * 60
SESSION_SAVE_EVERY_REQUEST = True

# Pul birligi belgisi (shablonlarda ishlatiladi)
PUL_BIRLIGI = "so'm"

# Dastur versiyasi — yagona manba `versiya.txt` fayli. Uni qo'lda tahrirlash
# shart emas: `python versiya.py 1.1.0 "izoh"` yangilaydi, VERSIYALAR.md ga
# yozadi, commit qiladi va teg qo'yadi.
VERSIYA_FAYL = BASE_DIR / "versiya.txt"
VERSIYA = (VERSIYA_FAYL.read_text(encoding="utf-8").strip()
           if VERSIYA_FAYL.exists() else "0.0.0")
