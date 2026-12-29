"""Dollar kursini O'zbekiston Markaziy bankidan oladi.

Do'kon internetsiz ham ishlashi kerak, shuning uchun:

* kurs **kuniga bir marta, soat 9:00 da** so'raladi va bazaga yoziladi (`DollarKursi`),
  kun bo'yi o'sha ishlatiladi; 9:00 gacha kechagisi turadi;
* so'rov orqa fonda ketadi — hech bir sahifa bank javobini kutmaydi;
* bank sayti javob bermasa o'sha kunning rasmiy kursi goldenpages.uz dan olinadi (`zaxiradan_sora`);
* u ham bo'lmasa soatiga bir marta yana uriniladi, ungacha oxirgi olingan kurs
  sanasi bilan ko'rsatiladi. Kassir kursni baribir qo'lda yozib qo'ya oladi.

Bank JSON i bitta ro'yxat qaytaradi:
`[{"Ccy": "USD", "Rate": "12345.67", "Date": "22.09.2026", ...}]`
"""
import json
import logging
import re
import threading
import time
from datetime import timedelta
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from urllib.error import URLError
from urllib.request import urlopen

from django.conf import settings
from django.db import connection, transaction
from django.utils import timezone

from .models import DollarKursi

MANZIL = "https://cbu.uz/uz/arkhiv-kursov-valyut/json/USD/"
# Markaziy bank kursini sanasi bilan ko'chirib beradi. Xalqaro kurs saytlari yaramaydi: ular rasmiy
# kursdan 150-200 so'm farq qiladi.
ZAXIRA_MANZIL = "https://www.goldenpages.uz/uz/kurs/"
ZAXIRA_NAQSH = re.compile(r"Bugungi (\d\d\.\d\d\.\d{4}) kunda dollar \(USD\) kursi (\d[\d\s]*(?:[.,]\d+)?) so")
ZAXIRA_FARQ = Decimal("0.10")           # oxirgi kursdan bundan ko'p farq qilsa sahifa noto'g'ri o'qilgan
SOAT = 9                                # shu soatdan keyin bugungi kurs so'raladi
KUTISH = 20                             # soniya — orqa fonda, kassirga ta'sir qilmaydi
TEKSHIRUV = 60                          # soniya — vaqti kelganini bazadan shuncha oraliqda tekshiramiz
QAYTA_URINISH = timedelta(minutes=60)   # olib bo'lmasa qancha vaqtdan keyin qayta urinish

logger = logging.getLogger(__name__)
_keyingi = 0.0


def bankdan_sora():
    """Tarmoqqa chiqib kursni oladi. Kurs yoki None qaytaradi.

    Sinovlar shu funksiyani almashtiradi — tarmoqqa chiqmaydi.
    """
    try:
        with urlopen(MANZIL, timeout=KUTISH) as javob:
            malumot = json.loads(javob.read().decode("utf-8"))
        # Bank tiyinigacha aytadi (11809.82) — do'konda butun so'm ishlatiladi
        kurs = Decimal(str(malumot[0]["Rate"])).quantize(Decimal("1"),
                                                         rounding=ROUND_HALF_UP)
    except (URLError, TimeoutError, OSError, ValueError, TypeError,
            KeyError, IndexError, InvalidOperation) as xato:
        logger.warning("Markaziy bank kursi olinmadi: %s", xato)
        return None
    return kurs if kurs > 0 else None


def zaxiradan_sora(sana):
    """Bank javob bermaganda: shu kunning rasmiy kursi yoki None. Sanasi boshqa kurs olinmaydi."""
    try:
        with urlopen(ZAXIRA_MANZIL, timeout=KUTISH) as javob:
            topildi = ZAXIRA_NAQSH.search(javob.read(5_000_000).decode("utf-8", "replace"))
        if not topildi or topildi[1] != f"{sana:%d.%m.%Y}":
            raise ValueError(f"{sana} kursi sahifada yo'q")
        kurs = Decimal(re.sub(r"\s", "", topildi[2]).replace(",", ".")).quantize(
            Decimal("1"), rounding=ROUND_HALF_UP)
        oldingi = DollarKursi.objects.filter(kurs__gt=0).order_by("-sana").first()
        if kurs <= 0 or (oldingi and abs(kurs - oldingi.kurs) > oldingi.kurs * ZAXIRA_FARQ):
            raise ValueError(f"shubhali kurs: {kurs}")
    except (OSError, ValueError, InvalidOperation) as xato:
        logger.warning("Zaxira manbadan kurs olinmadi: %s", xato)
        return None
    logger.warning("Dollar kursi zaxira manbadan olindi: %s", kurs)
    return kurs


def _navbatni_ol(hozir):
    """Hozir so'rash shu jarayonga tegadimi. Hostda uchta jarayon bor — bankka bittasi boradi."""
    yozuvlar = DollarKursi.objects.filter(sana=hozir.date())
    yozuv = yozuvlar.first()
    if yozuv and (yozuv.kurs > 0 or hozir - yozuv.urinish < QAYTA_URINISH):
        return False
    with transaction.atomic():
        _, yangi = DollarKursi.objects.get_or_create(sana=hozir.date(), defaults={"kurs": Decimal("0")})
        return yangi or bool(yozuvlar.filter(kurs=0, urinish__lte=hozir - QAYTA_URINISH)
                             .update(urinish=hozir))


def _olib_yoz(sana):
    kurs = bankdan_sora() or zaxiradan_sora(sana)
    if kurs:
        DollarKursi.objects.filter(sana=sana).update(kurs=kurs)
    return kurs


def kunlik_yangila(fon=True, hozir=None):
    """Har kuni soat 9:00 dan keyin bugungi kursni bir marta oladi va bazaga yozadi.

    Kassa yordamchisining navbatdagi so'rovi (config/kassa_agent.py) yoki kurs kerak bo'lgan sahifa
    chaqiradi. Bank bilan gaplashish alohida oqimda: hech kim kutmaydi.
    """
    global _keyingi
    if fon:
        if not settings.KURS_OLISH or time.monotonic() < _keyingi:
            return None
        _keyingi = time.monotonic() + TEKSHIRUV
    hozir = timezone.localtime(hozir)
    if hozir.hour < SOAT or not _navbatni_ol(hozir):
        return None
    if not fon:
        return _olib_yoz(hozir.date())

    def ish():
        try:
            _olib_yoz(hozir.date())
        except Exception:
            logger.exception("Kurs bazaga yozilmadi")
        finally:
            connection.close()
    threading.Thread(target=ish, daemon=True, name="dollar-kursi").start()
    return "boshlandi"


def bank_kursi():
    """Bankdan oxirgi olingan kurs yozuvi (`sana`, `kurs`) yoki None. Tarmoqni kutmaydi."""
    kunlik_yangila()
    return DollarKursi.objects.filter(kurs__gt=0).order_by("-sana").first()
