"""Ilovaning `SaytBilanTest` sinovi uchun sayt: xotiradagi baza, haqiqiy qarzdorlarga tegmaydi.

    py -3 sms_ilova/sinov_server.py                  (8123-port, 30 daqiqadan keyin o'zi to'xtaydi)
    py -3 sms_ilova/sinov_server.py 901234567        bitta qarzdor, shu raqam bilan — telefonda sinash uchun
                                                     (`qur.bat assembleXozmagDebug`, `adb reverse tcp:8123 tcp:8123`)

Sayt sahifalarini ko'rish: login `egasi`, parol `sinov-parol-2026`.
"""
import hashlib
import json
import os
import shutil
import sys
import tempfile
import threading
from datetime import timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from config import brend  # noqa: E402

papka = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
os.environ[brend.MUHIT + "MALUMOT"] = papka.name  # bo'sh baza, do'kon bazasi emas
os.environ["DJANGO_SETTINGS_MODULE"] = "config.settings"

import django  # noqa: E402

django.setup()

from django.contrib.auth import get_user_model  # noqa: E402
from django.contrib.auth.decorators import login_not_required  # noqa: E402
from django.contrib.staticfiles.handlers import StaticFilesHandler  # noqa: E402
from django.core.management import call_command  # noqa: E402
from django.core.wsgi import get_wsgi_application  # noqa: E402
from django.http import HttpResponse  # noqa: E402
from django.urls import path  # noqa: E402
from django.utils import timezone  # noqa: E402
from socketserver import ThreadingMixIn  # noqa: E402
from wsgiref.simple_server import WSGIServer, make_server  # noqa: E402

from config import urls  # noqa: E402
from ombor.models import HarakatTuri, Mahsulot, OmborHarakati  # noqa: E402
from qarz import sms, sms_ilova, sms_qoldiq  # noqa: E402
from qarz.models import Hudud, Qarz, Qarzdor, QoldiqSms, SmsTelefon, SmsXabar  # noqa: E402

call_command("migrate", verbosity=0)
sms.oyna_ochiq = sms_qoldiq.oyna_ochiq = lambda hozir: True
sms_qoldiq.hisobot_kerakmi = lambda hozir: False      # 20:00 dan keyin ham sinov bir xil o'tsin


@login_not_required
def boshla(request):
    Qarzdor.objects.all().delete()
    Mahsulot.objects.all().delete()
    QoldiqSms.objects.all().delete()
    SmsTelefon.objects.all().delete()
    shutil.rmtree(sms_ilova.papka(), ignore_errors=True)
    m = Mahsulot.objects.create(nom="Sinov tovar", qoldiq=50, chegara=5)
    OmborHarakati.objects.create(mahsulot=m, tur=HarakatTuri.KIRIM, miqdor=50)
    (Path(papka.name) / ".sms_egasi").write_text("+998 90 000 00 99")
    get_user_model().objects.filter(username="egasi").delete()
    get_user_model().objects.create_user("egasi", password="sinov-parol-2026")
    hudud, _ = Hudud.objects.get_or_create(nom="Sinov")
    raqam = sys.argv[1] if len(sys.argv) > 1 else ""
    for i in range(1 if raqam else 16):
        q = Qarzdor.objects.create(ism=f"Ism{i}", familiya="Sinovov", hudud=hudud,
                                   telefon=raqam or (f"+998 90 000 00 {i:02}" if i else ""))
        Qarz.objects.create(qarzdor=q, jami=10000 * (i + 1), yakunlangan=True)
    return HttpResponse("ok")


@login_not_required
def tanla(request, belgi):
    (Path(papka.name) / ".sms_telefon").write_text(belgi)
    return HttpResponse("ok")


@login_not_required
def sim(request, belgi, pk):
    SmsTelefon.objects.filter(belgi=belgi).update(sim=pk, sim_nomi="Sinov SIM")
    return HttpResponse("ok")


@login_not_required
def ikki_soat(request):
    for x in SmsXabar.objects.exclude(vaqt=None):
        SmsXabar.objects.filter(pk=x.pk).update(vaqt=x.vaqt - timedelta(hours=2))
    for x in QoldiqSms.objects.all():
        QoldiqSms.objects.filter(pk=x.pk).update(vaqt=x.vaqt - timedelta(hours=2))
    return HttpResponse("ok")


@login_not_required
def qoldiq(request, son):
    Mahsulot.objects.update(qoldiq=son)
    return HttpResponse("ok")


@login_not_required
def ilova(request, versiya):
    """Saytga shu versiyali soxta APK qo'yadi."""
    apk = os.urandom(300_000)
    sms_ilova.papka().mkdir(exist_ok=True)
    (sms_ilova.papka() / f"{versiya}.apk").write_bytes(apk)
    (sms_ilova.papka() / "ilova.json").write_text(json.dumps(
        {"versiya": versiya, "sha256": hashlib.sha256(apk).hexdigest(), "hajm": len(apk)}))
    return HttpResponse("ok")


@login_not_required
def yangila(request, belgi):
    """Saytda «Yangilash» bosildi."""
    SmsTelefon.objects.filter(belgi=belgi).update(yangilash_versiya=sms_ilova.malumot()["versiya"],
                                                  yangilash_vaqti=timezone.now())
    return HttpResponse("ok")


urls.urlpatterns[:0] = [path("sinov/boshla/", boshla), path("sinov/tanla/<str:belgi>/", tanla),
                       path("sinov/sim/<str:belgi>/<int:pk>/", sim), path("sinov/ikki_soat/", ikki_soat),
                       path("sinov/qoldiq/<int:son>/", qoldiq),
                       path("sinov/ilova/<str:versiya>/", ilova),
                       path("sinov/yangila/<str:belgi>/", yangila)]
boshla(None)


class Server(ThreadingMixIn, WSGIServer):
    """Brauzer bir nechta ulanishni ochiq ushlaydi — bir oqimli server qotib qoladi."""
    daemon_threads = True


server = make_server("127.0.0.1", 8123, StaticFilesHandler(get_wsgi_application()), Server)
threading.Timer(1800, server.shutdown).start()
print("tayyor", flush=True)
server.serve_forever()
