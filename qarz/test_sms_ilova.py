"""SMS ilovasi eskirganini saytdan biladi va yangisini shu yerdan oladi (qarz/sms_ilova.py)."""
import hashlib
import json
import sys
import tempfile
from pathlib import Path
from unittest import skipUnless
from unittest.mock import patch

from django.conf import settings
from django.test import Client, SimpleTestCase
from django.urls import reverse

from config import brend

from . import sms_ilova
from .models import SmsTelefon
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
                          HTTP_AUTHORIZATION="Bearer " + self.kalit, HTTP_USER_AGENT=f"{brend.SMS_ILOVA}/1.3.1 (TECNO LH6n)")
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
    """Jadvaldagi «Yangilash»: faqat ilovasi eskirgan telefonda."""

    def setUp(self):
        super().setUp()
        self.kir()

    def telefon(self, harf, versiya):
        self.ulan(harf, f"{brend.SMS_ILOVA}/{versiya} (TECNO LH6n)")
        return SmsTelefon.objects.get(versiya=versiya)

    def sahifa(self):
        return self.client.get(reverse("qarz:sms"))

    def bos(self, telefon):
        return self.client.post(reverse("qarz:sms_yangilash"), {"belgi": telefon.belgi}, follow=True)

    def test_telefonga_ulash_tugmasi(self):
        self.assertContains(self.client.get(reverse("qarz:sms")), f'href="bizaropos-{brend.SMS_ILOVA.lower()}:"')

    def test_yangi_versiyada_tugma_yoq(self):
        t = self.telefon("b", "1.6.0")
        self.assertNotContains(self.sahifa(), reverse("qarz:sms_ilova"))      # saytda APK yo'q
        self.qoy()
        j = self.sahifa()
        self.assertContains(j, f'href="{reverse("qarz:sms_ilova")}"', count=1)
        self.assertNotContains(j, "Yangilash</")
        self.assertContains(self.bos(t), "eng yangi versiyada")
        t.refresh_from_db()
        self.assertIsNone(t.yangilash_vaqti)

    def test_1_5_dan_eskisiga_qolda_ornatish(self):
        self.qoy()
        t = self.telefon("b", "1.4.0")
        j = self.sahifa()
        self.assertContains(j, "Yangilash</summary>", count=1)
        self.assertContains(j, "Eskisini o'chirmang")
        self.assertNotContains(j, reverse("qarz:sms_yangilash"))
        self.assertNotContains(self.bos(t), "So'rov yuborildi")
        t.refresh_from_db()
        self.assertIsNone(t.yangilash_vaqti)

    def test_sorov_telefonga_yetadi_va_yangilangach_yoqoladi(self):
        m = self.qoy()
        t = self.telefon("b", "1.5.0")
        j = self.sahifa()
        self.assertContains(j, "Yangilash</button>", count=1)
        self.assertNotContains(j, "Eskisini o'chirmang")
        self.assertContains(self.bos(t), "So'rov yuborildi")
        t.refresh_from_db()
        j = self.sahifa()
        self.assertContains(j, "So'rov yuborildi", count=1)
        self.assertNotContains(j, "Yangilash</button>")
        # Tanlanmagan telefon ham so'rovni oladi, boshqa telefonga u bormaydi
        self.assertEqual(self.post("ulash", kalit="b" * 64).json()["ilova"],
                         m | {"soralgan": int(t.yangilash_vaqti.timestamp())})
        self.assertEqual(self.post("ulash").json()["ilova"], m)
        self.telefon("b", "1.6.0")
        j = self.sahifa()
        self.assertNotContains(j, "So'rov yuborildi")
        self.assertNotContains(j, "Yangilash</button>")

    def test_yangiroq_versiya_chiqsa_tugma_qaytadi(self):
        self.qoy()
        t = self.telefon("b", "1.5.0")
        self.bos(t)
        SmsTelefon.objects.filter(pk=t.pk).update(yangilash_versiya="1.5.1")    # o'sha paytda yangisi 1.5.1 edi
        self.assertContains(self.sahifa(), "Yangilash</button>", count=1)
        self.assertNotIn("soralgan", self.post("ulash", kalit="b" * 64).json()["ilova"])

    def test_begona_soray_olmaydi(self):
        self.qoy()
        t = self.telefon("b", "1.5.0")
        self.assertEqual(self.client.get(reverse("qarz:sms_yangilash")).status_code, 405)
        self.assertEqual(self.client.post(reverse("qarz:sms_yangilash"), {"belgi": "yoq"}).status_code, 404)
        Client().post(reverse("qarz:sms_yangilash"), {"belgi": t.belgi})
        t.refresh_from_db()
        self.assertIsNone(t.yangilash_vaqti)


@skipUnless((settings.BASE_DIR / "sms_ilova").exists(), "ilova manbasi Xozmag omborida")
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
