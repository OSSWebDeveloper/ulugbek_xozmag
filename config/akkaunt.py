"""Kirish, urinishlar chegarasi va xodimning login-parolini xavfsiz o'zgartirish."""
import hashlib
import math
import threading
import time

from django import forms
from django.conf import settings
from django.contrib import admin, messages
from django.contrib.admin.forms import AdminAuthenticationForm
from django.contrib.auth import get_user_model, update_session_auth_hash
from django.contrib.auth.decorators import login_required
from django.contrib.auth.forms import AuthenticationForm
from django.contrib.auth.hashers import check_password as parol_mos
from django.contrib.auth.models import Group
from django.contrib.auth.password_validation import validate_password
from django.contrib.auth.views import LoginView
from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.db import transaction
from django.http import Http404
from django.shortcuts import redirect, render

# Standart hisoblar guruhi (qarz/management/commands/standart_akkauntlar.py); nomlari do'konniki.
# MOBIL_GURUH dagi hisob telefondan faqat kuzatadi (config/mobil_middleware.py)
from .brend import KASSA_GURUH, MOBIL_GURUH, ORNATUVCHI_GURUH, ORNATUVCHI_LOGIN, SERVER_GURUH  # noqa: F401

MOBIL_BOSH = "/mobil/"
MOBIL_SEANS = 30 * 24 * 60 * 60     # telefonda har kuni parol terilmasin
STANDART_LOGINLAR = ("server", "kassa")     # paroli loginning o'zi bo'lib yaratiladi
STANDART_SEANS = "standart_parol"

# Parol taxmin qilishga qarshi. Hisoblagich keshda (bitta jarayon; qayta ishga tushsa nolga qaytadi).
LOGIN_CHEGARA = 5       # bitta manzildan bitta login uchun noto'g'ri urinishlar
IP_CHEGARA = 20         # bitta manzildan jami noto'g'ri urinishlar
OYNA = 15 * 60          # birinchi xatodan boshlab (soniya)
_qulf = threading.Lock()


def mobilmi(user):
    return user.is_authenticated and user.groups.filter(name=MOBIL_GURUH).exists()


def mobil_boshqara_oladi(user):
    """Mobil login-parolni faqat server hisobi yoki superuser almashtiradi (kassa emas)."""
    return (user.is_superuser or user.groups.filter(name=SERVER_GURUH).exists()) and not mobilmi(user)


def mijoz_ip(request):
    # PythonAnywhere oldidagi proksi haqiqiy manzilni X-Real-IP da beradi. X-Forwarded-For ni
    # mijoz o'zi yozib yuborishi mumkin, shuning uchun unga qaralmaydi.
    if settings.HOST and request.META.get("HTTP_X_REAL_IP"):
        return request.META["HTTP_X_REAL_IP"][:64]
    return request.META.get("REMOTE_ADDR", "")[:64]


def _kesh_kaliti(tur, qiymat):
    return f"urinish:{tur}:" + hashlib.sha256(qiymat.encode("utf-8")).hexdigest()


class Urinishlar:
    """Noto'g'ri parol hisobi. Login hisobi manzilga bog'liq: begona odam xodimni qulflab qo'ymaydi."""

    def __init__(self, request, login, login_chegara=LOGIN_CHEGARA, ip_chegara=IP_CHEGARA):
        ip = mijoz_ip(request)
        self.juftlik = _kesh_kaliti("u", f"{ip}\n{login.strip().lower()}")
        self.chegaralar = ((self.juftlik, login_chegara), (_kesh_kaliti("ip", ip), ip_chegara))

    def kutish(self):
        """Yana necha soniya kutish kerak (0 — urinsa bo'ladi)."""
        qoldi = 0
        for kalit, chegara in self.chegaralar:
            soni, tugash = cache.get(kalit, (0, 0))
            if soni >= chegara:
                qoldi = max(qoldi, math.ceil(tugash - time.time()))
        return qoldi

    def xato(self):
        with _qulf:
            for kalit, _ in self.chegaralar:
                hozir = time.time()
                soni, tugash = cache.get(kalit, (0, 0))
                if tugash <= hozir:
                    soni, tugash = 0, hozir + OYNA
                cache.set(kalit, (soni + 1, tugash), tugash - hozir)

    def tozala(self):
        cache.delete(self.juftlik)


def kutish_matni(soniya):
    return f"Noto‘g‘ri urinishlar juda ko‘p. {math.ceil(soniya / 60)} daqiqadan keyin qayta urinib ko‘ring."


class CheklovliKirish:
    """Login formasiga urinishlar chegarasi (sayt va /admin/)."""
    kutish_xabari = ""

    def clean(self):
        login = self.cleaned_data.get("username")
        if not login or not self.cleaned_data.get("password"):
            return super().clean()
        urinishlar = Urinishlar(self.request, login)
        kutish = urinishlar.kutish()
        if kutish:      # parol tekshirilmaydi ham
            self.kutish_xabari = kutish_matni(kutish)
            raise ValidationError(self.kutish_xabari, code="kutish")
        try:
            natija = super().clean()
        except ValidationError:
            urinishlar.xato()
            raise
        urinishlar.tozala()
        return natija


class KirishForma(CheklovliKirish, AuthenticationForm):
    pass


class AdminKirishForma(CheklovliKirish, AdminAuthenticationForm):
    pass


admin.site.login_form = AdminKirishForma


class Kirish(LoginView):
    template_name = "kirish.html"
    authentication_form = KirishForma
    redirect_authenticated_user = True

    def form_valid(self, form):
        javob = super().form_valid(form)
        if not mobilmi(self.request.user):
            return javob
        self.request.session.set_expiry(MOBIL_SEANS)
        return redirect(MOBIL_BOSH)     # `next` boshqa sahifa bo'lsa ham

    def get_redirect_url(self):
        """Sayt manzili yozib kirilganda `next=/` keladi — bu ham Sotuvga (LOGIN_REDIRECT_URL) tushadi."""
        manzil = super().get_redirect_url()
        return "" if manzil == "/" else manzil


def boshlangich_parol(user):
    """Hisob hali standart parolda (login bilan bir xil) turibdimi."""
    # `user.check_password` emas: u xeshni qayta yozib, seansni uzib qo'yishi mumkin
    return user.is_authenticated and user.username in STANDART_LOGINLAR and parol_mos(user.username, user.password)


def standart_parolmi(request):
    """Bildirishnomalardagi ogohlantirish uchun. Xesh tekshiruvi qimmat — natija seansda eslab qolinadi."""
    user = request.user
    if not user.is_authenticated or user.username not in STANDART_LOGINLAR or mobilmi(user):
        return False
    belgi = [user.username, user.get_session_auth_hash()]      # parol yoki login o'zgarsa qayta tekshiriladi
    saqlangan = request.session.get(STANDART_SEANS)
    if not saqlangan or saqlangan[:2] != belgi:
        saqlangan = request.session[STANDART_SEANS] = [*belgi, boshlangich_parol(user)]
    return saqlangan[2]


class HisobForm(forms.Form):
    username = forms.CharField(label="Yangi login", max_length=150)
    old_password = forms.CharField(label="Hozirgi parol", widget=forms.PasswordInput)
    new_password1 = forms.CharField(label="Yangi parol", widget=forms.PasswordInput)
    new_password2 = forms.CharField(label="Yangi parolni takrorlang", widget=forms.PasswordInput)

    def __init__(self, *args, user, tasdiqlovchi=None, **kwargs):
        """`user` — o'zgaradigan hisob, `tasdiqlovchi` — hozirgi parolini yozadigan odam."""
        super().__init__(*args, **kwargs)
        self.user = user
        self.tasdiqlovchi = tasdiqlovchi or user
        self.fields["username"].initial = user.username
        for field in self.fields.values():
            field.widget.attrs["class"] = "kirish"
        self.fields["username"].widget.attrs["autocomplete"] = "username"
        self.fields["old_password"].widget.attrs["autocomplete"] = "current-password"
        self.fields["new_password1"].widget.attrs["autocomplete"] = "new-password"
        self.fields["new_password2"].widget.attrs["autocomplete"] = "new-password"

    def clean_username(self):
        value = self.cleaned_data["username"].strip()
        if not value:
            raise forms.ValidationError("Login bo'sh bo'lishi mumkin emas.")
        if get_user_model().objects.filter(username__iexact=value).exclude(pk=self.user.pk).exists():
            raise forms.ValidationError("Bu login band.")
        return value

    def clean_old_password(self):
        password = self.cleaned_data["old_password"]
        if not self.tasdiqlovchi.check_password(password):
            raise forms.ValidationError("Hozirgi parol noto'g'ri.")
        return password

    def clean(self):
        values = super().clean()
        first, second = values.get("new_password1"), values.get("new_password2")
        if first and second and first != second:
            self.add_error("new_password2", "Parollar bir xil emas.")
        if first:
            if first in ("server", "kassa", "mobil") or first == values.get("username"):
                self.add_error("new_password1", "Standart login/paroldan foydalanmang.")
            elif self.user.check_password(first):
                self.add_error("new_password1", "Yangi parol eskisidan farq qilishi kerak.")
            else:
                try:
                    validate_password(first, self.user)
                except ValidationError as exc:
                    self.add_error("new_password1", exc)
        return values


class MobilForm(HisobForm):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, prefix="mobil", **kwargs)
        self.fields["username"].label = "Mobil login"
        self.fields["username"].widget.attrs["autocomplete"] = "off"
        self.fields["new_password1"].label = "Mobil login uchun yangi parol"
        self.fields["old_password"].label = "O'zingizning hozirgi parolingiz"
        self.order_fields(["username", "new_password1", "new_password2", "old_password"])

    def save(self):
        with transaction.atomic():
            self.user.username = self.cleaned_data["username"]
            self.user.set_password(self.cleaned_data["new_password1"])
            self.user.save()
            self.user.groups.add(Group.objects.get_or_create(name=MOBIL_GURUH)[0])


def _hisobni_saqla(user, form):
    """Login-parolni yozadi va eski yordamchi kalitini bekor qiladi; kalit bo'lgan bo'lsa True."""
    from .kassa_agent import kalitni_bekor_qil      # kassa_agent shu moduldan import qiladi
    with transaction.atomic():
        user.username = form.cleaned_data["username"]
        user.set_password(form.cleaned_data["new_password1"])
        user.save(update_fields=["username", "password"])
        return kalitni_bekor_qil(user)


@login_required
def sozlamalar(request):
    from sotuv.models import KassaTerminal
    majburiy = boshlangich_parol(request.user)
    form = HisobForm(request.POST or None, user=request.user)
    if request.method == "POST" and form.is_valid():
        uzildi = _hisobni_saqla(request.user, form)
        update_session_auth_hash(request, request.user)
        if uzildi:
            messages.warning(request, "Login va parol o'zgartirildi. Kassa yordamchisi uzildi: "
                                      "uni shu sahifadagi ko'rsatma bo'yicha qayta ulang.")
            return redirect("akkaunt_sozlamalar")
        messages.success(request, "Login va parol muvaffaqiyatli o'zgartirildi.")
        return redirect("qarz:boshlash")
    kalit = KassaTerminal.objects.filter(kassir=request.user).values_list("kalit_hash", flat=True).first()
    return render(request, "akkaunt/sozlamalar.html", {
        "form": form, "majburiy": majburiy, "yordamchi_ulangan": bool(kalit), "yordamchi_uzilgan": kalit == ""})


@login_required
def mobil_login(request):
    """Mobil login va parolni egasi shu yerda almashtiradi. Saytda havolasi yo'q: do'kon hisoblari
    mobil kuzatuv borligini bilmasin; huquqi yo'q hisobga sahifa umuman yo'qdek ko'rinadi."""
    if not mobil_boshqara_oladi(request.user):
        raise Http404
    User = get_user_model()
    # Hisob yo'q bo'lishi mumkin: `mobil` nomi oldindan band bo'lgan (standart_akkauntlar) — shu yerda yaratiladi
    hisob = User.objects.filter(groups__name=MOBIL_GURUH).order_by("pk").first() or User()
    form = MobilForm(request.POST or None, user=hisob, tasdiqlovchi=request.user)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Mobil login va parol o'zgartirildi. Telefonda yangisi bilan qaytadan kiriladi.")
        return redirect("akkaunt_mobil")
    return render(request, "akkaunt/mobil.html", {
        "mobil_form": form, "mobil_standart": hisob.check_password("mobil"), "mobil_bor": hisob.pk is not None})
