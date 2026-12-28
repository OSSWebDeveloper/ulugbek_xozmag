"""PDF kirimdan keyin hamma tovar shtrixini bir yo'la chiqarish. Printer va PowerShell soxta."""
import json
import os
import time
import uuid
from datetime import timedelta
from decimal import Decimal as D
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import Client, override_settings
from django.urls import reverse
from django.utils import timezone

from config import etiketka_print as ep
from config.kassa_agent import digest
from config.sinov import KirganTest
from sotuv.models import ChekVazifa, KassaTerminal, Sotuv

from . import nakladnoy as nk, nakladnoy_etiketka as ne
from .models import Mahsulot, Nakladnoy, NakladnoyEtiketka, NakladnoyQator

KASSA = {"REMOTE_ADDR": "192.168.100.88"}
PRINTER = "USB label"
TOKEN = "c" * 64


class Asos(KirganTest):
    def setUp(self):
        super().setUp()
        papka = TemporaryDirectory()
        self.addCleanup(papka.cleanup)
        o = override_settings(MALUMOT_DIR=Path(papka.name))
        o.enable()
        self.addCleanup(o.disable)
        for nom, kw in (("printers", {"return_value": [{"nom": PRINTER, "port": "USB003", "drayver": "x"}]}),
                        ("render", {})):
            p = patch.object(ep, nom, **kw)
            setattr(self, nom, p.start())
            self.addCleanup(p.stop)
        p = patch.object(ne.threading, "Thread")
        self.oqim = p.start()
        self.addCleanup(p.stop)
        self.user = get_user_model().objects.get(username=self.LOGIN)

    def hujjat(self, *qatorlar, raqam="", sana=None):
        """qatorlar: (tovar, miqdor, PDF birligi, qo'shiladi, qo'shimcha maydonlar)."""
        n = Nakladnoy.objects.create(yetkazuvchi="Zavod", raqam=raqam, hujjat_sanasi=sana)
        for i, (m, miqdor, birlik, qoshiladi, *kw) in enumerate(qatorlar, start=1):
            NakladnoyQator.objects.create(**{**dict(
                nakladnoy=n, tartib=i, nom=m.nom, kalit=nk.kalit(m.nom), birlik=birlik, miqdor=miqdor,
                qoshiladi=qoshiladi, mahsulot=m, moslik="aniq", tasdiqlangan=True), **(kw[0] if kw else {})})
        return n

    def kirim(self, *qatorlar, **kw):
        n = self.hujjat(*qatorlar, **kw)
        nk.qollash(n, takrorga_rozi=True)
        n.refresh_from_db()
        return n

    def tovar(self, nom, **kw):
        return Mahsulot.objects.create(nom=nom, **{"narx": 5000, "birlik": "dona", **kw})

    def sonlari(self, n):
        return [(y.mahsulot.nom, y.soni) for y in ne.yorliqlar(n)]

    def chop(self, n, extra=KASSA, **body):
        return self.client.post(reverse("ombor:nakladnoy_shtrix_chop", args=[n.pk]),
                                json.dumps({"printer": PRINTER, "olcham": "40x30", **body}),
                                content_type="application/json", **extra)

    def holat(self, kalit):
        return self.client.get(reverse("ombor:nakladnoy_shtrix_holat", args=[kalit])).json()

    def terminal(self, **kw):
        return KassaTerminal.objects.create(**{**dict(
            kassir=self.user, kalit_hash=digest(TOKEN), etiketka_tayyor=True, oxirgi_aloqa=timezone.now(),
            printerlar=[{"nom": PRINTER, "port": "USB003"}]), **kw})

    def poll(self, chek_printer="Xprinter XP-80", **data):
        return Client().post(reverse("kassa_agent_almashish"), json.dumps({
            "printer": chek_printer, "printerlar": [{"nom": PRINTER, "port": "USB003"}],
            "etiketka": True, "tayyor": True, **data}), content_type="application/json",
            HTTP_AUTHORIZATION="Bearer " + TOKEN).json()["vazifa"]


class SoniTests(Asos):
    def test_har_tovarga_kirgan_soniga_teng(self):
        a, b, c = self.tovar("Lampochka"), self.tovar("Rozetka"), self.tovar("Chiqarilgan")
        n = self.kirim((b, 6, "шт", 6), (a, 20, "шт", 20), (c, 9, "шт", 9, {"chiqarilgan": True}),
                       (a, 5, "шт", 5), (c, 4, "шт", 4, {"tasdiqlangan": False}))
        self.assertEqual(self.sonlari(n), [("Rozetka", 6), ("Lampochka", 25)])

    def test_qoralama_va_bekor_qilinganda_yoq(self):
        n = self.hujjat((self.tovar("Lampochka"), 20, "шт", 20))
        self.assertEqual(self.sonlari(n), [])
        nk.qollash(n)
        nk.bekor_qil(n)
        n.refresh_from_db()
        self.assertEqual(self.sonlari(n), [])
        self.assertEqual(self.chop(n).status_code, 400)

    def test_ustiga_yozilsa_faqat_ortgan_farqi(self):
        a, b, c = self.tovar("Lampochka"), self.tovar("Rozetka"), self.tovar("Vilka")
        sana = timezone.now()
        self.kirim((a, 20, "шт", 20), (b, 6, "шт", 6), (c, 3, "шт", 3), raqam="7", sana=sana)
        n = self.kirim((a, 25, "шт", 25), (b, 4, "шт", 4), (c, 3, "шт", 3), raqam="7", sana=sana)
        self.assertEqual(self.sonlari(n), [("Lampochka", 5)])

    def test_pachka_va_olchanadigan_birlik(self):
        gvozd = self.tovar("Gvozd", olish_birligi="pachka", olish_miqdori=100)
        gayka = self.tovar("Gayka", olish_birligi="pachka", olish_miqdori=100)
        bolt = self.tovar("Bolt", olish_birligi="pachka", olish_miqdori=100)
        sim = self.tovar("Sim", birlik="metr")
        rulon = self.tovar("Kabel", birlik="metr", olish_birligi="rulon", olish_miqdori=100)
        n = self.kirim((gvozd, 2, "пач", 200), (gayka, 2, "шт", 200), (bolt, 30, "шт", 30),
                       (sim, 50, "м", 50), (rulon, 3, "рулон", 300))
        self.assertEqual(self.sonlari(n), [("Gvozd", 2), ("Gayka", 2), ("Bolt", 30), ("Sim", 1), ("Kabel", 3)])

    def test_500_dan_kopi_aytiladi(self):
        g, k = self.tovar("G'isht"), self.tovar("Qum", birlik="kg")
        n = self.kirim((g, 5000, "шт", 5000), (k, 900, "кг", 900))
        self.assertEqual([(y.soni, y.kop) for y in ne.yorliqlar(n)], [(1, True), (1, False)])
        j = self.client.get(reverse("ombor:nakladnoy", args=[n.pk]))
        self.assertContains(j, "faqat 1 ta shtrix chiqadi", count=1)


class ChopTests(Asos):
    def setUp(self):
        super().setUp()
        self.a, self.b = self.tovar("Lampochka"), self.tovar("Rozetka")

    def oddiy(self):
        return self.kirim((self.a, 20, "шт", 20), (self.b, 3, "шт", 3))

    def test_navbatga_bir_marta_tushadi(self):
        self.terminal()
        n = self.oddiy()
        j1, j2 = self.chop(n), self.chop(n)
        self.assertEqual((j1.status_code, j1.json()["takror"]), (202, False))
        self.assertEqual((j2.status_code, j2.json()["takror"], j2.json()["id"]), (200, True, j1.json()["id"]))
        ishlar = list(ChekVazifa.objects.order_by("pk").values_list("malumot", flat=True))
        self.assertEqual([(d["kind"], d["nom"], d["copies"], d["printer"], d["width_mm"]) for d in ishlar],
                         [("etiketka", "Lampochka", 20, PRINTER, 40), ("etiketka", "Rozetka", 3, PRINTER, 40)])
        self.assertEqual(ishlar[0]["narx"], "5 000 so'm")
        # Ataylab qayta chiqarish; bir bosishning o'zi takror kelsa — bitta
        kalit = str(uuid.uuid4())
        self.chop(n, id=kalit)
        self.chop(n, id=kalit)
        self.assertEqual((ChekVazifa.objects.count(), n.etiketkalar.count()), (4, 2))
        self.oqim.assert_not_called()
        self.assertEqual(n.jurnal.filter(matn__startswith="Shtrixlar: 23 ta").count(), 2)

    def test_kop_nusxa_bolinadi(self):
        self.terminal()
        self.chop(self.kirim((self.a, 120, "шт", 120)))
        self.assertEqual([d["copies"] for d in ChekVazifa.objects.order_by("pk").values_list("malumot", flat=True)],
                         [50, 50, 20])

    def test_500_dan_ortiq_bolsa_tasdiq(self):
        self.terminal()
        n = self.kirim((self.a, 500, "шт", 500))
        self.assertEqual(self.chop(n).status_code, 202)
        n = self.kirim((self.a, 499, "шт", 499), (self.b, 2, "шт", 2))
        j = self.chop(n)
        self.assertEqual((j.status_code, j.json()["tasdiq"]), (409, True))
        self.assertFalse(n.etiketkalar.exists())
        self.assertEqual(self.chop(n, tasdiq=True).status_code, 202)

    def test_printer_bolmasa_kirim_joyida_va_keyin_chiqadi(self):
        n = self.oddiy()
        j = self.chop(n)                                        # yordamchi yo'q
        self.assertEqual((j.status_code, j.json()["tanlash"]), (503, True))
        t = self.terminal()
        for body in ({"printer": "Boshqa"}, {"printer": None}):
            j = self.chop(n, **body)
            self.assertEqual((j.status_code, j.json()["tanlash"]), (400, True))
        t.etiketka_tayyor = False
        t.save()
        self.assertEqual(self.chop(n).status_code, 503)
        for body in ({"olcham": "A4"}, {"id": "x"}):
            self.assertEqual(self.chop(n, **body).status_code, 400)
        self.a.refresh_from_db()
        self.assertEqual((self.a.qoldiq, NakladnoyEtiketka.objects.count()), (20, 0))
        t.etiketka_tayyor = True
        t.save()
        self.assertEqual(self.chop(n).status_code, 202)

    def test_holat_va_xatolar(self):
        self.terminal()
        kalit = self.chop(self.oddiy()).json()["id"]
        self.assertEqual({k: self.holat(kalit)[k] for k in ("jami", "ketdi", "xato", "qoldi")},
                         {"jami": 23, "ketdi": 0, "xato": 0, "qoldi": 23})
        v = self.poll()
        self.poll(tayyor=False, ack={"id": v["id"], "claim": v["claim"], "ok": True})
        v = self.poll()
        self.poll(tayyor=False, ack={"id": v["id"], "claim": v["claim"], "ok": False, "xato": "Printer ulanmagan."})
        h = self.holat(kalit)
        self.assertEqual((h["ketdi"], h["xato"], h["qoldi"]), (20, 3, 0))
        self.assertEqual(h["xatolar"], [{"nom": "Rozetka", "soni": 3, "sabab": "Printer ulanmagan.",
                                         "manzil": reverse("ombor:etiketka", args=[self.b.pk]) + "?soni=3"}])

    def test_yordamchi_yopilib_qolsa_xato_boladi(self):
        self.terminal()
        kalit = self.chop(self.oddiy()).json()["id"]
        ChekVazifa.objects.update(yaratilgan=timezone.now() - timedelta(minutes=6))
        self.assertEqual((self.holat(kalit)["xato"], self.holat(kalit)["qoldi"]), (23, 0))

    def test_chek_yorliqlardan_oldin_chiqadi(self):
        t = self.terminal()
        self.chop(self.oddiy())
        chek = ChekVazifa.objects.create(terminal=t, malumot={"nom": "SAVDO CHEKI"},
                                         sotuv=Sotuv.objects.create(kassir=self.user))
        self.assertEqual(self.poll()["id"], chek.pk)
        self.assertEqual(self.poll()["data"]["nom"], "Lampochka")
        self.assertEqual(self.poll(chek_printer="")["data"]["nom"], "Rozetka")
        self.assertIsNone(self.poll())

    def test_uzun_navbat_yurib_tursa_eskirmaydi(self):
        t = self.terminal()
        self.chop(self.oddiy())
        yakka = ChekVazifa.objects.create(terminal=t, malumot={"kind": "etiketka", "nom": "Yakka"})
        ChekVazifa.objects.update(yaratilgan=timezone.now() - timedelta(minutes=4))
        v = self.poll()
        ChekVazifa.objects.update(yaratilgan=timezone.now() - timedelta(minutes=6))
        self.poll(tayyor=False, ack={"id": v["id"], "claim": v["claim"], "ok": True})
        self.assertEqual(self.poll()["data"]["nom"], "Rozetka")
        yakka.refresh_from_db()
        self.assertEqual(yakka.holat, "xato")                   # oddiy vazifa muddati o'zgarmagan
        # Navbat to'xtab qolsa yorliqlar ham eskiradi
        self.chop(self.oddiy())
        ChekVazifa.objects.update(yaratilgan=timezone.now() - timedelta(minutes=6))
        self.assertIsNone(self.poll())

    def test_server_kompyuteri_bitta_oqimda_ketma_ket(self):
        n = self.oddiy()
        j = self.chop(n, extra={})
        self.assertEqual(j.status_code, 202)
        self.assertEqual(self.chop(n, extra={}).status_code, 200)
        self.oqim.assert_called_once()
        self.assertFalse(ChekVazifa.objects.exists())
        kalit = j.json()["id"]
        self.assertEqual(self.holat(kalit)["qoldi"], 23)
        kw = self.oqim.call_args.kwargs
        self.render.side_effect = [None, RuntimeError("Qog'oz yo'q")]
        kw["target"](*kw["args"])
        self.assertEqual([json.loads(c.args[0].read_text())["copies"] for c in self.render.call_args_list], [20, 3])
        h = self.holat(kalit)
        self.assertEqual((h["ketdi"], h["xato"], h["xatolar"][0]["sabab"]), (20, 3, "Qog'oz yo'q"))

    def test_server_ochib_qolsa_holat_abadiy_kutmaydi(self):
        kalit = self.chop(self.oddiy(), extra={}).json()["id"]
        for f in ep.folder().glob("*.json"):
            os.utime(f, (time.time() - 600,) * 2)
        self.assertEqual((self.holat(kalit)["xato"], self.holat(kalit)["qoldi"]), (23, 0))

    def test_brauzerdan(self):
        n = self.oddiy()
        j = self.chop(n, brauzer=True, printer=None)
        self.assertEqual(j.status_code, 202)
        self.assertTrue(self.holat(j.json()["id"])["brauzer"])
        self.assertTrue(self.chop(n, brauzer=True).json()["takror"])
        s = self.client.get(j.json()["bosma"])
        self.assertContains(s, '<template data-soni="20">')
        self.assertContains(s, '<template data-soni="3">')
        self.assertContains(s, self.a.kod)
        self.assertFalse(ChekVazifa.objects.exists())

    # ---------- Faqat chiqmaganlari ----------

    def javob(self, ok=True, xato="Printer ulanmagan."):
        """Yordamchi navbatdagi bitta vazifani oladi va natijasini aytadi."""
        v = self.poll()
        self.poll(tayyor=False, ack={"id": v["id"], "claim": v["claim"], "ok": ok, "xato": "" if ok else xato})
        return v["data"]["nom"], v["data"]["copies"]

    def nusxalar(self, partiya):
        return [(v["nom"], v["soni"]) for v in NakladnoyEtiketka.objects.get(kalit=partiya).vazifalar]

    def test_faqat_chiqmagani_qayta_ketadi(self):
        self.terminal()
        n = self.kirim((self.a, 120, "шт", 120), (self.b, 3, "шт", 3))
        k1 = self.chop(n).json()["id"]
        for ok in (True, False, True, False):                   # 50, 50, 20 lampochka va 3 rozetka
            self.javob(ok)
        self.assertEqual(self.holat(k1)["xato"], 53)
        j = self.chop(n, qoldiq=k1, soni=999)
        self.assertEqual((j.status_code, j.json()["takror"]), (202, False))
        k2 = j.json()["id"]
        self.assertEqual(self.nusxalar(k2), [("Lampochka", 50), ("Rozetka", 3)])
        self.assertEqual(self.holat(k2)["jami"], 53)
        self.assertTrue(n.jurnal.filter(matn=f"Chiqmagan shtrixlar qayta: 53 ta, {PRINTER}.").exists())
        # Ikki marta bosish, ikkinchi tab — o'sha partiyaning o'zi
        j = self.chop(n, qoldiq=k1)
        self.assertEqual((j.status_code, j.json()["takror"], j.json()["id"]), (200, True, k2))
        self.assertEqual(ChekVazifa.objects.count(), 6)
        # Yana bittasi chiqmasa — faqat o'sha, hammasi chiqqach esa hech narsa
        self.assertEqual([self.javob(True), self.javob(False)], [("Lampochka", 50), ("Rozetka", 3)])
        k3 = self.chop(n, qoldiq=k2).json()["id"]
        self.assertEqual(self.nusxalar(k3), [("Rozetka", 3)])
        self.javob()
        self.assertEqual((self.holat(k3)["ketdi"], self.holat(k3)["xato"]), (3, 0))
        self.assertEqual(self.chop(n, qoldiq=k3).status_code, 400)
        self.assertIsNone(self.poll())

    def test_navbat_tugamaguncha_qolgani_yuborilmaydi(self):
        self.terminal()
        n = self.oddiy()
        k = self.chop(n).json()["id"]
        self.javob(False)
        j = self.chop(n, qoldiq=k)
        self.assertEqual((j.status_code, n.etiketkalar.count()), (409, 1))
        self.assertNotIn("tasdiq", j.json())
        self.javob()
        self.assertEqual(self.nusxalar(self.chop(n, qoldiq=k).json()["id"]), [("Lampochka", 20)])

    def test_eskirgan_navbat_keyin_ikkinchi_marta_chiqmaydi(self):
        self.terminal()
        n = self.oddiy()
        k = self.chop(n).json()["id"]
        band = self.poll()                                      # olindi, javobi kelmadi
        ChekVazifa.objects.update(yaratilgan=timezone.now() - timedelta(minutes=6))
        self.assertEqual(self.chop(n, qoldiq=k).status_code, 202)
        # Kechikkan javob eski navbatni qayta jonlantirmaydi
        self.poll(tayyor=False, ack={"id": band["id"], "claim": band["claim"], "ok": True})
        self.assertEqual([self.javob(), self.javob()], [("Lampochka", 20), ("Rozetka", 3)])
        self.assertIsNone(self.poll())

    def test_qolgani_begona_yoki_eski_partiyadan_olinmaydi(self):
        self.terminal()
        n = self.oddiy()
        k = self.chop(n).json()["id"]
        self.javob(False)
        self.javob(False)
        boshqa = self.kirim((self.a, 1, "шт", 1))
        self.assertEqual(self.chop(boshqa, qoldiq=k).status_code, 404)
        self.assertEqual(self.chop(n, qoldiq=str(uuid.uuid4())).status_code, 404)
        self.assertEqual(self.chop(n, qoldiq="x").status_code, 400)
        self.chop(n, id=str(uuid.uuid4()))                      # hammasi qayta yuborildi
        self.assertEqual(self.chop(n, qoldiq=k).status_code, 409)
        self.assertEqual(n.etiketkalar.count(), 2)

    def test_qolgani_500_dan_kop_bolsa_tasdiq(self):
        self.terminal()
        n = self.kirim((self.a, 499, "шт", 499), (self.b, 2, "шт", 2))
        k = self.chop(n, tasdiq=True).json()["id"]
        ChekVazifa.objects.update(holat="xato")
        j = self.chop(n, qoldiq=k)
        self.assertEqual((j.status_code, j.json()["tasdiq"]), (409, True))
        self.assertEqual(self.chop(n, qoldiq=k, tasdiq=True).status_code, 202)

    def test_qolgani_server_kompyuterida(self):
        n = self.oddiy()
        k = self.chop(n, extra={}).json()["id"]
        self.assertEqual(self.chop(n, extra={}, qoldiq=k).status_code, 409)
        self.render.side_effect = [None, RuntimeError("Qog'oz yo'q"), None]
        kw = self.oqim.call_args.kwargs
        kw["target"](*kw["args"])
        k2 = self.chop(n, extra={}, qoldiq=k).json()["id"]
        kw = self.oqim.call_args.kwargs
        kw["target"](*kw["args"])
        self.assertEqual(json.loads(self.render.call_args.args[0].read_text())["copies"], 3)
        self.assertEqual((self.holat(k2)["ketdi"], self.holat(k2)["xato"]), (3, 0))

    def test_qolgani_brauzerdan(self):
        self.terminal()
        n = self.oddiy()
        k = self.chop(n).json()["id"]
        self.javob()
        self.javob(False)
        j = self.chop(n, qoldiq=k, brauzer=True, printer=None).json()
        self.assertTrue(j["brauzer"])
        s = self.client.get(j["bosma"])
        self.assertContains(s, '<template data-soni="3">')
        self.assertNotContains(s, '<template data-soni="20">')
        self.assertEqual(self.client.get(j["bosma"][:-3] + "zzz").status_code, 404)
        self.assertEqual(self.chop(n, qoldiq=j["id"]).status_code, 400)

    def test_csrf(self):
        c = Client(enforce_csrf_checks=True)
        c.force_login(self.user)
        self.assertEqual(c.post(reverse("ombor:nakladnoy_shtrix_chop", args=[self.oddiy().pk]), "{}",
                                content_type="application/json").status_code, 403)


class SahifaTests(Asos):
    def test_saqlash_belgisi(self):
        m = self.tovar("Lampochka")
        for belgi, manzil in (("1", "?shtrix=1"), ("", None)):
            n = self.hujjat((m, 20, "шт", 20))
            url = reverse("ombor:nakladnoy", args=[n.pk])
            self.assertContains(self.client.get(url), 'id="shtrix-belgi"')
            j = self.client.post(reverse("ombor:nakladnoy_amal", args=[n.pk]),
                                 {"amal": "qollash", "takror": "1", "shtrix": belgi})
            self.assertRedirects(j, url + manzil if manzil else reverse("ombor:royxat"))
        self.assertContains(self.client.get(url + "?shtrix=1"), " data-avto>")
        self.assertNotContains(self.client.get(url), " data-avto>")
        m.refresh_from_db()
        self.assertEqual(m.qoldiq, D(40))

    def test_shtrixsiz_kirimda_omborga_qaytadi(self):
        m, sana = self.tovar("Lampochka"), timezone.now()
        self.kirim((m, 20, "шт", 20), raqam="7", sana=sana)
        n = self.hujjat((m, 20, "шт", 20), raqam="7", sana=sana)
        j = self.client.post(reverse("ombor:nakladnoy_amal", args=[n.pk]), {"amal": "qollash", "shtrix": "1"})
        self.assertRedirects(j, reverse("ombor:royxat"))
        self.assertNotContains(self.client.get(reverse("ombor:nakladnoy", args=[n.pk])), "shtrix-panel")

    def test_qayta_chiqarish_tugmasi(self):
        n = self.kirim((self.tovar("Lampochka"), 20, "шт", 20))
        url = reverse("ombor:nakladnoy", args=[n.pk])
        self.assertContains(self.client.get(url), "Shtrixlarni chiqarish")
        kalit = self.chop(n, extra={}).json()["id"]
        j = self.client.get(url)
        self.assertContains(j, "Shtrixlarni qayta chiqarish")
        self.assertContains(j, f'data-oxirgi="{kalit}"')
