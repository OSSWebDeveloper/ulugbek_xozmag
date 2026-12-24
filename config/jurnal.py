"""Ombor jurnali — kassa yordamchilari uchun.

Sayt internetda turadi, jurnal esa do'kon kompyuterida saqlanishi kerak: yordamchi
(`kassa_yordamchi/jurnal.py`) shu manzildan yangi yozuvlarni olib, o'z fayliga qo'shib boradi.
"""
import json

from django.contrib.auth.decorators import login_not_required
from django.http import JsonResponse
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from ombor.models import OmborJurnal
from .zaxira import terminal_ol

BIR_MARTADA = 500


@csrf_exempt
@login_not_required
@require_POST
def jurnal(request):
    """{"keyin": oxirgi_id} -> {"yozuvlar": [{"oy", "satr"}], "oxirgi": id, "yana": bool}"""
    if not terminal_ol(request):
        return JsonResponse({"xato": "Kalit noto‘g‘ri yoki bekor qilingan."}, status=401)
    try:
        keyin = max(0, int(json.loads(request.body or b"{}").get("keyin", 0)))
    except (ValueError, TypeError, AttributeError):
        return JsonResponse({"xato": "So‘rov noto‘g‘ri."}, status=400)
    yozuvlar = list(OmborJurnal.objects.filter(pk__gt=keyin).order_by("pk")[:BIR_MARTADA])
    if yozuvlar:
        oxirgi = yozuvlar[-1].pk
    else:       # baza eski nusxadan tiklangan bo'lsa raqam orqaga qaytadi
        oxirgi = min(keyin, OmborJurnal.objects.order_by("-pk").values_list("pk", flat=True).first() or 0)
    return JsonResponse({"oxirgi": oxirgi, "yana": len(yozuvlar) == BIR_MARTADA, "yozuvlar": [
        {"oy": f"{timezone.localtime(j.vaqt):%Y-%m}", "satr": j.satr} for j in yozuvlar]})
