"""Sof foyda: sotilgan mol puli − o'sha molning kelish narxi.

Tovarning bir qismi so'mda, bir qismi dollarda keladi, shuning uchun bu hisob
kurs bilan qilinadi: dollarlik kelish narxi ham, dollarda olingan pul ham
oynada yozilgan bitta kurs bo'yicha so'mga aylantiriladi. Saytning qolgan
joyida so'm va dollar avvalgidek alohida yuradi.

* Tushum — chekning haqiqiy (savdolashilgan) summasi, qarzga yozilgani bilan:
  mol ketgan, foydasi ham o'sha kunniki. Qarz undiruvi qo'shilmaydi.
* Qaytarilgan tovar va uning puli ikkala tomondan ham ayriladi.
* Kelish narxi — tovarning hozirgi kelish narxi (chekda saqlanmaydi).
* Excel'dan kelgan bazada ba'zi tovarlarning kelish narxi butun pachka yoki
  rulon uchun yozilgan. Bunday narx qadoqdagi songa bo'linadi.
* Kelish narxi yo'q yoki sotuv narxiga umuman to'g'ri kelmaydigan tovar hisobga
  kirmaydi: tushumdagi ulushi ham chiqariladi va ekranda alohida aytiladi.
  Qadoqlab olinadigan, sotuv narxi yo'q tovar ham shunday: kelish narxi
  qadoqnikimi yoki bittasinikimi, solishtirib bilib bo'lmaydi.
"""
import re
from collections import defaultdict
from datetime import datetime, time, timedelta
from decimal import Decimal

from django.shortcuts import render
from django.utils import timezone

from ombor.models import Mahsulot, Valyuta
from ombor.xizmat import tozala
from qarz.models import Qarz, QarzQator

from .hisobot import davr_sotuvlari
from .models import SotuvQator

NOL = Decimal("0")
# Kelish narxi / sotuv narxi shu oraliqdan chiqsa — narx xato yoki butun qadoqniki
ENG_KAM, ENG_KOP = Decimal("0.1"), Decimal("1.5")
# Qadoqqa bo'lingandan keyin shu oraliqqa tushsa — haqiqatan qadoq narxi ekan
QADOQ_KAM, QADOQ_KOP = Decimal("0.3"), Decimal("1.1")
ROYXAT = 100


def _somda(summa, valyuta, kurs):
    return summa * kurs if valyuta == Valyuta.DOLLAR else summa


def birlik_tannarxi(m, narx, kurs):
    """1 sotuv birligining kelish narxi so'mda. (tannarx | None, qadoqdanmi, sabab)"""
    if m.kelish_narxi is None:
        return None, False, "kelish narxi yozilmagan"
    kelish = _somda(m.kelish_narxi, m.kelish_valyutasi or m.valyuta, kurs)
    if not narx:
        if m.ikki_birlikmi and m.olish_miqdori > 1:     # solishtiradigan narx yo'q
            return None, False, "sotuv narxi yozilmagan: kelish narxi butun qadoqnikimi, bilib bo'lmaydi"
        return kelish, False, ""
    if ENG_KAM <= kelish / narx < ENG_KOP:
        return kelish, False, ""
    if kelish >= narx * ENG_KOP and m.ikki_birlikmi and m.olish_miqdori > 1:
        bolingan = kelish / m.olish_miqdori
        if QADOQ_KAM <= bolingan / narx <= QADOQ_KOP:
            return bolingan, True, ""
    return None, False, "kelish narxi sotuv narxiga to'g'ri kelmaydi"


def davr_hujjatlari(boshlanish, tugash):
    """Davrda mol ketgan hujjatlar: (cheklar, chekdan tashqari qarzlar)."""
    dan = timezone.make_aware(datetime.combine(boshlanish, time.min))
    gacha = timezone.make_aware(datetime.combine(tugash + timedelta(days=1), time.min))
    # Qatorsiz qarz — Excel'dan ko'chirilgan eski balans, savdo emas
    qarzlar = Qarz.objects.filter(yakunlangan=True, sotuv=None, qatorlar__isnull=False,
                                  sana__gte=dan, sana__lt=gacha).distinct()
    return davr_sotuvlari(boshlanish, tugash), qarzlar


def _hujjatlar(boshlanish, tugash):
    """Davrdagi cheklar va alohida qarz hujjatlari: (qatorlar, {pk: (so'm, dollar)})."""
    sotuvlar, qarzlar = davr_hujjatlari(boshlanish, tugash)
    summalar = {s.pk: [s.sof_jami, s.sof_jami_dollar] for s in sotuvlar}
    for q in Qarz.objects.filter(sotuv__in=sotuvlar, yakunlangan=True):
        summalar[q.sotuv_id][0] += q.sof_jami
        summalar[q.sotuv_id][1] += q.sof_jami_dollar
    yield SotuvQator.objects.filter(sotuv__in=sotuvlar), "sotuv_id", summalar

    yield (QarzQator.objects.filter(qarz__in=qarzlar), "qarz_id",
           {q.pk: [q.sof_jami, q.sof_jami_dollar] for q in qarzlar})


def hisobla(boshlanish, tugash, kurs):
    tushum = tannarx = chiqarilgan = NOL
    cheklar = 0
    qadoqli, kirmagan = {}, {}
    for qatorlar, ota, summalar in _hujjatlar(boshlanish, tugash):
        guruh = defaultdict(list)
        for q in qatorlar:
            guruh[getattr(q, ota)].append(q)
        tovarlar = {m.pk: m for m in Mahsulot.objects.filter(
            pk__in=qatorlar.values("mahsulot_id"))}
        cheklar += len(summalar)
        for pk, (som, dollar) in summalar.items():
            jami = som + dollar * kurs
            hammasi = kirgan = NOL
            narxsiz = False     # narxi umuman yo'q tovar: ulushini nisbatdan bilib bo'lmaydi
            for q in guruh[pk]:
                m, miqdor = tovarlar[q.mahsulot_id], q.qolgan_miqdor
                if miqdor <= 0:
                    continue
                if q.narx:
                    narx = _somda(q.narx, q.valyuta, kurs)
                else:
                    narx = _somda(m.narx, m.valyuta, kurs)
                birlik, qadoqdan, sabab = birlik_tannarxi(m, narx, kurs)
                qiymat = (narx or birlik or NOL) * miqdor
                hammasi += qiymat
                if birlik is None:
                    kirmagan[m.pk] = (m, sabab)
                    narxsiz = narxsiz or not qiymat
                    continue
                if qadoqdan:
                    qadoqli[m.pk] = (m, birlik)
                kirgan += qiymat
                tannarx += birlik * miqdor
            # Savdolashilgan summa tovarlarga ro'yxatdagi narxi nisbatida bo'linadi
            if guruh[pk] and kirgan == hammasi:
                ulush = jami
            else:
                ulush = jami * kirgan / hammasi if hammasi else NOL
            if narxsiz:
                # Hisobga kirganlar o'z narxidan ortiq olmaydi, qolgani chiqariladi
                ulush = min(ulush, kirgan)
            tushum += ulush
            chiqarilgan += jami - ulush
    foyda = tushum - tannarx
    return {
        "cheklar": cheklar, "tushum": tushum, "tannarx": tannarx, "foyda": foyda,
        "foiz": foyda * 100 / tushum if tushum else None,
        "chiqarilgan": chiqarilgan,
        "kirmagan": sorted(kirmagan.values(), key=lambda x: x[0].nom)[:ROYXAT],
        "kirmagan_soni": len(kirmagan),
        "qadoqli": sorted(qadoqli.values(), key=lambda x: x[0].nom)[:ROYXAT],
        "qadoqli_soni": len(qadoqli),
    }


def kursni_oqi(matn):
    """Yozilgan dollar kursi; noto'g'ri bo'lsa None."""
    kurs = tozala(matn)
    # Faqat oddiy son: Decimal «NaN» va «1e99» ni ham qabul qiladi
    if not re.fullmatch(r"\d{1,6}(\.\d{1,4})?", kurs, re.ASCII):
        return None
    return Decimal(kurs) or None


def natija(request):
    """«Sof foyda» oynasidagi natija bo'lagi (static/js/foyda.js chaqiradi)."""
    try:
        dan, gacha = (datetime.strptime(request.GET.get(k, ""), "%Y-%m-%d").date()
                      for k in ("dan", "gacha"))
    except ValueError:
        return render(request, "sotuv/foyda_natija.html",
                      {"xato": "Boshlanish va tugash sanasini tanlang."}, status=400)
    kurs = kursni_oqi(request.GET.get("kurs"))
    if kurs is None:
        return render(request, "sotuv/foyda_natija.html",
                      {"xato": "Dollar kursini to'g'ri yozing, masalan 12 000."}, status=400)
    if gacha < dan:
        dan, gacha = gacha, dan
    return render(request, "sotuv/foyda_natija.html",
                  {"dan": dan, "gacha": gacha, "kurs": kurs, **hisobla(dan, gacha, kurs)})
