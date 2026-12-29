"""BizaroPOS - asosiy manzillar."""
from django.contrib import admin
from django.contrib.auth import views as auth_views
from django.urls import include, path
from . import brend
from . import qurilmalar
from . import rongta
from . import kassa_agent
from . import etiketka_print
from . import printer_sinov
from . import akkaunt
from . import faq
from . import jurnal
from . import statik
from . import yordamchi
from . import zaxira

urlpatterns = [
    path("s/<path:yol>", statik.fayl, name="statik"),
    path("akkaunt/", akkaunt.sozlamalar, name="akkaunt_sozlamalar"),
    path("akkaunt/mobil/", akkaunt.mobil_login, name="akkaunt_mobil"),     # saytda havolasi yo'q
    path("qurilmalar/kassa-agent/yangila/", kassa_agent.yangila, name="kassa_agent_yangila"),
    path('qurilmalar/printer/sinov/', printer_sinov.chop, name='printer_sinov'),
    path('qurilmalar/printer/sinov/<int:pk>/', printer_sinov.holat, name='printer_sinov_holat'),
    path('qurilmalar/printer/sinov/bosma/', printer_sinov.bosma, name='printer_sinov_bosma'),
    path('qurilmalar/etiketka/printerlar/', etiketka_print.royxat, name='etiketka_printerlar'),
    path('ombor/<int:pk>/etiketka/chop/', etiketka_print.chop, name='etiketka_chop'),
    path('qurilmalar/etiketka/holat/<uuid:token>/', etiketka_print.holat, name='etiketka_chop_holat'),
    path('qurilmalar/kassa-agent/yukla/', kassa_agent.paket, name='kassa_agent_yukla'),
    path('qurilmalar/kassa-agent/almashish/', kassa_agent.almashish, name='kassa_agent_almashish'),
    path('qurilmalar/kassa-agent/ulash/', kassa_agent.ulash, name='kassa_agent_ulash'),
    path('qurilmalar/kassa-agent/jurnal/', jurnal.jurnal, name='kassa_agent_jurnal'),
    path('qurilmalar/kassa-agent/zaxira/', zaxira.zaxira, name='kassa_agent_zaxira'),
    path('qurilmalar/kassa-agent/zaxira/excel/', zaxira.zaxira_excel, name='kassa_agent_zaxira_excel'),
    path("qurilmalar/", qurilmalar.sahifa, name="qurilmalar"),
    path("qurilmalar/royxat/", qurilmalar.royxat, name="qurilmalar_royxat"),
    path("faq/", faq.sahifa, name="faq"),
    path("faq/video/<str:nom>", faq.video, name="faq_video"),
    path("faq/yordamchi/", yordamchi.savol, name="yordamchi_savol"),
    path("faq/yordamchi/<int:pk>/", yordamchi.javob, name="yordamchi_javob"),
    path("kirish/", akkaunt.Kirish.as_view(), name="kirish"),
    path("chiqish/", auth_views.LogoutView.as_view(), name="chiqish"),
    path("admin/", admin.site.urls),
    path("ombor/", include("ombor.urls")),
    path("sotuv/", include("sotuv.urls")),
    path("mobil/", include("mobil.urls")),
    path("xabar/", include("xabar.urls")),
    path("", include("qarz.urls")),
]

if brend.TAROZI:        # tarozisiz do'konda bu manzillar umuman yo'q (404)
    urlpatterns += [
        path("qurilmalar/tarozi/", rongta.status, name="tarozi_status"),
        path("qurilmalar/tarozi/yukla/", rongta.sync, name="tarozi_sync"),
        path("qurilmalar/tarozi/royxat/", rongta.royxat, name="tarozi_royxat"),
        path("qurilmalar/tarozi/ip/", rongta.ip_saqla, name="tarozi_ip"),
        path("qurilmalar/tarozi/holat/<uuid:token>/", rongta.progress, name="tarozi_progress"),
    ]
