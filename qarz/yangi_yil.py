"""Bosh sahifaning yangi yil bezagi: qachon yoqiladi va taymer nimani sanaydi.

20-dekabrdan 31-dekabrgacha — yangi yilgacha qolgan vaqt; 1–7-yanvar — «Yangi yil
muborak!»; qolgan kunlarda None, sahifa odatdagi ko'rinishida. O'zi yoqiladi va
o'zi o'chadi, har yili kodga tegish shart emas.
"""
from datetime import datetime
from math import ceil

from django.utils import timezone

BOSHI = (12, 20)
OXIRI = (1, 7)


def bezak(hozir=None):
    """-> {"yil", "bayram", "qoldi", "kun", "soat", "minut", "sekund"} yoki None.

    `qoldi` — server vaqti bo'yicha qolgan soniya: kassa kompyuterining soati noto'g'ri
    bo'lsa ham taymer to'g'ri yuradi (js/yangi_yil.js).
    """
    hozir = timezone.localtime(hozir)
    kun = (hozir.month, hozir.day)
    if kun >= BOSHI:
        yil, bayram = hozir.year + 1, False
    elif kun <= OXIRI:
        yil, bayram = hozir.year, True
    else:
        return None
    qoldi = 0
    if not bayram:
        yangi = datetime(yil, 1, 1, tzinfo=hozir.tzinfo)
        qoldi = ceil((yangi - hozir).total_seconds())
    minut, sekund = divmod(qoldi, 60)
    soat, minut = divmod(minut, 60)
    kunlar, soat = divmod(soat, 24)
    return {"yil": yil, "bayram": bayram, "qoldi": qoldi,
            "kun": kunlar, "soat": soat, "minut": minut, "sekund": sekund}
