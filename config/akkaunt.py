"""Xodimning login va parolini xavfsiz o'zgartirish."""
from django import forms
from django.contrib import messages
from django.contrib.auth import get_user_model, update_session_auth_hash
from django.contrib.auth.decorators import login_required
from django.contrib.auth.models import Group
from django.contrib.auth.password_validation import validate_password
from django.contrib.auth.views import LoginView
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.shortcuts import redirect, render

# Standart hisoblar guruhi (qarz/management/commands/standart_akkauntlar.py)
SERVER_GURUH = "BizaroPOS-boshlangich-server"
KASSA_GURUH = "BizaroPOS-boshlangich-kassa"
# Shu guruhdagi hisob telefondan faqat kuzatadi (config/mobil_middleware.py)
MOBIL_GURUH = "Xozmag-mobil"
MOBIL_BOSH = "/mobil/"
MOBIL_SEANS = 30 * 24 * 60 * 60     # telefonda har kuni parol terilmasin


def mobilmi(user):
    return user.is_authenticated and user.groups.filter(name=MOBIL_GURUH).exists()


def mobil_boshqara_oladi(user):
    """Mobil login-parolni faqat server hisobi yoki superuser almashtiradi (kassa emas)."""
    return (user.is_superuser or user.groups.filter(name=SERVER_GURUH).exists()) and not mobilmi(user)


class Kirish(LoginView):
    template_name = "kirish.html"
    redirect_authenticated_user = True

    def form_valid(self, form):
        javob = super().form_valid(form)
        if not mobilmi(self.request.user):
            return javob
        self.request.session.set_expiry(MOBIL_SEANS)
        return redirect(MOBIL_BOSH)     # `next` boshqa sahifa bo'lsa ham


def boshlangich_parol(user):
    """Standart parol bilan kirgan hisob birinchi kirishda uni o'zgartirsin."""
    return user.is_authenticated and user.username in ("server", "kassa") and user.check_password(user.username)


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


def _mobil_bolim(request):
    """«Mobil login» bo'limi: (forma, standart parol turibdimi, hisob bormi)."""
    User = get_user_model()
    # Hisob yo'q bo'lishi mumkin: `mobil` nomi oldindan band bo'lgan (standart_akkauntlar) — shu yerda yaratiladi
    hisob = User.objects.filter(groups__name=MOBIL_GURUH).order_by("pk").first() or User()
    form = MobilForm(request.POST if "mobil" in request.POST else None, user=hisob, tasdiqlovchi=request.user)
    return form, hisob.check_password("mobil"), hisob.pk is not None


@login_required
def sozlamalar(request):
    majburiy = boshlangich_parol(request.user)
    mobil_soralgan = "mobil" in request.POST
    mobil_form, mobil_standart, mobil_bor = None, False, False
    if mobil_boshqara_oladi(request.user):
        mobil_form, mobil_standart, mobil_bor = _mobil_bolim(request)
    elif mobil_soralgan:
        raise PermissionDenied
    if mobil_soralgan and mobil_form.is_valid():
        mobil_form.save()
        messages.success(request, "Mobil login va parol o'zgartirildi. Telefonda yangisi bilan qaytadan kiriladi.")
        return redirect("akkaunt_sozlamalar")
    form = HisobForm(None if mobil_soralgan else request.POST or None, user=request.user)
    if request.method == "POST" and form.is_valid():
        user = request.user
        user.username = form.cleaned_data["username"]
        user.set_password(form.cleaned_data["new_password1"])
        user.save(update_fields=["username", "password"])
        update_session_auth_hash(request, user)
        messages.success(request, "Login va parol muvaffaqiyatli o'zgartirildi.")
        return redirect("qarz:boshlash")
    return render(request, "akkaunt/sozlamalar.html", {
        "form": form, "majburiy": majburiy, "mobil_form": mobil_form,
        "mobil_standart": mobil_standart, "mobil_bor": mobil_bor})
