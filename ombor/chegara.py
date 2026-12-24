"""Tovarning «chizig'i» (eng kam qoldiq) va qoldiq rangi. Qoida shu yerda, bitta joyda.

    rangsiz — omborda umuman yo'q (qoldiq 0) yoki chizig'i qo'yilmagan
    qizil   — chiziqqa yetgan yoki undan tushgan (egasiga SMS shu payt boradi)
    sariq   — chiziqqacha ko'pi bilan 3 birlik qolgan
    yashil  — chiziqdan 3 birlikdan ko'proq yuqori (4 va undan ko'p)
"""
from decimal import Decimal

from django.db.models import Count, F, Q

YAQIN = Decimal("3")
YOQ, QIZIL, SARIQ, YASHIL, CHIZIQSIZ = "yoq", "qizil", "sariq", "yashil", "chiziqsiz"
TOIFALAR = [(QIZIL, "Chiziqdan tushgan"), (SARIQ, "Chiziqqa yaqin"), (YASHIL, "Yetarli"),
            (YOQ, "Umuman yo'q"), (CHIZIQSIZ, "Chizig'i qo'yilmagan")]
NOMLAR = dict(TOIFALAR)


def toifa(qoldiq, chegara):
    if qoldiq <= 0:
        return YOQ
    if chegara is None:
        return CHIZIQSIZ
    if qoldiq <= chegara:
        return QIZIL
    return SARIQ if qoldiq - chegara <= YAQIN else YASHIL


def shart(nom):
    """`toifa` ning o'zi, baza uchun: Mahsulot.objects.filter(shart(QIZIL))."""
    bor = Q(qoldiq__gt=0)
    return {
        YOQ: Q(qoldiq__lte=0),
        CHIZIQSIZ: bor & Q(chegara__isnull=True),
        QIZIL: bor & Q(qoldiq__lte=F("chegara")),
        SARIQ: bor & Q(qoldiq__gt=F("chegara"), qoldiq__lte=F("chegara") + YAQIN),
        YASHIL: bor & Q(qoldiq__gt=F("chegara") + YAQIN),
    }[nom]


def sonlar(qs):
    """Har toifada nechta tovar borligi — bitta so'rovda: {"hammasi": ..., "qizil": ..., ...}."""
    return qs.order_by().aggregate(hammasi=Count("pk"), **{
        nom: Count("pk", filter=shart(nom)) for nom in NOMLAR})
