"""Cheklarni boshqa dasturdan Excel orqali ko'chirish (Hisobot -> Cheklar ro'yxati -> Import).

Tartib Ombor Excel'idagidek: fayl -> qoralama (ko'rib chiqiladi) -> «Qo'llash» -> kerak bo'lsa
«Bekor qilish».

Fayl: har qator — chekdagi bitta tovar. Bir xil «Chek» raqamli (va bir kunlik) qatorlar bitta
chekka yig'iladi; «Chek» bo'sh bo'lsa ketma-ket kelgan, sanasi, kassiri va mijozi bir xil qatorlar
bitta chek bo'ladi. Ustun nomlari o'zbekcha yoki ruscha bo'lishi mumkin, tartibi muhim emas.
Saytning o'z eksportidagi «Sotuvlar» varag'i ham shu yerda o'qiladi.

Qoidalar:
  * tovar avval **nomi** bo'yicha topiladi (boshqa dasturning kodlari bizning joy kodlarimiz
    bilan mos kelmaydi), nomi bo'lmasa — kod bo'yicha; topilmasa yashirin yangi tovar yaratiladi;
  * qarzdor familiya + ism + telefon bo'yicha topiladi, topilmasa yangisi (hududi bilan) yaratiladi;
  * **ombor qoldig'i o'zgarmaydi** — sotuvlar tarix bo'lib kiradi (qoldiq boshqa yo'l bilan
    olinadi, ikki marta ayrilmasin);
  * avval qo'llangan importdagi chek (raqami va kuni bir xil) qayta kiritilmaydi;
  * pul: «To'landi» / «Qarzga» ustunlari chek bo'yicha qo'shiladi; ular bo'lmasa summa narx ×
    miqdordan olinadi va «Turi» (naqd / qarz) bo'yicha yoziladi. So'm va dollar alohida.
"""
import hashlib
import re
from collections import defaultdict
from datetime import date, datetime, time
from decimal import Decimal

from django.db import transaction
from django.db.models import Max, Sum
from django.db.models.deletion import ProtectedError
from django.utils import timezone

NOL = Decimal("0")
MAX_QATOR = 50000

# Kalit -> fayldagi sarlavha variantlari (_norm qilingan holda)
SARLAVHALAR = {
    "sana": {"sana", "sana va vaqt", "vaqt", "дата", "дата и время", "date", "время"},
    "chek": {"chek", "chek raqami", "chek №", "№ chek", "chek no", "чек", "№ чека", "номер чека",
             "чек №", "№"},
    "turi": {"turi", "tur", "to'lov turi", "tolov turi", "тип", "тип оплаты", "вид оплаты",
             "оплата"},
    "kassir": {"kassir", "sotuvchi", "кассир", "продавец", "сотрудник"},
    "kod": {"kod", "tovar kodi", "код", "код товара", "артикул"},
    "nom": {"tovar nomi", "tovar", "mahsulot", "nomi", "mahsulot nomi", "наименование", "товар",
            "название", "название товара", "наименование товара"},
    "birlik": {"birlik", "ед.", "ед", "ед. изм.", "ед.изм.", "единица", "единица измерения"},
    "miqdor": {"miqdor", "soni", "количество", "кол-во", "кол."},
    "qaytarilgan": {"qaytarilgan", "qaytarildi", "возврат"},
    "narx": {"narxi", "narx", "цена", "цена продажи"},
    "valyuta": {"valyuta", "валюта"},
    "summa": {"summa", "сумма", "итого", "jami"},
    "tolandi": {"to'landi (so'm)", "to'landi", "to'langan", "naqd", "to'landi so'm", "оплачено",
                "наличные"},
    "tolandi_d": {"to'landi ($)", "to'landi $", "to'landi dollar", "оплачено ($)"},
    "qarzga": {"qarzga (so'm)", "qarzga", "qarz", "qarz (so'm)", "qarzga so'm", "долг", "в долг"},
    "qarzga_d": {"qarzga ($)", "qarzga $", "qarz ($)", "qarzga dollar", "долг ($)"},
    "qarzdor": {"qarzdor", "mijoz", "kimga", "xaridor", "клиент", "покупатель", "должник"},
    "familiya": {"familiya", "фамилия"},
    "ism": {"ism", "имя"},
    "telefon": {"telefon", "tel", "телефон"},
    "hudud": {"hudud", "manzil", "mahalla", "район", "адрес"},
    "izoh": {"izoh", "комментарий", "примечание"},
}
_SARLAVHA = {}

# Shablon ustunlari: (kalit, sarlavha, eni)
SHABLON = [
    ("sana", "Sana", 17), ("chek", "Chek", 9), ("turi", "Turi", 12), ("kassir", "Kassir", 14),
    ("kod", "Kod", 8), ("nom", "Tovar nomi", 34), ("birlik", "Birlik", 8),
    ("miqdor", "Miqdor", 10), ("narx", "Narxi", 13), ("valyuta", "Valyuta", 9),
    ("tolandi", "To'landi (so'm)", 16), ("tolandi_d", "To'landi ($)", 12),
    ("qarzga", "Qarzga (so'm)", 16), ("qarzga_d", "Qarzga ($)", 12),
    ("familiya", "Familiya", 18), ("ism", "Ism", 16), ("telefon", "Telefon", 16),
    ("hudud", "Hudud", 16), ("izoh", "Izoh", 26),
]
CHEKLAR_VARAGI = "Cheklar"
NAMUNA_VARAGI = "Namuna"
YORIQNOMA_VARAGI = "Yo'riqnoma"
_OQILMAYDI = {"namuna", "yoriqnoma"}

_SANA_FORMATLARI = ["%d.%m.%Y %H:%M:%S", "%d.%m.%Y %H:%M", "%d.%m.%Y", "%d.%m.%y %H:%M",
                    "%d.%m.%y", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d",
                    "%d/%m/%Y %H:%M:%S", "%d/%m/%Y %H:%M", "%d/%m/%Y", "%Y-%m-%dT%H:%M:%S"]


class ImportXatosi(Exception):
    def __init__(self, sabablar):
        self.sabablar = sabablar if isinstance(sabablar, list) else [sabablar]
        super().__init__("; ".join(self.sabablar))


def _norm(matn):
    """Solishtirish uchun: kichik harf, tutuq belgilarisiz («To‘landi» = «Tolandi»)."""
    s = re.sub(r"[ʻʼ'`’‘´]", "", str(matn or "").strip().lower())
    return re.sub(r"\s+", " ", s)


_SARLAVHA.update({_norm(v): k for k, vs in SARLAVHALAR.items() for v in vs})


def _matn(v, cheg=200):
    if v is None:
        return ""
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    return re.sub(r"\s+", " ", str(v)).strip()[:cheg]


def _son(v, nomi):
    from ombor.excel import _son as excel_son
    try:
        d, val = excel_son(v, 4)
    except ValueError as e:
        raise ValueError(f"{nomi}: {e}")
    return d, val


def _sana(v):
    if isinstance(v, datetime):
        return v.replace(tzinfo=None)
    if isinstance(v, date):
        return datetime.combine(v, time(12, 0))
    s = _matn(v)
    if not s:
        raise ValueError("sana yo'q")
    for f in _SANA_FORMATLARI:
        try:
            d = datetime.strptime(s, f)
        except ValueError:
            continue
        if "%H" not in f:
            d = datetime.combine(d.date(), time(12, 0))
        return d
    raise ValueError(f"«{s}» — sana tushunarsiz (masalan 25.11.2026 14:30)")


def _turi(matn):
    """'qarz' — faqat qarzga, 'naqd' — pul to'langan, '' — aytilmagan."""
    s = _norm(matn)
    if not s:
        return ""
    qarz = any(k in s for k in ("qarz", "nasiya", "долг", "кредит", "насия"))
    naqd = any(k in s for k in ("naqd", "karta", "plastik", "нал", "карт", "terminal", "click",
                                "payme", "перечисл"))
    if qarz and not naqd:
        return "qarz"
    return "naqd"


def _q(d):
    return str((d or NOL).quantize(Decimal("0.01")))


# ---------- Shablon ----------

def shablon_baytlari():
    from io import BytesIO
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter

    wb = Workbook()

    def varaq(ws, satrlar):
        ws.append([s for _, s, _ in SHABLON])
        for i, (_, _, eni) in enumerate(SHABLON, start=1):
            c = ws.cell(row=1, column=i)
            c.font = Font(bold=True, color="FFFFFF")
            c.fill = PatternFill("solid", fgColor="2F7AE0")
            c.alignment = Alignment(horizontal="center", vertical="center")
            ws.column_dimensions[get_column_letter(i)].width = eni
        ws.row_dimensions[1].height = 24
        ws.freeze_panes = "A2"
        for satr in satrlar:
            ws.append(satr)
        for r in range(2, max(len(satrlar) + 2, 500)):
            ws.cell(row=r, column=1).number_format = "dd.mm.yyyy hh:mm"
            for kalit in ("chek", "kod", "telefon"):
                j = [k for k, _, _ in SHABLON].index(kalit) + 1
                ws.cell(row=r, column=j).number_format = "@"

    ws = wb.active
    ws.title = CHEKLAR_VARAGI
    varaq(ws, [])
    n = wb.create_sheet(NAMUNA_VARAGI)
    d1, d2 = datetime(2026, 11, 25, 10, 15), datetime(2026, 11, 25, 16, 40)
    varaq(n, [
        [d1, "101", "Naqd", "kassa", None, "Sement M400", "qop", 2, 65000, "so'm", 130000,
         None, None, None, None, None, None, None, None],
        [d1, "101", "Naqd", "kassa", None, "Mix 100 mm", "kg", 1.5, 22000, "so'm", 33000,
         None, None, None, None, None, None, None, None],
        [d2, "102", "Qarz", "kassa", None, "Bo'yoq oq 10 l", "dona", 1, 45, "$", None, 10, None,
         35, "Karimov", "Anvar", "901234567", "Hudud 3", "keyin to'laydi"],
    ])
    y = wb.create_sheet(YORIQNOMA_VARAGI)
    y.column_dimensions["A"].width = 110
    for satr in [
        "Cheklar importi — qanday to'ldiriladi",
        "",
        "«Cheklar» varag'iga yozing. «Namuna» varag'i o'qilmaydi — faqat ko'rish uchun.",
        "Har qator — chekdagi bitta tovar. Bir xil «Chek» raqamli qatorlar bitta chek bo'ladi.",
        "Sana: 25.11.2026 14:30 (vaqtsiz bo'lsa ham bo'ladi).",
        "Turi: Naqd yoki Qarz. «To'landi» / «Qarzga» ustunlari bo'lsa pul shulardan olinadi.",
        "  Pul ustunlari chek bo'yicha qo'shiladi — chekning birinchi qatoriga yozish kifoya.",
        "  Pul ustunlari bo'sh bo'lsa summa = narx × miqdor, «Turi» ga qarab naqd yoki qarzga.",
        "So'm va dollar alohida: «Valyuta» ustuniga so'm yoki $ yozing.",
        "Qarz bo'lsa: Familiya, Ism (Telefon, Hudud — bo'lsa). Qarzdor topilmasa yangisi yaratiladi.",
        "Tovar nomi bo'yicha topiladi; topilmasa yashirin yangi tovar yaratiladi (qoldig'i 0).",
        "Ombor qoldig'i o'zgarmaydi — bu sotuvlar tarix bo'lib kiradi.",
        "Fayl yuklanganda hech narsa o'zgarmaydi: avval ko'rib chiqasiz, keyin «Qo'llash».",
    ]:
        y.append([satr])
    y["A1"].font = Font(bold=True, size=13)
    wb.active = 0
    b = BytesIO()
    wb.save(b)
    return b.getvalue()


# ---------- O'qish ----------

def _sarlavha_ustunlari(satr):
    ustun = {}
    for j, katak in enumerate(satr or ()):
        k = _SARLAVHA.get(_norm(katak))
        if k and k not in ustun:
            ustun[k] = j
    return ustun


def _mos_sarlavha(ustun):
    return "sana" in ustun and "miqdor" in ustun and ("nom" in ustun or "kod" in ustun)


def fayldan_oqi(fayl):
    """-> (varaq_nomi, [(excel_qatori, {kalit: qiymat}), ...]). Mos varaq bo'lmasa ImportXatosi."""
    from openpyxl import load_workbook
    if hasattr(fayl, "seek"):
        fayl.seek(0)
    try:
        wb = load_workbook(fayl, read_only=True, data_only=True)
    except Exception:
        raise ImportXatosi("Faylni ochib bo'lmadi — u .xlsx Excel fayli emas yoki buzilgan.")
    try:
        varaqlar = [w for w in wb.worksheets if _norm(w.title) not in _OQILMAYDI]
        # «Cheklar» / «Sotuvlar» nomli varaq birinchi tekshiriladi
        varaqlar.sort(key=lambda w: _norm(w.title) not in ("cheklar", "sotuvlar"))
        for ws in varaqlar:
            satrlar = ws.iter_rows(values_only=True)
            ustun, sarlavha_qatori = None, 0
            for i, satr in enumerate(satrlar, start=1):
                if i > 15:
                    break
                u = _sarlavha_ustunlari(satr)
                if _mos_sarlavha(u):
                    ustun, sarlavha_qatori = u, i
                    break
            if ustun is None:
                continue
            natija = []
            for i, satr in enumerate(satrlar, start=sarlavha_qatori + 1):
                satr = satr or ()
                xom = {k: (satr[j] if j < len(satr) else None) for k, j in ustun.items()}
                if all(v is None or str(v).strip() == "" for v in xom.values()):
                    continue
                natija.append((i, xom))
                if len(natija) > MAX_QATOR:
                    raise ImportXatosi(f"Faylda {MAX_QATOR} tadan ko'p qator — bo'lib yuklang.")
            return ws.title, natija
    finally:
        wb.close()
    raise ImportXatosi("Faylda cheklar varag'i topilmadi: birinchi qatorda kamida «Sana», "
                       "«Tovar nomi» (yoki «Kod») va «Miqdor» sarlavhalari bo'lishi kerak. "
                       "Bo'sh shablonni yuklab olib to'ldiring.")


def _qator_holati(xom):
    """Excel qatori -> (holat, xato). holat JSON'ga yoziladi (sonlar matn)."""
    from ombor.excel import birlikni_ani, valyutani_ani
    h, xato = {}, ""
    try:
        h["sana"] = _sana(xom.get("sana")).isoformat(timespec="minutes")
    except ValueError as e:
        h["sana"], xato = "", f"Sana: {e}"
    h["chek"] = _matn(xom.get("chek"), 40)
    h["turi"] = _turi(xom.get("turi"))
    h["kassir"] = _matn(xom.get("kassir"), 150)
    h["kod"] = _matn(xom.get("kod"), 20)
    h["nom"] = _matn(xom.get("nom"), 120)
    h["birlik"] = birlikni_ani(xom.get("birlik")) or ""
    h["izoh"] = _matn(xom.get("izoh"), 200)
    familiya, ism = _matn(xom.get("familiya"), 60), _matn(xom.get("ism"), 60)
    qarzdor = _matn(xom.get("qarzdor"), 120)
    if not familiya and not ism and qarzdor:
        # «Familiya Ism» bitta ustunda (saytning o'z eksporti, boshqa dasturlar)
        bolak = qarzdor.split(" ", 1)
        familiya, ism = (bolak[0], bolak[1]) if len(bolak) == 2 else ("", bolak[0])
        familiya, ism = familiya[:60], ism[:60]
    telefon = xom.get("telefon")
    h["qarzdor"] = {"familiya": familiya, "ism": ism,
                    "telefon": _matn(telefon, 25), "hudud": _matn(xom.get("hudud"), 80)}
    if not h["nom"] and not h["kod"]:
        xato = xato or "tovar nomi ham, kodi ham yo'q"
    sonlar = {}
    for k, nomi in (("miqdor", "Miqdor"), ("qaytarilgan", "Qaytarilgan"), ("narx", "Narxi"),
                    ("summa", "Summa"), ("tolandi", "To'landi (so'm)"),
                    ("tolandi_d", "To'landi ($)"), ("qarzga", "Qarzga (so'm)"),
                    ("qarzga_d", "Qarzga ($)")):
        try:
            sonlar[k] = _son(xom.get(k), nomi)
        except ValueError as e:
            sonlar[k] = (None, None)
            xato = xato or str(e)
    miqdor = (sonlar["miqdor"][0] or NOL) - (sonlar["qaytarilgan"][0] or NOL)
    if not xato and miqdor <= 0:
        xato = "miqdor 0 yoki yo'q"
    h["miqdor"] = str(miqdor.quantize(Decimal("0.001")))
    h["narx"] = "" if sonlar["narx"][0] is None else str(sonlar["narx"][0])
    h["summa"] = "" if sonlar["summa"][0] is None else str(sonlar["summa"][0])
    h["valyuta"] = (valyutani_ani(xom.get("valyuta")) or sonlar["narx"][1]
                    or sonlar["summa"][1] or "")
    for k in ("tolandi", "tolandi_d", "qarzga", "qarzga_d"):
        h[k] = "" if sonlar[k][0] is None else str(sonlar[k][0])
    return h, xato


# ---------- Tahlil (qoralama) ----------

def _guruhla(qatorlar):
    """[(excel_qatori, holat, xato)] -> cheklar ro'yxati [[...], ...] (fayl tartibida)."""
    guruhlar, raqamli, oldingi = [], {}, None
    for q in qatorlar:
        _, h, _ = q
        if h["chek"]:
            k = (h["chek"], h["sana"][:10])
            if k in raqamli:
                raqamli[k].append(q)
            else:
                raqamli[k] = [q]
                guruhlar.append(raqamli[k])
            oldingi = None
            continue
        imzo = (h["sana"], h["kassir"], h["turi"], h["qarzdor"]["familiya"],
                h["qarzdor"]["ism"])
        if oldingi is not None and oldingi[0] == imzo:
            oldingi[1].append(q)
        else:
            guruh = [q]
            guruhlar.append(guruh)
            oldingi = (imzo, guruh)
    return guruhlar


def _kalit(chek, sana, satrlar, qarzdor):
    if chek:
        return f"{chek}|{sana[:10]}"
    imzo = "|".join(f"{s['nom']}:{s['miqdor']}:{s['narx']}" for s in satrlar)
    imzo += f"|{qarzdor.get('familiya', '')}|{qarzdor.get('ism', '')}"
    return f"|{sana}|" + hashlib.sha1(imzo.encode("utf-8")).hexdigest()[:16]


def qollangan_kalitlar(bundan_tashqari=None):
    from .models import ChekImport
    kalitlar = set()
    qs = ChekImport.objects.filter(holat=ChekImport.QOLLANDI)
    if bundan_tashqari:
        qs = qs.exclude(pk=bundan_tashqari)
    for natija in qs.values_list("natija", flat=True):
        kalitlar.update((natija or {}).get("kalitlar", []))
    return kalitlar


def _tovarlar():
    from ombor.models import Mahsulot
    nomlar, kodlar = {}, {}
    for m in Mahsulot.objects.only("pk", "nom", "kod", "valyuta", "birlik"):
        nomlar.setdefault(_norm(m.nom), m)
        if m.kod:
            kodlar[m.kod] = m
    return nomlar, kodlar


def _kod_norm(kod):
    from ombor.models import KOD_MAX, kod_yasa
    kod = (kod or "").strip()
    if kod.isdigit() and 1 <= int(kod) <= KOD_MAX:
        return kod_yasa(kod)
    return kod


def _foydalanuvchilar():
    from django.contrib.auth import get_user_model
    from config.akkaunt import MOBIL_GURUH
    x = {}
    for u in get_user_model().objects.exclude(groups__name=MOBIL_GURUH):
        x.setdefault(_norm(u.username), u.pk)
        if u.get_full_name():
            x.setdefault(_norm(u.get_full_name()), u.pk)
    return x


def kalit(familiya, ism, telefon=""):
    """Qarzdor kaliti. Telefon oxirgi 9 raqami bilan: «+998 90 555 44 33» = «905554433»."""
    return (_norm(familiya), _norm(ism), re.sub(r"\D", "", telefon or "")[-9:])


def _yangi_kalit(qd, yangilar):
    """Fayldagi yangi qarzdor kaliti: bir odam bir qatorda telefon bilan, boshqasida telefonsiz
    yozilgan bo'lsa ham bitta qarzdor bo'ladi (shu ismli yangi qarzdor yagona bo'lsa)."""
    k = kalit(qd.get("familiya", ""), qd.get("ism", ""), qd.get("telefon", ""))
    qk = "|".join(k)
    if qk in yangilar:
        return qk
    nomdosh = [x for x in yangilar if x.rsplit("|", 1)[0] == "|".join(k[:2])]
    if len(nomdosh) == 1 and (not k[2] or not nomdosh[0].rsplit("|", 1)[1]):
        return nomdosh[0]
    return qk


def _qarzdorlar():
    from qarz.models import Qarzdor
    toliq, nomlar = {}, {}
    for q in Qarzdor.objects.all():
        toliq.setdefault(kalit(q.familiya, q.ism, q.telefon), q)
        nomlar.setdefault(kalit(q.familiya, q.ism)[:2], []).append(q)
    return toliq, nomlar


def _qarzdorni_top(qd, toliq, nomlar):
    k = kalit(qd.get("familiya", ""), qd.get("ism", ""), qd.get("telefon", ""))
    q = toliq.get(k)
    if q is None:
        # Bazada telefoni yo'q yoki faylda telefon yozilmagan — yagona nomdosh bo'lsa o'sha
        nomdoshlar = nomlar.get(k[:2], [])
        if len(nomdoshlar) == 1 and (not k[2] or not kalit("", "", nomdoshlar[0].telefon)[2]):
            q = nomdoshlar[0]
    return q


def tahlil(qatorlar, bundan_tashqari=None):
    """Fayl qatorlari -> reja (JSON). Bazaga hech narsa yozmaydi."""
    holatlar = []
    for excel_qator, xom in qatorlar:
        h, xato = _qator_holati(xom)
        holatlar.append((excel_qator, h, xato))
    nomlar, kodlar = _tovarlar()
    kassirlar = _foydalanuvchilar()
    qtoliq, qnomlar = _qarzdorlar()
    qollangan = qollangan_kalitlar(bundan_tashqari)
    cheklar, faylda_korilgan = [], {}
    yangi_tovarlar, yangi_qarzdorlar = {}, {}

    for guruh in _guruhla(holatlar):
        bosh = guruh[0][1]
        xatolar = [f"{eq}-qator: {x}" for eq, _, x in guruh if x]
        satrlar = []
        jami = {"som": NOL, "dollar": NOL}
        narxsiz = False
        for eq, h, _ in guruh:
            m = None
            if h["nom"]:
                m = nomlar.get(_norm(h["nom"]))
            elif h["kod"]:
                m = kodlar.get(_kod_norm(h["kod"]))
                if m is None:
                    xatolar.append(f"{eq}-qator: «{h['kod']}» kodli tovar omborda yo'q — "
                                   f"tovar nomini yozing")
            valyuta = h["valyuta"] or (m.valyuta if m else "som")
            valyuta = "dollar" if valyuta == "dollar" else "som"
            miqdor = Decimal(h["miqdor"])
            narx = Decimal(h["narx"]) if h["narx"] else None
            summa = Decimal(h["summa"]) if h["summa"] else (narx * miqdor if narx is not None
                                                             else None)
            if summa is None:
                narxsiz = True
            else:
                jami[valyuta] += summa
            if narx is None and summa is not None and miqdor:
                narx = (summa / miqdor).quantize(Decimal("0.0001"))
            nom = m.nom if m else (h["nom"] or h["kod"])
            if m is None and h["nom"]:
                yangi_tovarlar.setdefault(_norm(h["nom"]), {
                    "nom": h["nom"], "birlik": h["birlik"] or "dona", "valyuta": valyuta,
                    "narx": "" if narx is None else str(narx)})
            satrlar.append({"qator": eq, "mahsulot": m.pk if m else None, "nom": nom,
                            "kod": m.kod if m else "", "birlik": (m.birlik if m else "")
                            or h["birlik"] or "dona",
                            "miqdor": h["miqdor"], "narx": "" if narx is None else str(narx),
                            "valyuta": valyuta, "yangi": m is None})

        # Pul
        def yig(k):
            vs = [Decimal(h[k]) for _, h, _ in guruh if h[k]]
            return sum(vs, NOL) if vs else None
        tolandi, tolandi_d = yig("tolandi"), yig("tolandi_d")
        qarzga, qarzga_d = yig("qarzga"), yig("qarzga_d")
        turi = next((h["turi"] for _, h, _ in guruh if h["turi"]), "")
        if any(v is not None for v in (tolandi, tolandi_d, qarzga, qarzga_d)):
            pul = [tolandi or NOL, tolandi_d or NOL, qarzga or NOL, qarzga_d or NOL]
        else:
            if narxsiz and not xatolar:
                xatolar.append("summa noma'lum: «Narxi» yoki «To'landi» / «Qarzga» ustunini "
                               "to'ldiring")
            if turi == "qarz":
                pul = [NOL, NOL, jami["som"], jami["dollar"]]
            else:
                pul = [jami["som"], jami["dollar"], NOL, NOL]
        if any(p < 0 for p in pul):
            xatolar.append("summa manfiy")
        hujjat = "qarz" if (turi == "qarz" or (not turi and not pul[0] and not pul[1]
                                               and (pul[2] or pul[3]))) else "sotuv"
        qarzli = bool(pul[2] or pul[3]) or hujjat == "qarz"

        qd = next((h["qarzdor"] for _, h, _ in guruh
                   if h["qarzdor"]["familiya"] or h["qarzdor"]["ism"]), None)
        qarzdor = None
        if qarzli:
            if qd is None:
                xatolar.append("qarzga yozilgan, lekin qarzdor (familiya / ism) yo'q")
            else:
                topildi = _qarzdorni_top(qd, qtoliq, qnomlar)
                if topildi is not None:
                    qarzdor = {"id": topildi.pk, "familiya": topildi.familiya,
                               "ism": topildi.ism, "yangi": False}
                else:
                    qk = _yangi_kalit(qd, yangi_qarzdorlar)
                    yangi_qarzdorlar.setdefault(qk, dict(qd))
                    if qd["telefon"] and not yangi_qarzdorlar[qk]["telefon"]:
                        yangi_qarzdorlar[qk]["telefon"] = qd["telefon"]
                    if qd["hudud"] and not yangi_qarzdorlar[qk]["hudud"]:
                        yangi_qarzdorlar[qk]["hudud"] = qd["hudud"]
                    qarzdor = dict(qd, yangi=True, kalit=qk)

        sana = bosh["sana"]
        kalit_ = _kalit(bosh["chek"], sana, satrlar, qd or {}) if sana else ""
        takror = ""
        if kalit_ and kalit_ in qollangan:
            takror = "avvalgi importda kiritilgan"
        elif kalit_ and kalit_ in faylda_korilgan:
            takror = f"faylda takrorlangan ({faylda_korilgan[kalit_]}-qatorda ham bor)"
        if kalit_ and not takror:
            faylda_korilgan[kalit_] = guruh[0][0]

        kassir_nomi = bosh["kassir"]
        cheklar.append({
            "qatorlar": [g[0] for g in guruh], "sana": sana, "chek": bosh["chek"],
            "hujjat": hujjat, "kassir": kassirlar.get(_norm(kassir_nomi)) if kassir_nomi else None,
            "kassir_nomi": kassir_nomi, "qarzdor": qarzdor, "satrlar": satrlar,
            "tolandi": _q(pul[0]), "tolandi_d": _q(pul[1]),
            "qarzga": _q(pul[2]), "qarzga_d": _q(pul[3]),
            "izoh": next((h["izoh"] for _, h, _ in guruh if h["izoh"]), ""),
            "kalit": kalit_, "xato": "; ".join(xatolar)[:500], "takror": takror,
        })

    return {"cheklar": cheklar, "yangi_tovarlar": list(yangi_tovarlar.values()),
            "yangi_qarzdorlar": [dict(v, kalit=k) for k, v in yangi_qarzdorlar.items()],
            "qatorlar": len(holatlar)}


def sanoq(reja):
    n = {"jami": 0, "qollanadi": 0, "sotuv": 0, "qarz": 0, "xato": 0, "takror": 0,
         "tolandi": NOL, "tolandi_d": NOL, "qarzga": NOL, "qarzga_d": NOL,
         "yangi_tovarlar": len(reja.get("yangi_tovarlar", [])),
         "yangi_qarzdorlar": len(reja.get("yangi_qarzdorlar", []))}
    for c in reja.get("cheklar", []):
        n["jami"] += 1
        if c["xato"]:
            n["xato"] += 1
            continue
        if c["takror"]:
            n["takror"] += 1
            continue
        n["qollanadi"] += 1
        n[c["hujjat"]] += 1
        for k in ("tolandi", "tolandi_d", "qarzga", "qarzga_d"):
            n[k] += Decimal(c[k])
    return n


def qoldiq_tekshiruvi(reja):
    """Qoldiqdan ayirilsa yetmaydigan tovarlar: [{nom, kerak, bor}] (qoralamada ko'rsatiladi)."""
    from ombor.models import Mahsulot
    kerak = {}
    for c in reja.get("cheklar", []):
        if c["xato"] or c["takror"]:
            continue
        for s in c["satrlar"]:
            if s["mahsulot"]:
                kerak[s["mahsulot"]] = kerak.get(s["mahsulot"], NOL) + Decimal(s["miqdor"])
    yetmaydi = []
    for m in Mahsulot.objects.filter(pk__in=kerak).only("nom", "qoldiq", "birlik"):
        if kerak[m.pk] > m.qoldiq:
            yetmaydi.append({"nom": m.nom, "kerak": str(kerak[m.pk]), "bor": str(m.qoldiq),
                             "birlik": m.birlik})
    return sorted(yetmaydi, key=lambda x: x["nom"])


def fayldan_qoralama(fayl, izoh="", foydalanuvchi=None, qoldiqdan_ayir=False):
    from .models import ChekImport
    varaq, qatorlar = fayldan_oqi(fayl)
    if not qatorlar:
        raise ImportXatosi(f"«{varaq}» varag'ida birorta ham chek qatori yo'q.")
    reja = tahlil(qatorlar)
    if qoldiqdan_ayir:
        reja["qoldiq_yetmaydi"] = qoldiq_tekshiruvi(reja)
    return ChekImport.objects.create(
        fayl_nomi=(getattr(fayl, "name", "") or "")[:255], varaq=varaq[:100], izoh=izoh[:200],
        qoldiqdan_ayir=bool(qoldiqdan_ayir),
        foydalanuvchi=foydalanuvchi if getattr(foydalanuvchi, "pk", None) else None, reja=reja)


def _ombordan_ayir(hujjat, qatorlar, sana, imp, natija):
    """Sotilgan tovarni qoldiqdan ayiradi. Sotuv bo'lib o'tgan — qoldiq yetmasa rad etilmaydi,
    0 gacha tushadi (yetmagani natijaga yoziladi). Har qator chek sanasi bilan tarixga tushadi."""
    from ombor.models import HarakatTuri, Mahsulot, OmborHarakati
    from ombor.xizmat import qoldiqni_ozgartir
    for q in qatorlar:
        m = Mahsulot.objects.select_for_update().get(pk=q.mahsulot_id)
        miqdor = min(q.miqdor, max(m.qoldiq, NOL))
        if miqdor < q.miqdor:
            natija["yetmadi"].append({"nom": m.nom, "kerak": str(q.miqdor), "ayirildi": str(miqdor)})
        if miqdor <= 0:
            continue
        qoldiqni_ozgartir(m, -miqdor)
        h = OmborHarakati.objects.create(
            mahsulot=m, tur=HarakatTuri.CHIQIM, miqdor=miqdor,
            izoh=f"{hujjat._meta.verbose_name} #{hujjat.pk}: cheklar importi #{imp.pk}"[:200])
        OmborHarakati.objects.filter(pk=h.pk).update(sana=sana)
        natija["harakatlar"].append(h.pk)


# ---------- Qo'llash ----------

def _kurs(kun):
    from ombor.models import DollarKursi
    k = DollarKursi.objects.filter(sana__lte=kun, kurs__gt=0).order_by("-sana").first()
    return k.kurs if k else NOL


def qollash(imp):
    from ombor.models import Birlik, Mahsulot, Valyuta
    from qarz.models import Hudud, Qarz, QarzQator, Qarzdor, Tolov
    from ombor.excel_qarzdor import STANDART_HUDUD
    from .models import ChekImport, Sotuv, SotuvQator

    with transaction.atomic():
        imp = ChekImport.objects.select_for_update().get(pk=imp.pk)
        if imp.holat != ChekImport.QORALAMA:
            raise ImportXatosi("Bu import allaqachon qo'llangan yoki bekor qilingan.")
        qollangan = qollangan_kalitlar(imp.pk)
        natija = {"sotuvlar": [], "qarzlar": [], "tolovlar": [], "qarzdorlar": [],
                  "tovarlar": [], "kalitlar": [], "otkazildi": 0, "harakatlar": [], "yetmadi": []}
        nomlar, _ = _tovarlar()
        qtoliq, qnomlar = _qarzdorlar()
        yangi_qarzdorlar = {}
        birliklar = {b.value for b in Birlik}

        def tovar(s):
            if s["mahsulot"] and Mahsulot.objects.filter(pk=s["mahsulot"]).exists():
                return s["mahsulot"]
            m = nomlar.get(_norm(s["nom"]))
            if m is None:
                m = Mahsulot.objects.create(
                    nom=s["nom"][:120], birlik=s["birlik"] if s["birlik"] in birliklar else "dona",
                    valyuta=s["valyuta"], narx=Decimal(s["narx"]) if s["narx"] else NOL,
                    qoldiq=NOL, faol=False, manba={"chek_import": imp.pk})
                nomlar[_norm(m.nom)] = m
                natija["tovarlar"].append(m.pk)
            return m.pk

        # Qoralamadagi yangi qarzdor ma'lumoti (fayldagi barcha qatorlaridan yig'ilgan telefon, hudud)
        yangi_malumot = {y.get("kalit"): y for y in imp.reja.get("yangi_qarzdorlar", [])}

        def qarzdor(qd):
            if not qd.get("yangi"):
                if Qarzdor.objects.filter(pk=qd["id"]).exists():
                    return qd["id"]
                qd = dict(qd, telefon="")
            k = qd.get("kalit") or "|".join(kalit(qd["familiya"], qd["ism"], qd.get("telefon", "")))
            if k in yangi_qarzdorlar:
                return yangi_qarzdorlar[k]
            info = yangi_malumot.get(k, qd)
            # Qoralamadan keyin qo'shilgan bo'lishi mumkin
            topildi = _qarzdorni_top(info, qtoliq, qnomlar)
            if topildi is not None:
                yangi_qarzdorlar[k] = topildi.pk
                return topildi.pk
            nom = (info.get("hudud") or "").strip() or STANDART_HUDUD
            hudud = (Hudud.objects.filter(nom__iexact=nom).first()
                     or Hudud.objects.create(nom=nom[:80]))
            q = Qarzdor.objects.create(familiya=info["familiya"], ism=info["ism"],
                                       telefon=info.get("telefon", ""), hudud=hudud,
                                       izoh=f"Cheklar importi #{imp.pk}")
            natija["qarzdorlar"].append(q.pk)
            yangi_qarzdorlar[k] = q.pk
            return q.pk

        for c in imp.reja.get("cheklar", []):
            if c["xato"] or c["takror"]:
                natija["otkazildi"] += 1
                continue
            if c["kalit"] in qollangan:
                natija["otkazildi"] += 1
                continue
            qollangan.add(c["kalit"])
            sana = timezone.make_aware(datetime.fromisoformat(c["sana"]))
            kurs = _kurs(sana.date())
            izoh = f"Import #{imp.pk}"
            if c["chek"]:
                izoh += f", chek {c['chek']}"
            if c["kassir_nomi"] and not c["kassir"]:
                izoh += f", kassir: {c['kassir_nomi']}"
            if c["izoh"]:
                izoh += f" — {c['izoh']}"
            izoh = izoh[:200]
            tolandi, tolandi_d = Decimal(c["tolandi"]), Decimal(c["tolandi_d"])
            qarzga, qarzga_d = Decimal(c["qarzga"]), Decimal(c["qarzga_d"])
            qatorlar = [dict(s, mahsulot=tovar(s)) for s in c["satrlar"]]

            def qator_obyektlari(model, **ota):
                return [model(mahsulot_id=s["mahsulot"], mahsulot_nomi=s["nom"][:120],
                              birlik=s["birlik"][:10], miqdor=Decimal(s["miqdor"]),
                              narx=Decimal(s["narx"]) if s["narx"] else None,
                              valyuta=s["valyuta"], **ota) for s in qatorlar]

            if c["hujjat"] == "sotuv":
                s = Sotuv.objects.create(kassir_id=c["kassir"], jami=tolandi, jami_dollar=tolandi_d,
                                         kurs=kurs, izoh=izoh, yakunlangan=True)
                yaratilgan = SotuvQator.objects.bulk_create(qator_obyektlari(SotuvQator, sotuv=s))
                Sotuv.objects.filter(pk=s.pk).update(sana=sana)
                natija["sotuvlar"].append(s.pk)
                if imp.qoldiqdan_ayir:
                    _ombordan_ayir(s, yaratilgan, sana, imp, natija)
                if qarzga or qarzga_d:
                    q = Qarz.objects.create(kassir_id=c["kassir"], qarzdor_id=qarzdor(c["qarzdor"]),
                                            sotuv=s, jami=qarzga, jami_dollar=qarzga_d, kurs=kurs,
                                            izoh=izoh, yakunlangan=True)
                    Qarz.objects.filter(pk=q.pk).update(sana=sana)
                    natija["qarzlar"].append(q.pk)
            else:
                qid = qarzdor(c["qarzdor"])
                q = Qarz.objects.create(kassir_id=c["kassir"], qarzdor_id=qid,
                                        jami=qarzga + tolandi, jami_dollar=qarzga_d + tolandi_d,
                                        kurs=kurs, izoh=izoh, yakunlangan=True)
                yaratilgan = QarzQator.objects.bulk_create(qator_obyektlari(QarzQator, qarz=q))
                Qarz.objects.filter(pk=q.pk).update(sana=sana)
                natija["qarzlar"].append(q.pk)
                if imp.qoldiqdan_ayir:
                    _ombordan_ayir(q, yaratilgan, sana, imp, natija)
                # Qarz yozilayotganda darrov to'langan qismi — oldindan to'lov
                for summa, valyuta in ((tolandi, Valyuta.SOM), (tolandi_d, Valyuta.DOLLAR)):
                    if summa > 0:
                        t = Tolov.objects.create(qarzdor_id=qid, qarz=q, summa=summa,
                                                 valyuta=valyuta, izoh=izoh)
                        Tolov.objects.filter(pk=t.pk).update(sana=sana)
                        natija["tolovlar"].append(t.pk)
            natija["kalitlar"].append(c["kalit"])

        if not natija["kalitlar"]:
            raise ImportXatosi("Qo'llanadigan chek yo'q — hammasi xato yoki avval kiritilgan.")
        # pk faqat o'sadi: bundan kattasi — importdan keyin yozilgan to'lov (sanasi eski bo'lsa ham)
        natija["tolov_chegara"] = Tolov.objects.aggregate(m=Max("pk"))["m"] or 0
        imp.natija = natija
        imp.holat = ChekImport.QOLLANDI
        imp.qollangan = timezone.now()
        imp.save(update_fields=["natija", "holat", "qollangan"])
    return imp


# ---------- Bekor qilish ----------

def bekor_toqnashuvlari(imp):
    """Bekor qilishga to'sqinlik qiladigan o'zgarishlar (qaytarish yoki to'lov)."""
    from qarz.models import QarzQator
    from .models import Sotuv, SotuvQator
    n = imp.natija or {}
    sabab = []
    s_ids, q_ids = n.get("sotuvlar", []), n.get("qarzlar", [])
    for pk in (Sotuv.objects.filter(pk__in=s_ids)
               .filter(qaytarilgan_summa__gt=0) | Sotuv.objects.filter(pk__in=s_ids)
               .filter(qaytarilgan_summa_dollar__gt=0)).values_list("pk", flat=True):
        sabab.append(f"chek #{pk} da pul qaytarilgan")
    for pk in (SotuvQator.objects.filter(sotuv_id__in=s_ids, qaytarilgan__gt=0)
               .values_list("sotuv_id", flat=True).distinct()):
        sabab.append(f"chek #{pk} da tovar qaytarilgan")
    for pk in (QarzQator.objects.filter(qarz_id__in=q_ids, qaytarilgan__gt=0)
               .values_list("qarz_id", flat=True).distinct()):
        sabab.append(f"qarz #{pk} da tovar qaytarilgan")
    sabab += [f"{ism} allaqachon pul to'lagan" for ism in _tolab_bolganlar(imp)]
    return sorted(set(sabab))


def _keyin_tolaganlar(imp):
    """Import qo'llangandan keyin pul to'laganlar: {(qarzdor id, dollarmi)}. Qaytarib berilgan
    pul (manfiy to'lov) ayriladi."""
    from ombor.models import Valyuta
    from qarz.models import Tolov
    n = imp.natija or {}
    ozi = n.get("tolovlar", [])
    # Eski importlarda chegara yozilmagan: o'z to'lovining pk si, u ham bo'lmasa qo'llangan vaqt
    chegara = n.get("tolov_chegara", max(ozi, default=None))
    keyin = (Tolov.objects.filter(pk__gt=chegara) if chegara is not None
             else Tolov.objects.filter(sana__gt=imp.qollangan))
    yigindi = (keyin.exclude(pk__in=ozi).order_by()
               .values("qarzdor", "valyuta").annotate(s=Sum("summa")))
    return {(y["qarzdor"], y["valyuta"] == Valyuta.DOLLAR)
            for y in yigindi if y["s"] >= Decimal("0.01")}


def _tolab_bolganlar(imp):
    """Keyin pul to'lagan va import o'chsa balansi manfiyga tushadigan qarzdorlar ismlari.
    Importdan oldingi avans (manfiy balans) to'sqinlik qilmaydi."""
    from qarz.models import Qarz, Qarzdor, Tolov
    natija, tolagan = imp.natija or {}, _keyin_tolaganlar(imp)
    orqaga = defaultdict(lambda: [Decimal("0"), Decimal("0")])     # [so'm, dollar]
    for q in Qarz.objects.filter(pk__in=natija.get("qarzlar", [])):
        orqaga[q.qarzdor_id][0] -= q.sof_jami
        orqaga[q.qarzdor_id][1] -= q.sof_jami_dollar
    for t in Tolov.objects.filter(pk__in=natija.get("tolovlar", [])):
        orqaga[t.qarzdor_id][int(t.dollarmi)] += t.summa
    sent = Decimal("0.01")     # SQLite yig'indisidagi mayda xato manfiy bo'lib ko'rinmasin
    return [q.toliq_ism for q in Qarzdor.objects.filter(pk__in=orqaga)
            if any(f < 0 and (q.pk, dollarmi) in tolagan and (b + f).quantize(sent) < 0
                   for dollarmi, (b, f) in enumerate(
                       zip((q.balans, q.balans_dollar), orqaga[q.pk])))]


def bekor_qil(imp):
    from ombor.models import Mahsulot
    from qarz.models import Qarz, Qarzdor, Tolov
    from .models import ChekImport, Sotuv
    with transaction.atomic():
        imp = ChekImport.objects.select_for_update().get(pk=imp.pk)
        if imp.holat != ChekImport.QOLLANDI:
            raise ImportXatosi("Faqat qo'llangan importni bekor qilish mumkin.")
        toqnash = bekor_toqnashuvlari(imp)
        if toqnash:
            raise ImportXatosi(["Bekor qilib bo'lmaydi — keyin qaytarish yoki to'lov bo'lgan:"]
                               + toqnash[:10])
        n = imp.natija or {}
        # Ombordan ayirilgani qaytadi; import yozgan chiqim yozuvlari tarixdan o'chadi
        from ombor.models import OmborHarakati
        from ombor.xizmat import qoldiqni_ozgartir
        for h in OmborHarakati.objects.filter(pk__in=n.get("harakatlar", [])):
            qoldiqni_ozgartir(Mahsulot.objects.select_for_update().get(pk=h.mahsulot_id), h.miqdor)
            h.delete()
        Tolov.objects.filter(pk__in=n.get("tolovlar", [])).delete()
        Qarz.objects.filter(pk__in=n.get("qarzlar", [])).delete()
        Sotuv.objects.filter(pk__in=n.get("sotuvlar", [])).delete()
        qolgan = {"qarzdorlar": [], "tovarlar": []}
        for q in Qarzdor.objects.filter(pk__in=n.get("qarzdorlar", [])):
            if q.qarzlar.exists() or q.tolovlar.exists():
                qolgan["qarzdorlar"].append(q.pk)
            else:
                q.delete()
        for m in Mahsulot.objects.filter(pk__in=n.get("tovarlar", [])):
            if (m.qoldiq or m.sotuv_qatorlari.exists() or m.qarz_qatorlari.exists()
                    or m.harakatlar.exists()):
                qolgan["tovarlar"].append(m.pk)
                continue
            try:
                with transaction.atomic():
                    m.delete()
            except ProtectedError:
                qolgan["tovarlar"].append(m.pk)
        imp.natija = dict(n, qolgan=qolgan)
        imp.holat = ChekImport.BEKOR
        imp.bekor_qilingan = timezone.now()
        imp.save(update_fields=["natija", "holat", "bekor_qilingan"])
    return imp
