"""PDF nakladnoy bo'yicha kirim: tovarni topish, qoralama, qo'llash, bekor qilish.

Tovar uch bosqichda topiladi:
  1. shu yetkazib beruvchining shu nomiga oldin xodim tanlagan tovar (eslab qolinadi);
  2. nomi bir xil tovar (harf katta-kichikligi, tinish belgisi, kirill/lotin,
     so'zlar tartibi hisobga olinmaydi; sonlari aynan bir xil bo'lishi shart);
  3. topilmasa — o'xshashlari **taklif** qilinadi, lekin o'zi tanlanmaydi: noto'g'ri tovarga
     tushgan kirimni keyin topish qiyin. Xodim bir marta tanlaydi, keyingi safar 1-bosqich ishlaydi.

Faqat son qo'shiladi, narxlarga tegilmaydi. PDF'dagi son **olish birligida** keladi, qoldiq esa
doim sotuv birligida: tovarda «1 rulon = 100 metr» yozilgan bo'lsa 3 rulon o'zi 300 metr bo'lib
qo'shiladi (`miqdorni_top`). Birligi tushunarsiz qatorgina tasdiq kutadi.

Shu hujjat qayta yuklansa **ustiga yoziladi**: faqat oldingi kirimdan farqi qo'shiladi, yangi
PDF'da yo'q tovarlar oldingidek qoladi. Boshqa hujjat yoki qo'lda kirim bilan takrorlansa
taqiqlanmaydi, sanasiga qarab ogohlantiriladi (`takrorlar`).

Muammoli tovar butun hujjatni to'xtatmaydi: o'zi tashlab ketiladi (`qator.tashlandi`), qolgani
kiradi. Hammasi jurnalga yoziladi (`OmborJurnal`).
"""
import logging
import re
from collections import defaultdict
from datetime import timedelta
from decimal import Decimal
from difflib import SequenceMatcher
from pathlib import Path

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from . import nakladnoy_pdf
from .excel import birlikni_ani
from .models import (Birlik, HarakatTuri, Mahsulot, Nakladnoy, NakladnoyQator, OmborHarakati,
                     OmborJurnal, keyingi_kod, tekis_matn)
from .xizmat import qoldiqni_ozgartir

Qator = NakladnoyQator
NOL = Decimal("0")
IZOH_BOSHI = "PDF kirim #"
INFO, OGOH = OmborJurnal.INFO, OmborJurnal.OGOH
TAKLIF_SONI = 5
ENG_KAM_OXSHASHLIK = 0.45

_KIRILL = {
    "а": "a", "б": "b", "в": "v", "г": "g", "д": "d", "е": "e", "ё": "yo", "ж": "j", "з": "z",
    "и": "i", "й": "y", "к": "k", "л": "l", "м": "m", "н": "n", "о": "o", "п": "p", "р": "r",
    "с": "s", "т": "t", "у": "u", "ф": "f", "х": "x", "ц": "ts", "ч": "ch", "ш": "sh",
    "щ": "sh", "ъ": "", "ы": "i", "ь": "", "э": "e", "ю": "yu", "я": "ya", "ў": "o", "қ": "q",
    "ғ": "g", "ҳ": "h", "×": "x", "*": "x",
}


class NakladnoyXatosi(Exception):
    pass


# ---------- Nomni solishtirish ----------

def kalit(nom):
    """'Zaglushka  Kanal «Best» 100' -> 'zaglushka kanal best 100'."""
    s = "".join(_KIRILL.get(h, h) for h in str(nom or "").lower())
    s = re.sub(r"[ʻʼ'`’‘´]", "", s)
    s = re.sub(r"(?<=\d),(?=\d)", ".", s)                    # 3,6 = 3.6
    s = re.sub(r"(?<!\d)\.|\.(?!\d)|[^\w.]+|_", " ", s)      # nuqta faqat son ichida qoladi
    # So'z va son ajratiladi: «6mm» = «6 mm», «100x75» = «100 x 75»
    return " ".join(re.findall(r"\d+(?:\.\d+)?|[^\W\d]+", s))[:200]


def _tartibsiz(k):
    """So'zlar tartibi muhim emas (kanal TETRA = TETRA kanal), sonlarniki muhim (100x75)."""
    sozlar = k.split()
    return (tuple(s for s in sozlar if s[0].isdigit()),
            tuple(sorted(s for s in sozlar if not s[0].isdigit())))


class Izlovchi:
    """Hamma tovar bir marta o'qiladi — 100 qatorli PDF ham tez tahlil qilinadi."""

    def __init__(self):
        self.tovar, self.kalitlar, self.indeks = {}, defaultdict(list), defaultdict(set)
        self.sozlar, self.tartibsiz = {}, defaultdict(list)
        for m in Mahsulot.objects.all():
            k = kalit(m.nom)
            self.tovar[m.pk] = (m, k)
            self.kalitlar[k].append(m)
            self.tartibsiz[_tartibsiz(k)].append(m)
            self.sozlar[m.pk] = set(k.split())
            for s in self.sozlar[m.pk]:
                self.indeks[s].add(m.pk)

    def aniq(self, k):
        """Nomi bir xil yagona tovar; ikkita bo'lsa — faol bittasi, bo'lmasa None."""
        bor = self.kalitlar.get(k) or self.tartibsiz.get(_tartibsiz(k), [])
        if len(bor) > 1:
            bor = [m for m in bor if m.faol]
        return bor[0] if len(bor) == 1 else None

    def _vazn(self, s):
        # Kam uchraydigan so'z (Best, Tetra) ko'p uchraydiganidan (kod, dona) muhimroq
        return 1 / (1 + len(self.indeks.get(s, ()))) ** 0.5

    def oxshashlar(self, k):
        sozlar = set(k.split())
        ball = defaultdict(float)
        for s in sozlar:
            v = self._vazn(s)
            for pk in self.indeks.get(s, ()):
                ball[pk] += v
        nomzod = sorted(ball, key=lambda pk: -ball[pk])[:60]
        natija = []
        for pk in nomzod:
            m, mk = self.tovar[pk]
            jami = sum(self._vazn(s) for s in sozlar | self.sozlar[pk])
            umumiy = ball[pk] / jami if jami else 0
            harf = SequenceMatcher(None, k, mk).ratio()
            o = 0.5 * umumiy + 0.5 * harf
            # O'lcham boshqa bo'lsa (100 va 50) — boshqa tovar, pastroq tursin
            if ({s for s in sozlar if s[0].isdigit()} !=
                    {s for s in self.sozlar[pk] if s[0].isdigit()}):
                o *= 0.8
            if o >= ENG_KAM_OXSHASHLIK:
                natija.append((o, m.faol, pk))
        natija.sort(reverse=True)
        return [pk for _, _, pk in natija[:TAKLIF_SONI]]


# ---------- Jurnal ----------

def jurnal(n, kim, yozuvlar):
    """`yozuvlar` — [(daraja, matn)]. Bazaga va shu sayt ishlayotgan kompyuterdagi faylga."""
    qatorlar = OmborJurnal.objects.bulk_create([
        OmborJurnal(nakladnoy=n if n.pk else None, hujjat=n.nomi[:200], kim=kim[:150],
                    daraja=d, matn=m[:500]) for d, m in yozuvlar])
    transaction.on_commit(lambda: _faylga(qatorlar))


def _faylga(qatorlar):
    papka = Path(settings.MALUMOT_DIR) / "loglar"
    try:
        papka.mkdir(parents=True, exist_ok=True)
        with open(papka / f"ombor_{timezone.localtime():%Y-%m}.log", "a", encoding="utf-8") as f:
            f.writelines(q.satr + "\n" for q in qatorlar)
    except OSError:             # jurnal bazada bor — fayl yozilmagani kirimni buzmasin
        logging.getLogger(__name__).exception("Ombor jurnali faylga yozilmadi")


# ---------- Miqdor ----------

# PDF'larda uchraydigan qisqartmalar (nuqta va bo'sh joysiz yoziladi)
PDF_BIRLIKLARI = {
    Birlik.DONA: {"штук", "штука", "штуки", "sht", "dn"},
    Birlik.PACHKA: {"пач", "пачка", "пачки", "пачек", "упак", "упаковка", "уп", "upak", "up", "pach"},
    Birlik.RULON: {"рул", "рулон", "рулона", "рулонов", "рулоны", "rul"},
    Birlik.QOP: {"мешок", "мешка", "мешков", "меш"},
    Birlik.QUTI: {"коробка", "коробки", "коробок", "кор"},
    Birlik.LIST: {"лист", "листа", "листов"},
    Birlik.BLOK: {"блок", "блока", "блоков"},
    Birlik.METR: {"погм", "пм", "мп", "метров", "метра"},
    Birlik.KVM: {"м2", "м²", "m2", "квм", "kvm"},
    Birlik.TONNA: {"т", "тн", "тонна", "тонн"},
}
_PDF_SOZI = {s: b.value for b, sozlar in PDF_BIRLIKLARI.items() for s in sozlar}
OLCHOVLI = (Birlik.KG, Birlik.METR, Birlik.LITR, Birlik.TONNA, Birlik.KVM)


def pdf_birligi(matn):
    """PDF'dagi birlik -> Birlik qiymati | None (yozilmagan yoki notanish)."""
    return birlikni_ani(matn) or _PDF_SOZI.get(re.sub(r"[\s./]", "", matn or "").lower())


def miqdorni_top(m, q):
    """PDF'dagi son -> (sotuv birligidagi miqdor, ogohlantirish).

    Mol olish birligida keladi, shuning uchun o'zi aylantiriladi. «шт» ham olish birligi deb
    olinadi: yetkazib beruvchilar rulon va pachkani ham «шт» deb yozadi.
    """
    miqdor, b = q.miqdor, pdf_birligi(q.birlik)
    yozilgan = q.birlik.strip()
    if m.ikki_birlikmi:
        if b == m.birlik and b != Birlik.DONA:      # «300 м» — sotuv birligida yozilgan
            return miqdor, ""
        aylangan = m.sotuvga_aylantir(miqdor, m.olish_birligi)
        if b in (m.olish_birligi, Birlik.DONA) or not yozilgan:
            return aylangan, ""
        gap = f"PDF'da «{yozilgan}», omborda {m.birlik_qoidasi} — qo'shiladigan {m.birlik} sonini tekshiring."
        return (miqdor if b in OLCHOVLI else aylangan), gap
    if yozilgan and b != m.birlik:
        return miqdor, (f"PDF'da «{yozilgan}», omborda «{m.birlik}» — miqdorni tekshiring. Tovar boshqa "
                        f"birlikda kelsa, uning sahifasida «1 … = … {m.birlik}» ni yozib qo'ying.")
    return miqdor, ""


def tovarni_qoy(q, m, moslik, koef=None):
    """Qatorga tovar biriktiradi va miqdorini hisoblaydi (saqlamaydi)."""
    q.mahsulot, q.moslik = m, moslik
    q.qoshiladi, q.ogohlantirish = miqdorni_top(m, q)
    # Oldin xodim «1 pachka = 100 dona» deb tasdiqlagan (yoki «шт» aynan dona deb tuzatgan) bo'lsa
    # shu qoladi. Faqat birligi noaniq qatorda va butun nisbatda: 40 o'rniga 33 dona kelgani bir
    # martalik tuzatish, qoida emas.
    noaniq = q.ogohlantirish or (m.ikki_birlikmi and m.olish_birligi != Birlik.DONA
                                 and pdf_birligi(q.birlik) in (Birlik.DONA, None))
    if noaniq and koef and koef == koef.to_integral_value() and (
            not m.ikki_birlikmi or koef in (1, m.olish_miqdori)):
        q.qoshiladi, q.ogohlantirish = (q.miqdor * koef).quantize(Decimal("0.001")), ""
    q.tasdiqlangan = not q.ogohlantirish


def _eslanganlar(yetkazuvchi, kalitlar):
    """{kalit: (mahsulot_id, koeffitsient)} — oxirgi qo'llangan hujjatlardan."""
    natija = {}
    for q in (Qator.objects.filter(nakladnoy__holat=Nakladnoy.QOLLANDI,
                                   nakladnoy__yetkazuvchi=yetkazuvchi, kalit__in=kalitlar,
                                   chiqarilgan=False, tasdiqlangan=True,
                                   mahsulot__isnull=False)
              .order_by("nakladnoy__qollangan", "pk")):
        natija[q.kalit] = (q.mahsulot_id, q.qoshiladi / q.miqdor)
    return natija


# ---------- Qoralama ----------

def bir_hujjat(yetkazuvchi, raqam, sana):
    """Aynan shu hujjatning (yetkazuvchi, raqam va sana bir xil) hamma yuklanganlari."""
    if not raqam:
        return Nakladnoy.objects.none()
    return Nakladnoy.objects.filter(yetkazuvchi=yetkazuvchi, raqam=raqam, hujjat_sanasi=sana)


def _oilasi(n):
    return bir_hujjat(n.yetkazuvchi, n.raqam, n.hujjat_sanasi).exclude(pk=n.pk)


def oldingi_sonlar(n):
    """{mahsulot_id: miqdor} — shu hujjat bilan oldin kirgan (bekor qilinmagan) son."""
    jami = defaultdict(Decimal)
    for ozgarish in _oilasi(n).values_list("ozgarish", flat=True):
        for pk, son in ozgarish.items():
            jami[int(pk)] += Decimal(son)
    return {pk: son for pk, son in jami.items() if son}


def ustiga_yozgan(n):
    """Shu kirimning ustiga yozilgan keyingi kirim (bo'lsa)."""
    return (_oilasi(n).filter(holat=Nakladnoy.QOLLANDI, qollangan__gt=n.qollangan).last()
            if n.qollangan else None)


def _kun(vaqt):
    return timezone.localtime(vaqt).strftime("%d.%m.%Y")


def takrorlar(n):
    """-> {qator_pk: ogohlantirish}. Shu hujjatning o'zi hisobmas — u ustiga yoziladi.

    Tovar takror deb qaraladi, agar u: shu PDF'da ikki qatorda bo'lsa; sanasi shu kungi
    boshqa PDF bilan kirim qilingan bo'lsa; yoki PDF sanasidan beri qo'lda kirim qilingan
    bo'lsa (mol kelganda xodim o'zi kiritib qo'ygan). Boshqa kungi kirimlar — odatiy hol.
    """
    qatorlar = list(n.qatorlar.filter(chiqarilgan=False, mahsulot__isnull=False)
                    .select_related("mahsulot"))
    tovarlar = {q.mahsulot_id for q in qatorlar}
    sana = n.hujjat_sanasi or n.yaratilgan
    kun = timezone.localtime(sana).replace(hour=0, minute=0, second=0, microsecond=0)

    sabab = {}
    for h in (OmborHarakati.objects.filter(mahsulot__in=tovarlar, tur=HarakatTuri.KIRIM, sana__gte=kun)
              .exclude(izoh__startswith=IZOH_BOSHI).select_related("mahsulot").order_by("sana")):
        sabab[h.mahsulot_id] = f"{_kun(h.sana)} da qo'lda {h.korinish} kirim qilingan."
    boshqa = Qator.objects.filter(
        mahsulot__in=tovarlar, chiqarilgan=False, tashlandi="", nakladnoy__holat=Nakladnoy.QOLLANDI,
        nakladnoy__hujjat_sanasi__gte=kun, nakladnoy__hujjat_sanasi__lt=kun + timedelta(days=1))
    boshqa = boshqa.exclude(nakladnoy__in=_oilasi(n))
    for q in boshqa.select_related("nakladnoy", "mahsulot").order_by("nakladnoy__qollangan"):
        sabab[q.mahsulot_id] = (f"{_kun(q.nakladnoy.hujjat_sanasi)} sanali {q.nakladnoy.nomi} bilan "
                                f"{tekis_matn(q.qoshiladi)} {q.mahsulot.birlik} kirim qilingan.")

    natija, birinchi = {}, {}
    for q in qatorlar:
        gap = [sabab[q.mahsulot_id]] if q.mahsulot_id in sabab else []
        if q.mahsulot_id in birinchi:
            gap.append(f"Shu PDF'ning {birinchi[q.mahsulot_id]}-qatorida ham bor.")
        birinchi.setdefault(q.mahsulot_id, q.tartib)
        if gap:
            natija[q.pk] = " ".join(gap)
    return natija


def fayldan_qoralama(fayl, kim=""):
    """-> (nakladnoy, yangimi). Shu hujjatning qoralamasi turgan bo'lsa o'shaning o'zi qaytadi."""
    try:
        d = nakladnoy_pdf.oqi(fayl)
    except nakladnoy_pdf.PdfXatosi as e:
        raise NakladnoyXatosi(str(e))
    sana = timezone.make_aware(d["sana"]) if d["sana"] else None
    with transaction.atomic():
        bor = bir_hujjat(d["yetkazuvchi"], d["raqam"], sana).filter(holat=Nakladnoy.QORALAMA).first()
        if bor:
            return bor, False
        n = Nakladnoy.objects.create(
            fayl_nomi=(getattr(fayl, "name", "") or "")[:255], yetkazuvchi=d["yetkazuvchi"],
            raqam=d["raqam"], hujjat_sanasi=sana, ogohlar=d["ogohlar"])
        izlovchi = Izlovchi()
        eslangan = _eslanganlar(n.yetkazuvchi, [kalit(x["nom"]) for x in d["qatorlar"]])
        qatorlar = []
        for i, x in enumerate(d["qatorlar"], start=1):
            q = Qator(nakladnoy=n, tartib=i, kalit=kalit(x["nom"]), qoshiladi=x["miqdor"], **x)
            pk, koef = eslangan.get(q.kalit, (None, None))
            aniq = izlovchi.aniq(q.kalit)
            if pk in izlovchi.tovar:
                tovarni_qoy(q, izlovchi.tovar[pk][0], Qator.ESLANGAN, koef)
            elif aniq:
                tovarni_qoy(q, aniq, Qator.ANIQ)
            else:
                q.takliflar = izlovchi.oxshashlar(q.kalit)
            qatorlar.append(q)
        Qator.objects.bulk_create(qatorlar)
        jurnal(n, kim, [(INFO, f"PDF yuklandi: {n.fayl_nomi}, {len(qatorlar)} ta tovar.")])
    return n, True


# ---------- Qo'llash ----------

def _yangi_tovar(q):
    if Mahsulot.objects.filter(nom=q.nom[:120]).exists():
        raise NakladnoyXatosi(f"«{q.nom}» nomli tovar omborda bor — ro'yxatdan tanlang.")
    if keyingi_kod() is None:
        raise NakladnoyXatosi("Bo'sh kod qolmadi (99999 to'lgan).")
    m = Mahsulot(nom=q.nom[:120], birlik=pdf_birligi(q.birlik) or Birlik.DONA)
    m.save()                    # kod: oxirgisidan keyingisi
    return m


def _qulfla(n, holat, xabar):
    n = Nakladnoy.objects.select_for_update().get(pk=n.pk)
    if n.holat != holat:
        raise NakladnoyXatosi(xabar)
    return n


def _muammosi(q):
    """Qator nega kirmaydi ("" — tayyor)."""
    if q.moslik != Qator.YANGI and q.mahsulot is None:
        return "omborda mos tovar tanlanmagan"
    if not q.tasdiqlangan:
        return "birligi va soni tasdiqlanmagan"
    return ""


def _nomi(m):
    return f"{m.kod} {m.nom}"


def _ozgartir(m, farq, tur, izoh, **kw):
    """Qoldiqni o'zgartiradi, yangi qoldiqni qaytaradi. Yetmasa — hech narsa qilmaydi, None."""
    if farq < 0 and m.qoldiq + farq < 0:
        return None
    qoshimcha = {"faol": True} if farq > 0 and tur == HarakatTuri.KIRIM else {}
    qoldiqni_ozgartir(m, farq, **qoshimcha)
    OmborHarakati.objects.create(mahsulot=m, tur=tur, miqdor=farq, izoh=izoh[:200], **kw)
    return m.qoldiq


@transaction.atomic
def qollash(n, kim=""):
    """Tayyor qatorlarni omborga kiritadi -> (kirgan, tashlangan) tovarlar soni.

    Takror kirim to'xtatilmaydi — sahifa faqat ogohlantiradi (`takrorlar`).
    """
    n = _qulfla(n, Nakladnoy.QORALAMA, "Bu hujjat allaqachon kirim qilingan yoki bekor qilingan.")
    qatorlar = list(n.qatorlar.filter(chiqarilgan=False).select_related("mahsulot"))
    if all(_muammosi(q) for q in qatorlar):
        raise NakladnoyXatosi("Kirim qilinadigan tayyor qator yo'q.")

    izoh = f"{IZOH_BOSHI}{n.pk}: {n.nomi}"
    yozuvlar, guruh = [], defaultdict(list)

    def tashla(qlar, nomi, sabab):
        for q in qlar:
            q.tashlandi = sabab[:300]
            q.save(update_fields=["tashlandi"])
        yozuvlar.append((OGOH, f"{nomi} — tashlab ketildi: {sabab}."))

    for q in qatorlar:
        sabab = _muammosi(q)
        if not sabab and q.moslik == Qator.YANGI:
            try:
                q.mahsulot = _yangi_tovar(q)
                q.save(update_fields=["mahsulot"])
            except NakladnoyXatosi as e:
                sabab = str(e).rstrip(".")
        if sabab:
            tashla([q], q.nom, sabab)
        else:
            guruh[q.mahsulot_id].append(q)

    oldin = oldingi_sonlar(n)
    n.ozgarish, kirgan = {}, 0
    for pk, qlar in guruh.items():
        m = Mahsulot.objects.select_for_update().get(pk=pk)
        yangi, eski = sum(q.qoshiladi for q in qlar), oldin.get(pk, NOL)
        farq, b = yangi - eski, m.birlik
        nechta = (f"{tekis_matn(eski)} → {tekis_matn(yangi)} {b} (ustiga yozildi)" if eski
                  else f"+{tekis_matn(yangi)} {b}")
        if farq:
            q, kw = qlar[0], {}
            if len(qlar) == 1 and not eski and q.qoshiladi != q.miqdor:
                kw = {"kiritilgan_miqdor": q.miqdor, "kiritilgan_birlik":
                      m.olish_birligi if q.aylantirildi else pdf_birligi(q.birlik) or ""}
            qoldiq = _ozgartir(m, farq, HarakatTuri.KIRIM if farq > 0 else HarakatTuri.TUZATISH,
                               f"{izoh}, {nechta}" if eski else izoh, **kw)
            if qoldiq is None:
                tashla(qlar, _nomi(m), f"oldingi {tekis_matn(eski)} {b} o'rniga {tekis_matn(yangi)} "
                       f"yozib bo'lmaydi, omborda {tekis_matn(m.qoldiq)} {b} qolgan (sotilgan)")
                continue
            n.ozgarish[str(pk)] = str(farq)
        else:
            qoldiq = m.qoldiq
        kirgan += 1
        yozuvlar.append((INFO, f"{_nomi(m)}: {nechta}, qoldiq {tekis_matn(qoldiq)} {b}."))

    n.holat, n.qollangan = Nakladnoy.QOLLANDI, timezone.now()
    n.save(update_fields=["holat", "qollangan", "ozgarish"])
    jurnal(n, kim, yozuvlar)
    return kirgan, sum(d == OGOH for d, _ in yozuvlar)


# ---------- Bekor qilish ----------

@transaction.atomic
def bekor_qil(n, kim=""):
    """Shu kirim o'zgartirgan son qaytariladi -> (qaytgan, tashlangan). Ustiga yozgan kirim bekor
    qilinsa oldingi son tiklanadi. Sotilib ketgan tovar tashlab ketiladi va `ozgarish` da qoladi:
    keyin yana urinish mumkin. Yangi ochilgan tovar o'chmaydi — kodlar tartibi buzilmasin."""
    n = Nakladnoy.objects.select_for_update().get(pk=n.pk)
    if n.holat != n.QOLLANDI and not (n.holat == n.BEKOR and n.ozgarish):
        raise NakladnoyXatosi("Faqat kirim qilingan hujjatni bekor qilish mumkin.")
    keyingi = ustiga_yozgan(n)
    if keyingi:
        raise NakladnoyXatosi(f"Bu kirimning ustiga yozilgan. Avval {timezone.localtime(keyingi.qollangan):%d.%m.%Y %H:%M} "
                              "dagisini bekor qiling.")
    yozuvlar, qoldi = [], {}
    for pk, son in n.ozgarish.items():
        m = Mahsulot.objects.select_for_update().filter(pk=pk).first()
        if m is None:
            continue
        farq = -Decimal(son)
        qoldiq = _ozgartir(m, farq, HarakatTuri.TUZATISH, f"{IZOH_BOSHI}{n.pk} bekor qilindi")
        if qoldiq is None:
            qoldi[pk] = son
            yozuvlar.append((OGOH, f"{_nomi(m)} — bekor qilinmadi: {tekis_matn(-farq)} {m.birlik} ayrilishi "
                                   f"kerak, omborda {tekis_matn(m.qoldiq)} qolgan (sotilgan)."))
        else:
            belgi = "+" if farq > 0 else ""
            yozuvlar.append((INFO, f"{_nomi(m)}: bekor qilindi, {belgi}{tekis_matn(farq)} {m.birlik}, "
                                   f"qoldiq {tekis_matn(qoldiq)}."))
    qaytgan = len(n.ozgarish) - len(qoldi)
    n.holat, n.bekor_qilingan, n.ozgarish = Nakladnoy.BEKOR, timezone.now(), qoldi
    n.save(update_fields=["holat", "bekor_qilingan", "ozgarish"])
    jurnal(n, kim, yozuvlar or [(INFO, "Kirim bekor qilindi, ombor o'zgarmadi.")])
    return qaytgan, len(qoldi)
