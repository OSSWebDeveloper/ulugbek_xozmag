"""Omborni Excel orqali yangilash va yuklab olish (v3.0.0).

Yo'l: fayl yuklanadi -> **qoralama** (nima o'zgarishi ko'rsatiladi, qatorlarni
tuzatish/chiqarib tashlash mumkin) -> **qo'llash** -> kerak bo'lsa **bekor qilish**.

O'qish ikki xil faylni tushunadi:
  * saytning o'z shabloni (Kod | Tovar nomi | Birlik | Qoldiq | Narxi | Valyuta);
  * do'kon dasturining «Products …xlsx» eksporti (Товар | Остаток |
    Sotish narxi = «180726 UZS» …) — kodsiz, valyuta narx ichida yozilgan.
Ustunlar sarlavhasi bo'yicha topiladi, tartibi muhim emas. Faylda yo'q ustun
tovarda o'zgarmaydi (masalan faqat «Kod + Qoldiq» fayli faqat qoldiqni yangilaydi).

Tovar avval **kod** bo'yicha (kod — turgan joyi), kod bo'lmasa **nomi** bo'yicha
topiladi. Topilmasa — yangi tovar, kodi bo'sh bo'lsa navbatdagi bo'sh kod.
Qoldiq o'zgarsa ombor tarixiga (`OmborHarakati`) «Tuzatish» bo'lib yoziladi —
qoldiq boshqa hamma joydagidek izsiz o'zgarmaydi.
"""
import io
import re
from decimal import Decimal, InvalidOperation

from django.db import connection, transaction
from django.db.models import Case, IntegerField, OuterRef, ProtectedError, Q, Subquery, Value, When
from django.db.models.functions import Length
from django.utils import timezone
from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.worksheet.datavalidation import DataValidation

from config.brend import TAROZI

from . import chegara
from .models import (HOLAT_MAYDONLARI, KOD_MAX, Birlik, HarakatTuri, Mahsulot, OmborHarakati,
                     OmborYangilanish, Valyuta, YangilanishQatori, holatni_qoy, kod_yasa,
                     holat_mosmi, mahsulot_holati, tekis_son)

Qator = YangilanishQatori


class ExcelXatosi(Exception):
    """Foydalanuvchiga ko'rsatiladigan xato (bir nechta sabab bo'lishi mumkin)."""

    def __init__(self, sabablar):
        self.sabablar = sabablar if isinstance(sabablar, list) else [sabablar]
        super().__init__("; ".join(self.sabablar))


# ---------- Ustunlar ----------

USTUNLAR = ["kod", "nom", "birlik", "qoldiq", "narx", "valyuta", "kelish_narxi",
            "kelish_valyutasi", "shtrix_kod", *(["tarozi_kodi"] if TAROZI else []), "olish_birligi",
            "olish_miqdori", "faol"]
USTUN_NOMI = {"kod": "Kod", "nom": "Tovar nomi", "birlik": "Birlik", "qoldiq": "Qoldiq",
              "narx": "Narxi", "valyuta": "Valyuta", "kelish_narxi": "Kelish narxi",
              "kelish_valyutasi": "Kelish valyutasi", "shtrix_kod": "Shtrix kod",
              "tarozi_kodi": "Tarozi kodi", "olish_birligi": "Olish birligi",
              "olish_miqdori": "Bittasida", "faol": "Ko'rinadi"}
USTUN_ENI = {"kod": 9, "nom": 60, "birlik": 10, "qoldiq": 12, "narx": 14, "valyuta": 10,
             "kelish_narxi": 14, "kelish_valyutasi": 16, "shtrix_kod": 16,
             "tarozi_kodi": 12, "olish_birligi": 14, "olish_miqdori": 11, "faol": 11}
# Matn sifatida yoziladigan ustunlar: boshidagi nollar yo'qolmasin, 13 raqamli
# shtrix Excel'da 1,23E+12 bo'lib ketmasin
MATN_USTUNLARI = tuple(u for u in ("kod", "shtrix_kod", "tarozi_kodi") if u in USTUNLAR)
# Faqat shu ustunlar (+ kod/nom) bor fayl — «xarid narxlari fayli»: yashirilgan
# tovarni ochmaydi, chunki u ombordagi tovarlar ro'yxati emas.
KELISH_USTUNLARI = {"kelish_narxi", "kelish_valyutasi"}


def _norm(matn):
    matn = str(matn or "").lower().strip()
    matn = re.sub(r"[ʻʼ'`’‘]", "", matn)
    return re.sub(r"\s+", " ", matn)


SARLAVHALAR = {
    "kod": ["kod", "код", "tovar kodi", "joy kodi"],
    "nom": ["tovar nomi", "tovar", "nomi", "товар", "наименование", "название"],
    "birlik": ["birlik", "birligi", "olchov", "ед", "ед.", "единица", "ед. изм."],
    "qoldiq": ["qoldiq", "остаток", "soni", "miqdori", "количество"],
    "narx": ["narxi", "narx", "sotish narxi", "цена", "цена продажи"],
    "valyuta": ["valyuta", "валюта"],
    "kelish_narxi": ["kelish narxi", "kelish narx", "xarid narxi", "xarid narx",
                     "olish narxi", "закупочная цена", "цена закупки", "себестоимость"],
    "kelish_valyutasi": ["kelish valyutasi", "kelish valyuta", "xarid valyutasi",
                         "валюта закупки"],
    "shtrix_kod": ["shtrix kod", "shtrix kodi", "shtrix", "zavod shtrixi", "штрихкод",
                   "штрих-код", "штрих код", "barcode"],
    "tarozi_kodi": ["tarozi kodi", "tarozi", "tarozi shtrix identifikatori", "plu"],
    "olish_birligi": ["olish birligi", "olish birlik"],
    "olish_miqdori": ["bittasida", "olish miqdori", "olish birligida"],
    "faol": ["korinadi", "faol", "korinishi"],
}
# Tarozisiz do'konda faylda qolgan «Tarozi kodi» ustuni notanish ustundek o'tkaziladi
_SARLAVHA = {_norm(s): m for m, ss in SARLAVHALAR.items() if m in USTUNLAR for s in ss}

VALYUTA_SOZLARI = {
    Valyuta.SOM: {"uzs", "som", "sum", "сум", "сўм", "so‘m"},
    Valyuta.DOLLAR: {"usd", "$", "dollar", "доллар", "долл"},
}
BIRLIK_SOZLARI = {b.value: {_norm(b.value), _norm(b.label)} for b in Birlik}
BIRLIK_SOZLARI[Birlik.DONA] |= {"шт", "шт.", "dona", "ta"}
BIRLIK_SOZLARI[Birlik.KG] |= {"кг"}
BIRLIK_SOZLARI[Birlik.METR] |= {"м", "m", "метр"}
BIRLIK_SOZLARI[Birlik.LITR] |= {"л", "l", "литр"}


def valyutani_ani(matn):
    s = _norm(matn).replace(".", "")
    for val, sozlar in VALYUTA_SOZLARI.items():
        if s in sozlar:
            return val
    return None


def birlikni_ani(matn):
    s = _norm(matn)
    for b, sozlar in BIRLIK_SOZLARI.items():
        if s in sozlar:
            return b
    return None


HA_SOZLARI = {"ha", "1", "true", "yes", "да", "+", "korinadi", "faol"}
YOQ_SOZLARI = {"yoq", "0", "false", "no", "нет", "-", "yashirin", "yashirilgan"}


def valyuta_yozuvi(valyuta):
    return "USD" if valyuta == Valyuta.DOLLAR else "UZS"


# ---------- Qatorni o'qish ----------

def _son(qiymat, kasr):
    """Katakdagi son -> (Decimal | None, valyuta | None).

    «180726 UZS», «2.65 USD», «1 200,5» kabi matnlarni ham tushunadi.
    """
    if qiymat is None or (isinstance(qiymat, str) and not qiymat.strip()):
        return None, None
    valyuta = None
    if isinstance(qiymat, (int, float, Decimal)) and not isinstance(qiymat, bool):
        d = Decimal(str(qiymat))
    else:
        s = str(qiymat).strip().replace("\xa0", " ")
        m = re.match(r"^(.*?)\s*([A-Za-zА-Яа-яЎўʻ‘'$.]+)$", s)
        if m and valyutani_ani(m.group(2)):
            s, valyuta = m.group(1), valyutani_ani(m.group(2))
        s = s.replace(" ", "")
        s = s.replace(",", ".") if s.count(",") == 1 and "." not in s else s.replace(",", "")
        try:
            d = Decimal(s)
        except InvalidOperation:
            raise ValueError(f"«{qiymat}» son emas")
    if not d.is_finite():
        raise ValueError(f"«{qiymat}» son emas")
    d = d.quantize(Decimal(1).scaleb(-kasr))
    if abs(d) >= Decimal(10) ** (9 if kasr == 3 else 12):
        raise ValueError(f"«{qiymat}» juda katta")
    return d, valyuta


def _kod(qiymat):
    if qiymat is None or str(qiymat).strip() == "":
        return ""
    if isinstance(qiymat, float) and qiymat.is_integer():
        qiymat = int(qiymat)
    s = str(qiymat).strip()
    if not s.isdigit() or not 1 <= int(s) <= KOD_MAX:
        raise ValueError(f"kod «{s}» noto'g'ri — 0001 dan 99999 gacha bo'lishi kerak")
    return kod_yasa(s)


def _shtrix(qiymat):
    """Zavod shtrixi — tovar formasidagi qoidalar bilan bir xil. Bo'sh = yo'q."""
    if isinstance(qiymat, float) and qiymat.is_integer():
        qiymat = int(qiymat)
    s = str(qiymat if qiymat is not None else "").strip()
    if not s:
        return ""
    if not s.isascii() or not s.isdigit() or len(s) not in (8, 12, 13, 14):
        raise ValueError(f"«{s}» — shtrix kod 8, 12, 13 yoki 14 ta raqam bo'lsin")
    if (TAROZI and len(s) == 13 and s.startswith("2")) or (len(s) == 12 and s.startswith(("77", "88"))):
        raise ValueError(f"«{s}» — bu prefiks {'tarozi yoki ' if TAROZI else ''}chek kodlari uchun ajratilgan")
    return s


def _tarozi_kodi(qiymat):
    """Tarozi etiketkalaridagi doimiy identifikator: 000001 … 999999. Bo'sh = yo'q."""
    if isinstance(qiymat, float) and qiymat.is_integer():
        qiymat = int(qiymat)
    s = str(qiymat if qiymat is not None else "").strip()
    if not s:
        return ""
    if not s.isascii() or not s.isdigit() or len(s) > 6 or not 1 <= int(s) <= 999999:
        raise ValueError(f"«{s}» — tarozi kodi 1 dan 999999 gacha son bo'lsin")
    return f"{int(s):06d}"


def qatorni_tekshir(xom):
    """Bir qatorning xom qiymatlari (maydon -> katak) -> (holat, xato, ogohlantirish).

    Holatda faqat faylda bor ustunlar bo'ladi (+ `faol`: faylda bor tovar
    ko'rinadi). Qiymatlar `mahsulot_holati()` dagi ko'rinishda.
    """
    holat, xatolar, ogoh = {}, [], []
    if not (set(xom) & KELISH_USTUNLARI) or set(xom) - KELISH_USTUNLARI - {"kod", "nom"}:
        holat["faol"] = True
    if "faol" in xom and str(xom["faol"] if xom["faol"] is not None else "").strip():
        soz = _norm(xom["faol"])
        if soz in HA_SOZLARI:
            holat["faol"] = True
        elif soz in YOQ_SOZLARI:
            holat["faol"] = False
        else:
            xatolar.append(f"Ko'rinadi: «{xom['faol']}» — Ha yoki Yo'q yozing")
    if "kod" in xom:
        try:
            holat["kod"] = _kod(xom["kod"])
        except ValueError as e:
            xatolar.append(str(e))
            holat["kod"] = str(xom["kod"]).strip()[:10]

    if "nom" in xom:
        # Nom aynan fayldagidek: do'kon dasturida «SHlang sam 15» va
        # «shlang  sam 15» — ikki alohida tovar (faqat chetdagi bo'shliq olinadi)
        nom = str(xom["nom"] if xom["nom"] is not None else "").strip()
        if not nom:
            xatolar.append("tovar nomi bo'sh")
        elif len(nom) > 120:
            xatolar.append("tovar nomi 120 belgidan uzun")
        holat["nom"] = nom

    if "birlik" in xom and str(xom["birlik"] or "").strip():
        b = birlikni_ani(xom["birlik"])
        if not b:
            xatolar.append(f"birlik «{xom['birlik']}» noma'lum — "
                           f"{', '.join(x.value for x in Birlik)}")
        holat["birlik"] = b or str(xom["birlik"])

    narx_valyutasi = None
    for m, kasr in (("qoldiq", 3), ("narx", 4)):
        if m not in xom:
            continue
        try:
            d, val = _son(xom[m], kasr)
            if d is not None and d < 0 and m == "narx":
                raise ValueError(f"«{xom[m]}» manfiy")
        except ValueError as e:
            xatolar.append(f"{USTUN_NOMI[m]}: {e}")
            holat[m] = str(xom[m])
            continue
        holat[m] = tekis_son(d)          # bo'sh katak = 0
        if m == "narx" and val:
            narx_valyutasi = val

    if "valyuta" in xom and str(xom["valyuta"] or "").strip():
        val = valyutani_ani(xom["valyuta"])
        if not val:
            xatolar.append(f"valyuta «{xom['valyuta']}» noma'lum — UZS yoki USD yozing")
        holat["valyuta"] = val or str(xom["valyuta"])
        if val and narx_valyutasi and narx_valyutasi != val:
            ogoh.append("narx yonidagi valyuta «Valyuta» ustunidan farq qiladi — ustundagisi olindi")
    elif narx_valyutasi:
        holat["valyuta"] = narx_valyutasi

    kelish_valyutasi = None
    if "kelish_narxi" in xom:
        try:
            d, kelish_valyutasi = _son(xom["kelish_narxi"], 4)
            if d is not None and d < 0:
                raise ValueError(f"«{xom['kelish_narxi']}» manfiy")
            holat["kelish_narxi"] = "" if d is None else tekis_son(d)   # bo'sh = noma'lum
        except ValueError as e:
            xatolar.append(f"{USTUN_NOMI['kelish_narxi']}: {e}")
            holat["kelish_narxi"] = str(xom["kelish_narxi"])
    if "kelish_valyutasi" in xom and str(xom["kelish_valyutasi"] or "").strip():
        val = valyutani_ani(xom["kelish_valyutasi"])
        if not val:
            xatolar.append(f"kelish valyutasi «{xom['kelish_valyutasi']}» noma'lum — "
                           f"UZS yoki USD yozing")
        holat["kelish_valyutasi"] = val or str(xom["kelish_valyutasi"])
        if val and kelish_valyutasi and kelish_valyutasi != val:
            ogoh.append("kelish narxi yonidagi valyuta «Kelish valyutasi» ustunidan farq "
                        "qiladi — ustundagisi olindi")
    elif kelish_valyutasi:
        holat["kelish_valyutasi"] = kelish_valyutasi

    for m, tekshir in (("shtrix_kod", _shtrix), ("tarozi_kodi", _tarozi_kodi)):
        if m in xom:
            try:
                holat[m] = tekshir(xom[m])
            except ValueError as e:
                xatolar.append(f"{USTUN_NOMI[m]}: {e}")
                holat[m] = str(xom[m]).strip()[:20]   # 14 dan uzuni xatoligicha qolsin
    if "olish_birligi" in xom:
        matn = str(xom["olish_birligi"] if xom["olish_birligi"] is not None else "").strip()
        b = birlikni_ani(matn) if matn else ""
        if b is None:
            xatolar.append(f"olish birligi «{matn}» noma'lum — "
                           f"{', '.join(x.value for x in Birlik)}")
        holat["olish_birligi"] = matn if b is None else b
    if "olish_miqdori" in xom:
        try:
            d, _val = _son(xom["olish_miqdori"], 3)
            if d is not None and d <= 0:
                raise ValueError(f"«{xom['olish_miqdori']}» noldan katta bo'lsin")
            holat["olish_miqdori"] = "1" if d is None else tekis_son(d)
        except ValueError as e:
            xatolar.append(f"{USTUN_NOMI['olish_miqdori']}: {e}")
            holat["olish_miqdori"] = str(xom["olish_miqdori"])
    return holat, "; ".join(xatolar), "; ".join(ogoh)


def kelishni_tekisla(holat):
    """Kelish narxi bor-u valyutasi aytilmagan bo'lsa — tovarning o'z valyutasi
    (tovar formasidagi qoida bilan bir xil); narxi yo'q bo'lsa valyutasi ham yo'q."""
    if holat.get("kelish_narxi", "") == "":
        holat["kelish_valyutasi"] = ""
    elif not holat.get("kelish_valyutasi"):
        holat["kelish_valyutasi"] = holat.get("valyuta") or Valyuta.SOM
    # Tovar modeli save() dagi qoida (bulk_update uni chaqirmaydi): olish birligi
    # sotuv birligining o'zi yoki bo'sh bo'lsa — 1 ga 1
    if "olish_birligi" in holat or "olish_miqdori" in holat:
        if not holat.get("olish_birligi") or holat.get("olish_birligi") == holat.get("birlik"):
            holat["olish_birligi"], holat["olish_miqdori"] = "", "1"
    return holat


def fayldan_oqi(fayl):
    """Excel faylini o'qiydi. (ustunlar, [(excel_qatori, xom), ...]) qaytaradi."""
    try:
        wb = load_workbook(fayl, read_only=True, data_only=True)
    except Exception:
        raise ExcelXatosi("Faylni o'qib bo'lmadi — u .xlsx Excel fayli bo'lishi kerak.")
    try:
        satrlar = wb.worksheets[0].iter_rows(values_only=True)
        ustunlar, sarlavha_qatori = None, 0
        for i, satr in enumerate(satrlar, start=1):
            topilgan = {}
            for j, katak in enumerate(satr or ()):
                m = _SARLAVHA.get(_norm(katak))
                if m and m not in topilgan:
                    topilgan[m] = j
            if "nom" in topilgan or ("kod" in topilgan and len(topilgan) > 1):
                ustunlar, sarlavha_qatori = topilgan, i
                break
            if i >= 15:
                break
        if not ustunlar:
            raise ExcelXatosi("Sarlavha qatori topilmadi: «Tovar nomi» (yoki «Товар») "
                              "yoki «Kod» ustuni bo'lishi kerak. Shablonni yuklab oling.")
        qatorlar = []
        for i, satr in enumerate(satrlar, start=sarlavha_qatori + 1):
            satr = satr or ()
            xom = {m: (satr[j] if j < len(satr) else None) for m, j in ustunlar.items()}
            if all(v is None or str(v).strip() == "" for v in xom.values()):
                continue
            qatorlar.append((i, xom))
        return set(ustunlar), qatorlar
    finally:
        wb.close()


# ---------- Tahlil: qoralama tuzish ----------

def _bosh_holat():
    return {"kod": "", "nom": "", "birlik": Birlik.DONA, "qoldiq": "0", "narx": "0",
            "valyuta": Valyuta.SOM, "faol": True, "kelish_narxi": "", "kelish_valyutasi": "",
            "shtrix_kod": "", **({"tarozi_kodi": ""} if TAROZI else {}), "olish_birligi": "", "olish_miqdori": "1"}


class _KodBeruvchi:
    """Kodsiz yangi tovarga navbatdagi bo'sh kodni beradi."""

    def __init__(self, band):
        self.band = {int(k) for k in band if k and str(k).isdigit()}
        self.keyingi = max(self.band, default=0) + 1

    def ber(self):
        while self.keyingi <= KOD_MAX and self.keyingi in self.band:
            self.keyingi += 1
        if self.keyingi > KOD_MAX:                 # oxiriga yetdi — bo'shliqlardan
            self.keyingi = next((k for k in range(1, KOD_MAX + 1) if k not in self.band), None)
            if self.keyingi is None:
                return None
        self.band.add(self.keyingi)
        return kod_yasa(self.keyingi)


def tahlil_qil(yangilanish, xom_qatorlar):
    """Fayl qatorlarini hozirgi ombor bilan solishtirib, qoralama qatorlarini yozadi."""
    mahsulotlar = list(Mahsulot.objects.all())
    kod_boyicha = {m.kod: m for m in mahsulotlar}
    nom_boyicha = {m.nom: m for m in mahsulotlar}          # nom unique

    tekshirilgan, fayl_kodlari, fayl_nomlari = [], {}, {}
    fayl_noyob = {"shtrix_kod": {}, "tarozi_kodi": {}}
    for excel_qator, xom in xom_qatorlar:
        holat, xato, ogoh = qatorni_tekshir(xom)
        for maydon, korilgan in fayl_noyob.items():
            qiymat = holat.get(maydon)
            if not xato and qiymat:
                if qiymat in korilgan:
                    xato = (f"{USTUN_NOMI[maydon].lower()} {qiymat} faylda takrorlangan "
                            f"({korilgan[qiymat]}-qatorda ham bor)")
                else:
                    korilgan[qiymat] = excel_qator
        kod, nom = holat.get("kod", ""), holat.get("nom")
        if not xato and kod:
            if kod in fayl_kodlari:
                xato = f"kod {kod} faylda takrorlangan ({fayl_kodlari[kod]}-qatorda ham bor)"
            else:
                fayl_kodlari[kod] = excel_qator
        if not xato and nom:
            if nom in fayl_nomlari:
                xato = f"bu nom faylda takrorlangan ({fayl_nomlari[nom]}-qatorda ham bor)"
            else:
                fayl_nomlari[nom] = excel_qator
        if not xato and not kod and not nom:
            xato = "kod ham, nom ham yo'q"
        tekshirilgan.append((excel_qator, holat, xato, ogoh))

    kodlar = _KodBeruvchi(set(kod_boyicha) | set(fayl_kodlari))
    ishlatilgan = set()          # faylga mos kelgan tovarlar (id)
    natija, ozgarmagan = {}, 0

    # 1-o'tish: kodi omborda bor qatorlar (kod — tovarning joyi, asosiy kalit).
    # 2-o'tish: qolganlari — nomi bo'yicha yoki yangi tovar.
    for otish in (1, 2):
        for idx, (excel_qator, holat, xato, ogoh) in enumerate(tekshirilgan):
            if idx in natija:
                continue
            kod = holat.get("kod", "")
            if xato:
                if otish == 2:
                    natija[idx] = Qator(amal=Qator.XATO, excel_qator=excel_qator, kod=kod[:4],
                                        yangi=holat, xato=xato[:300], ogohlantirish=ogoh[:300])
                continue
            if otish == 1:
                if kod not in kod_boyicha:
                    continue
                mahsulot = kod_boyicha[kod]
            else:
                mahsulot = nom_boyicha.get(holat.get("nom"))
                if mahsulot is not None and mahsulot.pk in ishlatilgan:
                    mahsulot = None
            if mahsulot is not None:
                ishlatilgan.add(mahsulot.pk)
                eski = mahsulot_holati(mahsulot)
                yangi = kelishni_tekisla(eski | holat)
                if not kod:
                    yangi["kod"] = eski["kod"]
                if yangi == eski:
                    ozgarmagan += 1
                    natija[idx] = None
                else:
                    natija[idx] = Qator(amal=Qator.OZGARDI, excel_qator=excel_qator,
                                        mahsulot=mahsulot, kod=yangi["kod"], eski=eski,
                                        yangi=yangi, ogohlantirish=ogoh[:300])
            elif not holat.get("nom"):
                natija[idx] = Qator(amal=Qator.XATO, excel_qator=excel_qator, kod=kod,
                                    yangi=holat, xato=f"{kod} kodli tovar omborda yo'q, "
                                                      f"yangi tovar uchun nomi kerak")
            else:
                yangi = kelishni_tekisla(_bosh_holat() | holat)
                if not kod:
                    yangi["kod"] = kodlar.ber()
                    if not yangi["kod"]:
                        natija[idx] = Qator(amal=Qator.XATO, excel_qator=excel_qator, yangi=holat,
                                            xato="bo'sh kod qolmadi (99999 to'lgan)")
                        continue
                natija[idx] = Qator(amal=Qator.YANGI, excel_qator=excel_qator,
                                    kod=yangi["kod"], yangi=yangi, ogohlantirish=ogoh[:300])

    qatorlar = [natija[i] for i in sorted(natija) if natija[i] is not None]
    if yangilanish.yoqlarini_yashir:
        # Xato qator aytgan tovarga (kodi, bo'lmasa nomi bo'yicha) tegilmaydi. `ishlatilgan` dan
        # alohida: to'g'ri qator shu tovarga baribir mos keladi.
        xatodagi = [kod_boyicha.get(q.yangi.get("kod")) or nom_boyicha.get(q.yangi.get("nom"))
                    for q in qatorlar if q.amal == Qator.XATO]
        asralgan = ishlatilgan | {m.pk for m in xatodagi if m}
        for m in mahsulotlar:
            if m.pk not in asralgan and m.faol:
                eski = mahsulot_holati(m)
                qatorlar.append(Qator(amal=Qator.YASHIRILDI, mahsulot=m, kod=m.kod, eski=eski,
                                      yangi=eski | {"faol": False}))
    for q in qatorlar:
        q.yangilanish = yangilanish
    Qator.objects.bulk_create(qatorlar, batch_size=500)
    yangilanish.jami_qator = len(xom_qatorlar)
    yangilanish.ozgarmagan = ozgarmagan
    yangilanish.save(update_fields=["jami_qator", "ozgarmagan"])
    return yangilanish


def fayldan_qoralama(fayl, yoqlarini_yashir=False, izoh=""):
    ustunlar, xom = fayldan_oqi(fayl)
    if not xom:
        raise ExcelXatosi("Faylda birorta ham tovar qatori yo'q.")
    # Almashtirish faqat to'liq ombor fayli bilan: «Tovar nomi» va «Qoldiq» ustuni bo'lmagan
    # fayl (Kod + Qoldiq, xarid narxlari ...) faqat o'z qatorlarini yangilaydi.
    if not {"nom", "qoldiq"} <= set(ustunlar):
        yoqlarini_yashir = False
    with transaction.atomic():
        y = OmborYangilanish.objects.create(
            fayl_nomi=(getattr(fayl, "name", "") or "")[:255],
            yoqlarini_yashir=yoqlarini_yashir, izoh=izoh[:200])
        tahlil_qil(y, xom)
        asl = eksport_holati(fayl)
        eskirganini_belgila(y, asl["tovar"])
        from . import excel_qarzdor
        try:
            qarzdorlar = excel_qarzdor.fayldan_oqi(fayl)
        except Exception:
            raise ExcelXatosi("«Qarzdorlar» varag'ini o'qib bo'lmadi.")
        if qarzdorlar:
            y.qarzdor_reja = excel_qarzdor.tahlil(qarzdorlar, asl["qarzdor"])
            y.save(update_fields=["qarzdor_reja"])
        return y


# ---------- Fayl olingandan keyingi sotuv va to'lovlar ----------
# Eksport faylining yashirin varag'ida o'sha paytdagi qoldiq va qarzlar turadi. Fayl keyinroq
# yuklansa shundan bilinadi: qaysi sonni odam o'zgartirgan, qaysi biri shunchaki eskirgan.

ASL_VARAQ = "_eksport"


def _asl_yoz(wb, tovarlar_, qarzdorlar):
    from .excel_qarzdor import _balans, kalit
    ws = wb.create_sheet(ASL_VARAQ)
    ws.sheet_state = "hidden"
    ws.append(["BizaroPOS: fayl olingan paytdagi holat, o'zgartirmang", timezone.now().isoformat()])
    for kod, qoldiq in tovarlar_:
        ws.append(["tovar", kod, qoldiq])
    for q in qarzdorlar:
        som, dollar = _balans(q)
        ws.append(["qarzdor", "|".join(kalit(q.familiya, q.ism, q.telefon)), str(som), str(dollar)])


def eksport_holati(fayl):
    """{"tovar": {kod: qoldiq}, "qarzdor": {kalit: (so'm, dollar)}}; boshqa dastur fayli bo'lsa bo'sh."""
    natija = {"tovar": {}, "qarzdor": {}}
    if hasattr(fayl, "seek"):
        fayl.seek(0)
    wb = load_workbook(fayl, read_only=True, data_only=True)
    try:
        if ASL_VARAQ not in wb.sheetnames:
            return natija
        for satr in wb[ASL_VARAQ].iter_rows(min_row=2, values_only=True):
            tur, kalit, *sonlar = [str(k) if k is not None else "" for k in satr]
            if tur == "tovar" and sonlar:
                natija["tovar"][kalit] = sonlar[0]
            elif tur == "qarzdor" and len(sonlar) > 1:
                natija["qarzdor"][kalit] = (sonlar[0], sonlar[1])
    except (ValueError, KeyError):
        return {"tovar": {}, "qarzdor": {}}
    finally:
        wb.close()
    return natija


def eskirganini_belgila(yangilanish, asl):
    """Fayl olingandan keyin saytda qoldig'i o'zgargan qatorlarga ogohlantirish yozadi."""
    eskirgan, belgilangan = {}, []
    for q in yangilanish.qatorlar.filter(amal=Qator.OZGARDI):
        olingan, saytda, faylda = asl.get(q.eski["kod"]), q.eski["qoldiq"], q.yangi["qoldiq"]
        if olingan is None or olingan == saytda or faylda == saytda:
            continue
        gap = f"fayl olingandan keyin saytda qoldiq o'zgargan: {olingan} → {saytda}"
        if faylda == olingan:
            eskirgan[str(q.mahsulot_id)] = olingan
        q.ogohlantirish = "; ".join(x for x in (q.ogohlantirish, gap) if x)[:300]
        belgilangan.append(q)
    Qator.objects.bulk_update(belgilangan, ["ogohlantirish"], batch_size=500)
    yangilanish.eskirgan = eskirgan
    yangilanish.save(update_fields=["eskirgan"])


def eskirgan_soni(yangilanish):
    """(tovarlar, qarzdorlar) — eski fayl orqaga qaytarib yuboradigan yozuvlar soni."""
    return (len(yangilanish.eskirgan or {}),
            sum(bool(r.get("eskirgan")) for r in yangilanish.qarzdor_reja or []))


# ---------- Qoralama qatorini tuzatish ----------

def _mos_mahsulot(holat):
    kod, nom = holat.get("kod") or "", holat.get("nom") or ""
    if kod:
        m = Mahsulot.objects.filter(kod=kod).first()
        if m:
            return m
    if nom:      # kodsiz — nomi bo'yicha; yangi kod bilan — tovar boshqa joyga ko'chmoqda
        return Mahsulot.objects.filter(nom=nom).first()
    return None


def qator_formasi_uchun(qator):
    """Tuzatish formasining boshlang'ich qiymatlari — tovarning to'liq holati."""
    asos = _bosh_holat()
    if qator.eski:
        asos = dict(qator.eski)
    elif qator.amal == Qator.XATO:
        m = _mos_mahsulot({k: v for k, v in (qator.yangi or {}).items() if k in ("kod", "nom")})
        if m:
            asos = mahsulot_holati(m)
    return asos | (qator.yangi or {})


# Tuzatish formasida yo'q ustunlar; olish birligi va miqdori birga yuradi
FORMASIZ = (("shtrix_kod",), *([("tarozi_kodi",)] if TAROZI else []),
            ("olish_birligi", "olish_miqdori"))


def _fayldagilar(qator):
    """Qoralama qatoridagi fayldan kelgan formasiz qiymatlar -> (holat, ogohlantirishlar).

    Tovarning o'zinikiga (yangi tovarda — boshlang'ich qiymatga) teng guruh olinmaydi: qator
    boshqa tovarga ko'chsa, unga begona shtrix yoki bo'sh qiymat yozilmasin.
    """
    asos = qator.eski or (_bosh_holat() if qator.amal == Qator.YANGI else {})
    holat, ogohlar = {}, []
    for guruh in FORMASIZ:
        bor = {m: qator.yangi[m] for m in guruh if m in (qator.yangi or {})}
        if all(asos.get(m) == v for m, v in bor.items()):
            continue
        toza, xato, _ = qatorni_tekshir(bor)      # xato qatorda xom qiymat turgan bo'lishi mumkin
        if xato:
            ogohlar.append(f"{xato} — olinmadi")
        else:
            holat |= {m: toza[m] for m in bor}
    return holat, ogohlar


def _bandlik(boshqalar, maydon, qiymat, mahsulot):
    """Qiymat qoralamaning boshqa qatorida yoki boshqa tovarda band bo'lsa — sababi."""
    toqnash = [q for q in boshqalar.exclude(amal=Qator.YASHIRILDI)
               if (q.yangi or {}).get(maydon) == qiymat]
    if toqnash:
        joy = f" ({toqnash[0].excel_qator}-qator)" if toqnash[0].excel_qator else ""
        return f"«{qiymat}» qoralamaning boshqa qatorida ham bor{joy}."
    egasi = Mahsulot.objects.filter(**{maydon: qiymat}).exclude(
        pk=mahsulot.pk if mahsulot else None).first()
    if egasi and not boshqalar.filter(mahsulot=egasi, amal=Qator.OZGARDI).exists():
        return f"«{qiymat}» omborda boshqa tovarda band: {egasi.kod} {egasi.nom}."
    return None


def qatorni_yangila(qator, holat, ogoh=""):
    """Qoralamadagi qatorni yangi qiymatlar bilan qayta hisoblaydi.

    Xato bo'lsa matnini qaytaradi va hech narsa saqlanmaydi.
    """
    boshqalar = (qator.yangilanish.qatorlar.exclude(pk=qator.pk).exclude(amal=Qator.XATO)
                 .filter(chiqarilgan=False))
    mahsulot = _mos_mahsulot(holat)
    fayldan, ogohlar = _fayldagilar(qator)
    holat = fayldan | holat                       # formadagi maydonlar ustun
    # Formada tuzatib bo'lmaydi — band shtrix/tarozi kodi olinmaydi, qator saqlanaveradi
    for maydon in ("shtrix_kod", "tarozi_kodi"):
        sabab = holat.get(maydon) and _bandlik(boshqalar, maydon, holat[maydon], mahsulot)
        if sabab:
            del holat[maydon]
            ogohlar.append(f"{USTUN_NOMI[maydon]} {sabab[:-1]} — olinmadi")
    if mahsulot is not None:
        band = boshqalar.filter(mahsulot=mahsulot).exclude(amal=Qator.YASHIRILDI).first()
        if band:
            joy = f" ({band.excel_qator}-qator)" if band.excel_qator else ""
            return f"Bu tovar ({mahsulot.kod}) qoralamaning boshqa qatorida ham bor{joy}."
        eski = mahsulot_holati(mahsulot)
        yangi = kelishni_tekisla(eski | holat)
        if not holat.get("kod"):
            yangi["kod"] = eski["kod"]
        amal = Qator.OZGARDI
    else:
        eski, yangi, amal = None, kelishni_tekisla(_bosh_holat() | holat), Qator.YANGI
        if not yangi["kod"]:
            yangi["kod"] = _KodBeruvchi(set(Mahsulot.objects.values_list("kod", flat=True))
                                        | set(boshqalar.values_list("kod", flat=True))).ber()
    for maydon, nomi in (("kod", "Kod"), ("nom", "Nom")):
        sabab = _bandlik(boshqalar, maydon, yangi[maydon], mahsulot)
        if sabab:
            return f"{nomi} {sabab}"
    with transaction.atomic():
        if mahsulot is not None:     # «yashirish»ga tushgan bo'lsa — qaytarib olinadi
            boshqalar.filter(mahsulot=mahsulot, amal=Qator.YASHIRILDI).delete()
        qator.mahsulot, qator.amal, qator.eski, qator.yangi = mahsulot, amal, eski, yangi
        qator.kod, qator.xato = yangi["kod"], ""
        qator.ogohlantirish = "; ".join(x for x in (ogoh, *ogohlar) if x)[:300]
        qator.chiqarilgan = False
        qator.save()
    return None


# ---------- Qo'llash ----------

def _yakuniy_toqnashuvlar(qatorlar):
    """Qo'llashdan keyin bir kod (yoki nom) ikki tovarga tushib qolmasinmi."""
    ozgaradigan = {q.mahsulot_id: q.yangi for q in qatorlar
                   if q.amal in (Qator.OZGARDI, Qator.YASHIRILDI) and q.mahsulot_id}
    sabablar = []
    for maydon, nomi in (("kod", "kod"), ("nom", "nom"), ("shtrix_kod", "shtrix kod"),
                         *([("tarozi_kodi", "tarozi kodi")] if TAROZI else [])):
        band = {}
        for pk, qiymat in Mahsulot.objects.values_list("pk", maydon):
            qiymat = ozgaradigan.get(pk, {}).get(maydon, qiymat)
            if qiymat or maydon in ("kod", "nom"):
                band.setdefault(qiymat, []).append(f"tovar #{pk}")
        for q in qatorlar:
            if q.amal == Qator.YANGI and (q.yangi.get(maydon) or maydon in ("kod", "nom")):
                band.setdefault(q.yangi[maydon], []).append(f"{q.excel_qator or '—'}-qator")
        sabablar += [f"{nomi} «{k}» ikki joyda: {', '.join(v)}"
                     for k, v in band.items() if len(v) > 1]
    return sabablar


def _vaqtinchalik(i):
    """Almashuv paytidagi vaqtinchalik kod: «~0000» … «~zzzz» (raqam emas — hech bir
    haqiqiy kod bilan to'qnashmaydi)."""
    belgilar = "0123456789abcdefghijklmnopqrstuvwxyz"
    s = ""
    for _ in range(4):
        i, r = divmod(i, 36)
        s = belgilar[r] + s
    return "~" + s


def _ustunlarni_yoz(yozuvlar):
    """[(obyekt, maydon nomlari), ...] — `bulk_update` o'rniga: har yozuvga oddiy UPDATE, bir xil
    ustunlilar bitta `executemany` da. `bulk_update` ning CASE ifodasi 10 000 tovarda daqiqalab
    ishlardi. U kabi save() va signallar chaqirilmaydi. Tranzaksiya ichida chaqiring."""
    guruhlar = {}
    for obj, maydonlar in yozuvlar:
        if maydonlar:
            guruhlar.setdefault((type(obj), tuple(maydonlar)), []).append(obj)
    q = connection.ops.quote_name
    with connection.cursor() as kursor:
        for (model, nomlar), obyektlar in guruhlar.items():
            maydonlar = [model._meta.get_field(n) for n in nomlar]
            ustunlar = ", ".join(f"{q(f.column)} = %s" for f in maydonlar)
            sql = f"UPDATE {q(model._meta.db_table)} SET {ustunlar} WHERE {q(model._meta.pk.column)} = %s"
            kursor.executemany(sql, [
                [f.get_db_prep_save(getattr(o, f.attname), connection) for f in maydonlar] + [o.pk]
                for o in obyektlar])


def _holatlarni_yoz(juftlar, izoh):
    """[(mahsulot, holat), ...] ni bazaga yozadi, qoldiq farqini tarixga yozadi.

    Kod yoki nom almashsa (A<->B) unique cheklov xalaqit bermasin deb avval
    vaqtinchalik qiymat beriladi.
    """
    if not juftlar:
        return
    eski_qoldiq = {m.pk: m.qoldiq for m, _ in juftlar}
    almashadigan = [m for m, h in juftlar if m.kod != h["kod"] or m.nom != h["nom"]]
    for i, m in enumerate(almashadigan):
        m.kod, m.nom = _vaqtinchalik(i), f"~{m.pk}~"
    _ustunlarni_yoz([(m, ("kod", "nom")) for m in almashadigan])
    # Shtrix va tarozi kodi ham unique: almashadiganlari avval bo'shatiladi
    for maydon in ("shtrix_kod", "tarozi_kodi"):
        boshat = [m for m, h in juftlar
                  if maydon in h and (getattr(m, maydon) or "") != (h[maydon] or "")
                  and getattr(m, maydon)]
        for m in boshat:
            setattr(m, maydon, None)
        _ustunlarni_yoz([(m, (maydon,)) for m in boshat])

    harakatlar, yozuvlar = [], []
    for m, h in juftlar:
        bazada = {k: getattr(m, k) for k in HOLAT_MAYDONLARI}   # hozir bazada turgani
        holatni_qoy(m, h)
        yozuvlar.append((m, [k for k, v in bazada.items() if getattr(m, k) != v]))
        farq = m.qoldiq - eski_qoldiq[m.pk]
        if farq:
            harakatlar.append(OmborHarakati(mahsulot=m, tur=HarakatTuri.TUZATISH,
                                            miqdor=farq, izoh=izoh[:200]))
    _ustunlarni_yoz(yozuvlar)
    OmborHarakati.objects.bulk_create(harakatlar, batch_size=500)


def qollash(yangilanish, saqla=False):
    """`saqla` — fayl olingandan keyin saytda o'zgargan qoldiq va qarzlar joyida qoladi;
    aks holda hammasi fayldagidek bo'ladi (zaxirani tiklash)."""
    if yangilanish.holat != OmborYangilanish.QORALAMA:
        raise ExcelXatosi("Faqat qoralamani qo'llash mumkin.")
    izoh = f"Excel #{yangilanish.pk}: {yangilanish.nomi}"
    with transaction.atomic():
        qatorlar = list(yangilanish.qatorlar.filter(chiqarilgan=False).exclude(amal=Qator.XATO)
                        .select_related("mahsulot"))
        yoqolgan = [q.kod for q in qatorlar if q.amal != Qator.YANGI and q.mahsulot_id is None]
        if yoqolgan:
            raise ExcelXatosi(f"Bu tovarlar qoralama tuzilgandan keyin o'chirilgan: "
                              f"{', '.join(yoqolgan[:20])}. Ularni chiqarib tashlang.")
        sabablar = _yakuniy_toqnashuvlar(qatorlar)
        if sabablar:
            raise ExcelXatosi(sabablar[:20])

        mavjud = [q for q in qatorlar if q.amal != Qator.YANGI]
        for q in mavjud:
            # Qoralamadan keyin sotuv/kirim bo'lgan bo'lishi mumkin: faqat fayl
            # o'zgartirgan maydonlar yoziladi, qolgani tovarning hozirgi holatidan
            farq = {k: v for k, v in q.yangi.items() if (q.eski or {}).get(k) != v}
            if saqla and "qoldiq" in farq and farq["qoldiq"] == yangilanish.eskirgan.get(str(q.mahsulot_id)):
                del farq["qoldiq"]
            q.eski = mahsulot_holati(q.mahsulot)
            q.yangi = q.eski | farq
        _holatlarni_yoz([(q.mahsulot, q.yangi) for q in mavjud], izoh)

        yangilari = []
        for q in qatorlar:
            if q.amal == Qator.YANGI:
                m = Mahsulot()
                holatni_qoy(m, q.yangi)
                yangilari.append(m)
        Mahsulot.objects.bulk_create(yangilari, batch_size=500)
        if yangilari:
            yangilanish.qatorlar.filter(amal=Qator.YANGI, chiqarilgan=False).update(
                mahsulot=Subquery(Mahsulot.objects.filter(kod=OuterRef("kod")).values("pk")[:1]))
            pk_xarita = dict(Mahsulot.objects.filter(kod__in=[m.kod for m in yangilari])
                             .values_list("kod", "pk"))
            OmborHarakati.objects.bulk_create(
                [OmborHarakati(mahsulot_id=pk_xarita[m.kod], tur=HarakatTuri.KIRIM,
                               miqdor=m.qoldiq, izoh=f"Boshlang'ich qoldiq ({izoh})"[:200])
                 for m in yangilari if m.qoldiq], batch_size=500)

        _ustunlarni_yoz([(q, ("eski", "yangi")) for q in mavjud])
        if yangilanish.qarzdor_reja:
            from . import excel_qarzdor
            yangilanish.qarzdor_natija = excel_qarzdor.qollash(yangilanish.qarzdor_reja, izoh, saqla)
        yangilanish.holat = OmborYangilanish.QOLLANDI
        yangilanish.qollangan = timezone.now()
        yangilanish.save(update_fields=["holat", "qollangan", "qarzdor_natija"])
    return yangilanish


# ---------- Bekor qilish ----------

def bekor_toqnashuvlari(yangilanish):
    """Bekor qilishga xalaqit beradigan narsalar — keyin o'zgargan tovarlar.

    [(kod, sabab, keyingi_yangilanish | None), ...] qaytaradi.
    """
    qatorlar = list(yangilanish.qatorlar.filter(chiqarilgan=False).exclude(amal=Qator.XATO)
                    .select_related("mahsulot"))
    toqnash = []
    for q in qatorlar:
        if q.mahsulot is None:
            toqnash.append((q.kod, "tovar keyinroq o'chirilgan"))
        elif not holat_mosmi(mahsulot_holati(q.mahsulot), q.yangi):
            toqnash.append((q.mahsulot.kod, "tovar keyin yana o'zgargan (sotuv, kirim yoki tahrir)"))
    # Eski kod/nomga qaytishda uni boshqa tovar egallab olgan bo'lmasin
    qaytadigan = {q.mahsulot_id for q in qatorlar}
    for maydon in ("kod", "nom"):
        eskilari = {q.eski[maydon] for q in qatorlar
                    if q.amal == Qator.OZGARDI and q.eski[maydon] != q.yangi[maydon]}
        for m in Mahsulot.objects.filter(**{f"{maydon}__in": list(eskilari)}):
            if m.pk not in qaytadigan:
                toqnash.append((m.kod, f"eski {maydon}ni keyin boshqa tovar olgan"))

    natija = []
    for kod, sabab in toqnash:
        keyingi = (OmborYangilanish.objects
                   .filter(holat=OmborYangilanish.QOLLANDI, qollangan__gt=yangilanish.qollangan)
                   .filter(Q(qatorlar__kod=kod) | Q(qatorlar__eski__kod=kod))
                   .distinct().order_by("-qollangan").first())
        natija.append((kod, sabab, keyingi))
    return natija


def bekor_qil(yangilanish):
    if yangilanish.holat != OmborYangilanish.QOLLANDI:
        raise ExcelXatosi("Faqat qo'llangan yangilanishni bekor qilish mumkin.")
    izoh = f"Excel #{yangilanish.pk} bekor qilindi"
    with transaction.atomic():
        toqnash = bekor_toqnashuvlari(yangilanish)
        if toqnash:
            raise ExcelXatosi([f"{k}: {s}" for k, s, _ in toqnash[:20]])
        qatorlar = list(yangilanish.qatorlar.filter(chiqarilgan=False).exclude(amal=Qator.XATO)
                        .select_related("mahsulot"))
        yangilar = [q.mahsulot_id for q in qatorlar if q.amal == Qator.YANGI]
        try:
            Mahsulot.objects.filter(pk__in=yangilar).delete()
        except ProtectedError:
            raise ExcelXatosi("Yangi qo'shilgan tovarlarning ba'zisi allaqachon sotuv yoki "
                              "qarzga yozilgan — bekor qilib bo'lmaydi.")
        _holatlarni_yoz([(q.mahsulot, q.eski) for q in qatorlar if q.amal != Qator.YANGI], izoh)
        yangilanish.qarzi_qoldi = []
        if yangilanish.qarzdor_natija:
            from . import excel_qarzdor
            try:
                yangilanish.qarzi_qoldi = excel_qarzdor.bekor_qil(yangilanish.qarzdor_natija)
            except excel_qarzdor.BekorQilinmaydi as e:
                raise ExcelXatosi(str(e))
        yangilanish.holat = OmborYangilanish.BEKOR
        yangilanish.bekor_qilingan = timezone.now()
        yangilanish.save(update_fields=["holat", "bekor_qilingan"])
    return yangilanish


# ---------- Ro'yxat va yuklab olish ----------

def tovarlar(q="", valyuta="", kam_birinchi=False, toifa="", yashirilgan=False,
             bor_birinchi=False):
    """Ombor ro'yxati va eksport uchun bir xil filtr. `toifa` — ombor/chegara.py dagi nom.

    `bor_birinchi` — kassa qidiruvi uchun: natijalar soni cheklangan, tugagan tovarlar
    borlarini ro'yxatdan siqib chiqarmasin. Kod yoki shtrixga aniq moslik baribir
    birinchi turadi: kassir shu tovarni so'radi, tugagani ham ko'rinsin.
    """
    qs = Mahsulot.objects.all()
    if not yashirilgan:
        qs = qs.filter(faol=True)
    q = (q or "").strip()
    bor_tartibi = [When(qoldiq__gt=0, then=Value(1))]
    if q:
        raqam = q.replace(" ", "")
        izlov = Q()
        for soz in q.split():
            izlov &= Q(nom__icontains=soz)
        aniq = Q(shtrix_kod=raqam)
        if raqam.isdigit() and len(raqam) <= 10 and 1 <= int(raqam) <= KOD_MAX:
            aniq |= Q(kod=kod_yasa(raqam))
        bor_tartibi.insert(0, When(aniq, then=Value(0)))
        qs = qs.filter(izlov | aniq)
    if valyuta in (Valyuta.SOM, Valyuta.DOLLAR):
        qs = qs.filter(valyuta=valyuta)
    if toifa:
        qs = qs.filter(chegara.shart(toifa))
    # «Kam qolganlar birinchi»: omborda qolgan hajmiga teskari tartib
    qs = qs.annotate(kg_tartibi=Case(
        When(birlik=Birlik.KG, then=Value(0)), default=Value(1), output_field=IntegerField(),
    ))
    if bor_birinchi:
        return qs.annotate(bor_tartibi=Case(
            *bor_tartibi, default=Value(2), output_field=IntegerField(),
        )).order_by("bor_tartibi", "kg_tartibi", Length("kod"), "kod")
    # Kod matn: uzunligi avval, aks holda 10000 1001 dan oldin turib qoladi
    return (qs.order_by("kg_tartibi", "qoldiq", Length("kod"), "kod") if kam_birinchi
            else qs.order_by("kg_tartibi", Length("kod"), "kod"))


def _harf(i):
    return chr(ord("A") + i)


def excel_yoz(mahsulotlar, qarzdorlar=(), sotuvlar=False, cheklar=0):
    """Tovarlardan (yoki bo'sh ro'yxatdan — shablon) .xlsx baytlari; 2-varoq — qarzdorlar,
    `sotuvlar` bo'lsa 3-varoq — oxirgi 30 kunlik sotuv tarixi (faqat ma'lumot, yuklanmaydi);
    `cheklar=N` bo'lsa o'sha varoqda 30 kun o'rniga oxirgi N ta chek."""
    wb = Workbook()
    ws = wb.active
    ws.title = "Ombor"
    ws.append([USTUN_NOMI[m] for m in USTUNLAR])
    for i, m in enumerate(USTUNLAR):
        c = ws.cell(row=1, column=i + 1)
        c.font = Font(bold=True, color="FFFFFF")
        c.fill = PatternFill("solid", fgColor="2F7AE0")
        c.alignment = Alignment(horizontal="center", vertical="center")
        ws.column_dimensions[_harf(i)].width = USTUN_ENI[m]
    ws.row_dimensions[1].height = 24
    ws.freeze_panes = "C2"
    n = 1
    asl, qarzdorlar = [], list(qarzdorlar)
    for m in mahsulotlar:
        asl.append((m.kod, tekis_son(m.qoldiq)))
        ikki = bool(m.olish_birligi) and m.olish_birligi != m.birlik
        ws.append([m.kod, m.nom, m.birlik, m.qoldiq, m.narx, valyuta_yozuvi(m.valyuta),
                   m.kelish_narxi,
                   valyuta_yozuvi(m.kelish_valyutasi) if m.kelish_narxi is not None else None,
                   m.shtrix_kod or None, *([m.tarozi_kodi or None] if TAROZI else []),
                   m.olish_birligi if ikki else None, m.olish_miqdori if ikki else None,
                   "Ha" if m.faol else "Yo'q"])
        n += 1
    oxiri = max(n, 2) + 2000
    for ustun in MATN_USTUNLARI:              # 00001 boshidagi nollar yo'qolmasin
        j = USTUNLAR.index(ustun) + 1
        for (katak,) in ws.iter_rows(min_row=2, max_row=oxiri, min_col=j, max_col=j):
            katak.number_format = "@"
    for ustun, fmt in (("qoldiq", "#,##0.###"), ("narx", "#,##0.####"),
                       ("kelish_narxi", "#,##0.####"), ("olish_miqdori", "#,##0.###")):
        j = USTUNLAR.index(ustun) + 1
        for (katak,) in ws.iter_rows(min_row=2, max_row=n, min_col=j, max_col=j):
            katak.number_format = fmt
    ws.auto_filter.ref = f"A1:{_harf(len(USTUNLAR) - 1)}{n}"
    birliklar = '"' + ",".join(b.value for b in Birlik) + '"'
    for maydon, royxat in (("valyuta", '"UZS,USD"'), ("kelish_valyutasi", '"UZS,USD"'),
                           ("birlik", birliklar), ("olish_birligi", birliklar),
                           ("faol", '"Ha,Yo\'q"')):
        dv = DataValidation(type="list", formula1=royxat, allow_blank=True)
        ws.add_data_validation(dv)
        h = _harf(USTUNLAR.index(maydon))
        dv.add(f"{h}2:{h}{oxiri}")
    from .excel_qarzdor import varaq_yoz
    varaq_yoz(wb, qarzdorlar)
    if sotuvlar or cheklar:
        from .excel_sotuv import varaq_yoz as sotuv_varaq
        sotuv_varaq(wb, soni=cheklar)
    _yoriqnoma(wb, cheklar)
    if asl or qarzdorlar:
        _asl_yoz(wb, asl, qarzdorlar)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _yoriqnoma(wb, cheklar=0):
    ws = wb.create_sheet("Yo'riqnoma")
    ws.column_dimensions["A"].width = 18
    ws.column_dimensions["B"].width = 95
    ws.append(["Ombor shabloni", ""])
    ws["A1"].font = Font(bold=True, size=14)
    for a, b in [
        ("Kod", "0001 … 99999 — tovar turgan joyi. Bo'sh qolsa navbatdagi bo'sh "
                "kod beriladi. Tovar avval kod bo'yicha topiladi."),
        ("Tovar nomi", "Kod bo'lmasa tovar nomi bo'yicha topiladi (harfma-harf bir xil)."),
        ("Birlik", ", ".join(b.value for b in Birlik) + " — bo'sh bo'lsa dona."),
        ("Qoldiq", "Omborda qolgan miqdor (kasr bo'lishi mumkin: 12,5). O'zgarsa ombor "
                   "tarixiga «Tuzatish» bo'lib yoziladi."),
        ("Narxi", "Faqat son (180726 yoki 2,65)."),
        ("Valyuta", "UZS (so'm) yoki USD (dollar)."),
        ("Kelish narxi", "Xarid narxi, 1 sotuv birligi uchun (2,2 yoki «2.2 USD»). Bo'sh "
                         "katak — kelish narxi noma'lum."),
        ("Kelish valyutasi", "UZS yoki USD. Bo'sh bo'lsa tovarning valyutasi olinadi."),
        ("Shtrix kod", "Zavod shtrixi (8, 12, 13 yoki 14 raqam). Bo'sh — shtrixi yo'q."),
        *([("Tarozi kodi", "Tarozi etiketkalaridagi doimiy raqam (000001 …). Eski etiketkalar "
                           "o'qilishi uchun o'zgartirmang; bo'sh bo'lsa tarozi o'zi beradi.")] if TAROZI else []),
        ("Olish birligi", "Tovar boshqa birlikda olinsa (rulon, pachka). Bo'sh — sotuv "
                          "birligining o'zi."),
        ("Bittasida", "1 olish birligida nechta sotuv birligi bor: 1 rulon = 100 metr."),
        ("Ko'rinadi", "Ha yoki Yo'q. Yo'q — tovar yashirilgan."),
        ("", ""),
        ("Qanday ishlaydi", "1) Fayl yuklanadi — ombor hali o'zgarmaydi."),
        ("", "2) Nima o'zgarishi ko'rsatiladi: yangi, o'zgargan, xato qatorlar."),
        ("", "3) Kerak bo'lsa qatorni tuzatasiz yoki chiqarib tashlaysiz, keyin «Qo'llash»."),
        ("", "4) Xato bo'lsa «Bekor qilish» — ombor avvalgi holatiga qaytadi."),
        ("", ""),
        ("Muhim", "Faylda yo'q ustun o'zgarmaydi: faqat «Kod» va «Qoldiq» ustunli fayl faqat "
                  "qoldiqni yangilaydi."),
        ("", "Faqat «Kod» (yoki «Tovar nomi») va «Kelish narxi» ustunli fayl faqat xarid "
             "narxini yangilaydi — yashirilgan tovarlar yashirinligicha qoladi."),
        ("", "Do'kon dasturining «Products …xlsx» faylini ham to'g'ridan-to'g'ri yuklash mumkin."),
        ("", ""),
        ("Qarzdorlar varag'i", "Familiya, ism, telefon, hudud, izoh va qolgan qarz (so'm, $ alohida). "
                               "Qarzdor familiya + ism + telefon bo'yicha topiladi, bo'lmasa yangisi "
                               "qo'shiladi; qolgan qarz fayldagidek bo'ladi (farq «Boshlang'ich qarz» "
                               "yoki to'lov bo'lib yoziladi). Qarz katagi bo'sh bo'lsa yoki faylda yo'q "
                               "qarzdorga tegilmaydi; qarz tugagan bo'lsa 0 yozing."),
        ("Sotuvlar varag'i", (f"Oxirgi {cheklar} ta chek" if cheklar else "Oxirgi 30 kunlik sotuv tarixi") +
                             ": har qator — chekdagi bitta tovar. Chekning "
                             "puli (to'landi / qarzga) chekning birinchi qatorida. Faqat ma'lumot uchun — "
                             "fayl qayta yuklanganda bu varaq o'qilmaydi."),
    ]:
        ws.append([a, b])
    for row in ws.iter_rows(min_row=2):
        row[0].font = Font(bold=True)
        row[1].alignment = Alignment(wrap_text=True, vertical="top")
