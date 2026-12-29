"""Yakuniy summa tovarlar yig'indisidan kam bo'lsa — yopishdan oldin tasdiq so'raladi.

Server sahifadan kelgan «Jami» ga ko'r-ko'rona ishonmaydi: chek boshqa oynada yoki kompyuterda ham
ochiq bo'lsa, keyin qo'shilgan tovar eski sahifadagi «Jami» ga kirmay qoladi — ombordan ayiriladi,
puli esa yozilmaydi. Kassir chegirma berganini tasdiqlasa, chegirma hujjat izohiga yoziladi.
"""
from decimal import Decimal, ROUND_HALF_UP

from django.shortcuts import render

from qarz.templatetags.xozmag import pul, tekis

from .hisob import hisobla, qator_puli

NOL = Decimal("0")
# So'mlik tovarga dollar (yoki aksincha) to'lansa kurs bo'yicha shuncha so'mgacha farq — yaxlitlash
YAXLITLASH = Decimal("1000")


def kami(hisob, jami, jami_dollar, kurs):
    """Yozilgan summa tovarlar yig'indisidan qancha kam: (so'm, dollar). Kam bo'lmasa (0, 0)."""
    som, dollar = hisob["som"] - jami, hisob["dollar"] - jami_dollar
    if kurs > 0 and (som < 0 < dollar or dollar < 0 < som):
        farq = (som + dollar * kurs).quantize(Decimal("1"), rounding=ROUND_HALF_UP)
        return (farq, NOL) if farq > YAXLITLASH else (NOL, NOL)
    return max(som, NOL), max(dollar, NOL)


def matn(som, dollar):
    return " va ".join([f"{pul(som)} so'm"] * (som > 0) + [f"{tekis(dollar)} $"] * (dollar > 0))


def tekshir(request, hujjat, jami, jami_dollar, kurs, orqaga):
    """(javob, izoh): `javob` — tasdiq sahifasi yoki None; `izoh` — tasdiqlangan chegirma matni.

    Yopish tranzaksiyasi ichida chaqiriladi: tekshiruvdan keyin savatga tovar tushib qolmaydi.
    """
    qatorlar = list(hujjat.qatorlar.all())
    hisob = hisobla(qatorlar)
    kam = kami(hisob, jami, jami_dollar, kurs)
    if not any(kam):
        return None, ""
    # Tasdiq aynan shu savat va shu summaga: orada tovar qo'shilsa yana so'raladi
    tasdiq = "|".join(f"{x.normalize():f}" for x in (hisob["som"], hisob["dollar"], jami, jami_dollar))
    if request.POST.get("chegirma") == tasdiq:
        return None, f"Chegirma {matn(*kam)}"
    for q in qatorlar:
        q.puli = None if q.narx is None else matn(*((qator_puli(q), NOL) if q.valyuta == "som"
                                                    else (NOL, qator_puli(q))))
    return render(request, "chegirma_tasdiq.html", {
        "hujjat": hujjat, "qatorlar": qatorlar, "orqaga": orqaga, "tasdiq": tasdiq,
        "tovarlar": matn(hisob["som"], hisob["dollar"]), "yozilgan": matn(jami, jami_dollar), "kam": matn(*kam),
        "maydonlar": [(k, v) for k, v in request.POST.items() if k not in ("csrfmiddlewaretoken", "chegirma")],
    }), ""
