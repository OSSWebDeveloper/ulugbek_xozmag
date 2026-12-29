"""FAQ: savollar ro'yxati va videoni bo'lib berish."""
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from django.conf import settings
from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings

from config import brend, faq

NOM = "1_birinchi_sotuv.mp4"


class FaqTest(TestCase):
    def setUp(self):
        vaqtincha = TemporaryDirectory()
        self.addCleanup(vaqtincha.cleanup)
        sozlama = override_settings(MALUMOT_DIR=Path(vaqtincha.name), LOKAL=False)
        sozlama.enable()
        self.addCleanup(sozlama.disable)
        faq.papka().mkdir()
        self.client.force_login(get_user_model().objects.create_user("k", password="x"))

    def qoy(self, *nomlar):
        for n in nomlar:
            (faq.papka() / n).write_bytes(b"0123456789")

    def video(self, **k):
        j = self.client.get(f"/faq/video/{NOM}", **k)
        return j, b"".join(j.streaming_content) if j.streaming else j.content

    def test_faqat_fayli_bor_savol_korinadi(self):
        self.assertContains(self.client.get("/faq/"), "Videolar hali yuklanmagan")
        self.qoy(NOM)
        j = self.client.get("/faq/")
        self.assertContains(j, "<video", count=1)
        self.assertContains(j, 'class="faq-bolim ', count=1)        # bo'sh bo'lim chiqmaydi
        self.assertContains(j, f'data-manba="/faq/video/{NOM}"')

    def test_yoq_bolimning_savoli_chiqmaydi(self):
        def fayllar():
            return {s["fayl"] for b in faq.bolimlar() for s in b["savollar"]}

        self.qoy(*faq.VIDEOLAR)
        self.assertEqual(fayllar(), faq.VIDEOLAR)
        with patch.object(brend, "TAROZI", False), override_settings(LOKAL=True):
            self.assertEqual(fayllar(), faq.VIDEOLAR - faq.TAROZIGA_OID - faq.SMSGA_OID)

    def test_har_videoning_muqovasi_bor(self):
        for f in faq.VIDEOLAR:
            self.assertTrue((settings.STATICFILES_DIRS[0] / "rasm/faq" / f"{f[:-4]}.jpg").is_file(), f)

    def test_yuklovchi_hamma_videoni_biladi(self):
        from faq_yukla import nomlar
        self.assertEqual(sorted(nomlar()), sorted(faq.VIDEOLAR))

    def test_video_butun_va_bolib_beriladi(self):
        self.qoy(NOM)
        j, ichi = self.video()
        self.assertEqual((j.status_code, ichi, j["Accept-Ranges"]), (200, b"0123456789", "bytes"))
        for oraliq, kutilgan, manzil in (("bytes=2-4", b"234", "2-4"), ("bytes=7-", b"789", "7-9"),
                                         ("bytes=-3", b"789", "7-9"), ("bytes=5-99", b"56789", "5-9")):
            j, ichi = self.video(headers={"Range": oraliq})
            self.assertEqual((j.status_code, ichi, j["Content-Range"]), (206, kutilgan, f"bytes {manzil}/10"), oraliq)
            self.assertEqual(j["Content-Length"], str(len(kutilgan)))
        self.assertEqual(self.video(headers={"Range": "bytes=10-"})[0].status_code, 416)

    def test_begona_fayl_va_loginsiz_yopiq(self):
        self.qoy("boshqa.mp4", NOM)
        self.assertEqual(self.client.get("/faq/video/boshqa.mp4").status_code, 404)
        self.client.logout()
        for y in ("/faq/", f"/faq/video/{NOM}"):
            self.assertEqual(self.client.get(y).status_code, 302, y)
