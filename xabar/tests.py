"""Bildirishnomalar: kim yubora oladi, kimga ko'rinadi, o'qilganlik va fon so'rovi."""
import re
import uuid
from datetime import timedelta
from pathlib import Path

from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.contrib.sessions.models import Session
from django.test import SimpleTestCase, TestCase
from django.urls import reverse
from django.utils import timezone

from qarz.management.commands.standart_akkauntlar import KASSA_GURUH

from .models import Oqilgan, Xabar
from .xizmat import MOBIL_GURUH, SERVER_GURUH, holat, xabar_yubora_oladi

HAMMA_MANZIL = ("royxat", "soni", "oqildi", "yuborish", "ochirish")


class Asos(TestCase):
    def setUp(self):
        self.egasi = self.hisob("server", SERVER_GURUH)
        self.xodim = self.hisob("xodim")
        self.telefon = self.hisob("mobil", MOBIL_GURUH)
        self.kassa = self.hisob("kassa", KASSA_GURUH)

    def hisob(self, login, guruh=None):
        user = get_user_model().objects.create_user(login, password=login + "-Sinov-77")
        if guruh:
            user.groups.add(Group.objects.get_or_create(name=guruh)[0])
        return user

    def xabar(self, sarlavha="Salom", **q):
        return Xabar.objects.create(sarlavha=sarlavha, **{"matn": "Matn", "yuboruvchi": self.egasi, **q})

    def soni(self, user=None):
        if user:
            self.client.force_login(user)
        return self.client.get(reverse("xabar:soni")).json()

    def yubor(self, **q):
        return self.client.post(reverse("xabar:yuborish"), {
            "sarlavha": "Diqqat", "matn": "Ertaga dam olamiz", "daraja": "oddiy",
            "kalit": str(uuid.uuid4()), **q})


class RuxsatTest(Asos):
    def test_kim_yubora_oladi(self):
        boshliq = get_user_model().objects.create_superuser("boshliq", password="b")
        self.assertTrue(xabar_yubora_oladi(self.egasi))
        self.assertTrue(xabar_yubora_oladi(boshliq))
        self.assertFalse(xabar_yubora_oladi(self.xodim))
        self.assertFalse(xabar_yubora_oladi(self.telefon))
        self.assertFalse(xabar_yubora_oladi(self.kassa))
        # Mobil guruhdagi hisob boshqa huquqi bo'lsa ham faqat kuzatadi
        boshliq.groups.add(Group.objects.get(name=MOBIL_GURUH))
        self.assertFalse(xabar_yubora_oladi(boshliq))

    def test_boshqalar_yubora_va_ochira_olmaydi(self):
        x = self.xabar()
        for user in (self.xodim, self.telefon, self.kassa):
            self.client.force_login(user)
            # Mobil hisobni config/mobil_middleware.py oldinroq o'z sahifasiga qaytaradi (302)
            self.assertIn(self.client.get(reverse("xabar:yuborish")).status_code, (302, 403))
            self.assertEqual(self.yubor().status_code, 403)
            self.assertEqual(self.client.post(reverse("xabar:ochirish", args=[x.pk])).status_code, 403)
            self.assertNotContains(self.client.get(reverse("xabar:royxat")), reverse("xabar:yuborish"))
        self.assertEqual(Xabar.objects.filter(faol=True).count(), 1)

    def test_kirmagan_odamga_hammasi_yopiq(self):
        x = self.xabar()
        for nom in HAMMA_MANZIL:
            manzil = reverse("xabar:" + nom, args=[x.pk] if nom == "ochirish" else [])
            for usul in (self.client.get, self.client.post):
                j = usul(manzil)
                self.assertEqual(j.status_code, 302, nom)
                self.assertTrue(j.url.startswith(reverse("kirish")), nom)

    def test_usullar(self):
        x = self.xabar()
        self.client.force_login(self.egasi)
        self.assertEqual(self.client.get(reverse("xabar:oqildi")).status_code, 405)
        self.assertEqual(self.client.get(reverse("xabar:ochirish", args=[x.pk])).status_code, 405)
        self.assertEqual(self.client.post(reverse("xabar:soni")).status_code, 405)
        self.assertEqual(self.client.post(reverse("xabar:royxat")).status_code, 405)


class YuborishTest(Asos):
    def setUp(self):
        super().setUp()
        self.client.force_login(self.egasi)

    def test_yuboriladi_va_yetib_boradi(self):
        self.assertRedirects(self.yubor(daraja="muhim"), reverse("xabar:yuborish"))
        x = Xabar.objects.get()
        self.assertEqual((x.yuboruvchi, x.daraja, x.kimga), (self.egasi, "muhim", "hamma"))
        h = self.soni(self.xodim)
        self.assertEqual((h["soni"], h["yangi"][0]["sarlavha"], h["yangi"][0]["muhim"]), (1, "Diqqat", True))

    def test_ikki_marta_bosilsa_bitta_xabar(self):
        kalit = str(uuid.uuid4())
        self.yubor(kalit=kalit, matn="bir\r\nikki")
        self.assertRedirects(self.yubor(kalit=kalit, matn="bir\r\nikki"), reverse("xabar:yuborish"))
        self.assertEqual(Xabar.objects.get().matn, "bir\nikki")

    def test_orqaga_qaytib_boshqa_matn_yozilsa_yoqolmaydi(self):
        kalit = str(uuid.uuid4())
        self.yubor(kalit=kalit)
        j = self.yubor(kalit=kalit, matn="Butunlay boshqa")
        self.assertContains(j, "Butunlay boshqa")
        yangi = j.context["form"]["kalit"].value()
        self.assertNotEqual(yangi, kalit)
        self.yubor(kalit=yangi, matn="Butunlay boshqa")
        self.assertEqual(Xabar.objects.count(), 2)

    def test_notogri_forma(self):
        for q in ({"sarlavha": " "}, {"matn": ""}, {"sarlavha": "a" * 121}, {"matn": "a" * 2001},
                  {"daraja": "x"}, {"kalit": ""}, {"kalit": "buzuq"}):
            self.assertEqual(self.yubor(**q).status_code, 200, q)
        self.assertEqual(Xabar.objects.count(), 0)
        # 2000 belgi qator uzilishlari bilan ham sig'adi (brauzer \r\n yuboradi)
        self.assertEqual(self.yubor(matn="a\r\n" * 999 + "ab").status_code, 302)

    def test_nechta_kishi_oqigani_va_ochirish(self):
        x = self.xabar(daraja="muhim")
        self.assertContains(self.client.get(reverse("xabar:yuborish")), "Hali hech kim o'qimadi", html=False)
        for user in (self.xodim, self.telefon):
            self.client.force_login(user)
            self.client.post(reverse("xabar:oqildi"), {"id": x.pk})
        self.client.force_login(self.egasi)
        j = self.client.get(reverse("xabar:yuborish"))
        self.assertContains(j, "1 kishi o'qidi: xodim", html=False)
        for iz in ("mobil", "telefon"):
            self.assertNotIn(iz, j.content.decode().lower())
        self.assertRedirects(self.client.post(reverse("xabar:ochirish", args=[x.pk])), reverse("xabar:yuborish"))
        x.refresh_from_db()
        self.assertFalse(x.faol)
        yangi = self.hisob("yana")
        Xabar.objects.update(vaqt=timezone.now())
        self.assertEqual(self.soni(yangi)["soni"], 0)
        self.assertNotContains(self.client.get(reverse("xabar:royxat")), "Salom")
        self.client.force_login(self.egasi)
        self.assertEqual(self.client.post(reverse("xabar:ochirish", args=[x.pk])).status_code, 404)

    def test_yozgan_brauzerga_qaytmaydi_osha_logindagi_boshqasiga_boradi(self):
        """Bir login bilan bir nechta kompyuter ishlashi mumkin."""
        self.yubor()
        self.assertEqual(self.soni()["soni"], 0)
        self.assertNotContains(self.client.get(reverse("xabar:royxat")), "data-bx-oqish")
        boshqasi = self.client_class()
        boshqasi.force_login(self.egasi)
        self.assertEqual(boshqasi.get(reverse("xabar:soni")).json()["soni"], 1)


class KorinishTest(Asos):
    def test_kimga(self):
        for kimga in ("hamma", "mobil", "dokon"):
            self.xabar(kimga, kimga=kimga)
        self.assertEqual({x["sarlavha"] for x in self.soni(self.telefon)["yangi"]}, {"hamma", "mobil"})
        self.assertEqual({x["sarlavha"] for x in self.soni(self.xodim)["yangi"]}, {"hamma", "dokon"})
        royxat = self.client.get(reverse("xabar:royxat"))
        self.assertEqual({x.sarlavha for x in royxat.context["sahifa"]}, {"hamma", "dokon"})

    def test_hisobdan_oldingi_xabar_yangi_emas(self):
        self.xabar("eski", vaqt=self.xodim.date_joined - timedelta(days=1))
        self.xabar("yangi")
        h = self.soni(self.xodim)
        self.assertEqual((h["soni"], h["yangi"][0]["sarlavha"]), (1, "yangi"))
        j = self.client.get(reverse("xabar:royxat"))
        self.assertEqual({x.sarlavha: x.yangi for x in j.context["sahifa"]}, {"eski": False, "yangi": True})

    def test_oqildi(self):
        x, begona = self.xabar(), self.xabar(kimga="mobil")
        self.client.force_login(self.xodim)
        for _ in range(2):
            j = self.client.post(reverse("xabar:oqildi"), {"id": [x.pk, begona.pk, "abc", "9" * 30, "²"]})
            self.assertEqual(j.json()["soni"], 0)
        self.assertEqual([(o.xabar, o.user) for o in Oqilgan.objects.all()], [(x, self.xodim)])
        self.assertEqual(self.soni(self.telefon)["soni"], 2)

    def test_muhim_oldin_va_soni_toliq(self):
        muhim = self.xabar("muhim", daraja="muhim")
        for i in range(7):
            self.xabar(f"oddiy {i}")
        h = self.soni(self.xodim)
        self.assertEqual((h["soni"], len(h["yangi"]), h["yangi"][0]["id"]), (8, 5, muhim.pk))
        self.assertEqual(h["yangi"][1]["sarlavha"], "oddiy 6")

    def test_uzun_matn_oynachada_qisqaradi(self):
        self.xabar(matn="a" * 2000)
        matn = self.soni(self.xodim)["yangi"][0]["matn"]
        self.assertEqual(matn, "a" * 300 + "…")
        self.assertContains(self.client.get(reverse("xabar:royxat")), "a" * 2000)

    def test_html_ishlamaydi(self):
        yomon = "</script><img src=x onerror=alert(1)>\nikkinchi qator"
        self.xabar(yomon[:100], matn=yomon)
        for user in (self.xodim, self.telefon):
            self.client.force_login(user)
            j = self.client.get(reverse("xabar:royxat"))
            self.assertNotContains(j, "<img src=x")
            self.assertContains(j, "&lt;img src=x onerror=alert(1)&gt;\nikkinchi qator")
        self.client.force_login(self.egasi)
        self.assertNotContains(self.client.get(reverse("xabar:yuborish")), "<img src=x")

    def test_qongiroq_har_sahifada(self):
        self.xabar()
        for user in (self.xodim, self.telefon):
            self.client.force_login(user)
            j = self.client.get(reverse("xabar:royxat"))
            self.assertContains(j, 'id="bx-qongiroq"', count=1)
            self.assertContains(j, '<span class="bx-soni">1</span>')
        self.client.force_login(self.xodim)
        self.assertContains(self.client.get(reverse("ombor:royxat")), 'id="bx-qongiroq"', count=1)
        self.client.logout()
        self.assertNotContains(self.client.get(reverse("kirish")), "bx-qongiroq")

    def test_sahifalash(self):
        for i in range(21):
            self.xabar(f"x{i}")
        self.client.force_login(self.xodim)
        self.assertEqual(len(self.client.get(reverse("xabar:royxat")).context["sahifa"]), 20)
        self.assertEqual(len(self.client.get(reverse("xabar:royxat") + "?page=2").context["sahifa"]), 1)


class FonSorovTest(Asos):
    def test_arzon(self):
        for i in range(8):
            self.xabar(f"x{i}")
        self.client.force_login(self.xodim)
        request = self.client.get(reverse("xabar:soni")).wsgi_request
        with self.assertNumQueries(2):      # guruh va xabarlar
            holat(request)

    def test_seansni_uzaytirmaydi(self):
        self.client.force_login(self.xodim)
        self.client.get(reverse("xabar:royxat"))
        tugash = timezone.now() + timedelta(minutes=5)
        Session.objects.update(expire_date=tugash)
        j = self.client.get(reverse("xabar:soni"))
        self.assertEqual(j.status_code, 200)
        self.assertNotIn(settings.SESSION_COOKIE_NAME, j.cookies)
        self.assertEqual(Session.objects.get().expire_date, tugash)
        self.assertIn("no-store", j["Cache-Control"])
        # Oddiy sahifa avvalgidek uzaytiradi
        self.assertIn(settings.SESSION_COOKIE_NAME, self.client.get(reverse("xabar:royxat")).cookies)
        self.assertGreater(Session.objects.get().expire_date, tugash)

    def test_seans_tugasa_kirishga_buriladi(self):
        self.client.force_login(self.xodim)
        Session.objects.update(expire_date=timezone.now() - timedelta(minutes=1))
        self.assertEqual(self.client.get(reverse("xabar:soni")).status_code, 302)


class SkriptTest(SimpleTestCase):
    def test_matn_html_sifatida_yozilmaydi(self):
        js = (Path(settings.BASE_DIR) / "static/js/xabar.js").read_text(encoding="utf-8")
        self.assertIsNone(re.search(r"innerHTML|outerHTML|insertAdjacentHTML|document\.write|\balert\(|\.focus\(", js))
