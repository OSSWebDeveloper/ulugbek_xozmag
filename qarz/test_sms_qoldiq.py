"""Kam qolgan tovarlar haqida egasiga SMS (qarz/sms_qoldiq.py)."""
import json
from datetime import timedelta
from decimal import Decimal as D

from django.test import Client
from django.urls import reverse

from config import brend
from ombor.models import HarakatTuri, Mahsulot, OmborHarakati

from . import sms_qoldiq as sq
from .models import QoldiqSms, SmsTelefon, SmsXabar
from . import test_sms
from .test_sms import GSM7, vaqt

RAQAM = "+998901112233"


class QoldiqSmsTest(test_sms.SmsAsos):
    def setUp(self):
        super().setUp()
        self.soat = vaqt(2026, 12, 25, 12)
        self.egasi_fayl = self.fayl.with_name(".sms_egasi")
        self.egasi_fayl.write_text(RAQAM)

    def tovar(self, nom="Best 100", qoldiq=10, chegara=5, **kw):
        m = Mahsulot.objects.create(nom=nom, qoldiq=qoldiq, chegara=chegara, **kw)
        OmborHarakati.objects.create(mahsulot=m, tur=HarakatTuri.KIRIM, miqdor=qoldiq or 1)
        return m

    def qoy(self, m, son):
        Mahsulot.objects.filter(pk=m.pk).update(qoldiq=son)

    def sora(self):
        self.soat += timedelta(minutes=31)
        j = self.post("qoldiq_navbat")
        self.assertEqual(j.status_code, 200)
        return j.json()["xabarlar"]

    def ayt(self, x, holat="jonatildi", xato=""):
        j = self.post("qoldiq_natija", {"natijalar": [
            {"id": x["id"], "urinish": x["urinish"], "holat": holat, "xato": xato}]})
        self.assertEqual(j.status_code, 200)

    def test_chiziqqa_yetganda_bir_marta(self):
        m = self.tovar()
        self.assertEqual(self.sora(), [])
        self.qoy(m, 6)
        self.assertEqual(self.sora(), [])
        self.qoy(m, 5)
        x, = self.sora()
        self.assertEqual((x["telefon"], x["matn"]), (RAQAM, f"{brend.QISQA}, kam qolgan tovarlar: Best 100 - 5 dona."))
        self.ayt(x)
        self.qoy(m, 2)                      # pastga tushishda davom etdi — yangi SMS yo'q
        self.assertEqual(self.sora(), [])
        self.qoy(m, 0)
        self.assertEqual(self.sora(), [])

    def test_tanlangan_sim_yoq_bolsa_kutadi(self):
        def sora(*simlar):
            self.soat += timedelta(minutes=31)
            return Client().post(reverse("qarz:sms_qoldiq_navbat"),
                                 json.dumps({"simlar": [{"id": i, "orin": 1, "nom": ""} for i in simlar]}),
                                 content_type="application/json", HTTP_AUTHORIZATION="Bearer " + self.kalit,
                                 HTTP_USER_AGENT=f"{brend.SMS_ILOVA}/1.4.0 (TECNO X)").json()
        self.assertEqual(sora(3, 7)["xabarlar"], [])
        SmsTelefon.objects.update(sim=7, sim_nomi="SIM 1")
        self.tovar(qoldiq=1)
        self.assertEqual(sora(3)["xabarlar"], [])
        self.assertFalse(QoldiqSms.objects.exists())        # tovar «xabar qilingan» bo'lib qolmaydi
        j = sora(3, 7)
        self.assertEqual((j["sim"], len(j["xabarlar"])), (7, 1))

    def test_toldirilib_yana_tushsa_yana_boradi(self):
        m = self.tovar(qoldiq=4)
        self.ayt(self.sora()[0])
        self.qoy(m, 5)                      # chiziqning o'zi — hali ko'tarilmagan
        self.assertEqual(self.sora(), [])
        self.qoy(m, 20)
        self.assertEqual(self.sora(), [])
        m.refresh_from_db()
        self.assertIsNone(m.chegara_xabari)
        self.qoy(m, 0)                      # birdan tugadi
        self.assertIn("Best 100 - tugadi", self.sora()[0]["matn"])

    def test_birga_tushganlar_bitta_smsda_va_uzun_royxat(self):
        for i in range(300):
            self.tovar(f"Заглушка канал №{i:03} жуда узун номли товар, эни 100 мм", qoldiq=D("2.5"), birlik="kg")
        self.tovar("Tugagan", qoldiq=0)
        x, = self.sora()
        self.assertLessEqual(len(x["matn"]), sq.UZUNLIK)
        self.assertLessEqual(set(x["matn"]), GSM7 | set(":;"))
        self.assertTrue(x["matn"].startswith(f"{brend.QISQA}, kam qolgan tovarlar: Tugagan - tugadi; "))
        nechta = x["matn"].count(" - ")
        self.assertTrue(x["matn"].endswith(f" va yana {301 - nechta} ta."), x["matn"])
        self.assertEqual(QoldiqSms.objects.get().soni, 301)
        self.ayt(x)
        self.assertEqual(self.sora(), [])

    def test_yarim_soatda_bittadan_kop_emas(self):
        self.tovar("A", qoldiq=1)
        self.ayt(self.sora()[0])
        self.tovar("B", qoldiq=1)
        self.soat += timedelta(minutes=15)
        self.assertEqual(self.post("qoldiq_navbat").json()["xabarlar"], [])
        self.tovar("C", qoldiq=1)
        matn = self.sora()[0]["matn"]
        self.assertTrue("B - 1" in matn and "C - 1" in matn and "A - 1" not in matn, matn)

    def test_xabar_kerak_bolmagan_tovarlar(self):
        Mahsulot.objects.create(nom="Endi ochilgan", qoldiq=0, chegara=5)
        self.tovar("Chiziqsiz", qoldiq=0, chegara=None)
        self.tovar("Yashirilgan", qoldiq=0, faol=False)
        self.assertEqual(self.sora(), [])

    def test_raqam_yoq_yoki_kechasi(self):
        self.tovar(qoldiq=1)
        for ichi in (None, "", "123"):
            self.egasi_fayl.unlink(missing_ok=True)
            if ichi is not None:
                self.egasi_fayl.write_text(ichi)
            self.assertEqual(self.post("qoldiq_navbat").json(), {"ochiq": False, "xabarlar": [], "qolgan": 0})
        self.egasi_fayl.write_text(RAQAM)
        self.soat = vaqt(2026, 12, 25, 22)
        self.assertFalse(self.post("qoldiq_navbat").json()["ochiq"])
        self.assertFalse(QoldiqSms.objects.exists())
        self.soat = vaqt(2026, 12, 26, 7)
        self.assertEqual(len(self.post("qoldiq_navbat").json()["xabarlar"]), 1)

    def test_natija_yetmasa_osha_xabar_qayta_beriladi(self):
        self.tovar(qoldiq=1)
        x, = self.sora()
        self.assertEqual(self.post("qoldiq_navbat").json()["xabarlar"], [])
        self.assertEqual(self.sora(), [x])
        self.assertEqual(QoldiqSms.objects.count(), 1)

    def test_aniq_xatodan_keyin_yangidan_nomalumda_yoq(self):
        m = self.tovar(qoldiq=3)
        x, = self.sora()
        self.ayt(x, "xato", "SIM da pul yo'q")
        self.assertEqual(self.sora(), [])           # 2 soat kutadi
        self.qoy(m, 2)
        self.soat += timedelta(hours=2)
        y, = self.sora()
        self.assertNotEqual(x["id"], y["id"])
        self.assertIn("2 dona", y["matn"])
        self.ayt(y, "nomalum")
        self.soat += timedelta(hours=3)
        self.assertEqual(self.sora(), [])
        self.assertEqual([s.holat for s in QoldiqSms.objects.all()], ["xato", "xato"])

    def test_boshqa_telefon_tanlansa_takror_ketmaydi(self):
        self.tovar(qoldiq=1)
        self.sora()
        self.tanla("b" * 64)
        self.assertEqual(self.post("qoldiq_navbat", kalit="a" * 64).status_code, 403)
        self.assertEqual(self.sora(), [])
        self.assertIn("almashtirilgan", QoldiqSms.objects.get().xato)

    def test_qarzdorlar_smsiga_aralashmaydi(self):
        self.qarzdor()
        self.tovar(qoldiq=1)
        self.assertEqual(self.navbat(), {"ochiq": False, "xabarlar": [], "qolgan": 0})
        self.assertEqual(len(self.sora()), 1)
        self.assertFalse(SmsXabar.objects.exists())
        self.soat = vaqt(2027, 1, 3)
        q, = self.navbat()["xabarlar"]
        self.assertIn("qarzingiz", q["matn"])
        self.ayt(q)                                 # raqami bir xil bo'lsa ham qoldiq SMSi hisoblanadi
        self.assertEqual(SmsXabar.objects.get().holat, "berildi")

    def test_buzuq_natija_va_kalitsiz(self):
        self.assertEqual(self.post("qoldiq_natija", {"natijalar": 5}).status_code, 400)
        for nom in ("sms_qoldiq_navbat", "sms_qoldiq_natija"):
            self.assertEqual(Client().post(reverse("qarz:" + nom)).status_code, 403)

    def test_sahifada_raqam_va_holat(self):
        self.egasi_fayl.unlink()
        self.assertEqual(self.client.post(reverse("qarz:sms_egasi"), {"telefon": RAQAM}).status_code, 302)
        self.assertFalse(self.egasi_fayl.exists())  # login kerak
        self.kir()
        self.assertContains(self.client.get(reverse("qarz:sms")), "o'chiq")
        saqla = lambda t: self.client.post(reverse("qarz:sms_egasi"), {"telefon": t}, follow=True)
        self.assertContains(saqla("90 111-22-33"), RAQAM)
        self.assertContains(saqla("12345"), "Raqam noto&#x27;g&#x27;ri")
        self.assertEqual(sq.egasi_raqami(), RAQAM)
        self.tovar(qoldiq=1)
        self.ulan("a", f"{brend.SMS_ILOVA}/1.2.0 (TECNO LH6n)")
        self.assertContains(self.client.get(reverse("qarz:sms")), "ilova eski (1.2.0)")
        self.ulan("a", f"{brend.SMS_ILOVA}/1.3.0 (TECNO LH6n)")
        self.ayt(self.sora()[0])
        j = self.client.get(reverse("qarz:sms"))
        self.assertNotContains(j, "ilova eski")
        self.assertContains(j, "Best 100 - 1 dona")
        self.assertContains(saqla(""), "o&#x27;chirildi")
        self.assertEqual(sq.egasi_raqami(), "")
