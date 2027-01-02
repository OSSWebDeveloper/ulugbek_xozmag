"""Mobil hisob (`MOBIL_GURUH`) faqat kuzatadi, yagona istisno — login-parollar (mobil/parollar.py).

Ruxsat RO'YXATI: shu yerda yozilmagan har bir manzil yopiq. Saytga yangi sahifa qo'shilsa,
u mobil hisobga o'zidan o'zi ochilib qolmaydi.
"""
from django.conf import settings
from django.http import Http404, HttpResponseForbidden, JsonResponse
from django.shortcuts import redirect
from django.urls import Resolver404, resolve

from .akkaunt import MOBIL_BOSH, mobilmi

OQISH = ("GET", "HEAD")
# Manzil nomi -> ruxsat etilgan usullar. `mobil` ilovasining hamma sahifasi ham ochiq, faqat o'qishga.
RUXSAT = {
    "xabar:royxat": OQISH,
    "xabar:soni": OQISH,
    "xabar:oqildi": ("POST",),
    "chiqish": ("POST",),
    "mobil:parol": (*OQISH, "POST"),
}
XATO = "Mobil login faqat ko'rish uchun."


def ruxsatmi(request):
    if request.path_info.startswith((settings.STATIC_URL, "/s/")):
        return request.method in OQISH
    try:
        manzil = resolve(request.path_info)
    except Resolver404:
        return False
    if manzil.namespaces == ["mobil"] and request.method in OQISH:
        return True
    return request.method in RUXSAT.get(manzil.view_name, ())


def _json_sorov(request):
    return (request.content_type == "application/json" or "application/json" in request.headers.get("Accept", "")
            or request.headers.get("X-Requested-With") == "XMLHttpRequest")


class MobilMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if not mobilmi(request.user):
            # Do'kon hisobi mobil kuzatuv borligini bilmasin: manzilni qo'lda yozsa ham sahifa yo'q
            if request.user.is_authenticated and request.path_info.startswith(MOBIL_BOSH):
                raise Http404
            return self.get_response(request)
        if ruxsatmi(request):
            return self.get_response(request)
        if _json_sorov(request):
            return JsonResponse({"xato": XATO}, status=403)
        if request.method in OQISH:
            return redirect(MOBIL_BOSH)
        return HttpResponseForbidden(XATO, content_type="text/plain; charset=utf-8")
