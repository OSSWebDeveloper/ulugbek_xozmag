"""Ombor Excel faylining 2-varog'i — «Qarzdorlar».

Ombor yuklab olinganda qarzdorlar ham shu faylga tushadi (familiya, ism, telefon, hudud, izoh
va hozirgi **qolgan qarz** — so'm va dollar alohida). Fayl boshqa saytga yuklanganda varaq
omborning o'zi bilan birga qoralamaga o'qiladi va «Qo'llash» bilan qo'llanadi:

  * qarzdor familiya + ism + telefon bo'yicha topiladi (telefon bo'lmasa — shu familiya va ism
    bilan yagona qarzdor bo'lsa o'sha), topilmasa yangisi yaratiladi;
  * qolgan qarz fayldagidek bo'lishi uchun farq yoziladi: ko'p bo'lsa «Boshlang'ich qarz» hujjati
    (Qarz, qatorsiz), kam bo'lsa to'lov (Tolov). Hech narsa o'chirilmaydi;
  * faylda yo'q qarzdorlarga tegilmaydi;
  * «Bekor qilish» yaratilgan hujjat/to'lov/qarzdorlarni olib tashlaydi va o'zgargan
    ma'lumotlarni qaytaradi; fayldagi qarzini keyin to'lagan qarzdorning qarziga tegilmaydi.
"""
import re
from collections import defaultdict
from decimal import Decimal

from django.db import transaction

USTUNLAR = ["familiya", "ism", "telefon", "hudud", "izoh", "qarz", "qarz_dollar"]
USTUN_NOMI = {"familiya": "Familiya", "ism": "Ism", "telefon": "Telefon", "hudud": "Hudud",
              "izoh": "Izoh", "qarz": "Qarz (so'm)", "qarz_dollar": "Qarz ($)"}
USTUN_ENI = {"familiya": 22, "ism": 20, "telefon": 18, "hudud": 20, "izoh": 30,
             "qarz": 16, "qarz_dollar": 12}
_SARLAVHA = {"familiya": "familiya", "ism": "ism", "telefon": "telefon", "hudud": "hudud",
             "izoh": "izoh", "qarz (so'm)": "qarz", "qarz": "qarz", "qarz som": "qarz",
             "qarz ($)": "qarz_dollar", "qarz $": "qarz_dollar", "qarz dollar": "qarz_dollar"}
VARAQ = "Qarzdorlar"
STANDART_HUDUD = "Boshqa"


def _norm(matn):
    return re.sub(r"\s+", " ", str(matn or "").strip().lower().replace("‘", "'").replace("ʻ", "'"))


def _raqamlar(telefon):
    return re.sub(r"\D", "", telefon or "")


def kalit(familiya, ism, telefon=""):
    return (_norm(familiya), _norm(ism), _raqamlar(telefon))


# ---------- Yozish ----------

def varaq_yoz(wb, qarzdorlar, indeks=1):
    from openpyxl.styles import Alignment, Font, PatternFill
    ws = wb.create_sheet(VARAQ, indeks)
    ws.append([USTUN_NOMI[u] for u in USTUNLAR])
    for i, u in enumerate(USTUNLAR):
        c = ws.cell(row=1, column=i + 1)
        c.font = Font(bold=True, color="FFFFFF")
        c.fill = PatternFill("solid", fgColor="2F7AE0")
        c.alignment = Alignment(horizontal="center", vertical="center")
        ws.column_dimensions[chr(ord("A") + i)].width = USTUN_ENI[u]
    ws.row_dimensions[1].height = 24
    ws.freeze_panes = "C2"
    n = 1
    for q in qarzdorlar:
        som, dollar = _balans(q)
        ws.append([q.familiya, q.ism, q.telefon or None, q.hudud.nom if q.hudud_id else None,
                   q.izoh or None, som, dollar])
        n += 1
        ws.cell(row=n, column=3).number_format = "@"
        ws.cell(row=n, column=6).number_format = "#,##0"
        ws.cell(row=n, column=7).number_format = "#,##0.00"
    ws.auto_filter.ref = f"A1:G{max(n, 1)}"
    return ws


def balansli(qs):
    """Qarzdorlarga qolgan qarzni bitta so'rovda qo'shadi (q.balans har biriga 4 so'rov qilardi)."""
    from django.db.models import DecimalField, F, OuterRef, Subquery, Sum, Value
    from django.db.models.functions import Coalesce
    from qarz.models import Qarz, Tolov
    from ombor.models import Valyuta
    son = DecimalField(max_digits=16, decimal_places=2)

    def yigindi(model, ifoda, **filtr):
        ichki = (model.objects.filter(qarzdor=OuterRef("pk"), **filtr).order_by()
                 .values("qarzdor").annotate(s=Sum(ifoda)).values("s"))
        return Coalesce(Subquery(ichki, output_field=son), Value(0, output_field=son))

    return qs.annotate(
        _qarz=yigindi(Qarz, F("jami") - F("qaytarilgan_summa")),
        _qarz_d=yigindi(Qarz, F("jami_dollar") - F("qaytarilgan_summa_dollar")),
        _tolov=yigindi(Tolov, F("summa"), valyuta=Valyuta.SOM),
        _tolov_d=yigindi(Tolov, F("summa"), valyuta=Valyuta.DOLLAR),
    )


def _balans(q):
    if hasattr(q, "_qarz"):
        return (Decimal(q._qarz) - Decimal(q._tolov)).quantize(Decimal("0.01")), \
               (Decimal(q._qarz_d) - Decimal(q._tolov_d)).quantize(Decimal("0.01"))
    return q.balans.quantize(Decimal("0.01")), q.balans_dollar.quantize(Decimal("0.01"))


def eksport_royxati():
    from qarz.models import Qarzdor
    return balansli(Qarzdor.objects.select_related("hudud")).order_by("familiya", "ism", "pk")


# ---------- O'qish ----------

def fayldan_oqi(fayl):
    """«Qarzdorlar» varag'i bo'lsa [(excel_qatori, holat, xato), ...], bo'lmasa None."""
    from openpyxl import load_workbook
    from .excel import _son
    if hasattr(fayl, "seek"):
        fayl.seek(0)
    wb = load_workbook(fayl, read_only=True, data_only=True)
    try:
        ws = next((w for w in wb.worksheets if _norm(w.title) == _norm(VARAQ)), None)
        if ws is None:
            return None
        satrlar = ws.iter_rows(values_only=True)
        sarlavha = next(satrlar, None) or ()
        ustun = {}
        for j, katak in enumerate(sarlavha):
            m = _SARLAVHA.get(_norm(katak))
            if m and m not in ustun:
                ustun[m] = j
        if "familiya" not in ustun and "ism" not in ustun:
            return None
        natija = []
        for i, satr in enumerate(satrlar, start=2):
            satr = satr or ()
            xom = {m: (satr[j] if j < len(satr) else None) for m, j in ustun.items()}
            if all(v is None or str(v).strip() == "" for v in xom.values()):
                continue
            holat, xato = {}, ""
            for m in ("familiya", "ism", "telefon", "hudud", "izoh"):
                v = xom.get(m)
                holat[m] = "" if v is None else re.sub(r"\s+", " ", str(v)).strip()
            if isinstance(xom.get("telefon"), float) and xom["telefon"].is_integer():
                holat["telefon"] = str(int(xom["telefon"]))
            for m, cheg in (("familiya", 60), ("ism", 60), ("telefon", 25), ("hudud", 80), ("izoh", 200)):
                holat[m] = holat[m][:cheg]
            if not holat["familiya"] and not holat["ism"]:
                xato = "familiya ham, ism ham yo'q"
            for m, kasr in (("qarz", 2), ("qarz_dollar", 2)):
                try:
                    d, _ = _son(xom.get(m), kasr)
                except ValueError as e:
                    xato = xato or f"{USTUN_NOMI[m]}: {e}"
                    d = None
                # Ustun yo'q yoki katak bo'sh — «aytilmagan», qarzni 0 qilish emas
                holat[m] = None if d is None else str(d)
            natija.append((i, holat, xato))
        return natija
    finally:
        wb.close()


# ---------- Tahlil (qoralama) ----------

def tahlil(qatorlar, asl=None):
    """Fayl qatorlarini hozirgi qarzdorlar bilan solishtiradi -> JSON'ga yoziladigan reja.

    `asl` — fayl saytdan olingan paytdagi qarzlar (excel.eksport_holati): {kalit: (so'm, dollar)}.
    Faylda o'shandan beri tegilmagan, saytda esa o'zgargan qarz `eskirgan` deb belgilanadi.
    """
    from qarz.models import Qarzdor
    mavjud = list(balansli(Qarzdor.objects.select_related("hudud")))
    toliq = {kalit(q.familiya, q.ism, q.telefon): q for q in mavjud}
    nomlar = {}
    for q in mavjud:
        nomlar.setdefault(kalit(q.familiya, q.ism)[:2], []).append(q)
    reja, korilgan, band = [], {}, set()
    for excel_qator, holat, xato in qatorlar:
        k = kalit(holat["familiya"], holat["ism"], holat["telefon"])
        if not xato and k in korilgan:
            xato = f"bu qarzdor faylda takrorlangan ({korilgan[k]}-qatorda ham bor)"
        if xato:
            reja.append({"qator": excel_qator, "amal": "xato", "xato": xato[:300], "yangi": holat})
            continue
        korilgan[k] = excel_qator
        q = toliq.get(k)
        if q is None:
            nomdoshlar = [n for n in nomlar.get(k[:2], []) if n.pk not in band]
            if len(nomdoshlar) == 1 and (not k[2] or not _raqamlar(nomdoshlar[0].telefon)):
                q = nomdoshlar[0]
        if q is not None and q.pk in band:
            q = None
        if q is None:
            holat = {**holat, "qarz": holat["qarz"] or "0.00", "qarz_dollar": holat["qarz_dollar"] or "0.00"}
            reja.append({"qator": excel_qator, "amal": "yangi", "yangi": holat,
                         "farq": holat["qarz"], "farq_dollar": holat["qarz_dollar"]})
            continue
        band.add(q.pk)
        som, dollar = _balans(q)
        eski = {"familiya": q.familiya, "ism": q.ism, "telefon": q.telefon,
                "hudud": q.hudud.nom if q.hudud_id else "", "izoh": q.izoh,
                "qarz": str(som), "qarz_dollar": str(dollar)}
        maydon_farq = any(holat[m] and holat[m] != eski[m] for m in ("telefon", "hudud", "izoh"))
        holat = {**holat, "qarz": holat["qarz"] or eski["qarz"],
                 "qarz_dollar": holat["qarz_dollar"] or eski["qarz_dollar"]}
        farq = Decimal(holat["qarz"]) - Decimal(eski["qarz"])
        farq_d = Decimal(holat["qarz_dollar"]) - Decimal(eski["qarz_dollar"])
        if not maydon_farq and not farq and not farq_d:
            reja.append({"qator": excel_qator, "amal": "bir_xil", "qarzdor": q.pk})
            continue
        olingan = (asl or {}).get("|".join(k)) or (None, None)
        eskirgan = [m for m, a, f in (("qarz", olingan[0], farq), ("qarz_dollar", olingan[1], farq_d))
                    if f and a is not None and Decimal(holat[m]) == Decimal(a)]
        reja.append({"qator": excel_qator, "amal": "ozgardi", "qarzdor": q.pk, "eski": eski,
                     "yangi": holat, "farq": str(farq), "farq_dollar": str(farq_d), "eskirgan": eskirgan})
    return reja


def sanoq(reja):
    n = {"yangi": 0, "ozgardi": 0, "bir_xil": 0, "xato": 0}
    for r in reja or []:
        n[r["amal"]] += 1
    n["jami"] = sum(n.values())
    return n


# ---------- Qo'llash va bekor qilish ----------

def _hudud(nom):
    from qarz.models import Hudud
    nom = (nom or "").strip() or STANDART_HUDUD
    h = Hudud.objects.filter(nom__iexact=nom).first()
    return h or Hudud.objects.create(nom=nom[:80])


def _balans_yoz(qarzdor, farq, farq_dollar, izoh, natija):
    from qarz.models import Qarz, Tolov
    from ombor.models import Valyuta
    qarz_som, qarz_dollar = max(farq, 0), max(farq_dollar, 0)
    if qarz_som or qarz_dollar:
        q = Qarz.objects.create(qarzdor=qarzdor, jami=qarz_som, jami_dollar=qarz_dollar,
                                izoh=f"{izoh}: boshlang'ich qarz"[:200], yakunlangan=True)
        natija["qarzlar"].append(q.pk)
    for summa, valyuta in ((-farq, Valyuta.SOM), (-farq_dollar, Valyuta.DOLLAR)):
        if summa > 0:
            t = Tolov.objects.create(qarzdor=qarzdor, summa=summa, valyuta=valyuta,
                                     izoh=f"{izoh}: qarz fayldagidek tuzatildi"[:200])
            natija["tolovlar"].append(t.pk)


def qollash(reja, izoh, saqla=False):
    """Rejani qo'llaydi (chaqiruvchi transaksiyasi ichida). Bekor qilish uchun natija qaytaradi.
    `saqla` — fayl olingandan keyin saytda o'zgargan qarzlarga (`eskirgan`) tegilmaydi."""
    from qarz.models import Qarzdor
    natija = {"yangi_qarzdorlar": [], "qarzlar": [], "tolovlar": [], "ozgargan": []}
    for r in reja or []:
        if r["amal"] == "yangi":
            h = r["yangi"]
            q = Qarzdor.objects.create(familiya=h["familiya"], ism=h["ism"], telefon=h["telefon"],
                                       hudud=_hudud(h["hudud"]), izoh=h["izoh"])
            natija["yangi_qarzdorlar"].append(q.pk)
            _balans_yoz(q, Decimal(r["farq"]), Decimal(r["farq_dollar"]), izoh, natija)
        elif r["amal"] == "ozgardi":
            q = Qarzdor.objects.filter(pk=r["qarzdor"]).select_related("hudud").first()
            if q is None:
                continue
            h = r["yangi"]
            natija["ozgargan"].append({"id": q.pk, "telefon": q.telefon, "hudud": q.hudud_id,
                                       "izoh": q.izoh})
            if h["telefon"]:
                q.telefon = h["telefon"]
            if h["izoh"]:
                q.izoh = h["izoh"]
            if h["hudud"] and (not q.hudud_id or q.hudud.nom != h["hudud"]):
                q.hudud = _hudud(h["hudud"])
            q.save()
            # Qoralamadan keyin qarz/to'lov bo'lgan bo'lishi mumkin: farq hozirgi balansdan qayta hisoblanadi
            # Fayl o'zgartirmagan valyutaga tegilmaydi: oradagi to'lov bekor bo'lib ketmasin
            tegma = {m for m, f in (("qarz", r["farq"]), ("qarz_dollar", r["farq_dollar"])) if not Decimal(f)}
            if saqla:
                tegma |= set(r.get("eskirgan", []))
            nol = Decimal("0")
            farq = nol if "qarz" in tegma else Decimal(h["qarz"]) - q.balans
            farq_d = nol if "qarz_dollar" in tegma else Decimal(h["qarz_dollar"]) - q.balans_dollar
            _balans_yoz(q, farq, farq_d, izoh, natija)
    return natija


class BekorQilinmaydi(Exception):
    pass


@transaction.atomic
def bekor_qil(natija):
    """Fayl yozgan qarz va to'lovlarni qaytaradi -> qarziga tegilmagan qarzdorlar ismlari."""
    from qarz.models import Qarz, Qarzdor, Tolov
    if not natija:
        return []
    tolovlar = Tolov.objects.filter(pk__in=natija.get("tolovlar", []))
    qarzlar = Qarz.objects.filter(pk__in=natija.get("qarzlar", []))
    # Fayl yozgan qarz keyin to'langan bo'lsa u o'chirilmaydi — aks holda balans manfiy bo'lib qolardi
    orqaga = defaultdict(lambda: [Decimal("0"), Decimal("0")])
    for q in qarzlar:
        orqaga[q.qarzdor_id][0] -= q.sof_jami
        orqaga[q.qarzdor_id][1] -= q.sof_jami_dollar
    for t in tolovlar:
        orqaga[t.qarzdor_id][int(t.dollarmi)] += t.summa
    qoldi = [q for q in Qarzdor.objects.filter(pk__in=orqaga)
             if any(f < 0 and b + f < 0 for b, f in zip((q.balans, q.balans_dollar), orqaga[q.pk]))]
    tolovlar.exclude(qarzdor__in=qoldi).delete()
    qarzlar.exclude(qarzdor__in=qoldi).delete()
    for o in natija.get("ozgargan", []):
        Qarzdor.objects.filter(pk=o["id"]).update(telefon=o["telefon"], hudud_id=o["hudud"], izoh=o["izoh"])
    yangilar = Qarzdor.objects.filter(pk__in=natija.get("yangi_qarzdorlar", []))
    band = [q.toliq_ism for q in yangilar if q.qarzlar.exists() or q.tolovlar.exists()]
    if band:
        raise BekorQilinmaydi("Yangi qo'shilgan qarzdorlarga keyin qarz yoki to'lov yozilgan: "
                              + ", ".join(band[:10]))
    yangilar.delete()
    return [q.toliq_ism for q in qoldi]
