"""Standart zaif parol bilan dasturdan foydalanishga yo'l qo'ymaydi.

Parolni tekshirish qimmat (xesh), shuning uchun natija seansda eslab qolinadi: oddiy so'rovlar
hech narsa to'lamaydi.
"""
from django.conf import settings
from django.http import JsonResponse
from django.shortcuts import redirect
from django.urls import reverse

from .akkaunt import STANDART_LOGINLAR, boshlangich_parol, mobilmi
from .mobil_middleware import _json_sorov

SEANS_KALITI = "standart_parol"
XATO = "Avval standart parolni o'zgartiring (Login / Parol sahifasi)."


def standart_parolmi(request):
    user = request.user
    # Mobil hisob faqat kuzatadi va sozlama sahifasini ocholmaydi: uni qulflab bo'lmaydi
    if not user.is_authenticated or user.username not in STANDART_LOGINLAR or mobilmi(user):
        return False
    belgi = [user.username, user.get_session_auth_hash()]      # parol yoki login o'zgarsa qayta tekshiriladi
    saqlangan = request.session.get(SEANS_KALITI)
    if not saqlangan or saqlangan[:2] != belgi:
        saqlangan = request.session[SEANS_KALITI] = [*belgi, boshlangich_parol(user)]
    return saqlangan[2]


def _ochiq_manzil(request):
    if request.path_info.startswith((settings.STATIC_URL, "/s/")):
        return True
    return request.path in (reverse("akkaunt_sozlamalar"), reverse("chiqish"))


class StandartParolMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if _ochiq_manzil(request) or not standart_parolmi(request):
            return self.get_response(request)
        # fetch() yo'naltirishni jimgina kuzatib HTML olardi — unga aniq xato
        if _json_sorov(request) or request.headers.get("Sec-Fetch-Dest") == "empty":
            request.fon_sorovi = True       # rad etilgan so'rov seansni uzaytirmasin
            return JsonResponse({"xato": XATO}, status=403)
        return redirect("akkaunt_sozlamalar")
