"""Egasi telefondan hamma hisobning login-parolini almashtiradi (mobil bo'limdagi yagona yozuvchi sahifa).

Har safar mobil hisobning hozirgi paroli so'raladi. Mobil hisobning o'zi standart parolda turganda
boshqa hisoblar qulfda: bu parol ochiq omborda yozilgan, uni bilgan begona odam do'konni egallab olardi.
"""
from django.contrib import messages
from django.contrib.auth import get_user_model, update_session_auth_hash
from django.contrib.auth.hashers import check_password
from django.db.models import Q
from django.http import Http404
from django.shortcuts import redirect, render
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_http_methods

from config.akkaunt import MOBIL_GURUH, HisobForm, _hisobni_saqla
from sotuv.models import KassaTerminal


def standartmi(user):
    """Parol login bilan bir xilmi (`manage.py xodim` shunday qo'yadi). Xesh qimmat: bitta tekshiruv."""
    return check_password(user.username, user.password)


def hisoblar(request):
    """O'zi birinchi, keyin do'kon hisoblari. Admin panelga kiradiganlar va boshqa mobil hisoblar yo'q."""
    User = get_user_model()
    dokon = (User.objects.filter(is_active=True, is_staff=False, is_superuser=False)
             .exclude(Q(groups__name=MOBIL_GURUH) | Q(pk=request.user.pk)).order_by("pk"))
    return [User.objects.get(pk=request.user.pk), *dokon]


@require_GET
@never_cache
def royxat(request):
    qatorlar = [{"hisob": h, "standart": standartmi(h)} for h in hisoblar(request)]
    return render(request, "mobil/parollar.html", {"qatorlar": qatorlar, "qulf": qatorlar[0]["standart"]})


@require_http_methods(["GET", "HEAD", "POST"])
@never_cache
def almashtir(request, pk):
    hammasi = hisoblar(request)
    hisob = next((h for h in hammasi if h.pk == pk), None)
    ozi = pk == request.user.pk
    if hisob is None or (not ozi and standartmi(hammasi[0])):
        raise Http404
    form = HisobForm(request.POST or None, user=hisob, tasdiqlovchi=hammasi[0])
    form.fields["username"].label = "Login"
    form.fields["old_password"].label = "Hozirgi parol" if ozi else f"Tasdiqlash: «{request.user.username}» paroli"
    form.order_fields(["username", "new_password1", "new_password2", "old_password"])
    if request.method == "POST" and form.is_valid():
        uzildi = _hisobni_saqla(hisob, form)
        if ozi:
            update_session_auth_hash(request, hisob)        # telefon tizimdan chiqib ketmasin
        messages.success(request, f"«{hisob.username}» login-paroli saqlandi."
                         + (" Kassa yordamchisi uzildi: uni yangi parol bilan qayta ulang." if uzildi else ""))
        return redirect("mobil:parollar")
    return render(request, "mobil/parol.html", {
        "form": form, "nom": get_user_model().objects.values_list("username", flat=True).get(pk=pk), "ozi": ozi,
        "yordamchi": KassaTerminal.objects.filter(kassir=pk).exclude(kalit_hash="").exists()})
