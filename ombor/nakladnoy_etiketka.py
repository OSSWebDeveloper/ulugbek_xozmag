"""PDF kirimdan keyin kirgan hamma tovarning shtrix yorlig'ini bir yo'la chiqarish.

Soni — shu kirimda haqiqatan qo'shilgani (`Nakladnoy.ozgarish`): hujjat ustiga yozilsa faqat
ortgan farqi, tashlab ketilgan yoki chiqarilgan qatorlar kirmaydi.

Chop vazifasi yakka yorliqniki bilan bir xil (`config/etiketka_print.py`): kassada — yordamchi
navbati, server kompyuterida — o'z printeri, yordamchisi yo'q qurilmada — brauzer. Kirim bu yerga
bog'liq emas: u oldin saqlanadi, chop xatosi unga ta'sir qilmaydi.
"""
import json
import threading
import time
import uuid
from collections import defaultdict
from datetime import timedelta
from decimal import ROUND_CEILING, Decimal
from typing import NamedTuple

from django.conf import settings
from django.db import transaction
from django.http import Http404, JsonResponse
from django.shortcuts import get_object_or_404, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_POST

from config import etiketka_print as ep

from . import nakladnoy as nk
from .excel import birlikni_ani
from .models import ETIKETKA_KOPI, Mahsulot, Nakladnoy, NakladnoyEtiketka as Partiya
from .shtrix import chiziqlar

# Bitta vazifadagi yorliqlar: yordamchi vazifani 40 soniyada tugatishi kerak, kassadagi chek esa
# ko'pi bilan bitta vazifani kutadi.
BOLAK = 50
WINDOWS_JIM = 3 * 60        # s: shu kompyuterdagi chop oqimi shuncha jim tursa — to'xtab qolgan


class Yorliq(NamedTuple):
    mahsulot: Mahsulot
    soni: int
    miqdor: Decimal
    birlik: str
    kop: bool               # 500 dan ko'p — bittagina yorliq chiqadi


def yorliqlar(n):
    """Shu kirimda qo'shilgan tovarlar yorliqlari, PDF'dagi tartibda."""
    if n.holat != n.QOLLANDI:
        return []
    guruh = defaultdict(list)
    for q in n.qatorlar.filter(chiqarilgan=False, tashlandi="", mahsulot__isnull=False).select_related("mahsulot"):
        guruh[q.mahsulot].append(q)
    natija = []
    for m, qatorlar in guruh.items():
        miqdor, birlik = Decimal(n.ozgarish.get(str(m.pk), 0)), m.birlik
        if miqdor <= 0:
            continue
        # 2 pachka keldi (200 dona) — kirimdagi kabi har pachkaga bittadan
        if m.ikki_birlikmi and m.olish_miqdori and all(
                birlikni_ani(q.birlik) == m.olish_birligi or q.qoshiladi == q.miqdor * m.olish_miqdori
                for q in qatorlar):
            miqdor, birlik = (miqdor / m.olish_miqdori).to_integral_value(ROUND_CEILING), m.olish_birligi
        natija.append(Yorliq(m, m.etiketka_soni(miqdor, birlik), miqdor, birlik, m.etiketka_kopmi(miqdor, birlik)))
    return natija


def _xato(matn, status, **qoshimcha):
    return JsonResponse({"xato": matn, **qoshimcha}, status=status)


def _vazifalar(kalit, ishlar):
    return [{"t": str(uuid.uuid5(kalit, f"{y.mahsulot.pk}:{boshi}")), "m": y.mahsulot.pk,
             "nom": y.mahsulot.nom, "soni": min(BOLAK, y.soni - boshi)}
            for y in ishlar for boshi in range(0, y.soni, BOLAK)]


def _tovarlar(vazifalar):
    """Partiya vazifalari → tovar bo'yicha yig'ilgan yorliqlar (o'chirilgan tovarnikisiz)."""
    sonlar = defaultdict(int)
    for v in vazifalar:
        sonlar[v["m"]] += v["soni"]
    tovar = Mahsulot.objects.in_bulk(sonlar)
    return [Yorliq(tovar[pk], soni, soni, tovar[pk].birlik, False) for pk, soni in sonlar.items() if pk in tovar]


def _navbatga(partiya, terminal, malumotlar):
    from sotuv.models import ChekVazifa
    ChekVazifa.objects.bulk_create([
        ChekVazifa(request_key=v["t"], terminal=terminal,
                   malumot={**d, "kind": "etiketka", "partiya": str(partiya.kalit)})
        for v, d in zip(partiya.vazifalar, malumotlar)])


def _faylga(partiya, user, malumotlar):
    ishlar = []
    for v, d in zip(partiya.vazifalar, malumotlar):
        yol = ep.folder() / (v["t"] + ".json")
        holat = {"user": user.pk, "mahsulot": v["m"], "holat": "yuborilmoqda", "xabar": "Yorliq printerga yuborilmoqda…"}
        ep.save(yol, holat)
        ep.save(yol.with_suffix(".data.json"), d)
        ishlar.append((yol, holat))
    return ishlar


def _ketma_ket(ishlar):
    """Windows printeri: birma-bir — har yorliqqa bir yo'la PowerShell ochilsa kompyuter qotadi."""
    for yol, holat in ishlar:
        try:
            ep.work(yol, holat)
        except OSError:             # holat fayli shu payt o'qilayotgan edi; yorliq qayta chiqarilmaydi
            time.sleep(0.5)
            try:
                ep.save(yol, holat)
            except OSError:
                pass


@require_POST
def chop(request, pk):
    """JSON {printer, olcham, tasdiq, id} yoki {brauzer: true}. `id` faqat ataylab qayta chiqarishda
    beriladi; usiz kirimniki bitta va ikkinchi marta chiqmaydi.

    `qoldiq` — oldingi partiya kaliti: faqat uning chiqmagan yorliqlari yuboriladi. Yangi kalit ham
    o'shandan yasaladi: bitta partiyaning qolgani bir marta chiqadi, yana xato bo'lsa — keyingisiniki."""
    n = get_object_or_404(Nakladnoy, pk=pk)
    try:
        body = json.loads(request.body)
        tur = str(uuid.UUID(body["id"])) if body.get("id") else "avto"
        qoldiq = uuid.UUID(body["qoldiq"]) if body.get("qoldiq") else None
        olcham, printer, brauzer = body.get("olcham"), body.get("printer"), body.get("brauzer") is True
        if not brauzer and olcham not in ep.SIZES:
            raise ValueError
    except (ValueError, TypeError, KeyError, AttributeError):
        return _xato("Yorliq o'lchami noto'g'ri.", 400)
    ishlar = yorliqlar(n)
    if not ishlar:
        return _xato("Bu kirimda chiqariladigan shtrix yo'q.", 400)
    kalit = uuid.uuid5(uuid.NAMESPACE_URL, f"xozmag:nakladnoy:{n.pk}:{n.qollangan.isoformat()}:{tur}")
    bosma = reverse("ombor:nakladnoy_shtrix_bosma", args=[n.pk])
    if qoldiq:
        oldingi = get_object_or_404(n.etiketkalar, kalit=qoldiq)
        kalit = uuid.uuid5(oldingi.kalit, "qoldiq")
        bosma += f"?qoldiq={kalit}"
    bor = Partiya.objects.filter(kalit=kalit).first()
    if bor:
        return JsonResponse({"id": str(kalit), "takror": True, "bosma": bosma, "brauzer": bor.usul == bor.BRAUZER})
    if qoldiq:
        if oldingi != n.etiketkalar.last():
            return _xato("Shtrixlar bundan keyin yana chiqarilgan. Sahifani yangilang.", 409)
        holatlar = _holatlar(oldingi)
        if any(h == "kutilmoqda" for _, h, _ in holatlar):
            return _xato("Oldingi shtrixlar hali chiqib bo'lmagan. Biroz kuting.", 409)
        chiqmagan = [v for v, h, _ in holatlar if h == "xato"]
        ishlar = _tovarlar(chiqmagan)
        if not ishlar:
            return _xato("Chiqmay qolgan shtrix yo'q.", 400)
    jami = sum(y.soni for y in ishlar)
    if jami > ETIKETKA_KOPI and body.get("tasdiq") is not True:
        return _xato(f"{jami} ta shtrix chiqadi.", 409, tasdiq=True)

    terminal, usul = None, Partiya.BRAUZER
    if not brauzer:
        try:
            printerlar, terminal = ep.printer_source(request)
        except ep.BrauzerKerak as e:
            return _xato(str(e), 503, tanlash=True)
        except RuntimeError as e:
            return _xato(str(e), 503)
        except Exception:
            return _xato("Windows printerlari ro'yxatini olib bo'lmadi.", 503)
        if printer not in {p["nom"] for p in printerlar}:
            return _xato(f"«{printer}» printeri topilmadi." if printer else "Printerni tanlang.", 400, tanlash=True)
        usul = Partiya.NAVBAT if terminal else Partiya.WINDOWS

    oqim = []
    try:
        with transaction.atomic():
            partiya, yangi = Partiya.objects.get_or_create(kalit=kalit, defaults={
                "nakladnoy": n, "usul": usul, "jami": jami,
                "vazifalar": [] if brauzer and not qoldiq else _vazifalar(kalit, ishlar)})
            if yangi and qoldiq and oldingi.usul == oldingi.NAVBAT:
                # Muddati o'tgani navbatda qolgan bo'lsa, yordamchi uyg'onganda ikkinchi marta chiqmasin
                from sotuv.models import ChekVazifa
                ChekVazifa.objects.filter(request_key__in=[v["t"] for v in chiqmagan], holat="kutilmoqda").update(
                    holat="xato", xato="Qayta chiqarishga yuborildi.")
            if yangi and not brauzer:
                tovar = {y.mahsulot.pk: y.mahsulot for y in ishlar}
                malumotlar = [ep.payload(tovar[v["m"]], printer, olcham, v["soni"]) for v in partiya.vazifalar]
                if terminal:
                    _navbatga(partiya, terminal, malumotlar)
                else:
                    oqim = _faylga(partiya, request.user, malumotlar)
            if yangi:
                nima = "Chiqmagan shtrixlar qayta" if qoldiq else "Shtrixlar"
                nk.jurnal(n, request.user.get_username(), [
                    (nk.INFO, f"{nima}: {jami} ta, {'brauzerdan' if brauzer else printer}.")])
    except OSError:
        return _xato("Chop etish boshlanmadi.", 503)
    if oqim:
        threading.Thread(target=_ketma_ket, args=(oqim,), daemon=True).start()
    return JsonResponse({"id": str(kalit), "takror": not yangi, "bosma": bosma,
                         "brauzer": partiya.usul == partiya.BRAUZER}, status=202 if yangi else 200)


def _navbat_holati(partiya):
    """{kalit: (holat, xato)} — holat: tayyor / xato / kutilmoqda."""
    from config.kassa_agent import ESKIRGAN
    from sotuv.models import ChekVazifa
    chegara = timezone.now() - timedelta(seconds=settings.CHEK_NAVBAT_MUDDATI)
    natija = {}
    for kalit, holat, xato, vaqt in ChekVazifa.objects.filter(
            request_key__in=[v["t"] for v in partiya.vazifalar]).values_list("request_key", "holat", "xato", "yaratilgan"):
        if holat in ("kutilmoqda", "yuborildi"):
            # Yordamchi yopilib qolgan bo'lsa muddatni hech kim yozmaydi — shu yerda hisoblanadi
            holat, xato = ("xato", ESKIRGAN) if vaqt < chegara else ("kutilmoqda", "")
        natija[str(kalit)] = holat, xato
    return natija


def _windows_holati(partiya):
    natija, oxirgi = {}, 0
    for v in partiya.vazifalar:
        yol = ep.folder() / (v["t"] + ".json")
        try:
            d = json.loads(yol.read_text(encoding="ascii"))
            oxirgi = max(oxirgi, yol.stat().st_mtime)
        except (OSError, ValueError):
            continue
        natija[v["t"]] = {"yuborildi": "tayyor", "xato": "xato"}.get(d["holat"], "kutilmoqda"), d["xabar"]
    if time.time() - oxirgi > WINDOWS_JIM:
        natija = {k: ("xato", "Chop etish to'xtab qolgan.") if h == "kutilmoqda" else (h, x)
                  for k, (h, x) in natija.items()}
    return natija


def _holatlar(p):
    """[(vazifa, holat, sabab)] — holat: tayyor / xato / kutilmoqda. Brauzerniki doim chiqqan hisoblanadi."""
    if p.usul == p.BRAUZER:
        return [(v, "tayyor", "") for v in p.vazifalar]
    holatlar = _navbat_holati(p) if p.usul == p.NAVBAT else _windows_holati(p)
    return [(v, *holatlar.get(v["t"], ("xato", "Chop vazifasi topilmadi."))) for v in p.vazifalar]


@require_GET
@never_cache
def holat(request, kalit):
    p = get_object_or_404(Partiya, kalit=kalit)
    if p.usul == p.BRAUZER:
        return JsonResponse({"jami": p.jami, "ketdi": p.jami, "xato": 0, "qoldi": 0, "brauzer": True, "xatolar": []})
    ketdi, xato, xatolar = 0, 0, {}
    for v, h, sabab in _holatlar(p):
        if h == "tayyor":
            ketdi += v["soni"]
        elif h == "xato":
            xato += v["soni"]
            x = xatolar.setdefault(v["m"], {"nom": v["nom"], "soni": 0, "sabab": sabab})
            x["soni"] += v["soni"]
            x["manzil"] = f"{reverse('ombor:etiketka', args=[v['m']])}?soni={x['soni']}"
    return JsonResponse({"jami": p.jami, "ketdi": ketdi, "xato": xato, "qoldi": p.jami - ketdi - xato,
                         "brauzer": False, "xatolar": list(xatolar.values())})


@require_GET
def bosma(request, pk):
    """Yordamchisiz qurilma: hamma yorliq bitta sahifada, brauzerning chop oynasidan chiqadi.
    `?qoldiq=<partiya>` — faqat o'sha partiyaniki (chiqmay qolganlari)."""
    n = get_object_or_404(Nakladnoy, pk=pk)
    royxat = yorliqlar(n)
    if request.GET.get("qoldiq"):
        try:
            kalit = uuid.UUID(request.GET["qoldiq"])
        except ValueError:
            raise Http404
        royxat = _tovarlar(get_object_or_404(n.etiketkalar, kalit=kalit).vazifalar)
    ishlar = [(y, chiziqlar(y.mahsulot.etiketka_kodi)[1]) for y in royxat]
    return render(request, "ombor/nakladnoy_shtrix.html", {
        "n": n, "ishlar": ishlar, "jami": sum(y.soni for y, _ in ishlar)})
