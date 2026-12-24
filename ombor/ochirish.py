"""Tovarni ombordan butunlay o'chirish.

Faqat savdoda qatnashmagan tovar o'chadi. Sotilgan yoki qarzga yozilgani
himoyalangan (PROTECT): chekdan qaytarish va sof foyda (kelish narxi) uning
yozuviga tayanadi. Bunday tovarni tahrirda ro'yxatdan yashirish mumkin.

Tovar bilan birga kirim-chiqim tarixi ham o'chadi, kodi esa bo'shaydi.
O'chirilgan tovarning oxirgi holati Django jurnalida (`LogEntry`) qoladi.
"""
import json

from django.contrib import messages
from django.contrib.admin.models import DELETION, LogEntry
from django.contrib.contenttypes.models import ContentType
from django.db import transaction
from django.db.models import Q
from django.db.models.functions import Length
from django.shortcuts import redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST

from .models import Birlik, Mahsulot, mahsulot_holati

ENG_KOP = 200          # bir yo'la; ro'yxat sahifasida 50 ta tovar turadi


def ajrat(pklar):
    """Tanlanganlarni ajratadi: (o'chadiganlar, himoyalanganlar)."""
    tanlangan = Mahsulot.objects.filter(pk__in=pklar).order_by(Length("kod"), "kod")
    himoyali = set(tanlangan.filter(
        Q(sotuv_qatorlari__isnull=False) | Q(qarz_qatorlari__isnull=False)).values_list("pk", flat=True))
    hammasi = list(tanlangan)
    return ([m for m in hammasi if m.pk not in himoyali],
            [m for m in hammasi if m.pk in himoyali])


@transaction.atomic
def ochir(pklar, user):
    """O'chadiganlarini o'chiradi: (o'chirilganlar, himoyalangani uchun qolganlar)."""
    ochadi, qoladi = ajrat(pklar)
    tur = ContentType.objects.get_for_model(Mahsulot)
    LogEntry.objects.bulk_create([
        LogEntry(user=user, content_type=tur, object_id=str(m.pk), object_repr=str(m)[:200],
                 action_flag=DELETION,
                 change_message=json.dumps(mahsulot_holati(m), ensure_ascii=False, default=str))
        for m in ochadi])
    Mahsulot.objects.filter(pk__in=[m.pk for m in ochadi]).delete()
    return ochadi, qoladi


@require_POST
def ochirish(request):
    """Avval tasdiqlash sahifasi, `tasdiq=1` bilan kelsa — o'chirish."""
    pklar = {int(p) for p in request.POST.getlist("tovar") if p.isascii() and p.isdigit() and len(p) < 12}
    qayt = request.POST.get("qayt", "")
    royxat = reverse("ombor:royxat") + (f"?{qayt}" if qayt else "")
    if not pklar or len(pklar) > ENG_KOP:
        messages.error(request, f"Bir yo'la {ENG_KOP} tagacha tovar o'chiriladi." if pklar
                       else "O'chiriladigan tovarni belgilang.")
        return redirect(royxat)
    if request.POST.get("tasdiq") != "1":
        ochadi, qoladi = ajrat(pklar)
        return render(request, "ombor/ochirish.html", {
            "ochadi": ochadi, "qoladi": qoladi, "qayt": qayt, "royxat": royxat,
            "qoldiqli": sum(m.qoldiq > 0 for m in ochadi),
            "kg_bor": any(m.birlik == Birlik.KG for m in ochadi),
        })
    ochadi, qoladi = ochir(pklar, request.user)
    if len(ochadi) == 1:
        messages.success(request, f"{ochadi[0].nom} o'chirildi, {ochadi[0].kod} kodi bo'shadi.")
    elif ochadi:
        messages.success(request, f"{len(ochadi)} ta tovar o'chirildi, kodlari bo'shadi.")
    if qoladi:
        messages.warning(request, f"{len(qoladi)} ta tovar o'chmadi: savdo yoki qarzda qatnashgan.")
    if not ochadi and not qoladi:
        messages.error(request, "Bu tovarlar allaqachon o'chirilgan.")
    return redirect(royxat)
