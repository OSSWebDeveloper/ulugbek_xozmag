"""Telefondagi SMS ilovasining yangi versiyasi: ilova o'zi eskirganini bilib, shu saytdan yangilanadi.

`MALUMOT_DIR/sms_apk/` da `1.5.0.apk` va `ilova.json` ({"versiya", "sha256", "hajm"}) turadi; ularni
`sms_ilova/chiqar.py` yuklaydi, saytni joylash bu papkaga tegmaydi. Papka bo'sh yoki buzuq bo'lsa
yangilash haqida hech narsa aytilmaydi va ilova odatdagidek ishlayveradi.

Ma'lumot ilova so'rovlarining javobida `ilova` maydonida boradi, tanlanmagan telefonga ham (403).
APK login'siz beriladi: ichida maxfiy narsa yo'q, buzilmaganini ilova sha256 dan, muallifini Android imzodan biladi.
"""
import json
import re
from pathlib import Path

from django.conf import settings
from django.contrib.auth.decorators import login_not_required
from django.http import FileResponse, Http404
from django.views.decorators.http import require_safe

OZI_YANGILANADI = (1, 5)        # undan eski ilova yangilashni bilmaydi, unga APK qo'lda o'rnatiladi
VERSIYA = re.compile(r"\d{1,3}\.\d{1,2}\.\d{1,2}")


def papka():
    return Path(settings.MALUMOT_DIR) / "sms_apk"


def malumot():
    """{"versiya", "sha256", "hajm"} yoki None. APK chala yuklangan bo'lsa ham None."""
    try:
        j = json.loads((papka() / "ilova.json").read_text(encoding="utf-8"))
        versiya, sha256, hajm = j["versiya"], j["sha256"], j["hajm"]
        if (VERSIYA.fullmatch(versiya) and re.fullmatch(r"[0-9a-f]{64}", sha256)
                and hajm == (papka() / f"{versiya}.apk").stat().st_size):
            return {"versiya": versiya, "sha256": sha256, "hajm": hajm}
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return None


def soni(versiya):
    return tuple(int(q) for q in versiya.split("."))


@login_not_required
@require_safe
def yuklash(request):
    m = malumot()
    if not m:
        raise Http404
    javob = FileResponse(open(papka() / f"{m['versiya']}.apk", "rb"), as_attachment=True,
                         filename=f"BizaroPOS-SMS-{m['versiya']}.apk",
                         content_type="application/vnd.android.package-archive")
    javob["Cache-Control"] = "no-cache"
    return javob
