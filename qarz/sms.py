"""Qarzdorlarga oylik SMS eslatma — telefondagi «Xozmag SMS» ilovasi (sms_ilova/) uchun.

Har oyning 3-sanasida qarzi bor har bir qarzdorga bitta SMS boradi. SMS telefonning SIM
kartasidan ketadi; sayt faqat kimga va nima yozilishini aytadi:

    ilova → navbat/   navbatdagi xabarlar (ko'pi bilan LIMIT ta)
    ilova → natija/   har bir xabar ketdimi yoki xatomi

Bir kishiga ikki marta SMS bormasligi uchun:
  * oy + qarzdor bo'yicha bitta yozuv (`sms_oyiga_bitta`);
  * telefonga berilgan xabar (`berildi`) natijasi kelmasa QAYTA_BERISH dan keyin **o'sha urinish
    raqami bilan** qayta beriladi — ilova bu raqamni allaqachon jo'natgan bo'lsa faqat natijasini aytadi;
  * natijasi noma'lum qolgan xabar qayta jo'natilmaydi.
"""
import hashlib
import hmac
import json
import re
import secrets
import unicodedata
from datetime import timedelta
from decimal import Decimal
from functools import wraps

from django.contrib.auth.decorators import login_not_required
from django.db import transaction
from django.db.models import Count, F, Sum
from django.http import JsonResponse
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_GET, require_POST

from config.kassa_agent import login_tekshir, sayt_manzili
from ombor.models import Valyuta

from .models import Qarz, Qarzdor, SmsTelefon, SmsXabar, Tolov

# Ilovadagi Vaqt.kt bilan bir xil bo'lishi shart
KUN = 3              # shu sanada boshlanadi
OXIRGI_KUN = 5       # telefon 3-sanada o'chiq bo'lsa, shu kungacha yetkaziladi
SOAT_BOSH, SOAT_OXIR = 10, 20

LIMIT = 12           # Android bitta ilovaga 30 daqiqada 30 ta SMS ga ruxsat beradi
URINISH_CHEGARA = 6
QAYTA_BERISH = timedelta(minutes=30)
XATODAN_KEYIN = timedelta(hours=2)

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
    return (f"Hurmatli {ism}, Ulug'bek Xozmagdan qarzingiz {summa_matni(som, dollar)}. "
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
        som[q["qarzdor"]], dollar[q["qarzdor"]] = q["s"] or nol, q["d"] or nol
    for t in Tolov.objects.order_by().values("qarzdor", "valyuta").annotate(s=Sum("summa")):
        hisob = dollar if t["valyuta"] == Valyuta.DOLLAR else som
        hisob[t["qarzdor"]] = hisob.get(t["qarzdor"], nol) - t["s"]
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

def _digest(kalit):
    return hashlib.sha256(kalit.encode("utf-8")).hexdigest()


def telefon_kerak(view):
    """Bearer kaliti ulangan telefonniki bo'lsa `view` ga uni uzatadi."""
    @wraps(view)
    def ichki(request):
        bosh, _, kalit = request.headers.get("Authorization", "").partition(" ")
        xesh = _digest(kalit)
        telefon = None
        if bosh == "Bearer" and len(kalit) == 64:
            telefon = SmsTelefon.objects.filter(kalit_hash=xesh, foydalanuvchi__is_active=True).first()
        if not telefon or not hmac.compare_digest(telefon.kalit_hash, xesh):
            return JsonResponse({"xato": "Telefon saytdan uzilgan. Qayta ulang."}, status=401)
        SmsTelefon.objects.filter(pk=telefon.pk).update(oxirgi_aloqa=timezone.now())
        javob = view(request)
        javob["Cache-Control"] = "no-store"
        return javob
    return csrf_exempt(login_not_required(ichki))


@csrf_exempt
@login_not_required
@require_POST
def ulash(request):
    """Login-parol → telefon kaliti. Yangi telefon ulansa eskisi uziladi."""
    user, xato = login_tekshir(request)
    if xato:
        return xato
    nom = ""
    if request.content_type == "application/json":
        nom = str(json.loads(request.body).get("telefon", ""))[:100]
    kalit = secrets.token_hex(32)
    with transaction.atomic():
        SmsTelefon.objects.all().delete()
        SmsTelefon.objects.create(kalit_hash=_digest(kalit), nom=nom, foydalanuvchi=user)
        # Oldingi telefonga berilgani ketgan-ketmagani noma'lum — ikki marta bormasin
        SmsXabar.objects.filter(holat=H.BERILDI).update(
            holat=H.XATO, xato="Natijasi noma'lum: telefon qayta ulangan", vaqt=timezone.now())
    javob = JsonResponse({"url": sayt_manzili(request), "kalit": kalit})
    javob["Cache-Control"] = "no-store"
    return javob


@telefon_kerak
@require_GET
def holat(request):
    """Ilova ekrani uchun: keyingi safar kimlarga boradi, shu oy nima bo'ldi."""
    hozir = timezone.localtime()
    oy = hozir.date().replace(day=1)
    qarzlar = qarzi_borlar()
    odamlar = [q for q in Qarzdor.objects.all() if q.pk in qarzlar]
    raqamli = [q for q in odamlar if telefon_raqami(q.telefon)]
    return JsonResponse({
        "ochiq": oyna_ochiq(hozir),
        "keyingi": keyingi_sana(hozir).isoformat(),
        "oladi": len(raqamli),
        "raqamsiz": [q.toliq_ism for q in odamlar if not telefon_raqami(q.telefon)],
        "namuna": xabar_matni(raqamli[0], *qarzlar[raqamli[0].pk]) if raqamli else "",
        "oy": oy.isoformat(),
        "sonlar": sonlar(oy),
        "xatolar": [{"nom": x.qarzdor.toliq_ism, "xato": x.xato}
                    for x in SmsXabar.objects.filter(oy=oy).exclude(xato="")
                    .exclude(holat=H.JONATILDI).select_related("qarzdor")],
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
            if len(beriladi) == LIMIT:
                break
            if x.holat == H.BERILDI:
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
            x.vaqt = hozir
            x.save()
            beriladi.append({"id": x.pk, "urinish": x.urinish, "telefon": x.telefon, "matn": x.matn})
    son = sonlar(oy)
    return JsonResponse({"ochiq": True, "xabarlar": beriladi,
                         "qolgan": son[H.KUTILMOQDA] + son[H.BERILDI] - len(beriladi)})


@telefon_kerak
@require_POST
def natija(request):
    """[{id, urinish, holat: jonatildi|xato|nomalum, xato}]. Takror kelsa zarari yo'q."""
    try:
        royxat = json.loads(request.body)["natijalar"]
        natijalar = {int(n["id"]): (int(n["urinish"]), str(n["holat"]), str(n.get("xato", ""))[:200])
                     for n in royxat}
    except (ValueError, KeyError, TypeError, AttributeError):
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
    return JsonResponse({"ok": True, "sonlar": sonlar(timezone.localdate().replace(day=1))})
