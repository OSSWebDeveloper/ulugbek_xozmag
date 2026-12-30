"""Ombor qoldig'ini o'zgartiruvchi umumiy amallar.

Qarz ham, naqd sotuv ham shu funksiyalardan foydalanadi — qoldiq bir joyda
o'zgaradi va har bir o'zgarish tarixga yoziladi.
"""
from collections import Counter, namedtuple
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

from django.core.cache import cache
from django.db import transaction
from django.utils import timezone

from .models import HarakatTuri, Mahsulot, OmborHarakati


class OmborXatosi(Exception):
    """Ombordagi qoldiq yetmaganda ko'tariladi."""


def tozala(qiymat):
    """Kiritilgan matnni songa tayyorlaydi.

    Maydonlarda son chiroyli ko'rinadi — «12 800», «250 000» — shuning uchun
    ajratuvchi bo'shliqlar (oddiy va uzilmas) olib tashlanadi, vergul esa
    nuqtaga aylantiriladi: do'konda kasr vergul bilan yoziladi.
    """
    matn = "" if qiymat is None else str(qiymat)
    for bosh in (" ", " ", " ", "	"):
        matn = matn.replace(bosh, "")
    return matn.replace(",", ".").strip()


# Bazadagi maydonlarga sig'adigan chegaralar (max_digits): undan kattasi server xatosi berardi
MIQDOR_CHEGARA, SOM_CHEGARA, DOLLAR_CHEGARA = Decimal(10) ** 9, Decimal(10) ** 12, Decimal(10) ** 10


def _oqi(matn, nom, aniqlik, chegara):
    try:
        son = Decimal(matn)
    except (InvalidOperation, AttributeError, TypeError):
        return None, f"{nom} xato kiritildi."
    if not son.is_finite():         # «NaN», «Infinity»
        return None, f"{nom} xato kiritildi."
    if abs(son) >= chegara:
        return None, f"{nom} juda katta."
    return son.quantize(Decimal(aniqlik), rounding=ROUND_HALF_UP), None


def songa(qiymat, nom):
    """Matnni miqdorga (3 kasr xona) aylantiradi. (son, xato_matni) qaytaradi."""
    son, xato = _oqi(tozala(qiymat), nom, "0.001", MIQDOR_CHEGARA)
    if xato:
        return None, xato
    if son <= 0:
        return None, f"{nom} noldan katta bo'lishi kerak."
    return son, None


def pulga(qiymat, nom, chegara=SOM_CHEGARA):
    """Pul maydonini o'qiydi. Bo'sh bo'lsa 0, manfiy bo'lsa xato.

    `songa()` dan farqi: bu yerda bo'sh qoldirish mumkin — chekda faqat so'm
    yoki faqat dollar bo'lishi mumkin, ikkinchisi bo'sh turadi.
    """
    matn = tozala(qiymat)
    if not matn:
        return Decimal("0"), None
    son, xato = _oqi(matn, nom, "0.01", chegara)
    if xato:
        return None, xato
    if son < 0:
        return None, f"{nom} manfiy bo'lmaydi."
    return son, None


# `eski` — bank kursi bugungi bo'lmasa uning sanasi (ekranda ko'rsatiladi), aks holda None
Kurs = namedtuple("Kurs", "qiymat manba eski", defaults=[None])


def qolda_yozilgan_kurs():
    """Oxirgi marta hujjatga qo'lda yozilgan kurs.

    Modellar shu yerda import qilinadi — ombor ilovasi qarz va sotuvga
    bog'lanib qolmasin.
    """
    from qarz.models import Qarz
    from sotuv.models import Sotuv

    oxirgilar = []
    for model in (Qarz, Sotuv):
        hujjat = model.objects.filter(kurs__gt=0).order_by("-sana").first()
        if hujjat:
            oxirgilar.append((hujjat.sana, hujjat.kurs))
    return max(oxirgilar)[1] if oxirgilar else None


def oxirgi_kurs():
    """Kassada tayyor turadigan dollar kursi.

    Avval Markaziy bank kursi olinadi — klient shuni so'radi: har kuni 9:00 da
    yangilanadi, olib bo'lmasa oxirgisi sanasi bilan turadi. Bankdan hali hech
    narsa olinmagan bo'lsa oxirgi marta qo'lda yozilgan kurs qoladi. Ikkalasi
    ham bo'lmasa maydon bo'sh turadi, kassir o'zi yozadi.

    `Kurs(qiymat, manba, eski)` yoki None qaytaradi — manba ekranda ko'rsatiladi.
    """
    from .markaziy_bank import bank_kursi

    bank = bank_kursi()
    if bank:
        if bank.sana == timezone.localdate():
            return Kurs(bank.kurs, "Markaziy bank kursi")
        return Kurs(bank.kurs, f"Markaziy bank kursi, {bank.sana:%d.%m.%Y}", bank.sana)

    qolda = qolda_yozilgan_kurs()
    if qolda:
        return Kurs(qolda, "oxirgi yozilgan kurs")
    return None


def qaytarishni_oqi(post, qator):
    """Qaytarib berish formasini o'qiydi.

    Qaytarish to'liq bo'lmasligi mumkin: 20 qop sementning 5 tasi qaytishi
    ham normal. Shuning uchun miqdor sotilganidan oshmasligi tekshiriladi.
    Pul so'm va dollarda alohida yoziladi — boshqa joydagidek qo'lda.

    (miqdor, summa, summa_dollar, xato) qaytaradi.
    """
    from .models import tekis_matn

    miqdor, xato = songa(post.get("miqdor"), "Qaytarilgan miqdor")
    if xato:
        return None, None, None, xato
    if miqdor > qator.qolgan_miqdor:
        return None, None, None, (
            f"Bunchasi sotilmagan: ko'pi bilan {tekis_matn(qator.qolgan_miqdor)} "
            f"{qator.birlik} qaytarish mumkin."
        )

    summa, xato = pulga(post.get("summa"), "Qaytarilgan pul (so'm)")
    if xato:
        return None, None, None, xato

    summa_dollar, xato = pulga(post.get("summa_dollar"), "Qaytarilgan pul (dollar)", DOLLAR_CHEGARA)
    if xato:
        return None, None, None, xato

    return miqdor, summa, summa_dollar, None


def qaytarish_takrormi(post, qator):
    """Sahifa ochilgandan beri shu qatordan qaytarish yozilgan bo'lsa — aytiladigan gap, bo'lmasa "".

    Tugma ikki bosilsa yoki so'rov qayta ketsa tovar va pul ikki marta qaytmasin. Eski
    sahifalarda maydon yo'q — ular avvalgidek o'tadi.
    """
    from qarz.templatetags.xozmag import qaytish

    eski = post.get("eski_qaytarilgan")
    if eski is None or eski == f"{qator.qaytarilgan:f}":
        return ""
    return (f"Bu qaytarish allaqachon yozilgan — {qator.mahsulot_nomi}: {qaytish(qator)}."
            + (" Yana qaytsa, miqdorini qaytadan yozing." if qator.qolgan_miqdor > 0 else ""))


def qaytarish_ogohi(qator, miqdor, summa, summa_dollar, kurs, puli_bor=True):
    """Pul yozilmagan yoki tovar narxidan ko'p bo'lsa — ogohlantirish matni, bo'lmasa "".

    `puli_bor` — hujjatda qaytarsa bo'ladigan pul qolgan.

    Taqiq emas: savdolashib ro'yxatdagidan qimmatroq sotilgan bo'lishi mumkin. Narxi yozilmagan
    qator va kursi noma'lum aralash pul solishtirilmaydi.
    """
    from qarz.templatetags.xozmag import pul, tekis

    if summa <= 0 and summa_dollar <= 0:
        return ("Qaytariladigan pul yozilmagan: tovar omborga qaytadi, lekin mijozning puli ham, "
                "qarzi ham o'zgarmaydi.") if puli_bor else ""
    if not qator.narx:
        return ""
    dollarmi = qator.valyuta == "dollar"
    pul_shu, pul_boshqa = (summa_dollar, summa) if dollarmi else (summa, summa_dollar)
    if pul_boshqa > 0:
        if not kurs:
            return ""
        pul_shu += pul_boshqa / kurs if dollarmi else pul_boshqa * kurs
    narxi = qator.narx * miqdor
    if pul_shu <= narxi + (Decimal("0.01") if dollarmi else 1):
        return ""
    yoz = (lambda s: f"{tekis(s.quantize(Decimal('0.01')))} $") if dollarmi else (lambda s: f"{pul(s)} so'm")
    return (f"Pul tovar narxidan ko'p: {tekis(miqdor)} {qator.birlik} narxi {yoz(narxi)}, "
            f"siz {yoz(pul_shu)} qaytaryapsiz.")


def summalarni_oqi(post, nomi="Jami", majburiy=True):
    """Kassadagi so'm / dollar / kurs maydonlarini o'qiydi.

    So'm va dollar **qo'shilmaydi** — ikkalasi alohida yoziladi. Bittasi
    to'ldirilsa yetadi; dollar yozilgan bo'lsa o'sha kungi kurs ham so'raladi,
    chunki keyin bu summa qaysi kursda olingani kerak bo'ladi.

    `majburiy=False` — ikkala maydon ham bo'sh qolishi mumkin. Naqd sotuvda
    pulning hammasi qarzga yozilsa shunday bo'ladi: kassaga hech narsa
    tushmaydi, summa qarz hujjatiga o'tadi.

    (jami, jami_dollar, kurs, xato) qaytaradi.
    """
    jami, xato = pulga(post.get("jami"), f"{nomi} (so'm)")
    if xato:
        return None, None, None, xato

    jami_dollar, xato = pulga(post.get("jami_dollar"), f"{nomi} (dollar)", DOLLAR_CHEGARA)
    if xato:
        return None, None, None, xato

    kurs, xato = pulga(post.get("kurs"), "Dollar kursi", DOLLAR_CHEGARA)
    if xato:
        return None, None, None, xato

    if majburiy and jami <= 0 and jami_dollar <= 0:
        return None, None, None, f"{nomi} summasini yozing — so'mda yoki dollarda."
    if jami_dollar > 0 and kurs <= 0:
        return None, None, None, "Dollar summasi yozildi — o'sha kungi kursni ham yozing."
    return jami, jami_dollar, kurs, None


def qoldiqni_ozgartir(mahsulot, farq, **maydonlar):
    """Qoldiqqa `farq` ni qo'shadi va bazaga aniq (3 xonali) son yozadi.

    `F("qoldiq") - miqdor` ishlatilmaydi: SQLite uni suzuvchi nuqtada hisoblaydi va 0,3 − 0,1 dan
    0,2 emas, 0,19999999999999998 qoladi — ekranda 0,2 turadi, lekin uni sotib bo'lmaydi.
    `mahsulot` shu tranzaksiyaning o'zida o'qilgan bo'lsin.
    """
    mahsulot.qoldiq = (mahsulot.qoldiq + farq).quantize(Decimal("0.001"))
    for maydon, qiymat in maydonlar.items():
        setattr(mahsulot, maydon, qiymat)
    mahsulot.save(update_fields=["qoldiq", *maydonlar])


@transaction.atomic
def ayir(mahsulot_id, miqdor, izoh):
    """Ombordan tovar ayiradi. Qoldiq yetmasa OmborXatosi ko'tariladi."""
    mahsulot = Mahsulot.objects.select_for_update().get(pk=mahsulot_id)
    if miqdor > mahsulot.qoldiq:
        raise OmborXatosi(
            f"Omborda yetarli emas. {mahsulot.nom}: "
            f"{mahsulot.qoldiq_son} {mahsulot.birlik} qoldi."
        )
    qoldiqni_ozgartir(mahsulot, -miqdor)
    OmborHarakati.objects.create(
        mahsulot=mahsulot, tur=HarakatTuri.CHIQIM, miqdor=miqdor, izoh=izoh,
    )
    return mahsulot


@transaction.atomic
def hujjatga_qosh(qatorlar, mahsulot, miqdor, izoh):
    """Tovarni savatga qo'shadi. Ombor faqat yakunlashda kamayadi.

    Bir xil tovar ikkinchi qator bo'lib tushmaydi — mavjud qatorning miqdori
    oshadi: skaner bilan uchta rozetka o'qilsa chekda «Rozetka 3 dona» turadi.
    `qatorlar` — hujjatning qatorlar menejeri (`sotuv.qatorlar`,
    `qarz.qatorlar`). Qoldiq yetmasa OmborXatosi — hech narsa yozilmaydi.
    Qo'shilgan (yoki kattalashgan) qatorni qaytaradi.
    """
    document = type(qatorlar.instance).objects.select_for_update().get(pk=qatorlar.instance.pk)
    if document.yakunlangan or getattr(document, 'bekor_qilingan', False):
        raise OmborXatosi('Hujjat allaqachon yopilgan.')
    mahsulot.refresh_from_db()
    if not mahsulot.faol:
        raise OmborXatosi(f"{mahsulot.nom} ombordan yashirilgan — avval faollashtiring.")
    qator = qatorlar.filter(mahsulot=mahsulot).first()
    yangi = miqdor + (qator.miqdor if qator else 0)
    if yangi > mahsulot.qoldiq:
        raise OmborXatosi(f'Omborda yetarli emas. {mahsulot.nom}: {mahsulot.qoldiq_son} {mahsulot.birlik} qoldi.')
    if qator is None:
        return qatorlar.create(mahsulot=mahsulot, miqdor=miqdor)
    qator.miqdor += miqdor
    qator.save(update_fields=["miqdor"])
    return qator


@transaction.atomic
def qaytar(mahsulot_id, miqdor, izoh, tur=HarakatTuri.KIRIM):
    """Tovarni omborga qaytaradi.

    Ikki holatda ishlatiladi: qator o'chirilganda (oddiy kirim) va mijoz
    tovarni qaytarib berganda (`HarakatTuri.QAYTARISH`) — tarixda ikkisi
    ajralib tursin, do'kon nima qaytganini ko'rishi kerak.
    """
    mahsulot = Mahsulot.objects.select_for_update().get(pk=mahsulot_id)
    qoldiqni_ozgartir(mahsulot, miqdor)
    OmborHarakati.objects.create(
        mahsulot=mahsulot, tur=tur, miqdor=miqdor, izoh=izoh,
    )
    return mahsulot


@transaction.atomic
def qator_miqdorini_qoy(qator, yangi, eski, izoh):
    """Ochiq savat miqdori o'zgaradi; ombor o'zgarmaydi."""
    relation = 'sotuv' if hasattr(qator, 'sotuv_id') else 'qarz'
    document = getattr(qator, relation)
    document = type(document).objects.select_for_update().get(pk=document.pk)
    if document.yakunlangan or getattr(document, 'bekor_qilingan', False):
        raise OmborXatosi('Hujjat allaqachon yopilgan.')
    qator = type(qator).objects.select_for_update().get(pk=qator.pk)
    if qator.miqdor != eski:
        raise OmborXatosi("Qator miqdori o‘zgargan. Sahifani yangilab qayta kiriting.")
    mahsulot = Mahsulot.objects.get(pk=qator.mahsulot_id)
    # Kamaytirish doim mumkin: savat turganda tovarni boshqa kassa sotib qo'ygan bo'lishi mumkin
    if yangi > mahsulot.qoldiq and yangi > qator.miqdor:
        raise OmborXatosi(f'Omborda yetarli emas: {mahsulot.nom} — {mahsulot.qoldiq_son} {mahsulot.birlik} bor.')
    qator.miqdor = yangi
    qator.save(update_fields=['miqdor'])
    return qator


def hujjatni_ayir(hujjat):
    """Yakunlash tranzaksiyasi ichida barcha qatorlarni birga ayiradi."""
    for qator in hujjat.qatorlar.order_by('mahsulot_id', 'pk'):
        ayir(qator.mahsulot_id, qator.miqdor, f'{hujjat._meta.verbose_name} #{hujjat.pk}: yakunlandi')


# ---------- Kassadagi tovar tanlash oynasi ----------

OYNA_KALITI = 'kassa_oyna_tartibi'
OYNA_SONI = 60       # oynada darrov ko'rinadigan kartalar (eng ko'p sotiladiganlari)
QIDIRUV_SONI = 30    # qidiruvda serverdan keladigan natijalar


def oyna_tovarlari():
    """Tovar tanlash oynasidagi kartalar — eng ko'p sotiladigan 60 tasi.

    Omborda 10 000 dan ortiq tovar bor (Excel'dan keladi): hammasini sahifaga
    chizsak kassa 10 soniyada ochilardi. Qolgani qidiruv orqali serverdan
    keladi (`/ombor/tovar-qidir/`), kod va skaner esa avvalgidek `/ombor/kod/`.
    """
    from django.db.models import Count
    # Avval faqat sotuv/qarz qatorlari sanaladi (indeksdan), keyin kerakli tovarlargina o'qiladi:
    # pastdagi so'rov har safar butun omborni diskdan o'qiydi va hostda kassani sekinlashtirardi.
    # Qaysi tovar ko'p sotilishi kun davomida deyarli o'zgarmaydi: faqat shu tartib 10 daqiqa
    # eslab turiladi, qoldiq va narx har safar bazadan yangi olinadi.
    tartib = cache.get(OYNA_KALITI)
    if tartib:
        topilgan = Mahsulot.objects.filter(faol=True).in_bulk(tartib)
        if len(topilgan) >= OYNA_SONI:
            return [topilgan[pk] for pk in tartib if pk in topilgan][:OYNA_SONI]
    sonlar = Counter()
    for nom in ("sotuv_qatorlari", "qarz_qatorlari"):
        qator = Mahsulot._meta.get_field(nom).related_model
        sonlar.update(dict(qator.objects.order_by().values_list("mahsulot_id").annotate(n=Count("pk"))))
    if len(sonlar) >= OYNA_SONI:
        chegara = sonlar.most_common(OYNA_SONI)[-1][1]
        topilgan = list(Mahsulot.objects.filter(
            faol=True, pk__in=[pk for pk, n in sonlar.items() if n >= chegara]))
        if len(topilgan) >= OYNA_SONI:
            topilgan.sort(key=lambda m: (-sonlar[m.pk], m.nom))
            # Bir nechtasi yashirilsa ham 60 ta chiqsin
            cache.set(OYNA_KALITI, [m.pk for m in topilgan[:OYNA_SONI + 20]], 600)
            return topilgan[:OYNA_SONI]
    # Sotilgan tovar hali kam (yangi do'kon) — qolgani nomi bo'yicha to'ldiriladi
    return list(Mahsulot.objects.filter(faol=True)
                .annotate(sotilgan=Count("sotuv_qatorlari", distinct=True)
                          + Count("qarz_qatorlari", distinct=True))
                .order_by("-sotilgan", "nom")[:OYNA_SONI])


def karta_malumoti(m):
    """Oynadagi kartaning `data-*` qiymatlari — JS server javobidan ham shu kartani yasaydi."""
    from qarz.templatetags.xozmag import narxi, tekis
    return {
        "id": m.pk, "nom": m.nom, "kod": m.kod, "qisqa": m.qisqa_kod,
        "qoldiq": tekis(m.qoldiq), "birlik": m.birlik, "ikkinchi": m.qadoq_matni,
        "valyuta": m.valyuta_belgisi, "narx": narxi(m), "yoq": m.qoldiq <= 0,
    }
