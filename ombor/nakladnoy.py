"""PDF nakladnoy bo'yicha kirim: tovarni topish, qoralama, qo'llash, bekor qilish.

Tovar uch bosqichda topiladi:
  1. shu yetkazib beruvchining shu nomiga oldin xodim tanlagan tovar (eslab qolinadi);
  2. nomi bir xil tovar (harf katta-kichikligi, tinish belgisi, kirill/lotin,
     so'zlar tartibi hisobga olinmaydi; sonlari aynan bir xil bo'lishi shart);
  3. topilmasa — o'xshashlari **taklif** qilinadi, lekin o'zi tanlanmaydi: noto'g'ri tovarga
     tushgan kirimni keyin topish qiyin. Xodim bir marta tanlaydi, keyingi safar 1-bosqich ishlaydi.

Faqat son qo'shiladi, narxlarga tegilmaydi. Qoldiq doim sotuv birligida: birlik mos kelmasa
yoki tovar qadoqda olinib donalab sotilsa qator tasdiq kutadi.

Takror kirim taqiqlanmaydi, sanasiga qarab **ogohlantiriladi** (`takrorlar`).
"""
import re
from collections import defaultdict
from datetime import timedelta
from decimal import Decimal
from difflib import SequenceMatcher

from django.db import transaction
from django.db.models import F
from django.utils import timezone

from . import nakladnoy_pdf
from .excel import birlikni_ani
from .models import (Birlik, HarakatTuri, Mahsulot, Nakladnoy, NakladnoyQator, OmborHarakati,
                     keyingi_kod, tekis_matn)

Qator = NakladnoyQator
NOL = Decimal("0")
IZOH_BOSHI = "PDF kirim #"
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


# ---------- Miqdor ----------

def miqdorni_top(m, q):
    """PDF'dagi son -> (sotuv birligidagi miqdor, ogohlantirish)."""
    miqdor, b = q.miqdor, birlikni_ani(q.birlik)
    if m.ikki_birlikmi:
        if b == m.olish_birligi:
            return m.sotuvga_aylantir(miqdor, b), ""
        return miqdor, (f"{m.birlik_qoidasi}. PDF'dagi {tekis_matn(miqdor)} {q.birlik} — "
                        f"{m.olish_birligi}mi yoki {m.birlik}mi? Qo'shiladigan {m.birlik} sonini tekshiring.")
    if b and b != m.birlik:
        return miqdor, f"PDF'da «{q.birlik}», omborda «{m.birlik}» — miqdorni tekshiring."
    return miqdor, ""


def tovarni_qoy(q, m, moslik, koef=None):
    """Qatorga tovar biriktiradi va miqdorini hisoblaydi (saqlamaydi)."""
    q.mahsulot, q.moslik = m, moslik
    q.qoshiladi, q.ogohlantirish = miqdorni_top(m, q)
    # Oldin xodim «1 pachka = 100 dona» deb tasdiqlagan bo'lsa qayta so'ralmaydi. Faqat birligi
    # noaniq qatorda va butun nisbatda: 40 o'rniga 33 dona kelgani bir martalik tuzatish, qoida emas.
    if q.ogohlantirish and koef and koef == koef.to_integral_value() and (
            not m.ikki_birlikmi or koef in (1, m.olish_miqdori)):
        q.qoshiladi, q.ogohlantirish = (q.miqdor * koef).quantize(Decimal("0.001")), ""
    q.tasdiqlangan = not q.ogohlantirish


def _eslanganlar(yetkazuvchi, kalitlar):
    """{kalit: (mahsulot_id, koeffitsient)} — oxirgi qo'llangan hujjatlardan."""
    natija = {}
    for q in (Qator.objects.filter(nakladnoy__holat=Nakladnoy.QOLLANDI,
                                   nakladnoy__yetkazuvchi=yetkazuvchi, kalit__in=kalitlar,
                                   chiqarilgan=False, mahsulot__isnull=False)
              .order_by("nakladnoy__qollangan", "pk")):
        natija[q.kalit] = (q.mahsulot_id, q.qoshiladi / q.miqdor)
    return natija


# ---------- Qoralama ----------

def oldingisi(yetkazuvchi, raqam, sana, holat):
    """Aynan shu hujjatning (raqami va sanasi bir xil) oldingi yuklangani."""
    if not raqam:
        return None
    return Nakladnoy.objects.filter(yetkazuvchi=yetkazuvchi, raqam=raqam, hujjat_sanasi=sana,
                                    holat=holat).first()


def _kun(vaqt):
    return timezone.localtime(vaqt).strftime("%d.%m.%Y")


def takrorlar(n):
    """-> (hujjat ogohlantirishi yoki "", {qator_pk: ogohlantirish}).

    Tovar takror deb qaraladi, agar u: shu PDF'da ikki qatorda bo'lsa; sanasi shu kungi
    boshqa PDF bilan kirim qilingan bo'lsa; yoki PDF sanasidan beri qo'lda kirim qilingan
    bo'lsa (mol kelganda xodim o'zi kiritib qo'ygan). Boshqa kungi kirimlar — odatiy hol.
    """
    bor = oldingisi(n.yetkazuvchi, n.raqam, n.hujjat_sanasi, Nakladnoy.QOLLANDI)
    hujjat = (f"Bu hujjat {timezone.localtime(bor.qollangan):%d.%m.%Y %H:%M} da allaqachon kirim qilingan."
              if bor else "")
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
        mahsulot__in=tovarlar, chiqarilgan=False, nakladnoy__holat=Nakladnoy.QOLLANDI,
        nakladnoy__hujjat_sanasi__gte=kun, nakladnoy__hujjat_sanasi__lt=kun + timedelta(days=1))
    if bor:                     # buni hujjat ogohlantirishi aytadi, har qatorda takrorlanmasin
        boshqa = boshqa.exclude(nakladnoy__yetkazuvchi=bor.yetkazuvchi, nakladnoy__raqam=bor.raqam,
                                nakladnoy__hujjat_sanasi=bor.hujjat_sanasi)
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
    return hujjat, natija


def fayldan_qoralama(fayl):
    """-> (nakladnoy, yangimi). Shu hujjatning qoralamasi turgan bo'lsa o'shaning o'zi qaytadi."""
    try:
        d = nakladnoy_pdf.oqi(fayl)
    except nakladnoy_pdf.PdfXatosi as e:
        raise NakladnoyXatosi(str(e))
    sana = timezone.make_aware(d["sana"]) if d["sana"] else None
    with transaction.atomic():
        bor = oldingisi(d["yetkazuvchi"], d["raqam"], sana, Nakladnoy.QORALAMA)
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
    return n, True


# ---------- Qo'llash ----------

def _yangi_tovar(q):
    if Mahsulot.objects.filter(nom=q.nom[:120]).exists():
        raise NakladnoyXatosi(f"«{q.nom}» nomli tovar omborda bor — ro'yxatdan tanlang.")
    if keyingi_kod() is None:
        raise NakladnoyXatosi("Bo'sh kod qolmadi (99999 to'lgan).")
    m = Mahsulot(nom=q.nom[:120], birlik=birlikni_ani(q.birlik) or Birlik.DONA)
    m.save()                    # kod: oxirgisidan keyingisi
    return m


def _qulfla(n, holat, xabar):
    n = Nakladnoy.objects.select_for_update().get(pk=n.pk)
    if n.holat != holat:
        raise NakladnoyXatosi(xabar)
    return n


@transaction.atomic
def qollash(n, takrorga_rozi=False):
    """`takrorga_rozi` — xodim takror haqidagi ogohlantirishni ko'rib, baribir qo'sh dedi."""
    n = _qulfla(n, Nakladnoy.QORALAMA, "Bu hujjat allaqachon kirim qilingan yoki bekor qilingan.")
    qatorlar = list(n.qatorlar.filter(chiqarilgan=False).select_related("mahsulot"))
    if not qatorlar:
        raise NakladnoyXatosi("Kirim qilinadigan qator yo'q.")
    kutmoqda = [str(q.tartib) for q in qatorlar if not q.tasdiqlangan
                or (q.moslik != Qator.YANGI and q.mahsulot is None)]
    if kutmoqda:
        raise NakladnoyXatosi(f"Avval bu qatorlarni hal qiling: {', '.join(kutmoqda[:20])}.")
    if not takrorga_rozi and any(takrorlar(n)):
        raise NakladnoyXatosi("Takror kirim bo'lishi mumkin — ogohlantirishni ko'rib, qayta saqlang.")

    izoh = f"{IZOH_BOSHI}{n.pk}: {n.nomi}"[:200]
    for q in qatorlar:
        if q.moslik == Qator.YANGI:
            q.mahsulot = _yangi_tovar(q)
        m = Mahsulot.objects.select_for_update().get(pk=q.mahsulot_id)
        Mahsulot.objects.filter(pk=m.pk).update(qoldiq=F("qoldiq") + q.qoshiladi, faol=True)
        boshqa = q.qoshiladi != q.miqdor
        OmborHarakati.objects.create(
            mahsulot=m, tur=HarakatTuri.KIRIM, miqdor=q.qoshiladi,
            kiritilgan_miqdor=q.miqdor if boshqa else None,
            kiritilgan_birlik=(birlikni_ani(q.birlik) or "") if boshqa else "", izoh=izoh)
        q.save(update_fields=["mahsulot"])
    n.holat, n.qollangan = Nakladnoy.QOLLANDI, timezone.now()
    n.save(update_fields=["holat", "qollangan"])
    return n


# ---------- Bekor qilish ----------

@transaction.atomic
def bekor_qil(n):
    """Qo'shilgan miqdor qaytib ayriladi. Yangi ochilgan tovar o'chmaydi — kodlar tartibi
    buzilmasin, qoldig'i 0 bo'lib qoladi."""
    n = _qulfla(n, Nakladnoy.QOLLANDI, "Faqat kirim qilingan hujjatni bekor qilish mumkin.")
    izoh = f"{IZOH_BOSHI}{n.pk} bekor qilindi"
    for q in n.qatorlar.filter(chiqarilgan=False):
        m = Mahsulot.objects.select_for_update().filter(pk=q.mahsulot_id).first()
        if m is None:
            continue
        if m.qoldiq < q.qoshiladi:
            raise NakladnoyXatosi(
                f"Bekor qilib bo'lmaydi: {m.nom} dan {tekis_matn(q.qoshiladi)} {m.birlik} kelgan, "
                f"omborda {tekis_matn(m.qoldiq)} qoldi (sotilgan).")
        Mahsulot.objects.filter(pk=m.pk).update(qoldiq=F("qoldiq") - q.qoshiladi)
        OmborHarakati.objects.create(mahsulot=m, tur=HarakatTuri.TUZATISH, miqdor=-q.qoshiladi,
                                     izoh=izoh)
    n.holat, n.bekor_qilingan = Nakladnoy.BEKOR, timezone.now()
    n.save(update_fields=["holat", "bekor_qilingan"])
    return n
