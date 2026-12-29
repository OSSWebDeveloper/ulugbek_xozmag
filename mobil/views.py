"""Telefondan kuzatish: ombor, statistika, foyda va qarzlar. Hech narsa o'zgartirilmaydi.

Hisob qoidalari bu yerda qayta yozilmagan: tushum `sotuv/hisobot.py`, sof foyda
`sotuv/foyda.py`, qoldiq toifalari `ombor/chegara.py`, qarzlar `qarz/sms.py` dan.
Sof foyda sahifadan keyin alohida so'raladi (`foyda`): unga dollar kursi kerak,
kursni esa brauzer Markaziy bankdan oladi (static/js/mobil.js).
"""
import re
from collections import defaultdict
from datetime import date, datetime, timedelta
from decimal import Decimal
from urllib.parse import urlencode

from django.db.models import Count, F, Q, Sum
from django.db.models.functions import TruncDate
from django.shortcuts import render
from django.utils import timezone
from django.views.decorators.http import require_GET

from ombor import chegara
from ombor.excel import tovarlar
from ombor.models import Mahsulot
from ombor.xizmat import oxirgi_kurs
from qarz.models import Qarzdor, QarzQator
from qarz.sms import qarzi_borlar, telefon_raqami
from sotuv.foyda import davr_hujjatlari, hisobla, kursni_oqi
from sotuv.hisobot import TUSHUM, davr_sotuvlari
from sotuv.models import SotuvQator

NOL = Decimal("0")
SENT = Decimal("0.01")
SAHIFA = 30             # bir martada chiqadigan tovar yoki qarzdor
ENG_ESKI = date(2000, 1, 1)
KUNLIK_CHEGARA = 45     # bundan uzun davr grafigi oylar bo'yicha chiziladi
OYLAR = ["yan", "fev", "mar", "apr", "may", "iyn", "iyl", "avg", "sen", "okt", "noy", "dek"]
HAFTA = ["Du", "Se", "Ch", "Pa", "Ju", "Sh", "Ya"]
DAVRLAR = [("bugun", "Bugun"), ("kecha", "Kecha"), ("7", "7 kun"), ("30", "30 kun"),
           ("oy", "Shu oy"), ("tanlov", "Sana tanlash")]


# ---------- Tushum ----------

def kunlik_tushum(dan, gacha):
    """{kun: {"som", "dollar", "soni", "som_soni", "dollar_soni"}} — bitta so'rovda."""
    qatorlar = (davr_sotuvlari(dan, gacha).order_by().annotate(kun=TruncDate("sana")).values("kun")
                .annotate(soni=Count("pk"),
                          som_soni=Count("pk", filter=Q(jami__gt=F("qaytarilgan_summa"))),
                          dollar_soni=Count("pk", filter=Q(jami_dollar__gt=F("qaytarilgan_summa_dollar"))),
                          **TUSHUM))
    return {q.pop("kun"): q for q in qatorlar}


def yigindi(kunlar):
    jami = {"som": NOL, "dollar": NOL, "soni": 0, "som_soni": 0, "dollar_soni": 0}
    for q in kunlar:
        for k in jami:
            jami[k] += q[k] or 0
    # Har valyuta o'z cheklariga bo'linadi: faqat dollarlik chek so'mning o'rtachasini tushirmaydi
    for v in ("som", "dollar"):
        soni = jami[f"{v}_soni"]
        jami[f"{v}_ortacha"] = jami[v] / soni if soni else NOL
    return jami


def grafiklar(kunlar, dan, gacha):
    """Har valyutaga alohida ustunli grafik; pul tushmagan valyutaniki chizilmaydi."""
    if (gacha - dan).days < KUNLIK_CHEGARA:
        nuqtalar = [(dan + timedelta(days=i),) for i in range((gacha - dan).days + 1)]
        oylik = False
    else:
        oylik = True
        dan = max(dan, min(kunlar, default=gacha))      # birinchi savdogacha bo'sh ustun turmasin
        y, o, nuqtalar = dan.year, dan.month, []
        while (y, o) <= (gacha.year, gacha.month):
            nuqtalar.append((y, o))
            y, o = (y, o + 1) if o < 12 else (y + 1, 1)
    natija = []
    for v, belgi in (("som", "so'm"), ("dollar", "$")):
        qiymat = defaultdict(Decimal)
        for kun, q in kunlar.items():
            qiymat[(kun.year, kun.month) if oylik else (kun,)] += q[v] or 0
        eng_kop = max(qiymat.values(), default=NOL)
        if eng_kop <= 0:
            continue
        ustunlar = []
        for n in nuqtalar:
            q = qiymat[n]
            if oylik:
                nom, qisqa = f"{OYLAR[n[1] - 1]} {n[0]}", OYLAR[n[1] - 1]
            else:
                nom, qisqa = f"{n[0].day}-{OYLAR[n[0].month - 1]}", HAFTA[n[0].weekday()]
            ustunlar.append({"nom": nom, "qisqa": qisqa, "qiymat": q,
                             "foiz": f"{max(q, NOL) * 100 / eng_kop:.1f}", "eng_kop": q == eng_kop})
        natija.append({"valyuta": v, "belgi": belgi, "ustunlar": ustunlar, "oylik": oylik,
                       # Hafta kunlari sig'adi; uzunroq davrda faqat ikki chetning nomi yoziladi
                       "tor": len(ustunlar) > 7,
                       "tepa": next(u for u in ustunlar if u["eng_kop"])})
    return natija


# ---------- Sahifalar ----------

@require_GET
def bosh(request):
    bugun = timezone.localdate()
    dan = bugun - timedelta(days=6)
    kunlar = kunlik_tushum(dan, bugun)
    qarzlar_ = _qarzlar()
    return render(request, "mobil/bosh.html", {
        "bugun": bugun, "hozir": timezone.localtime(),
        "jami": yigindi([kunlar[bugun]] if bugun in kunlar else []),
        "grafiklar": grafiklar(kunlar, dan, bugun),
        "qarz_som": sum((s for s, _ in qarzlar_.values()), NOL),
        "qarz_dollar": sum((d for _, d in qarzlar_.values()), NOL),
        "qarzdorlar": len(qarzlar_),
        "sonlar": chegara.sonlar(tovarlar()),
    })


@require_GET
def ombor(request):
    q = request.GET.get("q", "").strip()
    toifa = request.GET.get("toifa", "")
    if toifa not in chegara.NOMLAR:
        toifa = ""
    # Qidirilganda aniq kod yoki shtrix birinchi, tugagan tovarlar oxirida chiqadi
    royxat = tovarlar(q=q, toifa=toifa, bor_birinchi=bool(q))
    javob = _sahifalab(request, royxat, {"q": q, "toifa": toifa})
    for m in javob["qatorlar"]:
        m.toifa_nomi = chegara.NOMLAR[m.toifa]
    if javob["qism"] != "qatorlar":
        sonlar = chegara.sonlar(tovarlar(q=q))
        javob["topildi"] = sonlar[toifa or "hammasi"]
        javob["toifalar"] = [
            {"nom": nom, "matn": matn, "soni": sonlar[nom or "hammasi"], "tanlangan": nom == toifa,
             "satr": _satr(q=q, toifa=nom)}
            for nom, matn in [("", "Hammasi"), *chegara.TOIFALAR]]
    return _qism(request, "ombor", {**javob, "q": q, "toifa": toifa})


@require_GET
def statistika(request):
    d = davr_oqi(request, "bugun")
    dan, gacha = d["dan"], d["gacha"]
    kunlar = kunlik_tushum(dan, gacha)
    return render(request, "mobil/statistika.html", {
        **d, "jami": yigindi(kunlar.values()),
        "grafiklar": grafiklar(kunlar, dan, gacha) if dan != gacha else [],
        "top": kop_sotilgan(dan, gacha),
    })


@require_GET
def qarzlar(request):
    q = request.GET.get("q", "").strip()
    qarz = _qarzlar()
    jami_som = sum((s for s, _ in qarz.values()), NOL)
    jami_dollar = sum((d for _, d in qarz.values()), NOL)
    # So'm va dollar qo'shilmaydi, shuning uchun qaysi biri bo'yicha tartiblash tanlanadi
    ikkalasi = bool(jami_som and jami_dollar)
    tartib = "dollar" if (request.GET.get("tartib") == "dollar" or not jami_som) and jami_dollar else "som"

    odamlar = []
    for o in Qarzdor.objects.select_related("hudud"):
        if o.pk in qarz and _mos(o, q):
            o.som, o.dollar = qarz[o.pk]
            o.raqam = telefon_raqami(o.telefon)
            odamlar.append(o)
    odamlar.sort(key=(lambda o: (o.dollar, o.som)) if tartib == "dollar" else (lambda o: (o.som, o.dollar)),
                 reverse=True)
    javob = _sahifalab(request, odamlar, {"q": q, "tartib": "dollar" if tartib == "dollar" else ""})
    return _qism(request, "qarzlar", {
        **javob, "q": q, "tartib": tartib, "ikkalasi": ikkalasi, "topildi": len(odamlar),
        "jami_som": jami_som, "jami_dollar": jami_dollar, "soni": len(qarz),
        "som_satr": _satr(q=q), "dollar_satr": _satr(q=q, tartib="dollar"),
    })


@require_GET
def foyda(request):
    """Sof foyda bo'lagi. Kursni brauzer beradi; bankdan ololmagan bo'lsa saytdagi oxirgi kurs."""
    try:
        dan, gacha = (date.fromisoformat(request.GET.get(k, "")) for k in ("dan", "gacha"))
    except ValueError:
        return render(request, "mobil/_foyda.html", {"xato": "Sana noto'g'ri."}, status=400)
    dan, gacha = _tartibla(dan, gacha, timezone.localdate())
    kurs = kursni_oqi(request.GET.get("kurs"))
    manba = "siz yozgan kurs" if request.GET.get("ozi") else "Markaziy bank kursi"
    if kurs is None:
        oxirgi = oxirgi_kurs()
        if oxirgi is None:
            return render(request, "mobil/_foyda.html", {"kurssiz": True})
        kurs, manba = oxirgi.qiymat, oxirgi.manba
    return render(request, "mobil/_foyda.html",
                  {"kurs": kurs, "manba": manba, **hisobla(dan, gacha, kurs)})


@require_GET
def ombor_puli(request):
    """Ombordagi hamma tovar puli (egasiga boradigan SMSdagi hisob). Hamma tovar o'qiladi, shuning uchun
    sahifadan keyin alohida so'raladi. Kursni brauzer beradi: bankniki yoki egasi o'zi yozgani (`ozi`)."""
    from qarz import sms_hisobot        # u shu moduldan foydalanadi
    kurs = kursni_oqi(request.GET.get("kurs"))
    ozi = bool(kurs and request.GET.get("ozi"))
    if kurs is None:
        oxirgi = oxirgi_kurs()
        kurs = oxirgi and oxirgi.qiymat
    puli = sms_hisobot.ombor_puli(kurs)
    if kurs:
        puli.update({f"{k}_jami": puli[k]["som"] + puli[k]["dollar"] * kurs for k in ("kelish", "sotish")})
    return render(request, "mobil/_ombor_puli.html", {**puli, "kurs": kurs, "ozi": ozi})


# ---------- Yordamchilar ----------

def davr_oqi(request, standart):
    """Chiplardan tanlangan davr — `mobil/_davr.html` kutadigan ko'rinishda."""
    bugun = timezone.localdate()
    davr = request.GET.get("davr", standart)
    if davr not in dict(DAVRLAR):
        davr = standart
    dan, gacha = {
        "bugun": (bugun, bugun),
        "kecha": (bugun - timedelta(days=1), bugun - timedelta(days=1)),
        "7": (bugun - timedelta(days=6), bugun),
        "30": (bugun - timedelta(days=29), bugun),
        "oy": (bugun.replace(day=1), bugun),
    }.get(davr) or _tanlangan(request, bugun)
    return {"davr": davr, "davrlar": DAVRLAR, "dan": dan, "gacha": gacha, "bugun": bugun}


def _tartibla(dan, gacha, bugun):
    """Sanalar joyiga qo'yiladi va mumkin bo'lgan oraliqqa keltiriladi."""
    dan, gacha = sorted(min(max(k, ENG_ESKI), bugun) for k in (dan, gacha))
    return dan, gacha


def _tanlangan(request, bugun):
    kunlar = []
    for k in ("dan", "gacha"):
        try:
            kunlar.append(datetime.strptime(request.GET.get(k, ""), "%Y-%m-%d").date())
        except ValueError:
            kunlar.append(bugun)
    return _tartibla(*kunlar, bugun)


def _satr(**k):
    return "?" + urlencode({a: b for a, b in k.items() if b})


def _sahifalab(request, royxat, shart):
    """Ro'yxatning navbatdagi bo'lagi. Umumiy son sanalmaydi: bitta ortiq qator olib ko'riladi."""
    sahifa = request.GET.get("page", "")
    sahifa = int(sahifa) if re.fullmatch(r"[1-9][0-9]{0,4}", sahifa) else 1
    qatorlar = list(royxat[(sahifa - 1) * SAHIFA:sahifa * SAHIFA + 1])
    return {"qatorlar": qatorlar[:SAHIFA], "qism": request.GET.get("qism", ""),
            "keyingi": _satr(**shart, page=sahifa + 1) if len(qatorlar) > SAHIFA else ""}


def _qism(request, nom, malumot):
    """Butun sahifa yoki JS so'ragan bo'lagi: `natija` — qidiruv natijasi, `qatorlar` — davomi."""
    shablon = {"natija": f"mobil/_{nom}_natija.html",
               "qatorlar": f"mobil/_{nom}_qatorlar.html"}.get(malumot["qism"], f"mobil/{nom}.html")
    return render(request, shablon, malumot)


def _qarzlar():
    """`qarzi_borlar` — sentgacha yaxlitlangan: SQLite kasr qoldig'i «0 $ qarz» bo'lib chiqmasin."""
    natija = {}
    for pk, (som, dollar) in qarzi_borlar().items():
        som, dollar = som.quantize(SENT), dollar.quantize(SENT)
        if som or dollar:
            natija[pk] = (som, dollar)
    return natija


def _norm(matn):
    return re.sub("[‘’ʻʼ`´]", "'", matn or "").casefold()


def _mos(qarzdor, q):
    """Ism, hudud yoki telefon bo'yicha. Raqam orasidagi bo'shliq va chiziqchalar ahamiyatsiz."""
    raqam = re.sub(r"[\s()+-]", "", q)
    if len(raqam) >= 3 and raqam.isdigit():
        return raqam in re.sub(r"\D", "", qarzdor.telefon)
    matn = _norm(f"{qarzdor.toliq_ism} {qarzdor.hudud.nom} {qarzdor.telefon}")
    return all(soz in matn for soz in _norm(q).split())


def kop_sotilgan(dan, gacha, soni=10):
    """Eng ko'p savdoda uchragan tovarlar, qarzga berilgani bilan (sof foydadagi hujjatlar).

    Miqdor bo'yicha tartiblanmaydi: 500 dona mix bilan 3 tonna sementni solishtirib bo'lmaydi.
    """
    sotuvlar, qarz_hujjatlari = davr_hujjatlari(dan, gacha)
    savdo, miqdor = defaultdict(int), defaultdict(Decimal)
    for qatorlar, ota in ((SotuvQator.objects.filter(sotuv__in=sotuvlar), "sotuv"),
                          (QarzQator.objects.filter(qarz__in=qarz_hujjatlari), "qarz")):
        for t in (qatorlar.filter(miqdor__gt=F("qaytarilgan")).order_by().values("mahsulot")
                  .annotate(savdo=Count(ota, distinct=True), m=Sum(F("miqdor") - F("qaytarilgan")))):
            savdo[t["mahsulot"]] += t["savdo"]
            miqdor[t["mahsulot"]] += t["m"]
    birinchilar = sorted(savdo, key=lambda pk: (-savdo[pk], -miqdor[pk], pk))[:soni]
    nomlar = Mahsulot.objects.in_bulk(birinchilar)
    return [{"m": nomlar[pk], "savdo": savdo[pk], "miqdor": miqdor[pk].quantize(Decimal("0.001")),
             "foiz": savdo[pk] * 100 // savdo[birinchilar[0]]} for pk in birinchilar]
