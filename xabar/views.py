"""Bildirishnomalar: ro'yxat, qo'ng'iroq javobi va jo'natish."""
import uuid

from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db.models import Prefetch
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.template.loader import select_template
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from .forms import XabarForm
from .models import Oqilgan, Xabar
from .xizmat import MOBIL_GURUH, SEANS_KALITI, holat, korinadigan, mobilmi, oqilmagan, standart_parolmi, xabar_yubora_oladi


@require_GET
@never_cache
def royxat(request):
    mobil = mobilmi(request.user)
    sahifa = Paginator(korinadigan(request.user, mobil), 20).get_page(request.GET.get("page"))
    yangilar = set(oqilmagan(request, mobil).filter(pk__in=[x.pk for x in sahifa]).values_list("pk", flat=True))
    for x in sahifa:
        x.yangi = x.pk in yangilar
    return render(request, "xabar/royxat.html", {
        "asos": select_template(["mobil/asos.html", "base.html"] if mobil else ["base.html"]),
        "sahifa": sahifa,
        "yubora_oladi": xabar_yubora_oladi(request.user),
        "standart_parol": standart_parolmi(request),
    })


@require_GET
@never_cache
def soni(request):
    request.fon_sorovi = True       # xabar/middleware.py: seansga tegilmaydi
    return JsonResponse(holat(request))


@require_POST
def oqildi(request):
    """`id` lar o'qilgan deb belgilanadi (faqat shu foydalanuvchiga ko'rinadiganlari)."""
    idlar = [int(i) for i in request.POST.getlist("id")[:100] if i.isascii() and i.isdigit() and len(i) < 19]
    korinadi = korinadigan(request.user, mobilmi(request.user)).filter(pk__in=idlar)
    Oqilgan.objects.bulk_create([Oqilgan(xabar=x, user=request.user) for x in korinadi], ignore_conflicts=True)
    return JsonResponse(holat(request))


@require_http_methods(["GET", "POST"])
def yuborish(request):
    if not xabar_yubora_oladi(request.user):
        raise PermissionDenied
    if request.method == "POST":
        form = XabarForm(request.POST)
        if form.is_valid():
            qiymat = {nom: form.cleaned_data[nom] for nom in form.Meta.fields}
            xabar, yangi = Xabar.objects.get_or_create(
                kalit=form.cleaned_data["kalit"], defaults={**qiymat, "yuboruvchi": request.user})
            if yangi or all(getattr(xabar, nom) == q for nom, q in qiymat.items()):
                if yangi:
                    request.session[SEANS_KALITI] = [*request.session.get(SEANS_KALITI, []), xabar.pk][-50:]
                    messages.success(request, "Xabar yuborildi.")
                return redirect("xabar:yuborish")
            # «Orqaga» bilan qaytib boshqa matn yozilgan: jim yo'qolmasin, yangi kalit bilan qayta yuborilsin
            form.add_error(None, "Bu oynadagi avvalgi xabar yuborilgan. Yangisini yuborish uchun tugmani yana bosing.")
            form.data = form.data.copy()
            form.data["kalit"] = str(uuid.uuid4())
    else:
        form = XabarForm(initial={"kalit": uuid.uuid4()})
    yuborilgan = Xabar.objects.filter(faol=True).select_related("yuboruvchi").prefetch_related(
        # Mobil hisob o'qigani ko'rsatilmaydi: do'kon hisobi u borligini bilmasin
        Prefetch("oqilganlar", Oqilgan.objects.exclude(user__groups__name=MOBIL_GURUH).select_related("user")))
    return render(request, "xabar/yuborish.html", {
        "form": form, "sahifa": Paginator(yuborilgan, 20).get_page(request.GET.get("page"))})


@require_POST
def ochirish(request, pk):
    if not xabar_yubora_oladi(request.user):
        raise PermissionDenied
    xabar = get_object_or_404(Xabar, pk=pk, faol=True)
    xabar.faol = False
    xabar.save(update_fields=["faol"])
    messages.success(request, "Xabar o'chirildi, endi hech kimga ko'rinmaydi.")
    return redirect("xabar:yuborish")
