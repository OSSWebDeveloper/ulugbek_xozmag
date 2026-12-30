"""Kirishni himoyalash: standart parol, urinishlar chegarasi, parol o'zgarganda yordamchi kaliti."""
import json
import shutil
import tempfile
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core.cache import cache
from django.test import Client, TestCase, override_settings
from django.urls import reverse

from config.akkaunt import LOGIN_CHEGARA, MOBIL_GURUH, OYNA
from config.kassa_agent import digest, key_path, terminal_kaliti
from sotuv.models import KassaTerminal

PAROL = "Kuchli-Parol-2026"
YANGI = "Boshqa-Parol-7788"


def yarat(login, parol=PAROL, **extra):
    return get_user_model().objects.create_user(username=login, password=parol, **extra)


class StandartParolTest(TestCase):
    def setUp(self):
        self.user = yarat("kassa", "kassa")
        self.client.force_login(self.user)
        self.sozlama = reverse("akkaunt_sozlamalar")

    def tekshiruvlar(self):
        return patch("config.akkaunt.parol_mos", return_value=True)

    def test_sahifa_sozlamaga_yonaltiriladi_va_halqa_yoq(self):
        javob = self.client.get(reverse("ombor:royxat"))
        self.assertRedirects(javob, self.sozlama, fetch_redirect_response=False)
        self.assertEqual(self.client.get(self.sozlama).status_code, 200)

    def test_parol_bir_marta_tekshiriladi(self):
        with self.tekshiruvlar() as tekshir:
            for _ in range(3):
                self.client.get(reverse("ombor:royxat"))
        self.assertEqual(tekshir.call_count, 1)

    def test_oddiy_hisobda_umuman_tekshirilmaydi(self):
        self.client.force_login(yarat("xodim"))
        with self.tekshiruvlar() as tekshir:
            self.assertEqual(self.client.get(reverse("ombor:royxat")).status_code, 200)
        tekshir.assert_not_called()

    def test_parol_almashgach_yol_ochiladi(self):
        self.client.get(reverse("ombor:royxat"))
        self.client.post(self.sozlama, {"username": "kassa", "old_password": "kassa",
                                        "new_password1": YANGI, "new_password2": YANGI})
        self.assertEqual(self.client.get(reverse("ombor:royxat")).status_code, 200)

    def test_fon_va_json_sorovga_json_javob(self):
        for sarlavha in ({"Accept": "application/json"}, {"Sec-Fetch-Dest": "empty"},
                         {"X-Requested-With": "XMLHttpRequest"}):
            javob = self.client.get(reverse("xabar:soni"), headers=sarlavha)
            self.assertEqual(javob.status_code, 403, sarlavha)
            self.assertIn("parol", javob.json()["xato"])

    def test_chiqish_va_statik_ochiq(self):
        self.assertNotEqual(self.client.get("/s/css/uslub.css").status_code, 302)
        self.assertRedirects(self.client.post(reverse("chiqish")), reverse("kirish"),
                             fetch_redirect_response=False)
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_sozlamada_ortga_tugmasi_yoq(self):
        self.assertNotContains(self.client.get(self.sozlama), ">Ortga<")

    def test_mobil_hisob_qulflanmaydi(self):
        mobil = yarat("server", "server")
        mobil.groups.add(Group.objects.create(name=MOBIL_GURUH))
        self.client.force_login(mobil)
        self.assertEqual(self.client.get("/mobil/").status_code, 200)


@override_settings(HOST="")
class UrinishChegarasiTest(TestCase):
    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)
        yarat("xodim")

    def kir(self, parol=PAROL, login="xodim", ip="10.0.0.1", url=None, **extra):
        return Client().post(url or reverse("kirish"), {"username": login, "password": parol},
                             REMOTE_ADDR=ip, **extra)

    def buz(self, soni=LOGIN_CHEGARA, **kw):
        for _ in range(soni):
            self.kir("xato", **kw)

    def test_chegaradan_keyin_togri_parol_ham_kutadi(self):
        self.buz()
        javob = self.kir()
        self.assertContains(javob, "15 daqiqadan keyin")
        self.assertNotIn("_auth_user_id", javob.wsgi_request.session)

    def test_muddat_otgach_ochiladi(self):
        with patch("config.akkaunt.time.time", return_value=1000.0):
            self.buz()
        with patch("config.akkaunt.time.time", return_value=1000.0 + OYNA + 1):
            self.assertEqual(self.kir().status_code, 302)

    def test_begona_manzil_xodimni_qulflamaydi(self):
        self.buz(LOGIN_CHEGARA * 2, ip="203.0.113.9")
        self.assertEqual(self.kir().status_code, 302)

    def test_togri_kirish_hisobni_tozalaydi(self):
        for _ in range(2):
            self.buz(LOGIN_CHEGARA - 1)
            self.assertEqual(self.kir().status_code, 302)

    def test_bitta_manzildan_kop_login(self):
        for i in range(20):
            self.kir("xato", login=f"yoq{i}")
        self.assertContains(self.kir(), "daqiqadan keyin")

    def test_x_forwarded_for_chetlab_otmaydi(self):
        for i in range(LOGIN_CHEGARA):
            self.kir("xato", headers={"X-Forwarded-For": f"198.51.100.{i}"})
        self.assertContains(self.kir(headers={"X-Forwarded-For": "198.51.100.99"}), "daqiqadan keyin")

    def test_admin_kirishi_ham_cheklangan(self):
        yarat("boshliq", is_staff=True)
        url = reverse("admin:login")
        self.buz(login="boshliq", url=url)
        javob = self.kir(login="boshliq", url=url)
        self.assertContains(javob, "daqiqadan keyin")
        self.assertNotIn("_auth_user_id", javob.wsgi_request.session)

    def test_sayt_va_ornatuvchi_bitta_hisob(self):
        self.buz()
        javob = self.kir(url=reverse("kassa_agent_ulash"))
        self.assertEqual(javob.status_code, 429)
        self.assertIn("Retry-After", javob.headers)


class KalitBekorTest(TestCase):
    def setUp(self):
        papka = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, papka, True)
        sozlama = override_settings(MALUMOT_DIR=papka)
        sozlama.enable()
        self.addCleanup(sozlama.disable)
        self.user = yarat("xodim")
        self.client.force_login(self.user)
        self.url = reverse("akkaunt_sozlamalar")

    def almashtir(self):
        return self.client.post(self.url, {"username": "xodim", "old_password": PAROL,
                                           "new_password1": YANGI, "new_password2": YANGI})

    def sorov(self, token):
        return Client().post(reverse("kassa_agent_almashish"), json.dumps({}), content_type="application/json",
                             HTTP_AUTHORIZATION="Bearer " + token)

    def test_eski_kalit_bekor_boladi(self):
        token = terminal_kaliti(self.user)
        self.assertEqual(self.sorov(token).status_code, 200)
        self.assertRedirects(self.almashtir(), self.url, fetch_redirect_response=False)
        self.assertEqual(self.sorov(token).status_code, 401)
        terminal = KassaTerminal.objects.get(kassir=self.user)
        self.assertEqual((terminal.kalit_hash, terminal.oxirgi_aloqa), ("", None))
        self.assertFalse(key_path(self.user.pk).exists())
        self.assertNotEqual(terminal_kaliti(self.user), token)

    def test_boshqa_hisob_kaliti_qoladi(self):
        boshqa = terminal_kaliti(yarat("boshqa"))
        terminal_kaliti(self.user)
        self.almashtir()
        self.assertEqual(self.sorov(boshqa).status_code, 200)

    def test_oldindan_va_keyin_tushuntiriladi(self):
        terminal_kaliti(self.user)
        self.assertContains(self.client.get(self.url), "Saqlasangiz")
        self.almashtir()
        javob = self.client.get(self.url)
        for matn in ("uzilgan", "Ornatuvchi.exe", "ORNATISH.bat"):
            self.assertContains(javob, matn)

    def test_yordamchisiz_hisobga_ogohlantirish_yoq(self):
        self.assertNotContains(self.client.get(self.url), "ORNATISH.bat")
        self.assertRedirects(self.almashtir(), reverse("qarz:boshlash"), fetch_redirect_response=False)

    def test_xato_forma_kalitga_tegmaydi(self):
        kalit = terminal_kaliti(self.user)
        self.client.post(self.url, {"username": "xodim", "old_password": "xato",
                                    "new_password1": YANGI, "new_password2": YANGI})
        self.assertEqual(KassaTerminal.objects.get(kassir=self.user).kalit_hash, digest(kalit))
