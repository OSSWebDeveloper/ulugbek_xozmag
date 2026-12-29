"""Mobil «AI» bo'limi: pullik AI qidiruvning tokenlari, puli, o'rtachasi va prognozi; AI yordamchiga savollar.

Hammasi `AiSorov` yozuvlaridan (ombor/ai_qidiruv.py). Pul dollarda yechiladi, so'mi saytdagi
oxirgi kurs bilan ko'rsatiladi. Hisobdagi qoldiqni oddiy API kalit bilan bilib bo'lmaydi.
"""
import calendar
from datetime import timedelta
from decimal import Decimal

from django.db.models import Avg, Count, Min, Q, Sum
from django.db.models.functions import TruncDate
from django.shortcuts import render
from django.utils import timezone
from django.views.decorators.http import require_GET

from ombor import ai_qidiruv
from ombor.models import AiSorov, YordamSavol
from ombor.xizmat import oxirgi_kurs

from .views import davr_oqi, grafiklar

NOL = Decimal("0")
PROGNOZ_KUNI = 14       # o'rtacha oxirgi shuncha to'liq kundan olinadi
ENG_KAM_KUN = 3         # bundan kam kunda prognoz tasodif bo'ladi
KREDIT = Decimal("5")   # «necha kunga yetadi» shu summaga hisoblanadi
OXIRGILAR = 10

SARF = {"soni": Count("pk"), "kirdi": Sum("kirish", default=0), "chiqdi": Sum("chiqish", default=0),
        "pul": Sum("narx", default=NOL)}


def _davrda(dan, gacha):
    return AiSorov.objects.filter(vaqt__date__gte=dan, vaqt__date__lte=gacha)


def _birinchi_kun():
    v = AiSorov.objects.aggregate(v=Min("vaqt"))["v"]
    return v and timezone.localdate(v)


def prognoz(bugun, birinchi):
    """Oxirgi to'liq kunlar o'rtachasi bo'yicha (bugun hali tugamagan, hisobga olinmaydi)."""
    if birinchi is None:
        return None
    dan = max(birinchi, bugun - timedelta(days=PROGNOZ_KUNI))
    kunlar = (bugun - dan).days
    if kunlar < ENG_KAM_KUN:
        return {"yana_kun": ENG_KAM_KUN - kunlar}
    s = _davrda(dan, bugun - timedelta(days=1)).aggregate(**SARF)
    kuniga = s["pul"] / kunlar
    qolgan = calendar.monthrange(bugun.year, bugun.month)[1] - bugun.day
    return {
        "kunlar": kunlar,
        "soni": round(s["soni"] * 30 / kunlar),
        "token": round((s["kirdi"] + s["chiqdi"]) * 30 / kunlar),
        "narx": kuniga * 30,
        "oy_oxiri": _davrda(bugun.replace(day=1), bugun).aggregate(**SARF)["pul"] + kuniga * qolgan,
        "kredit": KREDIT, "kredit_kun": int(KREDIT / kuniga) if kuniga else None,
    }


@require_GET
def sahifa(request):
    d = davr_oqi(request, "30")
    dan, gacha, bugun = d["dan"], d["gacha"], d["bugun"]
    kurs = oxirgi_kurs()
    sorovlar = _davrda(dan, gacha)
    jami = sorovlar.aggregate(**SARF, ortacha_muddat=Avg("muddat"), topgan=Count("pk", filter=Q(topdi=True)),
                              narxsiz=Count("pk", filter=Q(narx=None, kirish__gt=0)),
                              xato=Count("pk", filter=Q(kirish=0)))
    kunlar = list(sorovlar.order_by().annotate(kun=TruncDate("vaqt")).values("kun").annotate(**SARF).order_by("-kun"))
    for q in kunlar:
        q["token"] = q["kirdi"] + q["chiqdi"]
    javob = jami["soni"] - jami["xato"]
    birinchi = _birinchi_kun()
    ortacha = javob and {
        "narx": jami["pul"] / javob, "token": round((jami["kirdi"] + jami["chiqdi"]) / javob),
        "kuniga": Decimal(jami["soni"]) / ((gacha - max(dan, birinchi)).days + 1),      # AI yo'q kunlar kirmaydi
        "soniya": Decimal(jami["ortacha_muddat"] or 0) / 1000, "topdi": round(jami["topgan"] * 100 / javob),
    }
    yordam = YordamSavol.objects.filter(vaqt__date__gte=dan, vaqt__date__lte=gacha)
    sozlama = ai_qidiruv.sozlama()
    return render(request, "mobil/ai.html", {
        **d, "yoqilgan": sozlama is not None, "kurs": kurs.qiymat if kurs else None,
        "bugungi": ai_qidiruv.bugungi_soni(), "chegara": ai_qidiruv.kunlik_chegara(sozlama),
        "jami": jami, "token": jami["kirdi"] + jami["chiqdi"], "ortacha": ortacha, "prognoz": prognoz(bugun, birinchi),
        "grafiklar": grafiklar({q["kun"]: {"som": q["pul"] * kurs.qiymat, "dollar": NOL} for q in kunlar},
                               dan, gacha) if kurs and dan != gacha else [],
        "kunlar": kunlar if dan != gacha else [], "oxirgilar": sorovlar[:OXIRGILAR],
        "yordam": yordam.aggregate(soni=Count("pk"), pul=Sum("narx", default=NOL),
                                   xato=Count("pk", filter=Q(dastur_xatosi=True))),
        "dastur_xatolari": yordam.filter(dastur_xatosi=True)[:OXIRGILAR],
        "yordam_oxirgi": yordam.filter(dastur_xatosi=False)[:OXIRGILAR],
    })
