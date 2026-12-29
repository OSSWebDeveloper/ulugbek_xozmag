"""FAQ sahifasidagi AI yordamchi: do'kon egasi nosozlikni dasturchiga emas, shunga aytadi.

Claude Managed Agents orqali ishlaydi. Sababi hostda: bepul PythonAnywhere'da bitta jarayon bor va fon
oqimlari yo'q. Javobni shu yerda kutsak (10-20 soniya), kassa shu paytda qotib turardi. Suhbat esa
Anthropic serverida yuradi: sayt savolni topshiradi va brauzer so'raganda javob tayyormi, deb qaraydi.

AI ga ketadi: bilim matni (config/yordamchi_bilim.md), odam yozgan savol va qurilmalar holati (`holat`).
Savdo, qarz, mijoz, narx va loginlar YUBORILMAYDI. AI hech narsani o'zgartira olmaydi: unga asbob berilmagan.

Yoqish: `py ai_ulash.py --yordamchi`. Kalit AI qidiruvniki (MALUMOT_DIR/ai_qidiruv.json), agent raqamlari
MALUMOT_DIR/yordamchi.json da. Bilim matni o'zgarsa, o'sha buyruq qayta beriladi. Ixtiyoriy sozlamalar
(ai_qidiruv.json): "yordamchi_model", "yordamchi_chegara" (kuniga savol).
"""
import hashlib
import json
import logging
import re
from datetime import timedelta
from decimal import Decimal
from pathlib import Path

from django.conf import settings
from django.http import JsonResponse
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_POST

from ombor import ai_qidiruv
from ombor.models import YordamSavol

from . import brend, faq

log = logging.getLogger(__name__)

BILIM = Path(__file__).with_name("yordamchi_bilim.md")
MODEL = "claude-opus-5-6"
# 1 mln token uchun $: kirish, keshga yozish (5 daqiqa), keshdan o'qish, chiqish (platform.claude.com, 2026-12)
TARIF = {
    "claude-opus-5-6": ("4", "5", "0.20", "20"),
    "claude-sonnet-5-6": ("2", "2.50", "0.10", "10"),
    "claude-haiku-5-5": ("0.10", "0.125", "0.01", "0.50"),
}
KUNLIK_CHEGARA = 50
SUHBAT_CHEGARASI = "100"            # bitta suhbat ko'pi bilan shuncha sent sarflaydi
SUHBAT_SAVOLI = 12                  # shundan keyin yangi suhbat: eski yozishma har savolda qayta o'qiladi
SUHBAT_UMRI = timedelta(hours=2)
KUTISH = timedelta(minutes=3)       # javob shuncha vaqtda kelmasa, savol yopiladi
TARMOQ = 10.0                       # soniya: bitta qisqa so'rov
ENG_UZUN = 1000
SEANS = "yordamchi_suhbat"

XATO = "Yordamchi hozir javob bera olmadi. Birozdan keyin qayta yozing."


def _fayl():
    return Path(settings.MALUMOT_DIR) / "yordamchi.json"


def sozlama():
    """AI kaliti ham, agent ham tayyor bo'lsa sozlama, aks holda None."""
    s = ai_qidiruv.sozlama()
    if s is None or s.get("provayder", "claude") != "claude":
        return None
    try:
        a = json.loads(_fayl().read_text(encoding="utf-8-sig"))
        return {**s, "agent": a["agent"], "muhit": a["muhit"], "model": a["model"]}
    except FileNotFoundError:
        return None
    except (OSError, ValueError, KeyError, TypeError):
        log.warning("yordamchi.json o'qilmadi — yordamchi o'chiq")
        return None


def _mijoz(s):
    import anthropic            # faqat yoqilganda kerak
    return anthropic.Anthropic(api_key=s["kalit"], timeout=TARMOQ, max_retries=0)


def bilim_izi():
    return hashlib.sha256(BILIM.read_text(encoding="utf-8").encode()).hexdigest()[:12]


def tayyorla(s, eski):
    """Agentni yaratadi yoki bilimini yangilaydi (ai_ulash.py chaqiradi). yordamchi.json mazmunini qaytaradi."""
    import anthropic
    mijoz = _mijoz(s).with_options(timeout=60.0, max_retries=2)
    model = s.get("yordamchi_model") or MODEL
    maydon = {"name": f"{brend.NOM} yordamchisi", "model": {"id": model, "effort": "medium"},
              "system": BILIM.read_text(encoding="utf-8")}
    agent = None
    if eski.get("agent"):
        try:
            versiya = mijoz.beta.agents.retrieve(eski["agent"]).version
            agent = mijoz.beta.agents.update(eski["agent"], version=versiya, **maydon)
        except anthropic.NotFoundError:     # kalit boshqa hisobniki: agent ham, muhit ham yangidan ochiladi
            eski = {}
    agent = agent or mijoz.beta.agents.create(**maydon)
    muhit = eski.get("muhit") or mijoz.beta.environments.create(
        name=f"{brend.NOM} yordamchisi", config={"type": "cloud", "networking": {"type": "limited"}}).id
    return {"agent": agent.id, "muhit": muhit, "model": model, "bilim": bilim_izi()}


# ---- Do'kondagi qurilmalar holati ----

def _oldin(vaqt):
    if vaqt is None:
        return "hech qachon"
    daqiqa = int((timezone.now() - vaqt).total_seconds() // 60)
    if daqiqa < 2:
        return "hozir ulangan"
    if daqiqa < 120:
        return f"{daqiqa} daqiqa oldin"
    return f"{daqiqa // 60} soat oldin" if daqiqa < 2880 else f"{daqiqa // 1440} kun oldin"


def _kassalar(user):
    from sotuv.models import ChekVazifa

    from .kassa_agent import faol_terminallar
    qatorlar, kecha = [], timezone.now() - timedelta(days=1)
    for i, t in enumerate(faol_terminallar().order_by("pk"), 1):
        shu = " (savol yozayotgan odamning hisobi)" if t.kassir_id == user.pk else ""
        qatorlar.append(f"{i}-kassa{shu}: yordamchi dastur oxirgi aloqasi: {_oldin(t.oxirgi_aloqa)}; "
                        f"chek printeri: {t.printer or 'tanlanmagan'}")
        for p in t.printerlar or []:
            h = p.get("holat") or {}
            qatorlar.append(f"  printer {p.get('nom', '')[:60]}: {h.get('matn') or 'holati nomaʼlum'}")
        cheklar = ChekVazifa.objects.filter(terminal=t, yaratilgan__gte=kecha)
        navbat = cheklar.filter(holat="kutilmoqda").count()
        xatolar = list(cheklar.filter(holat="xato").order_by("-pk").values_list("xato", flat=True)[:3])
        if navbat or xatolar:
            qatorlar.append(f"  oxirgi 24 soat: navbatda turgan cheklar {navbat}; oxirgi chek xatolari: "
                            + ("; ".join(x[:150] or "sababi yozilmagan" for x in xatolar) or "yo'q"))
    return qatorlar or ["Kassa yordamchisi hali birorta kompyuterga o'rnatilmagan"]


def _tarozi(user):
    if not brend.TAROZI:
        return ["Tarozi: bu do'konda yo'q"]
    from . import rongta
    if rongta.mahalliy():
        return []
    hisobot = rongta.agentlar()
    if hisobot and hisobot[0].get("ok") is True:
        return ["Tarozi: aloqa bor"]
    return [f"Tarozi: aloqa yo'q. {rongta.agent_xatosi()}"]


def _sms(user):
    if settings.LOKAL:
        return ["SMS: bu o'rnatishda yo'q"]
    from qarz.models import QoldiqSms, SmsTelefon, SmsXabar
    telefonlar = [f"SMS ilovasi bor telefon: versiya {t.versiya or 'nomaʼlum'}, oxirgi aloqasi: {_oldin(t.oxirgi_aloqa)}"
                  + ("" if t.sim_joyida else ", tanlangan SIM karta ko'rinmayapti")
                  for t in SmsTelefon.objects.order_by("-oxirgi_aloqa")[:3]]
    hafta = timezone.now() - timedelta(days=7)
    xato = (QoldiqSms.objects.filter(holat="xato", vaqt__gte=hafta).count()
            + SmsXabar.objects.filter(holat="xato", vaqt__gte=hafta).count())
    return (telefonlar or ["SMS: ilova birorta telefonga ulanmagan"]) + [f"Oxirgi 7 kunda ketmagan SMS: {xato}"]


def _kurs(user):
    from ombor.models import DollarKursi
    k = DollarKursi.objects.filter(kurs__gt=0).order_by("-sana").first()
    return [f"Dollar kursi oxirgi marta olingan kun: {k.sana:%d.%m.%Y}" if k else "Dollar kursi hali olinmagan"]


def holat(user):
    """Savolga qo'shib yuboriladigan qisqa holat. Bir qismi o'qilmasa, savol baribir ketadi."""
    from .kontekst import _oqi as versiya
    qatorlar = [f"Vaqt: {timezone.localtime():%d.%m.%Y %H:%M}; dastur versiyasi {versiya()}"]
    for qism in (_kassalar, _tarozi, _sms, _kurs):
        try:
            qatorlar += qism(user)
        except Exception:
            log.exception("Yordamchi uchun holat o'qilmadi: %s", qism.__name__)
    # Printer nomi va xato matni tashqaridan keladi: belgi yopib yuborilmasin
    return "\n".join(qatorlar).replace("<", " ").replace(">", " ")


# ---- Suhbat ----

def _xabar(user, matn):
    return {"type": "user.message", "content": [
        {"type": "text", "text": f"<holat>\n{holat(user)}\n</holat>"}, {"type": "text", "text": matn}]}


def _suhbat(request):
    """Shu brauzerda davom etayotgan suhbat yozuvlari (eskisi birinchi) yoki bo'sh ro'yxat."""
    raqam = request.session.get(SEANS)
    if not raqam:
        return []
    yozuvlar = list(YordamSavol.objects.filter(suhbat=raqam, user=request.user).order_by("pk"))
    return yozuvlar if yozuvlar and timezone.now() - yozuvlar[-1].vaqt < SUHBAT_UMRI else []


def _yubor(s, yozuv, eski):
    """Savolni Anthropic serveriga topshiradi, javobini kutmaydi."""
    mijoz, xabar = _mijoz(s), _xabar(yozuv.user, yozuv.savol)
    davomi = eski and len(eski) < SUHBAT_SAVOLI and eski[-1].holat == YordamSavol.TAYYOR
    if davomi:
        javob = mijoz.beta.sessions.events.send(eski[-1].suhbat, events=[xabar])
        yozuv.suhbat, yozuv.hodisa = eski[-1].suhbat, javob.data[0].id
    else:
        yozuv.suhbat = mijoz.beta.sessions.create(
            agent=s["agent"], environment_id=s["muhit"], title="FAQ yordamchi", initial_events=[xabar],
            budget={"type": "limit", "max_list_cost": {"amount": SUHBAT_CHEGARASI, "currency": "USD"}}).id


def _narx(model, u):
    tarif = TARIF.get(model)
    if not tarif:
        return None
    sonlar = (u["kirish"], u["kesh_yozish"], u["kesh_oqish"], u["chiqish"])
    return sum(Decimal(t) * n for t, n in zip(tarif, sonlar)) / 1_000_000


def _tekshir(s, y):
    """Javob tayyor bo'lsa `y` ga yozadi. Hodisalar oxiridan shu savolgacha o'qiladi."""
    matnlar, tugadi, sabab = [], False, ""
    u = dict.fromkeys(("kirish", "kesh_yozish", "kesh_oqish", "chiqish"), 0)
    for h in _mijoz(s).beta.sessions.events.list(y.suhbat, order="desc", limit=100).data:
        if h.type == "user.message" and (not y.hodisa or h.id == y.hodisa):
            break
        if h.type == "agent.message":
            matnlar.insert(0, "".join(b.text for b in h.content if b.type == "text"))
        elif h.type == "session.status_idle" and not tugadi:
            tugadi, sabab = True, h.stop_reason.type
        elif h.type in ("session.status_terminated", "session.deleted"):
            tugadi, sabab = True, h.type
        elif h.type == "span.model_request_end":
            m = h.model_usage
            u["kirish"] += m.input_tokens
            u["kesh_yozish"] += m.cache_creation_input_tokens
            u["kesh_oqish"] += m.cache_read_input_tokens
            u["chiqish"] += m.output_tokens
    else:
        return              # savolning o'zi hali ro'yxatda yo'q: ko'ringan hodisalar oldingi javobniki
    if not tugadi:
        return
    y.kirish = u["kirish"] + u["kesh_yozish"] + u["kesh_oqish"]
    y.chiqish, y.narx = u["chiqish"], _narx(y.model, u)
    matn = "\n\n".join(m.strip() for m in matnlar if m.strip())
    if sabab == "end_turn" and matn:
        y.javob, y.dastur_xatosi, y.video = _ajrat(matn)
        y.holat = YordamSavol.TAYYOR
    else:
        log.warning("Yordamchi javobsiz tugadi: %s", sabab)
        y.holat = YordamSavol.XATO
    y.save()


def _ajrat(matn):
    """(ko'rinadigan matn, dastur xatosimi, video fayli)."""
    video = next((v for v in re.findall(r"\[VIDEO:\s*([\w.]+)\s*\]", matn) if v in faq.VIDEOLAR), "")
    xato = "[DASTUR XATOSI]" in matn
    matn = re.sub(r"\[VIDEO:[^\]]*\]|\[DASTUR XATOSI\]", "", matn).replace("**", "")
    return re.sub(r"\n{3,}", "\n\n", matn).strip(), xato, video


def _json(y):
    return {"id": y.pk, "savol": y.savol, "holat": y.holat, "video": y.video,
            "javob": XATO if y.holat == YordamSavol.XATO else y.javob}


def sahifa_uchun(request):
    """FAQ sahifasiga: {"yoqilgan", "suhbat"} yoki None (ulanmagan; faqat dasturchiga aytiladi)."""
    if sozlama() is None:
        return {"yoqilgan": False, "suhbat": []} if settings.DEBUG else None
    return {"yoqilgan": True, "suhbat": [_json(y) for y in _suhbat(request)]}


@require_POST
def savol(request):
    s = sozlama()
    if s is None:
        return JsonResponse({"xato": "Yordamchi ulanmagan."}, status=503)
    if request.POST.get("yangi"):
        request.session.pop(SEANS, None)
        return JsonResponse({"ok": True})
    matn = request.POST.get("matn", "").strip()[:ENG_UZUN]
    if not matn:
        return JsonResponse({"xato": "Avval savolni yozing."}, status=400)
    eski = _suhbat(request)
    if eski and eski[-1].holat == YordamSavol.KUTILMOQDA and timezone.now() - eski[-1].vaqt < KUTISH:
        return JsonResponse({"xato": "Oldingi savolingizga javob tayyorlanyapti. Ko'rinmasa, sahifani yangilang."}, status=409)
    chegara = int(s.get("yordamchi_chegara", KUNLIK_CHEGARA))
    if YordamSavol.objects.filter(vaqt__date=timezone.localdate()).count() >= chegara:
        return JsonResponse({"xato": "Bugungi savollar chegarasi tugadi. Ertaga yana yozing."}, status=429)
    # So'rovdan oldin yoziladi: hisob yozilmasa so'rov ham ketmaydi, xarajat nazoratsiz qolmasin
    y = YordamSavol.objects.create(user=request.user, savol=matn, model=s["model"])
    try:
        _yubor(s, y, eski)
    except Exception as e:      # kalit logga tushmasin: faqat turi va kodi
        log.warning("Yordamchiga savol ketmadi: %s %s", type(e).__name__, getattr(e, "status_code", ""))
        y.holat = YordamSavol.XATO
        y.save()
        return JsonResponse({"xato": XATO}, status=502)
    y.save()
    request.session[SEANS] = y.suhbat
    return JsonResponse(_json(y))


@require_GET
@never_cache
def javob(request, pk):
    y = get_object_or_404(YordamSavol, pk=pk, user=request.user)
    request.fon_sorovi = True       # seans yozilmaydi (xabar/middleware.py)
    if y.holat == YordamSavol.KUTILMOQDA:
        s = sozlama()
        try:
            if s and y.suhbat:
                _tekshir(s, y)
        except Exception as e:      # tarmoq uzilsa keyingi so'rovda yana qaraladi
            log.warning("Yordamchi javobi o'qilmadi: %s %s", type(e).__name__, getattr(e, "status_code", ""))
        if y.holat == YordamSavol.KUTILMOQDA and timezone.now() - y.vaqt > KUTISH:
            y.holat = YordamSavol.XATO
            y.save()
    return JsonResponse(_json(y))
