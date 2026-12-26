"""SMS ilovasi eskirganini saytdan biladi va yangisini shu yerdan oladi (qarz/sms_ilova.py)."""
import hashlib
import json
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

from django.conf import settings
from django.test import Client, SimpleTestCase
from django.urls import reverse

from . import sms_ilova
from .test_sms import SmsAsos

APK = b"PK soxta apk"


class IlovaAsos(SmsAsos):
    def qoy(self, versiya="1.6.0", **boshqa):
        papka = Path(settings.MALUMOT_DIR) / "sms_apk"
        papka.mkdir(exist_ok=True)
        (papka / "1.6.0.apk").write_bytes(APK)
        m = {"versiya": versiya, "sha256": hashlib.sha256(APK).hexdigest(), "hajm": len(APK)} | boshqa
        (papka / "ilova.json").write_text(json.dumps(m))
        return m


class MalumotTest(IlovaAsos):
    def test_ilova_hamma_sorovda_yangi_versiyani_biladi(self):
        m = self.qoy()
        for nom in ("ulash", "navbat", "qoldiq_navbat"):
            self.assertEqual(self.post(nom).json()["ilova"], m, nom)
        self.assertEqual(self.post("natija", {"natijalar": []}).json(), {"ok": True, "ilova": m})
        # Tanlanmagan telefon ham biladi, lekin boshqa hech narsa olmaydi
        j = self.post("navbat", kalit="b" * 64)
        self.assertEqual((j.status_code, j.json()), (403, {"xato": "Bu telefon tanlanmagan.", "ilova": m}))
        self.assertNotIn("ilova", self.post("navbat", kalit="qisqa").json())

    def test_eski_ilova_uchun_navbat_ozgarmaydi(self):
        """Eskirgan telefonga ham SMS berilaveradi."""
        self.qoy()
        self.qarzdor()
        j = Client().post(reverse("qarz:sms_navbat"), "{}", content_type="application/json",
                          HTTP_AUTHORIZATION="Bearer " + self.kalit, HTTP_USER_AGENT="XozmagSms/1.3.1 (TECNO LH6n)")
        self.assertTrue(j.json()["ochiq"])
        self.assertEqual(len(j.json()["xabarlar"]), 1)

    def test_buzuq_malumot_aytilmaydi(self):
        self.assertNotIn("ilova", self.post("ulash").json())
        for buzuq in ({"versiya": "1.7.0"}, {"versiya": "../1.6.0"}, {"versiya": 1}, {"sha256": "x"}, {"hajm": 5}):
            self.qoy(**buzuq)
            self.assertNotIn("ilova", self.post("ulash").json(), buzuq)
            self.assertEqual(Client().get(reverse("qarz:sms_ilova")).status_code, 404)
        for ichi in ("", "[]", "null", "{"):
            (sms_ilova.papka() / "ilova.json").write_text(ichi)
            self.assertIsNone(sms_ilova.malumot(), ichi)

    def test_apk_loginsiz_yuklanadi(self):
        self.qoy()
        manzil = reverse("qarz:sms_ilova")
        self.assertEqual(manzil, "/sms/ilova/")       # ilovada (SaytApi.kt) shunday yozilgan
        j = Client().get(manzil)
        self.assertEqual((j.status_code, b"".join(j.streaming_content)), (200, APK))
        j.close()
        self.assertEqual(j["Content-Type"], "application/vnd.android.package-archive")
        self.assertIn("BizaroPOS-SMS-1.6.0.apk", j["Content-Disposition"])
        j2 = Client().head(manzil)
        self.assertEqual(j2["Content-Length"], str(len(APK)))
        j2.close()
        self.assertEqual(Client().post(manzil).status_code, 405)


class SahifaTest(IlovaAsos):
    def test_eski_telefon_korinadi(self):
        self.kir()
        self.ulan("b", "XozmagSms/1.4.0 (TECNO LH6n)")
        j = self.client.get(reverse("qarz:sms"))
        self.assertNotContains(j, reverse("qarz:sms_ilova"))
        self.assertNotContains(j, "Yangilash kerak")
        self.qoy()
        j = self.client.get(reverse("qarz:sms"))
        self.assertContains(j, f'href="{reverse("qarz:sms_ilova")}"')
        self.assertContains(j, "Yangilash kerak", count=1)
        self.assertContains(j, "Eskisini o'chirmang")

    def test_ozi_yangilanadigan_va_yangi_telefon(self):
        self.kir()
        self.qoy()
        self.ulan("b", "XozmagSms/1.5.0 (HONOR ALI-NX1)")
        self.ulan("c", "XozmagSms/1.6.0 (TECNO LH6n)")
        j = self.client.get(reverse("qarz:sms"))
        self.assertContains(j, "Yangilash kerak", count=1)
        self.assertNotContains(j, "Eskisini o'chirmang")    # 1.5.0 o'zi yangilanadi


class ChiqarTest(SimpleTestCase):
    """sms_ilova/chiqar.py: noto'g'ri APK saytga chiqib ketmasin."""

    def test_tekshiruv(self):
        with patch.object(sys, "path", [str(settings.BASE_DIR / "sms_ilova"), *sys.path]):
            import chiqar
        versiya = (settings.BASE_DIR / "sms_ilova/versiya.txt").read_text().strip()
        with tempfile.TemporaryDirectory() as t:
            papka = Path(t)

            def yoz(paket="uz.xozmag.sms", v=versiya, fayl="app.apk"):
                (papka / fayl).write_bytes(APK)
                (papka / "output-metadata.json").write_text(json.dumps(
                    {"applicationId": paket, "elements": [{"versionName": v, "outputFile": fayl}]}))

            yoz()
            self.assertEqual(chiqar.apk_ol("xozmag", papka), (
                APK, {"versiya": versiya, "sha256": hashlib.sha256(APK).hexdigest(), "hajm": len(APK)}))
            for boshqa in ({"paket": "uz.aeq.sms"}, {"v": "0.0.1"}, {"fayl": "app-unsigned.apk"}):
                yoz(**boshqa)
                with self.assertRaises(SystemExit, msg=boshqa):
                    chiqar.apk_ol("xozmag", papka)
