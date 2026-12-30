"""Do'kon egasiga kunlik hisobot SMSi: savdo, foyda, ombor puli, kam qolgan tovarlar, qarzdorlar.

`sms_qoldiq.py` navbatidan ketadi: telefondagi ilova uchun u oddiy tayyor xabar, ilovani yangilash
shart emas. Kuniga bitta, BOSH_SOAT dan keyingi birinchi so'rovda tuziladi.

Hisob qoidalari bu yerda qayta yozilmagan: savdo va foyda «Mobil kuzatuv» dagi bilan bir xil.
So'm va dollar qo'shilmaydi. Kurs faqat sof foydaga va kelish narxi to'g'ri yozilganini
solishtirishga kerak, ombor puliga ta'sir qilmaydi.
"""
import json
import logging
from datetime import timedelta
from decimal import Decimal
from urllib.request import urlopen

from django.db.models import Exists, F, OuterRef, Q

from config import brend
from mobil.views import kop_sotilgan, kunlik_tushum, yigindi
from ombor.chegara import YAQIN
from ombor.models import Mahsulot, OmborHarakati, Valyuta, tekis_matn
from ombor.xizmat import oxirgi_kurs
from sotuv.foyda import birlik_tannarxi, hisobla

from .models import Qarzdor
from .sms import qarzi_borlar, sms_harf, summa_matni

log = logging.getLogger(__name__)

BOSH_SOAT = 20          # savdo asosan 20:00 gacha tugaydi; oyna 22:00 da yopiladi
UZUNLIK = 765           # ko'pi bilan beshta SMS (5 x 153)
ROYXAT = 5              # kam qolgan tovar va qarzdorlardan nechtasi nomi bilan yoziladi
NOM_UZUNLIK = 28
NOL, SENT = Decimal("0"), Decimal("0.01")
TAXMINIY_KURS = Decimal("12000")    # kurs topilmasa: faqat solishtirish va tartiblash uchun
SHUBHALI = Decimal("100000000")     # bitta tovarda shuncha so'mdan ko'p mol: qoldig'i xato yozilgan
KURS_MANZILI = "https://api.exchangerate-api.com/v4/latest/USD"


def kursni_ol():
    """Dollar kursi yoki None. Bepul hostingdan Markaziy bank ochilmaydi, shunda xalqaro kurs olinadi.

    Tarmoqqa chiqadi — baza tranzaksiyasi ichida chaqirilmasin."""
    kurs = oxirgi_kurs()
    if kurs:
        return kurs.qiymat
    try:
        with urlopen(KURS_MANZILI, timeout=4) as javob:
            qiymat = Decimal(str(json.loads(javob.read())["rates"]["UZS"])).quantize(Decimal("1"))
        return qiymat if qiymat > 0 else None
    except (OSError, ArithmeticError, ValueError, KeyError, TypeError) as e:
        log.warning("Hisobot uchun kurs olinmadi: %s", type(e).__name__)
        return None


def ombor_puli(kurs=None):
    """Omborda bor tovarlar puli: {"kelish": {valyuta: summa}, "sotish": {valyuta: summa}, "kirmagan": soni,
    "shubhali": [tovarlar]}.

    Shubhali — puli SHUBHALI dan oshgan tovar (soniga narxi yozilib qolgan va h.k.). Bittasi butun hisobni
    buzadi, shuning uchun hech qaysi summaga kirmaydi, nomi ko'rsatiladi.

    Kelish narxi yozilmagan yoki sotuv narxiga to'g'ri kelmaydigan (valyutasi adashgan) tovar kelish
    summasiga kirmaydi, `kirmagan` da sanaladi (sotuv narxi yo'q qadoqli tovar ham). Butun qadoqqa yozilgan narx qadoqdagi songa bo'linadi."""
    kurs = kurs or TAXMINIY_KURS
    kelish, sotish = dict.fromkeys(Valyuta.values, NOL), dict.fromkeys(Valyuta.values, NOL)
    kirmagan, shubhali = 0, []
    for m in Mahsulot.objects.filter(faol=True, qoldiq__gt=0):
        narx_som = m.narx * kurs if m.dollarmi else m.narx
        if narx_som * m.qoldiq > SHUBHALI:
            shubhali.append(m)
            continue
        sotish[m.valyuta] += m.narx * m.qoldiq
        birlik, qadoqdan, _ = birlik_tannarxi(m, narx_som, kurs)
        if birlik is None:
            kirmagan += 1
            continue
        narx = m.kelish_narxi / m.olish_miqdori if qadoqdan else m.kelish_narxi
        kelish[m.kelish_valyutasi or m.valyuta] += narx * m.qoldiq
    return {"kelish": kelish, "sotish": sotish, "kirmagan": kirmagan, "shubhali": shubhali}


def yaqinlashganlar():
    """Chizig'iga yetgan yoki 3 birlikkacha qolgan tovarlar, eng tanqisi birinchi."""
    bolgan = Exists(OmborHarakati.objects.filter(mahsulot=OuterRef("pk")))
    return (Mahsulot.objects.filter(Q(qoldiq__gt=0) | bolgan, faol=True, chegara__isnull=False,
                                    qoldiq__lte=F("chegara") + YAQIN)
            .order_by(F("qoldiq") - F("chegara"), "nom"))


def _nom(matn):
    return sms_harf(matn)[:NOM_UZUNLIK].strip(" ,.-/(")


def _pul(som, dollar):
    # Tiyin SMSda kerak emas; dollar sentgacha
    return summa_matni(som.quantize(Decimal("1")), dollar.quantize(SENT)) or "0 so'm"


def _butun(d):
    return f"{d:,.0f}".replace(",", " ")


def _royxat(bosh, qismlar, jami, soni):
    if not soni or not qismlar:
        return ""
    qolgani = jami - min(soni, len(qismlar))
    return bosh + "; ".join(qismlar[:soni]) + (f" va yana {qolgani} ta" if qolgani else "")


def hisobot_matni(bugun, kurs=None):
    kunlar = kunlik_tushum(min(bugun - timedelta(days=6), bugun.replace(day=1)), bugun)
    davr = lambda dan: yigindi(q for k, q in kunlar.items() if k >= dan)
    kun, hafta, oy = davr(bugun), davr(bugun - timedelta(days=6)), davr(bugun.replace(day=1))
    bosh = [f"{brend.QISQA} hisobot {bugun:%d.%m.%Y}",
            f"Bugungi savdo: {_pul(kun['som'], kun['dollar'])} ({kun['soni']} chek)",
            f"7 kunlik: {_pul(hafta['som'], hafta['dollar'])}",
            f"Shu oy: {_pul(oy['som'], oy['dollar'])}"]
    if kurs:
        f_kun, f_oy = (hisobla(dan, bugun, kurs)["foyda"] for dan in (bugun, bugun.replace(day=1)))
        bosh.append(f"Sof foyda (taxminan): bugun {_butun(f_kun)}, shu oy {_butun(f_oy)} so'm")

    pul = ombor_puli(kurs)
    ombor = [f"Ombor kelish narxida: {_pul(pul['kelish']['som'], pul['kelish']['dollar'])}"
             + (f" (narxi noaniq {pul['kirmagan']} ta tovarsiz)" if pul["kirmagan"] else ""),
             f"Ombor sotish narxida: {_pul(pul['sotish']['som'], pul['sotish']['dollar'])}"]
    if pul["shubhali"]:
        ombor.append("Qoldig'i xatoga o'xshaydi, hisobga kirmadi: kod " + ", ".join(m.kod for m in pul["shubhali"][:ROYXAT]))

    yaqin = list(yaqinlashganlar())
    kam = [f"{_nom(m.nom) or m.kod} - "
           + (f"{tekis_matn(m.qoldiq)} {sms_harf(m.birlik)}" if m.qoldiq > 0 else "tugadi") for m in yaqin]
    if yaqin:
        kam_soni = f"Kam qolgan tovarlar: {len(yaqin)} ta"
    elif Mahsulot.objects.filter(faol=True, chegara__isnull=False).exists():
        kam_soni = "Kam qolgan tovarlar: yo'q"
    else:
        kam_soni = "Kam qolgan tovarlar: chiziq qo'yilmagan"

    qarz = {pk: (s.quantize(SENT), d.quantize(SENT)) for pk, (s, d) in qarzi_borlar().items()}
    qarz = {pk: q for pk, q in qarz.items() if any(q)}
    tartib = sorted(qarz, key=lambda pk: -(qarz[pk][0] + qarz[pk][1] * (kurs or TAXMINIY_KURS)))
    odamlar = Qarzdor.objects.in_bulk(tartib[:ROYXAT])
    qarzdorlar = [f"{_nom(odamlar[pk].toliq_ism)} {_pul(*qarz[pk])}"
                  for pk in tartib[:ROYXAT]]
    qarz_soni = (f"Qarzdorlar: {len(qarz)} ta, jami "
                 + _pul(sum((s for s, _ in qarz.values()), NOL), sum((d for _, d in qarz.values()), NOL))
                 if qarz else "Qarzdorlar: yo'q")

    top = [_nom(t["m"].nom) for t in kop_sotilgan(bugun, bugun, soni=3)]
    # Sig'maguncha ro'yxatlar qisqaradi; sonlarning o'zi hech qachon tushib qolmaydi
    for soni in range(ROYXAT, -1, -1):
        qatorlar = [*bosh, _royxat("Ko'p sotildi: ", top, min(len(top), soni), soni), *ombor,
                    kam_soni + _royxat(": ", kam, len(yaqin), soni),
                    qarz_soni + _royxat(": ", qarzdorlar, len(qarz), soni)]
        matn = "\n".join(q for q in qatorlar if q)
        if len(matn) <= UZUNLIK:
            break
    return matn
