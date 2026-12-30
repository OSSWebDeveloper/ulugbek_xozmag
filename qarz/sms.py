"""Qarzdorlarga oylik SMS eslatma — telefondagi «Xozmag SMS» ilovasi (sms_ilova/) uchun.
(Kam qolgan tovarlar haqida egasiga SMS — `sms_qoldiq.py`.)

Har oyning 3-sanasida qarzi bor har bir qarzdorga bitta SMS boradi. SMS telefonning SIM
kartasidan ketadi; sayt faqat kimga va nima yozilishini aytadi:

    ilova → ulash/    shu telefon tanlanganmi, tanlangan bo'lsa holati
    ilova → navbat/   navbatdagi xabarlar (ko'pi bilan LIMIT ta)
    ilova → natija/   har bir xabar ketdimi yoki xatomi

Ilovada login-parol yo'q. Ilova ochilgan har bir telefon `SmsTelefon` ro'yxatiga tushadi va
«SMS xabarnoma» sahifasida ko'rinadi; SMS qaysi biridan ketishi o'sha yerda tanlanadi. Tanlov
`MALUMOT_DIR/.sms_telefon` faylida: ichida telefonning ilovada ko'rinadigan 16 belgili belgisi
(`python sms_ilova/telefon_tanla.py` ham yozadi). Belgi — telefondagi maxfiy kalitning xeshi, undan
kalitni topib bo'lmaydi. Boshqa telefonlarga qarzdorlar haqida hech narsa berilmaydi.

Ilova o'chirib qayta o'rnatilsa kalit ham yangi bo'ladi: bitta telefon ro'yxatda ikki marta turadi
(`eski_nusxalar`). Ro'yxatdan chiqarish taqiq emas: ilova o'sha telefonda ishlab tursa, keyingi
murojaatida yana ro'yxatga tushadi, lekin tanlanmaguncha unga hech narsa berilmaydi.

SIM: ilova (1.4.0+) har so'rovda telefondagi SIMlarni aytadi, sayt javobda tanlanganini (`sim`)
qaytaradi. Tanlanmagan bo'lsa null: ilova o'z sozlamasi bo'yicha jo'natadi. Tanlangan SIM telefonda
yo'q bo'lsa xabar berilmaydi — boshqa raqamdan jimgina ketmasin.

Bir kishiga ikki marta SMS bormasligi uchun:
  * oy + qarzdor bo'yicha bitta yozuv (`sms_oyiga_bitta`);
  * telefonga berilgan xabar (`berildi`) natijasi kelmasa QAYTA_BERISH dan keyin **o'sha urinish
    raqami bilan** qayta beriladi — ilova bu raqamni allaqachon jo'natgan bo'lsa faqat natijasini aytadi;
  * natijasi noma'lum qolgan xabar qayta jo'natilmaydi.
"""
import hashlib
import hmac
import json
import os
import re
import unicodedata
from datetime import timedelta
from decimal import Decimal
from functools import wraps
from pathlib import Path

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_not_required
from django.db import transaction
from django.db.models import Count, F, Sum
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from config import brend
from ombor.models import Valyuta

from . import sms_ilova
from .models import Qarz, Qarzdor, SmsTelefon, SmsXabar, Tolov, _pul

# Ilovadagi Vaqt.kt bilan bir xil bo'lishi shart
KUN = 3              # shu sanada boshlanadi
OXIRGI_KUN = 5       # telefon 3-sanada o'chiq bo'lsa, shu kungacha yetkaziladi
SOAT_BOSH, SOAT_OXIR = 10, 20

LIMIT = 12           # Android bitta ilovaga 30 daqiqada 30 ta SMS ga ruxsat beradi
URINISH_CHEGARA = 6
QAYTA_BERISH = timedelta(minutes=30)
XATODAN_KEYIN = timedelta(hours=2)

TELEFON_CHEGARA = 20                  # ro'yxatga login'siz tushiladi — cheksiz o'smasin
TELEFON_YANGI = timedelta(days=30)    # shuncha vaqt ulanmagani ro'yxatda ko'rinmaydi
ILOVA_SIM = (1, 4)                    # shu versiyadan boshlab SIMlarni aytadi
TELEFON_JIM = timedelta(days=1)       # ishlab turgan ilova kuniga kamida bir marta ulanadi (Fon.kt)

H = SmsXabar.Holat


# ---------- Vaqt ----------

def oyna_ochiq(hozir):
    return KUN <= hozir.day <= OXIRGI_KUN and SOAT_BOSH <= hozir.hour < SOAT_OXIR


def keyingi_sana(hozir):
    """Joriy yoki keyingi jo'natish boshlanadigan sana."""
    kun = hozir.date()
    tugadi = kun.day > OXIRGI_KUN or (kun.day == OXIRGI_KUN and hozir.hour >= SOAT_OXIR)
    if tugadi:
        kun = kun.replace(day=1) + timedelta(days=32)
    return kun.replace(day=KUN)


# ---------- Matn ----------

_KIRILL = dict(zip("абвгдежзийклмнопрстуфхэўқғҳ",
                   "a b v g d e j z i y k l m n o p r s t u f x e o' q g' h".split()))
_KIRILL |= {"ё": "yo", "ц": "ts", "ч": "ch", "ш": "sh", "щ": "sh", "ъ": "'", "ы": "i", "ь": "",
            "ю": "yu", "я": "ya"}


def sms_harf(matn):
    """Oddiy lotin harflariga o'tkazadi: aks holda SMS 160 o'rniga 70 belgidan bo'linib ketadi."""
    natija = []
    for h in re.sub("[‘’ʻʼ`´]", "'", matn):
        past = h.lower()
        if past in _KIRILL:
            y = _KIRILL[past]
            natija.append(y[:1].upper() + y[1:] if h != past else y)
        else:
            natija.append(h)
    matn = unicodedata.normalize("NFKD", "".join(natija)).encode("ascii", "ignore").decode()
    return re.sub(r"\s+", " ", re.sub(r"[^A-Za-z0-9 '.,()/-]", "", matn)).strip()


def _son(d):
    return f"{d:,.2f}".replace(",", " ").removesuffix(".00")


def summa_matni(som, dollar):
    qismlar = []
    if som > 0:
        qismlar.append(f"{_son(som)} so'm")
    if dollar > 0:
        qismlar.append(f"{_son(dollar)} $")
    return " va ".join(qismlar)


def xabar_matni(qarzdor, som, dollar):
    ism = sms_harf(qarzdor.toliq_ism)[:40].strip()
    return (f"Hurmatli {ism}, {brend.SMS_DOKON}dan qarzingiz {summa_matni(som, dollar)}. "
            "Iltimos, qarzingizni to'lang.")


def telefon_raqami(matn):
    """'90 123-45-67', '+998901234567', '901234567 / 935554433' → '+998901234567'; bo'lmasa ''."""
    for bolak in re.split(r"[,;/\n]| va ", matn or ""):
        r = re.sub(r"\D", "", bolak)
        if len(r) == 12 and r.startswith("998"):
            return "+" + r
        if len(r) == 9:
            return "+998" + r
    return ""


# ---------- Qarzlar ----------

def qarzi_borlar():
    """{qarzdor_id: (so'm, dollar)} — faqat qarzi qolganlar. `Qarzdor.balans` bilan bir xil hisob,
    lekin har qarzdorga alohida so'rovsiz. Ortiqcha to'langan valyuta 0 deb olinadi."""
    nol = Decimal("0")
    som, dollar = {}, {}
    for q in Qarz.objects.order_by().values("qarzdor").annotate(
            s=Sum(F("jami") - F("qaytarilgan_summa")),
            d=Sum(F("jami_dollar") - F("qaytarilgan_summa_dollar"))):
        som[q["qarzdor"]], dollar[q["qarzdor"]] = _pul(q["s"]), _pul(q["d"])
    for t in Tolov.objects.order_by().values("qarzdor", "valyuta").annotate(s=Sum("summa")):
        hisob = dollar if t["valyuta"] == Valyuta.DOLLAR else som
        hisob[t["qarzdor"]] = hisob.get(t["qarzdor"], nol) - _pul(t["s"])
    natija = {}
    for pk in som.keys() | dollar.keys():
        s, d = max(som.get(pk, nol), nol), max(dollar.get(pk, nol), nol)
        if s > 0 or d > 0:
            natija[pk] = (s, d)
    return natija


def sonlar(oy):
    bor = dict(SmsXabar.objects.filter(oy=oy).order_by().values_list("holat").annotate(Count("pk")))
    return {h: bor.get(h, 0) for h in H.values}


# ---------- Ilova bilan aloqa ----------

def tanlangan_belgi():
    try:
        belgi = (Path(settings.MALUMOT_DIR) / ".sms_telefon").read_text(encoding="utf-8").strip().lower()
    except (OSError, UnicodeError):
        return ""
    return belgi if re.fullmatch(r"[0-9a-f]{16}", belgi) else ""


def _belgi(request):
    """So'rov yuborgan telefonning belgisi; kalit noto'g'ri ko'rinishda bo'lsa ''."""
    bosh, _, kalit = request.headers.get("Authorization", "").partition(" ")
    if bosh != "Bearer" or not re.fullmatch(r"[0-9a-f]{64}", kalit):
        return ""
    return hashlib.sha256(kalit.encode()).hexdigest()[:16]


def _simlar(request):
    """Ilova aytgan SIMlar: ro'yxat, None (ruxsat yo'q) yoki False (so'rovda bu haqda gap yo'q).

    So'rov har qanday telefondan kelishi mumkin, shuning uchun faqat kerakligi olinadi. Operator
    o'rniga SIM raqami yozilgan bo'lsa saqlanmaydi."""
    try:
        kelgan = json.loads(request.body)["simlar"]
        if kelgan is None:
            return None
        natija = []
        for s in kelgan[:4]:
            pk, orin = s["id"], s["orin"]
            nom = " ".join(str(s["nom"]).encode("utf-8", "ignore").decode().split())[:30]
            if type(pk) is not int or type(orin) is not int or not (0 <= pk < 2**31 and 1 <= orin <= 9):
                return False
            natija.append({"id": pk, "orin": orin, "nom": "" if len(re.findall(r"\d", nom)) > 4 else nom})
        return natija
    except (ValueError, KeyError, TypeError, RecursionError):
        return False


def sim_nomi(s):
    return f"SIM {s['orin']}" + (f": {s['nom']}" if s["nom"] else "")


def royxatga_ol(request, belgi):
    """Telefonni ro'yxatga yozadi. Nomi va versiyasi User-Agent'da: `XozmagSms/1.2.0 (TECNO LH6n)`
    (boshi `brend.SMS_ILOVA`); 1.1.0 faqat `XozmagSms` deydi."""
    m = re.fullmatch(re.escape(brend.SMS_ILOVA) + r"(?:/([0-9.]{1,12}) \(([ -~]{1,60})\))?",
                     request.headers.get("User-Agent", ""))
    if not m:
        return
    versiya, nom = m[1] or "", (m[2] or "").strip()
    hozir = timezone.now()
    t = SmsTelefon.objects.filter(belgi=belgi).first()
    simlar = _simlar(request)
    if simlar is False:
        simlar = t.simlar if t else None
    # Ilova ochiq turganda har 30 soniyada so'raydi — bazaga har safar yozilmaydi
    if t and (t.nom, t.versiya, t.simlar) == (nom, versiya, simlar) and hozir - t.oxirgi_aloqa < timedelta(minutes=1):
        return
    if t is None:
        ortiqcha = SmsTelefon.objects.exclude(belgi=tanlangan_belgi()).order_by("-oxirgi_aloqa")
        SmsTelefon.objects.filter(pk__in=[x.pk for x in ortiqcha[TELEFON_CHEGARA - 1:]]).delete()
    SmsTelefon.objects.update_or_create(
        belgi=belgi, defaults={"nom": nom, "versiya": versiya, "oxirgi_aloqa": hozir, "simlar": simlar})


def ilova_bilan(javob, telefon):
    """Javobga ilovaning eng yangi versiyasini qo'shadi. Eski ilovalar (1.4.0 gacha) bu maydonga qaramaydi.

    `soralgan` — saytda «Yangilash» bosilgan vaqt: ilova har yangi so'rovga darrov bitta bildirishnoma chiqaradi."""
    m = sms_ilova.malumot()
    if not m:
        return javob
    if telefon and telefon.yangilash_vaqti and telefon.yangilash_versiya == m["versiya"]:
        m["soralgan"] = int(telefon.yangilash_vaqti.timestamp())
    return JsonResponse({**json.loads(javob.content), "ilova": m}, status=javob.status_code)


def telefon_kerak(view):
    """Faqat tanlangan telefon uchun; boshqasi faqat ro'yxatga tushadi va ilovasi eskirganini biladi."""
    @wraps(view)
    def ichki(request):
        belgi = _belgi(request)
        if belgi and request.method == "POST":
            royxatga_ol(request, belgi)
        t = SmsTelefon.objects.filter(belgi=belgi).first() if belgi else None
        if not belgi or not hmac.compare_digest(belgi, tanlangan_belgi()):
            javob = JsonResponse({"xato": "Bu telefon tanlanmagan."}, status=403)
            return ilova_bilan(javob, t) if belgi else javob
        request.sms_belgi = belgi
        request.sms_sim = t.sim if t else None
        request.sms_sim_joyida = not t or t.sim_joyida
        javob = view(request)
        if isinstance(javob, JsonResponse):
            javob = ilova_bilan(javob, t)
        javob["Cache-Control"] = "no-store"
        return javob
    return csrf_exempt(login_not_required(ichki))


# ---------- «SMS xabarnoma» sahifasi ----------

def eski_nusxalar(telefonlar):
    """{eski belgi: amaldagi telefon} — ilova qayta o'rnatilgandan qolgan bo'lishi mumkin bo'lgan yozuvlar.

    Nomi bir xil, keyinroq ro'yxatga tushgan telefon bunisi jim bo'lganidan keyin ham kamida bir kun
    ulanib turgan. Bu taxmin: ikkita bir xil telefondan biri o'chiq yotgan bo'lsa ham shunday
    ko'rinadi, shuning uchun hech narsa o'zi o'chirilmaydi."""
    natija = {}
    for t in telefonlar:
        yangilari = [y for y in telefonlar if t.nom and y.nom == t.nom and y.pk > t.pk
                     and y.oxirgi_aloqa - t.oxirgi_aloqa >= TELEFON_JIM]
        if yangilari:
            natija[t.belgi] = max(yangilari, key=lambda y: y.oxirgi_aloqa)
    return natija


def sahifa(request):
    from .sms_qoldiq import holat       # u shu moduldan foydalanadi
    belgi = tanlangan_belgi()
    chegara = timezone.now() - TELEFON_YANGI
    telefonlar = [t for t in SmsTelefon.objects.all() if t.belgi == belgi or t.oxirgi_aloqa >= chegara]
    tanlangan = next((t for t in telefonlar if t.belgi == belgi), None)
    eskilar = eski_nusxalar(telefonlar)
    ilova = sms_ilova.malumot()
    for t in telefonlar:
        t.amaldagisi = eskilar.get(t.belgi)
        t.ilovasi_eski = bool(ilova) and t.versiya_soni < sms_ilova.soni(ilova["versiya"])
        t.ozi_yangilanadi = t.versiya_soni >= sms_ilova.OZI_YANGILANADI
        t.soralgan = t.ilovasi_eski and t.yangilash_versiya == ilova["versiya"]
    return render(request, "qarz/sms.html", {
        **holat(tanlangan),
        "telefonlar": telefonlar,
        "tanlangan": tanlangan,
        "eski_bor": bool(eskilar),
        "apk": ilova,       # `ilova` nomi base.html da band
        "sim_eski": bool(tanlangan) and tanlangan.versiya_soni < ILOVA_SIM,
        "simlar": [(s["id"], sim_nomi(s)) for s in (tanlangan and tanlangan.simlar) or []],
        "tanlangan_belgi": "-".join(belgi[i:i + 4] for i in range(0, len(belgi), 4)),
    })


@require_POST
def tanlash(request):
    t = get_object_or_404(SmsTelefon, belgi=request.POST.get("belgi", ""))
    fayl = Path(settings.MALUMOT_DIR) / ".sms_telefon"
    vaqtincha = fayl.with_name(".sms_telefon.tmp")
    vaqtincha.write_text(t.belgi, encoding="utf-8")
    os.replace(vaqtincha, fayl)
    messages.success(request, f"SMS endi {t} telefonidan ketadi.")
    return redirect("qarz:sms")


@require_POST
def chiqarish(request):
    t = get_object_or_404(SmsTelefon, belgi=request.POST.get("belgi", ""))
    if t.belgi == tanlangan_belgi():
        messages.error(request, "SMS shu telefondan ketadi. Avval boshqa telefonni tanlang.")
    else:
        t.delete()
        messages.success(request, f"Ro'yxatdan chiqarildi: {t} ({t.belgi_korinishi}).")
    return redirect("qarz:sms")


@require_POST
def yangilash(request):
    """Telefondan yangilashni so'raydi: ilova buni keyingi so'rovida biladi. O'rnatishni telefonda odam tasdiqlaydi."""
    t = get_object_or_404(SmsTelefon, belgi=request.POST.get("belgi", ""))
    ilova = sms_ilova.malumot()
    if not ilova or t.versiya_soni >= sms_ilova.soni(ilova["versiya"]):
        messages.info(request, f"{t} telefonidagi ilova eng yangi versiyada.")
    elif t.versiya_soni < sms_ilova.OZI_YANGILANADI:
        messages.error(request, "Bu telefondagi ilova o'zi yangilana olmaydi. APK faylni telefonda o'rnating.")
    else:
        t.yangilash_versiya, t.yangilash_vaqti = ilova["versiya"], timezone.now()
        t.save(update_fields=["yangilash_versiya", "yangilash_vaqti"])
        messages.success(request, f"So'rov yuborildi: {t}. Telefonda bildirishnoma chiqadi, o'rnatishni o'sha yerda tasdiqlang.")
    return redirect("qarz:sms")


@require_POST
def sim_tanlash(request):
    t = get_object_or_404(SmsTelefon, belgi=request.POST.get("belgi", ""))
    tanlov = request.POST.get("sim")        # '' — telefonning o'zidagi sozlama
    s = next((s for s in t.simlar or [] if str(s["id"]) == tanlov), None)
    if tanlov != "" and not s:
        messages.error(request, "Bu SIM karta telefonda yo'q. Boshqasini tanlang.")
        return redirect("qarz:sms")
    t.sim, t.sim_nomi = (s["id"], sim_nomi(s)) if s else (None, "")
    t.save(update_fields=["sim", "sim_nomi"])
    messages.success(request, f"SMS endi shu SIM kartadan ketadi: {t.sim_nomi}." if s
                     else "SMS endi telefonning o'zida belgilangan SIM kartadan ketadi.")
    return redirect("qarz:sms")


# ---------- Ilova so'rovlari ----------

@telefon_kerak
@require_POST
def ulash(request):
    """Ilova ekrani uchun: keyingi safar nechta odamga, shu oy nima bo'ldi, kimga bormaydi."""
    hozir = timezone.localtime()
    oy = hozir.date().replace(day=1)
    qarzlar = qarzi_borlar()
    odamlar = [q for q in Qarzdor.objects.all() if q.pk in qarzlar]
    raqamsiz = [q.toliq_ism for q in odamlar if not telefon_raqami(q.telefon)]
    son = sonlar(oy)
    return JsonResponse({
        "sim": request.sms_sim, "ochiq": oyna_ochiq(hozir), "keyingi": keyingi_sana(hozir).isoformat(),
        "oladi": len(odamlar) - len(raqamsiz), "raqamsiz": raqamsiz,
        "jonatildi": son[H.JONATILDI], "qolgan": son[H.KUTILMOQDA] + son[H.BERILDI], "xato": son[H.XATO],
    })


@telefon_kerak
@require_POST
def navbat(request):
    """Hozir jo'natiladigan xabarlar. Oyna yopiq bo'lsa bo'sh ro'yxat."""
    hozir = timezone.localtime()
    if not oyna_ochiq(hozir):
        return JsonResponse({"ochiq": False, "xabarlar": [], "qolgan": 0})
    oy = hozir.date().replace(day=1)
    beriladi = []
    with transaction.atomic():
        qarzlar = qarzi_borlar()
        if not SmsXabar.objects.filter(oy=oy).exists():
            # Ro'yxat bir marta tuziladi: 4-sanada qarz olgan odamga darrov «to'lang» bormaydi
            SmsXabar.objects.bulk_create(
                [SmsXabar(oy=oy, qarzdor_id=pk) for pk in sorted(qarzlar)])
        for x in (SmsXabar.objects.filter(oy=oy, holat__in=[H.KUTILMOQDA, H.RAQAMSIZ, H.BERILDI])
                  .select_related("qarzdor").order_by("pk")):
            if len(beriladi) == LIMIT or not request.sms_sim_joyida:
                break
            if x.holat == H.BERILDI:
                if x.qurilma != request.sms_belgi:
                    # Oldingi telefonga berilgan, ketgan-ketmagani noma'lum — ikki marta bormasin
                    x.holat, x.xato, x.vaqt = H.XATO, "Natijasi noma'lum: telefon almashtirilgan", hozir
                    x.save()
                    continue
                if hozir - x.vaqt < QAYTA_BERISH:
                    continue
            else:
                if x.urinish and hozir - x.vaqt < XATODAN_KEYIN:
                    continue
                eski = x.holat
                raqam = telefon_raqami(x.qarzdor.telefon)
                if x.qarzdor_id not in qarzlar:  # ro'yxatdan keyin to'lab bo'lgan
                    x.holat, x.xato = H.TOLANGAN, ""
                elif not raqam:
                    x.holat = H.RAQAMSIZ
                else:
                    x.holat, x.telefon, x.urinish = H.BERILDI, raqam, x.urinish + 1
                    x.matn = xabar_matni(x.qarzdor, *qarzlar[x.qarzdor_id])
                if x.holat != H.BERILDI:
                    if x.holat != eski:
                        x.vaqt = hozir
                        x.save()
                    continue
            x.vaqt, x.qurilma = hozir, request.sms_belgi
            x.save()
            beriladi.append({"id": x.pk, "urinish": x.urinish, "telefon": x.telefon, "matn": x.matn})
    son = sonlar(oy)
    return JsonResponse({"ochiq": True, "sim": request.sms_sim, "xabarlar": beriladi,
                         "qolgan": son[H.KUTILMOQDA] + son[H.BERILDI] - len(beriladi)})


def natijalarni_oqi(request):
    """{id: (urinish, holat, xato)}; buzuq so'rovda ValueError."""
    try:
        return {int(n["id"]): (int(n["urinish"]), str(n["holat"]), str(n.get("xato", ""))[:200])
                for n in json.loads(request.body)["natijalar"]}
    except (ValueError, KeyError, TypeError, AttributeError) as e:
        raise ValueError("natijalar") from e


@telefon_kerak
@require_POST
def natija(request):
    """[{id, urinish, holat: jonatildi|xato|nomalum, xato}]. Takror kelsa zarari yo'q."""
    try:
        natijalar = natijalarni_oqi(request)
    except ValueError:
        return JsonResponse({"xato": "So'rov noto'g'ri."}, status=400)
    hozir = timezone.now()
    with transaction.atomic():
        for x in SmsXabar.objects.filter(pk__in=natijalar):
            urinish, kelgan, xato = natijalar[x.pk]
            if urinish != x.urinish or x.holat == H.JONATILDI:
                continue
            if kelgan == "jonatildi":
                x.holat, x.xato = H.JONATILDI, ""
            elif x.holat != H.BERILDI:
                continue
            elif kelgan == "xato" and x.urinish < URINISH_CHEGARA:
                x.holat, x.xato = H.KUTILMOQDA, xato or "Jo'natilmadi"
            else:
                x.holat, x.xato = H.XATO, xato or "Natijasi noma'lum"
            x.vaqt = hozir
            x.save()
    return JsonResponse({"ok": True})
