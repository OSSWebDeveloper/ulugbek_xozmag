"""Yetkazib beruvchi PDF nakladnoyini o'qish («Chek Asosiy» — Distr dasturi, Megamir).

Jadval **katak chiziqlari** bo'yicha o'qiladi, matnni bo'shliqlarga ajratib emas:
«Zaglushka kanal Best 100 20 Asosiy ombor шт» satrida 100 — nomning qismi, 20 — soni
ekani faqat katakdan bilinadi. Uzun nom katak ichida ikki satrga tushsa ham buzilmaydi.
Narx ustunlari o'qilmaydi — kirimga faqat son kerak.

Rasm (skaner) PDF'da matn bo'lmaydi — bunday fayl aniq xabar bilan rad etiladi.
"""
import re
from collections import namedtuple
from datetime import datetime
from decimal import Decimal, InvalidOperation
from io import BytesIO

MAX_SAHIFA = 60
ANIQLIK = 1.5        # pt: shu masofadagi chiziqlar bitta chiziq

# belgilar: [(x0, y0, x1, y1, harf)]; tik: [(x, y0, y1)]; yotiq: [(y, x0, x1)]
Sahifa = namedtuple("Sahifa", "belgilar tik yotiq")


class PdfXatosi(Exception):
    pass


USTUNLAR = {
    "tartib": {"№", "no", "n", "#"},
    "nom": {"товар", "наименование", "наименование товара", "tovar", "tovar nomi", "mahsulot"},
    "miqdor": {"кол-во", "кол во", "количество", "soni", "miqdor"},
    "birlik": {"ед. изм.", "ед.изм.", "ед изм", "ед.", "birlik"},
}
_USTUN = {v: k for k, vs in USTUNLAR.items() for v in vs}
JAMI_SOZLARI = ("итог", "итого", "всего", "jami")


def songa(matn):
    """'-4 266 726.12' -> Decimal. Tushunarsiz bo'lsa None."""
    s = re.sub(r"\s", "", str(matn or ""))
    s = s.replace(",", "") if "." in s else s.replace(",", ".")
    if not re.fullmatch(r"-?\d+(\.\d+)?", s):
        return None
    try:
        return Decimal(s)
    except InvalidOperation:
        return None


def sahifalarni_oqi(fayl):
    """PDF -> [Sahifa]. pdfminer shu yerda import qilinadi: sayt ochilishini sekinlatmasin."""
    from pdfminer.high_level import extract_pages
    from pdfminer.layout import LTChar, LTCurve

    def yur(o, s):
        if isinstance(o, LTChar):
            harf = o.get_text().replace("\xad", "-")       # yashirin defis: «Кол-во»
            s.belgilar.append((o.x0, o.y0, o.x1, o.y1, harf))
        elif isinstance(o, LTCurve):         # chiziq va to'rtburchak ham shuning turi
            nuqtalar = list(o.pts)
            for (x0, y0), (x1, y1) in zip(nuqtalar, nuqtalar[1:] + nuqtalar[:1]):
                if abs(x1 - x0) <= ANIQLIK < abs(y1 - y0):
                    s.tik.append((x0, min(y0, y1), max(y0, y1)))
                elif abs(y1 - y0) <= ANIQLIK < abs(x1 - x0):
                    s.yotiq.append((y0, min(x0, x1), max(x0, x1)))
        elif hasattr(o, "__iter__"):
            for x in o:
                yur(x, s)

    # pdfminer Django'ning yuklangan fayl obyektini tanimaydi — baytlari beriladi
    fayl.seek(0)
    oqim = BytesIO(fayl.read())
    sahifalar = []
    try:
        for i, sahifa in enumerate(extract_pages(oqim)):
            if i >= MAX_SAHIFA:
                raise PdfXatosi(f"PDF {MAX_SAHIFA} sahifadan uzun.")
            s = Sahifa([], [], [])
            yur(sahifa, s)
            sahifalar.append(s)
    except PdfXatosi:
        raise
    except Exception:
        raise PdfXatosi("Faylni ochib bo'lmadi — u PDF emas, buzilgan yoki parol qo'yilgan.")
    if not any(b[4].strip() for s in sahifalar for b in s.belgilar):
        raise PdfXatosi("Bu PDF ichida matn yo'q (rasm yoki skaner). Yetkazib beruvchi "
                        "dasturidan chiqqan asl PDF faylni yuklang.")
    return sahifalar


def satrlar(belgilar):
    """Harflarni satrlarga yig'adi: yuqoridan pastga, chapdan o'ngga."""
    qatorlar = []
    for b in sorted(belgilar, key=lambda b: -(b[1] + b[3]) / 2):
        orta = (b[1] + b[3]) / 2
        if qatorlar and abs(qatorlar[-1][0] - orta) < (b[3] - b[1]) * 0.4:
            qatorlar[-1][1].append(b)
        else:
            qatorlar.append((orta, [b]))
    natija = []
    for _, bs in qatorlar:
        matn, oldingi = "", None
        for b in sorted(bs, key=lambda b: b[0]):
            if oldingi is not None and b[0] - oldingi > (b[3] - b[1]) * 0.18:
                matn += " "
            matn += b[4]
            oldingi = b[2]
        matn = re.sub(r"\s+", " ", matn).strip()
        if matn:
            natija.append(matn)
    return natija


def _yaqinlarini_birlashtir(sonlar):
    natija = []
    for x in sorted(sonlar):
        if not natija or x - natija[-1] > ANIQLIK:
            natija.append(x)
    return natija


def kataklar(s):
    """Sahifadagi jadval qatorlari: [[(x0, x1, matn), ...], ...] yuqoridan pastga."""
    ylar = _yaqinlarini_birlashtir([y for y, _, _ in s.yotiq])[::-1]
    natija = []
    for yuqori, past in zip(ylar, ylar[1:]):
        xlar = _yaqinlarini_birlashtir([x for x, y0, y1 in s.tik
                                       if y0 <= past + ANIQLIK and y1 >= yuqori - ANIQLIK])
        if len(xlar) < 3:
            continue
        ichida = [b for b in s.belgilar if past < (b[1] + b[3]) / 2 < yuqori]
        natija.append([(x0, x1, " ".join(satrlar([b for b in ichida
                                                  if x0 <= (b[0] + b[2]) / 2 < x1])))
                       for x0, x1 in zip(xlar, xlar[1:])])
    return natija


def _sarlavha(qator):
    ustun = {}
    for x0, x1, matn in qator:
        k = _USTUN.get(matn.lower().strip())
        if k and k not in ustun:
            ustun[k] = (x0, x1)
    return ustun if {"nom", "miqdor"} <= set(ustun) else None


def jadval(sahifalar):
    """-> (qatorlar, jami son | None). Bitta qator ham jimgina tashlab ketilmaydi."""
    ustun, qatorlar, jami, tugadi = None, [], None, False
    for s in sahifalar:
        for q in kataklar(s):
            yangi = _sarlavha(q)
            if yangi:                        # keyingi sahifada sarlavha takrorlanishi mumkin
                ustun = yangi
                continue
            if ustun is None or tugadi:
                continue
            h = {k: next((m for x0, x1, m in q if x0 <= (a + b) / 2 < x1), "")
                 for k, (a, b) in ustun.items()}
            if not any(h.values()):
                continue
            if any(m.lower().strip(" :").startswith(JAMI_SOZLARI) for _, _, m in q[:2]):
                # «Итог» da son katagi qo'shni ustun bilan birlashgan — chapdan birinchi son
                jami = next((x for x in (songa(m) for _, _, m in q) if x is not None), None)
                tugadi = True
                continue
            miqdor = songa(h["miqdor"])
            if not h["nom"] or not miqdor or miqdor <= 0:
                raise PdfXatosi(f"Jadvalning {len(qatorlar) + 1}-qatorini o'qib bo'lmadi: "
                                f"«{' | '.join(m for _, _, m in q if m)[:150]}».")
            qatorlar.append({"nom": h["nom"][:200], "birlik": h.get("birlik", "")[:20],
                             "miqdor": miqdor})
    if ustun is None:
        raise PdfXatosi("PDF'da tovarlar jadvali topilmadi («Товар» va «Кол-во» "
                        "ustunlari bo'lishi kerak).")
    if not qatorlar:
        raise PdfXatosi("PDF jadvalida birorta ham tovar yo'q.")
    return qatorlar, jami


def oqi(fayl):
    """PDF -> {yetkazuvchi, raqam, sana, qatorlar, ogohlar}."""
    return tahlil(sahifalarni_oqi(fayl))


def tahlil(sahifalar):
    qatorlar, jami = jadval(sahifalar)
    bosh = satrlar(sahifalar[0].belgilar)
    matn = "\n".join(x for s in sahifalar for x in satrlar(s.belgilar))
    ogohlar = []

    hujjat = re.search(r"№\s*(\S+)\s+от\s+(\d{1,2})[-./](\d{1,2})[-./](\d{4})(?:\s+(\d{1,2}):(\d{2}))?",
                       matn)
    raqam, sana = "", None
    if hujjat:
        raqam = hujjat.group(1)[:40]
        k, o, y, s, d = hujjat.groups()[1:]
        try:
            sana = datetime(int(y), int(o), int(k), int(s or 12), int(d or 0))
        except ValueError:
            pass
    else:
        ogohlar.append("Hujjat raqami topilmadi — bu PDF oldin kiritilganini tekshirib bo'lmaydi.")

    hisob = sum(q["miqdor"] for q in qatorlar)
    if jami is None:
        ogohlar.append("PDF'da «Итог» qatori topilmadi — hamma tovar o'qilganini tekshiring.")
    elif hisob != jami:
        ogohlar.append(f"O'qilgan tovarlar soni jami {hisob}, PDF'dagi «Итог» esa {jami} — "
                       "sonlarni tekshiring.")
    return {
        "yetkazuvchi": bosh[0][:120] if bosh and "№" not in bosh[0] else "",
        "raqam": raqam, "sana": sana,
        "qatorlar": qatorlar, "ogohlar": ogohlar,
    }
