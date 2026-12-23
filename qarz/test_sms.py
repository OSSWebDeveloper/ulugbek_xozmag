"""Qarzdorlarga oylik SMS (qarz/sms.py): kimga, qachon va ikki marta bormasligi."""
import json
from datetime import datetime, timedelta
from decimal import Decimal
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import Client, SimpleTestCase, TestCase
from django.urls import reverse
from django.utils import timezone

from ombor.models import Valyuta

from . import sms
from .models import Hudud, Qarz, Qarzdor, SmsTelefon, SmsXabar, Tolov

GSM7 = set("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789 '.,()/-$!")


def vaqt(yil, oy, kun, soat=10, daq=0):
    return timezone.make_aware(datetime(yil, oy, kun, soat, daq))


class MatnTest(SimpleTestCase):
    def test_telefon_raqami(self):
        for kirish, chiqish in [
            ("+998 90 123-45-67", "+998901234567"), ("901234567", "+998901234567"),
            ("998901234567", "+998901234567"), ("(90) 123 45 67", "+998901234567"),
            ("12345, 93 555 44 33", "+998935554433"), ("901234567/935554433", "+998901234567"),
            ("", ""), (None, ""), ("1234567", ""), ("+7 912 345 67 89", ""),
        ]:
            self.assertEqual(sms.telefon_raqami(kirish), chiqish, kirish)

    def test_harflar(self):
        self.assertEqual(sms.sms_harf("Ўктам Ғаниев"), "O'ktam G'aniev")
        self.assertEqual(sms.sms_harf("Шавкат  Чориев"), "Shavkat Choriev")
        self.assertEqual(sms.sms_harf("O‘tkir Gʻayrat"), "O'tkir G'ayrat")

    def test_matn_bitta_smsga_sigadi(self):
        q = Qarzdor(ism="Щ" * 60, familiya="Ғ" * 60)
        matn = sms.xabar_matni(q, Decimal("999999999999.50"), Decimal("9999999.25"))
        self.assertLessEqual(len(matn), 160)
        self.assertLessEqual(set(matn), GSM7)

    def test_matn(self):
        q = Qarzdor(ism="Vali", familiya="Aliyev")
        self.assertEqual(
            sms.xabar_matni(q, Decimal("550000"), Decimal("20.50")),
            "Hurmatli Aliyev Vali, Ulug'bek Xozmagdan qarzingiz 550 000 so'm va 20.50 $. "
            "Iltimos, qarzingizni to'lang.")
        self.assertNotIn("$", sms.xabar_matni(q, Decimal("550000"), Decimal("0")))

    def test_oyna_va_keyingi_sana(self):
        for v, ochiq, keyingi in [
            (vaqt(2027, 1, 2, 12), False, "2027-01-03"), (vaqt(2027, 1, 3, 9, 59), False, "2027-01-03"),
            (vaqt(2027, 1, 3, 10), True, "2027-01-03"), (vaqt(2027, 1, 5, 19, 59), True, "2027-01-03"),
            (vaqt(2027, 1, 5, 20), False, "2027-02-03"), (vaqt(2026, 12, 23), False, "2027-01-03"),
            (vaqt(2027, 1, 31), False, "2027-02-03"),
        ]:
            self.assertEqual((sms.oyna_ochiq(v), sms.keyingi_sana(v).isoformat()), (ochiq, keyingi), v)


class SmsTest(TestCase):
    PAROL = "Telefon-parol-2026"

    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)
        self.user = get_user_model().objects.create_user(username="egasi", password=self.PAROL)
        self.hudud = Hudud.objects.create(nom="Hudud 1")
        self.soat = vaqt(2027, 1, 3)
        p = patch("django.utils.timezone.now", side_effect=lambda: self.soat)
        p.start()
        self.addCleanup(p.stop)
        self.kalit = self.ulan()

    def ulan(self):
        j = Client().post(reverse("qarz:sms_ulash"), json.dumps(
            {"username": "egasi", "password": self.PAROL, "telefon": "Sinov"}), content_type="application/json")
        self.assertEqual(j.status_code, 200, j.content)
        return j.json()["kalit"]

    def post(self, nom, tana=None, kalit=None):
        return Client().post(reverse("qarz:sms_" + nom), json.dumps(tana or {}),
                             content_type="application/json",
                             HTTP_AUTHORIZATION="Bearer " + (kalit or self.kalit))

    def navbat(self):
        j = self.post("navbat")
        self.assertEqual(j.status_code, 200)
        return j.json()

    def natija(self, x, holat="jonatildi", xato=""):
        j = self.post("natija", {"natijalar": [
            {"id": x["id"], "urinish": x["urinish"], "holat": holat, "xato": xato}]})
        self.assertEqual(j.status_code, 200)

    def qarzdor(self, ism="Vali", telefon="901234567", som=100000, dollar=0):
        q = Qarzdor.objects.create(ism=ism, familiya="Aliyev", telefon=telefon, hudud=self.hudud)
        Qarz.objects.create(qarzdor=q, jami=som, jami_dollar=dollar, yakunlangan=True)
        return q

    def test_kalitsiz_kirib_bolmaydi(self):
        for nom in ("navbat", "natija"):
            self.assertEqual(self.post(nom, kalit="a" * 64).status_code, 401)
            self.assertEqual(self.post(nom, kalit="ў").status_code, 401)
        self.assertEqual(Client().get(reverse("qarz:sms_holat")).status_code, 401)
        self.user.is_active = False
        self.user.save()
        self.assertEqual(self.post("navbat").status_code, 401)

    def test_notogri_parol(self):
        with patch("config.kassa_agent.ULASH_KUTISH", 0):
            j = Client().post(reverse("qarz:sms_ulash"), {"username": "egasi", "password": "xato"})
        self.assertEqual(j.status_code, 401)
        self.assertEqual(SmsTelefon.objects.count(), 1)

    def test_faqat_uchinchi_sanadan(self):
        self.qarzdor()
        self.soat = vaqt(2027, 1, 2)
        self.assertEqual(self.navbat(), {"ochiq": False, "xabarlar": [], "qolgan": 0})
        self.assertFalse(SmsXabar.objects.exists())
        self.soat = vaqt(2027, 1, 3)
        x, = self.navbat()["xabarlar"]
        self.assertEqual(x["telefon"], "+998901234567")
        self.assertIn("100 000 so'm", x["matn"])

    def test_faqat_qarzi_borlarga(self):
        self.qarzdor("Bor")
        toladi = self.qarzdor("Toladi")
        Tolov.objects.create(qarzdor=toladi, summa=100000)
        qaytardi = self.qarzdor("Qaytardi")
        qaytardi.qarzlar.update(qaytarilgan_summa=100000)
        self.qarzdor("Raqamsiz", telefon="")
        dollarli = self.qarzdor("Dollarli", som=50000, dollar=30)
        Tolov.objects.create(qarzdor=dollarli, summa=80000)  # so'mda ortiqcha to'lagan
        Tolov.objects.create(qarzdor=dollarli, summa=10, valyuta=Valyuta.DOLLAR)
        matnlar = [x["matn"] for x in self.navbat()["xabarlar"]]
        self.assertEqual(len(matnlar), 2)
        self.assertIn("Aliyev Bor", matnlar[0])
        self.assertIn("qarzingiz 20 $.", matnlar[1])
        self.assertEqual(SmsXabar.objects.get(holat="raqamsiz").qarzdor.ism, "Raqamsiz")

    def test_hisob_kartadagi_balans_bilan_bir_xil(self):
        a, b = self.qarzdor("A", som=70000, dollar=5), self.qarzdor("B", som=0, dollar=7)
        Tolov.objects.create(qarzdor=a, summa=20000)
        for q in (a, b):
            self.assertEqual(sms.qarzi_borlar()[q.pk], (q.balans, q.balans_dollar))

    def test_oyiga_bir_marta(self):
        self.qarzdor()
        x, = self.navbat()["xabarlar"]
        self.natija(x)
        for v in (vaqt(2027, 1, 3, 15), vaqt(2027, 1, 5, 12)):
            self.soat = v
            self.assertEqual(self.navbat(), {"ochiq": True, "xabarlar": [], "qolgan": 0})
        self.soat = vaqt(2027, 2, 3)
        self.assertEqual(len(self.navbat()["xabarlar"]), 1)

    def test_boliblab_beriladi(self):
        for i in range(sms.LIMIT + 3):
            self.qarzdor(f"N{i}")
        a = self.navbat()
        b = self.navbat()
        self.assertEqual([len(a["xabarlar"]), a["qolgan"], len(b["xabarlar"])], [sms.LIMIT, 3, 3])
        self.assertFalse({x["id"] for x in a["xabarlar"]} & {x["id"] for x in b["xabarlar"]})

    def test_natija_yetmasa_osha_urinish_qayta_beriladi(self):
        self.qarzdor()
        x, = self.navbat()["xabarlar"]
        self.assertEqual(self.navbat()["qolgan"], 1)
        self.soat += timedelta(minutes=31)
        self.assertEqual(self.navbat()["xabarlar"], [x])

    def test_xatodan_keyin_qayta_urinadi_va_toxtaydi(self):
        self.qarzdor()
        for i in range(1, sms.URINISH_CHEGARA + 1):
            x, = self.navbat()["xabarlar"]
            self.assertEqual(x["urinish"], i)
            self.natija(x, "xato", "Tarmoq yo'q")
            self.assertEqual(self.navbat()["xabarlar"], [])
            self.soat += timedelta(hours=2)
            if self.soat.astimezone(timezone.get_default_timezone()).hour >= 18:
                self.soat += timedelta(hours=16)
        x = SmsXabar.objects.get()
        self.assertEqual((x.holat, x.xato), ("xato", "Tarmoq yo'q"))
        self.assertEqual(self.navbat()["xabarlar"], [])

    def test_nomalum_natija_qayta_jonatilmaydi(self):
        self.qarzdor()
        x, = self.navbat()["xabarlar"]
        self.natija(x, "nomalum")
        self.soat = vaqt(2027, 1, 4)
        self.assertEqual(self.navbat()["xabarlar"], [])

    def test_eskirgan_natija_hisobga_olinmaydi(self):
        self.qarzdor()
        x, = self.navbat()["xabarlar"]
        self.natija(x, "xato")
        self.soat += timedelta(hours=2)
        y, = self.navbat()["xabarlar"]
        self.natija(x)
        self.assertEqual(SmsXabar.objects.get().holat, "berildi")
        self.natija(y)
        self.natija(y, "xato")
        self.assertEqual(SmsXabar.objects.get().holat, "jonatildi")

    def test_keyin_tolagan_va_raqami_kiritilgan(self):
        for i in range(sms.LIMIT):
            self.qarzdor(f"N{i}")
        toladi, raqamsiz = self.qarzdor("Toladi"), self.qarzdor("Raqamsiz", telefon="")
        self.navbat()
        Tolov.objects.create(qarzdor=toladi, summa=100000)
        self.assertEqual(self.navbat()["xabarlar"], [])
        self.assertEqual(toladi.smslar.get().holat, "tolangan")
        raqamsiz.telefon = "935554433"
        raqamsiz.save()
        yangi = self.qarzdor("Yangi")  # ro'yxat tuzilgandan keyin qarz olgan
        x, = self.navbat()["xabarlar"]
        self.assertEqual(x["telefon"], "+998935554433")
        self.assertFalse(yangi.smslar.exists())

    def test_yangi_telefon_eskisini_uzadi(self):
        self.qarzdor()
        x, = self.navbat()["xabarlar"]
        eski, self.kalit = self.kalit, self.ulan()
        self.assertEqual(self.post("navbat", kalit=eski).status_code, 401)
        self.soat = vaqt(2027, 1, 4)
        self.assertEqual(self.navbat()["xabarlar"], [])
        self.assertEqual(SmsXabar.objects.get(pk=x["id"]).holat, "xato")

    def test_holat(self):
        self.qarzdor("Bor")
        self.qarzdor("Raqamsiz", telefon="")
        self.soat = vaqt(2026, 12, 23)
        j = Client().get(reverse("qarz:sms_holat"), HTTP_AUTHORIZATION="Bearer " + self.kalit)
        d = j.json()
        self.assertEqual((d["ochiq"], d["keyingi"], d["oladi"], d["raqamsiz"]),
                         (False, "2027-01-03", 1, ["Aliyev Raqamsiz"]))
        self.assertIn("Aliyev Bor", d["namuna"])
        self.assertFalse(SmsXabar.objects.exists())

    def test_buzuq_natija(self):
        for tana in ([], {"natijalar": 5}, {"natijalar": [{"id": "x"}]}):
            j = Client().post(reverse("qarz:sms_natija"), json.dumps(tana), content_type="application/json",
                              HTTP_AUTHORIZATION="Bearer " + self.kalit)
            self.assertEqual(j.status_code, 400, tana)
