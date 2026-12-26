"""Qarz daftari manzillari."""
from functools import wraps

from django.conf import settings
from django.http import Http404
from django.urls import path

from . import sms, sms_ilova, sms_qoldiq, views

app_name = "qarz"

urlpatterns = [
    path("", views.boshlash, name="boshlash"),
    path("qidirish/", views.qidirish, name="qidirish"),
    path("yangi/", views.yangi_qarzdor, name="yangi_qarzdor"),
    path("yangi/oyna/", views.qarzdor_json, name="qarzdor_json"),
    path("qarzdorlar/", views.qarzdorlar_royxati, name="qarzdorlar"),
    path("hudud/qoshish/", views.hudud_qoshish, name="hudud_qoshish"),
    path("qarzdor/<int:pk>/", views.qarzdor_karta, name="qarzdor_karta"),
    path("qarzdor/<int:pk>/tahrir/", views.qarzdor_tahrir, name="qarzdor_tahrir"),
    path("qarzdor/<int:qarzdor_pk>/qarz/", views.qarz_boshlash, name="qarz_boshlash"),
    path("qarzdor/<int:qarzdor_pk>/tolov/", views.tolov_qoshish, name="tolov_qoshish"),
    path("tolov/<int:pk>/ochirish/", views.tolov_ochirish, name="tolov_ochirish"),
    path("qarz/<int:pk>/", views.qarz_tahrir, name="qarz_tahrir"),
    path("qarz/<int:pk>/qator/", views.qator_qoshish, name="qator_qoshish"),
    path("qarz/<int:pk>/yakun/", views.qarz_yakunlash, name="qarz_yakunlash"),
    path("qator/<int:pk>/ochirish/", views.qator_ochirish, name="qator_ochirish"),
    path("qator/<int:pk>/miqdor/", views.qator_miqdor, name="qator_miqdor"),
    path("qator/<int:pk>/qaytarish/", views.qator_qaytarish, name="qator_qaytarish"),
    path("sms/", sms.sahifa, name="sms"),
    path("sms/tanlash/", sms.tanlash, name="sms_tanlash"),
    path("sms/chiqarish/", sms.chiqarish, name="sms_chiqarish"),
    path("sms/sim/", sms.sim_tanlash, name="sms_sim"),
    path("sms/yangilash/", sms.yangilash, name="sms_yangilash"),
    # Telefondagi «Xozmag SMS» ilovasi uchun (sms_ilova/)
    path("sms/ulash/", sms.ulash, name="sms_ulash"),
    path("sms/navbat/", sms.navbat, name="sms_navbat"),
    path("sms/natija/", sms.natija, name="sms_natija"),
    path("sms/ilova/", sms_ilova.yuklash, name="sms_ilova"),
    path("sms/egasi/", sms_qoldiq.egasi, name="sms_egasi"),
    path("sms/qoldiq/navbat/", sms_qoldiq.navbat, name="sms_qoldiq_navbat"),
    path("sms/qoldiq/natija/", sms_qoldiq.natija, name="sms_qoldiq_natija"),
]


def _saytda(view):
    """SMS lokal o'rnatilgan saytda o'chiq: sahifa ham, ilova manzillari ham yo'q (404)."""
    @wraps(view)        # csrf_exempt va login_not_required belgilari ham ko'chadi
    def ichki(request, *args, **kwargs):
        if settings.LOKAL:
            raise Http404
        return view(request, *args, **kwargs)
    return ichki


for _p in urlpatterns:
    if str(_p.pattern).startswith("sms/"):
        _p.callback = _saytda(_p.callback)
