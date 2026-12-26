"""Tovar chizig'iga (`Mahsulot.chegara`) yetganda do'kon egasiga SMS.

Qoldiq juda ko'p yo'ldan o'zgaradi (sotuv, qarz, kirim, Excel, PDF, tuzatish), shuning uchun ularning
hech biriga ulanmagan: telefondagi «Xozmag SMS» ilovasi (1.3.0+) har 15 daqiqada navbat so'raganda
bazadan hisoblanadi.

    ilova → qoldiq/navbat/    ko'pi bilan bitta xabar
    ilova → qoldiq/natija/    ketdimi yoki xatomi

Bitta tushishga bitta SMS: xabarga kirgan tovarlarga `chegara_xabari` = xabarning `yaratilgan` vaqti
yoziladi va qoldiq chiziqdan ko'tarilgunicha turadi. Orada tushganlarning hammasi bitta SMSga yig'iladi.
Aniq xato bo'lsa (SIM da pul yo'q) belgilar bo'shatiladi va keyinroq yangi qoldiqlar bilan yangi xabar
tuziladi; natijasi noma'lum qolgan xabar qayta jo'natilmaydi.

Kunlik hisobot (`sms_hisobot.py`) ham shu navbatdan ketadi: kuniga bitta, kechqurun.

Egasining raqami `MALUMOT_DIR/.sms_egasi` faylida (baza ochiq omborga tushishi mumkin). Bo'sh — o'chiq.
"""
import os
from datetime import timedelta
from pathlib import Path

from django.conf import settings
from django.contrib import messages
from django.db import transaction
from django.db.models import Case, Exists, F, IntegerField, OuterRef, Q, Value, When
from django.http import JsonResponse
from django.shortcuts import redirect
from django.utils import timezone
from django.views.decorators.http import require_POST

from config import brend
from ombor.models import Mahsulot, OmborHarakati, tekis_matn

from . import sms_hisobot
from .models import QoldiqSms
from .sms import QAYTA_BERISH, XATODAN_KEYIN, natijalarni_oqi, sms_harf, telefon_kerak, telefon_raqami

# Ilovadagi Vaqt.kt bilan bir xil bo'lishi shart: kechasi egasi uyg'onmasin
SOAT_BOSH, SOAT_OXIR = 7, 22

ORALIQ = timedelta(minutes=30)      # ikki xabar orasi: shu orada tushganlar bitta SMSga yig'iladi
UZUNLIK = 300                       # ko'pi bilan ikkita SMS (2 x 153)
NOM_UZUNLIK = 40
ILOVA = (1, 3)                      # shu versiyadan boshlab so'raydi

H = QoldiqSms.Holat


# ---------- Egasining raqami ----------

def _fayl():
    return Path(settings.MALUMOT_DIR) / ".sms_egasi"


def egasi_raqami():
    try:
        return telefon_raqami(_fayl().read_text(encoding="utf-8"))
    except (OSError, UnicodeError):
        return ""


@require_POST
def egasi(request):
    kiritilgan = request.POST.get("telefon", "").strip()
    raqam = telefon_raqami(kiritilgan)
    if kiritilgan and not raqam:
        messages.error(request, "Raqam noto'g'ri. Masalan: 90 123 45 67.")
        return redirect("qarz:sms")
    vaqtincha = _fayl().with_name(".sms_egasi.tmp")
    vaqtincha.write_text(raqam, encoding="utf-8")
    os.replace(vaqtincha, _fayl())
    messages.success(request, f"Kunlik hisobot va kam qolgan tovarlar SMSi endi {raqam} raqamiga boradi." if raqam
                     else "Egasiga boradigan SMSlar o'chirildi.")
    return redirect("qarz:sms")


# ---------- Tovarlar va matn ----------

def tushganlar():
    """Chiziqqa yetgan, lekin hali xabar qilinmagan tovarlar: avval tugaganlari.

    Omborda hech qachon bo'lmagan (endi ochilgan, qoldig'i 0) tovar «tushgan» hisoblanmaydi."""
    bolgan = Exists(OmborHarakati.objects.filter(mahsulot=OuterRef("pk")))
    return (Mahsulot.objects.filter(Q(qoldiq__gt=0) | bolgan, faol=True, chegara__isnull=False,
                                    chegara_xabari__isnull=True, qoldiq__lte=F("chegara"))
            .order_by(Case(When(qoldiq__lte=0, then=Value(0)), default=Value(1), output_field=IntegerField()),
                      F("qoldiq") - F("chegara"), "nom"))


def xabar_matni(tovarlar):
    bosh, oxir = f"{brend.QISQA}, kam qolgan tovarlar: ", "."
    qismlar = []
    for m in tovarlar:
        nom = sms_harf(m.nom)[:NOM_UZUNLIK].strip() or m.kod
        holat = f"{tekis_matn(m.qoldiq)} {sms_harf(m.birlik)}" if m.qoldiq > 0 else "tugadi"
        qismlar.append(f"{nom} - {holat}")
    matn = ""
    for i, q in enumerate(qismlar):
        yangi = f"{matn}; {q}" if matn else q
        qolgani = len(qismlar) - i - 1
        dum = f" va yana {qolgani} ta" if qolgani else ""
        if matn and len(bosh + yangi + dum + oxir) > UZUNLIK:
            return f"{bosh}{matn} va yana {qolgani + 1} ta{oxir}"
        matn = yangi
    return bosh + matn + oxir


# ---------- Ilova so'rovlari ----------

def oyna_ochiq(hozir):
    return SOAT_BOSH <= hozir.hour < SOAT_OXIR


def hisobot_kerakmi(hozir):
    return (hozir.hour >= sms_hisobot.BOSH_SOAT
            and not QoldiqSms.objects.filter(tur=QoldiqSms.Tur.HISOBOT, yaratilgan__date=hozir.date()).exists())


def _navbatdagi(qurilma, hozir, kurs):
    """Shu telefonga hozir beriladigan xabar yoki None."""
    # Chiziqdan ko'tarilgan (yoki chizig'i olib tashlangan) tovar keyingi safar yana xabar qilinadi
    Mahsulot.objects.filter(Q(chegara__isnull=True) | Q(qoldiq__gt=F("chegara")),
                            chegara_xabari__isnull=False).update(chegara_xabari=None)
    x = QoldiqSms.objects.filter(holat=H.BERILDI).first()
    if x and x.qurilma != qurilma:
        x.holat, x.xato, x.vaqt = H.XATO, "Natijasi noma'lum: telefon almashtirilgan", hozir
        x.save()
        x = None
    if x:       # natijasi hali kelmagan: o'sha raqam bilan qayta beriladi, ilova takror jo'natmaydi
        if hozir - x.vaqt < QAYTA_BERISH:
            return None
        x.vaqt = hozir
        x.save()
        return x
    oxirgi = QoldiqSms.objects.first()
    if oxirgi and hozir - oxirgi.vaqt < (XATODAN_KEYIN if oxirgi.holat == H.XATO else ORALIQ):
        return None
    if hisobot_kerakmi(hozir):
        return QoldiqSms.objects.create(tur=QoldiqSms.Tur.HISOBOT, yaratilgan=hozir, vaqt=hozir, qurilma=qurilma,
                                        matn=sms_hisobot.hisobot_matni(hozir.date(), kurs))
    tovarlar = list(tushganlar())
    if not tovarlar:
        return None
    Mahsulot.objects.filter(pk__in=tushganlar().order_by().values("pk")).update(chegara_xabari=hozir)
    return QoldiqSms.objects.create(yaratilgan=hozir, vaqt=hozir, soni=len(tovarlar),
                                    matn=xabar_matni(tovarlar), qurilma=qurilma)


@telefon_kerak
@require_POST
def navbat(request):
    hozir, raqam = timezone.localtime(), egasi_raqami()
    if not raqam or not oyna_ochiq(hozir) or not request.sms_sim_joyida:
        return JsonResponse({"ochiq": False, "xabarlar": [], "qolgan": 0})
    kurs = sms_hisobot.kursni_ol() if hisobot_kerakmi(hozir) else None      # tarmoq tranzaksiyadan tashqarida
    with transaction.atomic():
        x = _navbatdagi(request.sms_belgi, hozir, kurs)
    return JsonResponse({"ochiq": True, "sim": request.sms_sim, "qolgan": 0, "xabarlar": [
        {"id": x.pk, "urinish": 1, "telefon": raqam, "matn": x.matn}] if x else []})


@telefon_kerak
@require_POST
def natija(request):
    try:
        natijalar = natijalarni_oqi(request)
    except ValueError:
        return JsonResponse({"xato": "So'rov noto'g'ri."}, status=400)
    with transaction.atomic():
        for x in QoldiqSms.objects.filter(pk__in=natijalar).exclude(holat=H.JONATILDI):
            _, kelgan, xato = natijalar[x.pk]
            if kelgan == "jonatildi":
                x.holat, x.xato = H.JONATILDI, ""
            elif x.holat != H.BERILDI:
                continue
            else:
                x.holat, x.xato = H.XATO, xato or ("Jo'natilmadi" if kelgan == "xato" else "Natijasi noma'lum")
                if kelgan == "xato":        # aniq ketmagan — tovarlar keyingi xabarga qaytadi
                    Mahsulot.objects.filter(chegara_xabari=x.yaratilgan).update(chegara_xabari=None)
            x.vaqt = timezone.now()
            x.save()
    return JsonResponse({"ok": True})


# ---------- «SMS xabarnoma» sahifasi uchun ----------

def holat(tanlangan):
    """`tanlangan` — SMS ketadigan SmsTelefon yoki None."""
    return {"egasi": egasi_raqami(), "ilova_eski": bool(tanlangan) and tanlangan.versiya_soni < ILOVA,
            "hisobot_soati": sms_hisobot.BOSH_SOAT,
            "chiziqli": Mahsulot.objects.filter(faol=True, chegara__isnull=False).count(),
            "qoldiq_smslar": QoldiqSms.objects.all()[:10]}
