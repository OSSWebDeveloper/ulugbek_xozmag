"""Egasiga kunlik hisobot SMSi (qarz/sms_hisobot.py)."""
from datetime import timedelta
from decimal import Decimal as D
from unittest.mock import patch

from django.urls import reverse
from django.utils import timezone

from config import brend
from ombor.models import HarakatTuri, Mahsulot, OmborHarakati
from sotuv.models import Sotuv

from . import sms_hisobot as sh, test_sms
from .models import QoldiqSms
from .test_sms import GSM7, vaqt

RAQAM = "+998901112233"


class HisobotTest(test_sms.SmsAsos):
    def setUp(self):
        super().setUp()
        self.soat = vaqt(2026, 12, 25, 20)
        self.fayl.with_name(".sms_egasi").write_text(RAQAM)
        p = patch.object(sh, "kursni_ol", return_value=D("12000"))
        self.kurs = p.start()
        self.addCleanup(p.stop)

    def tovar(self, nom, qoldiq, narx=0, kelish=None, kv="", chegara=None, **kw):
        m = Mahsulot.objects.create(nom=nom, qoldiq=qoldiq, narx=narx, kelish_narxi=kelish,
                                    kelish_valyutasi=kv, chegara=chegara, **kw)
        OmborHarakati.objects.create(mahsulot=m, tur=HarakatTuri.KIRIM, miqdor=qoldiq or 1)
        return m

    def savdo(self, kun, som, dollar=0):
        s = Sotuv.objects.create(jami=som, jami_dollar=dollar, yakunlangan=True)
        Sotuv.objects.filter(pk=s.pk).update(sana=vaqt(2026, 12, kun, 12))

    def sora(self):
        return self.post("qoldiq_navbat").json()["xabarlar"]

    def ayt(self, x, holat="jonatildi"):
        self.post("qoldiq_natija", {"natijalar": [{"id": x["id"], "urinish": 1, "holat": holat, "xato": ""}]})

    def matn(self):
        return sh.hisobot_matni(timezone.localdate(self.soat), D("12000"))

    def test_savdo_davrlari_va_valyuta_aralashmaydi(self):
        for kun, som, dollar in [(25, 1000, 5), (19, 200, 0), (18, 30, 0), (1, 4, 0)]:
            self.savdo(kun, som, dollar)
        m = self.matn()
        self.assertIn("Bugungi savdo: 1 000 so'm va 5 $ (1 chek)\n", m)
        self.assertIn("7 kunlik: 1 200 so'm va 5 $\n", m)
        self.assertIn("Shu oy: 1 234 so'm va 5 $\n", m)

    def test_oy_boshida_hafta_otgan_oydan_ham_oladi(self):
        self.soat = vaqt(2027, 1, 2, 20)
        self.savdo(28, 700)
        m = self.matn()
        self.assertIn("7 kunlik: 700 so'm", m)
        self.assertIn("Shu oy: 0 so'm", m)

    def test_ombor_puli(self):
        self.tovar("Som", 10, 1000, 700, "som")
        self.tovar("Dollar", 4, 60000, 4, "dollar")
        self.tovar("Rulon", 50, 5000, 300000, "som", birlik="metr", olish_birligi="rulon", olish_miqdori=100)
        self.tovar("Valyutasi adashgan", 2, 1369000, 104, "som")
        self.tovar("Kelishi yo'q", 1, 500)
        self.tovar("Yashirilgan", 5, 1000, 700, "som", faol=False)
        p = sh.ombor_puli(D("12000"))
        self.assertEqual(p["kelish"], {"som": 7000 + 50 * 3000, "dollar": 16})
        self.assertEqual(p["sotish"], {"som": 10000 + 240000 + 250000 + 2738000 + 500, "dollar": 0})
        self.assertEqual(p["kirmagan"], 2)
        self.assertIn("Ombor kelish narxida: 157 000 so'm va 16 $ (narxi noaniq 2 ta tovarsiz)", self.matn())

    def test_xato_qoldiq_ombor_puliga_kirmaydi(self):
        self.tovar("Som", 10, 1000, 700, "som")
        self.assertNotIn("xatoga", self.matn())
        x = self.tovar("Soniga narxi yozilgan", 240000, 240000, 16, "dollar")
        p = sh.ombor_puli(D("12000"))
        self.assertEqual((p["kelish"], p["sotish"]["som"], p["shubhali"]), ({"som": 7000, "dollar": 0}, 10000, [x]))
        self.assertIn(f"hisobga kirmadi: kod {x.kod}", self.matn())

    def test_yaqinlashgan_tovarlar(self):
        self.assertIn("chiziq qo'yilmagan", self.matn())
        self.tovar("Yetarli", 9, chegara=5)
        self.assertIn("Kam qolgan tovarlar: yo'q", self.matn())
        self.tovar("Yaqin", 8, chegara=5)
        self.tovar("Tugagan", 0, chegara=5)
        Mahsulot.objects.create(nom="Hech bo'lmagan", qoldiq=0, chegara=5)
        self.assertIn("Kam qolgan tovarlar: 2 ta: Tugagan - tugadi; Yaqin - 8 dona", self.matn())

    def test_qarzdorlar_kattasi_birinchi(self):
        self.assertIn("Qarzdorlar: yo'q", self.matn())
        self.qarzdor(som=50000)
        self.assertIn("Qarzdorlar: 1 ta, jami 50 000 so'm: ", self.matn())

    def test_uzunlik_va_harflar(self):
        for i in range(40):
            self.tovar(f"Заглушка канал №{i:03} жуда узун номли", 1, 10 ** 9, 9 * 10 ** 8, "som", chegara=5)
            self.qarzdor(som=10 ** 9 + i)
        self.savdo(25, 10 ** 11, 10 ** 9)
        m = self.matn()
        self.assertLessEqual(len(m), sh.UZUNLIK)
        self.assertLessEqual(set(m), GSM7 | set(":;\n"))
        self.assertIn("Qarzdorlar: 40 ta", m)

    def test_kuniga_bitta_va_faqat_kechqurun(self):
        self.soat = vaqt(2026, 12, 25, 19, 59)
        self.assertEqual(self.sora(), [])
        self.kurs.assert_not_called()
        self.soat = vaqt(2026, 12, 25, 20)
        x, = self.sora()
        self.assertEqual(x["telefon"], RAQAM)
        self.assertTrue(x["matn"].startswith(f"{brend.QISQA} hisobot 25.12.2026\n"))
        self.ayt(x)
        self.soat += timedelta(minutes=45)
        self.assertEqual(self.sora(), [])
        self.soat = vaqt(2026, 12, 26, 20)
        self.assertEqual(len(self.sora()), 1)

    def test_kam_qolgan_smsni_toxtatmaydi(self):
        m = self.tovar("Best 100", 1, chegara=5)
        self.ayt(self.sora()[0])
        m.refresh_from_db()
        self.assertIsNone(m.chegara_xabari)
        self.soat += timedelta(minutes=31)
        self.assertIn("kam qolgan tovarlar: Best 100", self.sora()[0]["matn"])

    def test_kurssiz_ham_ketadi(self):
        self.kurs.return_value = None
        self.assertNotIn("Sof foyda", self.sora()[0]["matn"])

    def test_sahifada_raqamlar_korinmaydi(self):
        self.savdo(25, 987654)
        self.ayt(self.sora()[0])
        self.kir()
        j = self.client.get(reverse("qarz:sms"))
        self.assertContains(j, "Kunlik hisobot")
        self.assertNotContains(j, "987 654")
        self.assertEqual(QoldiqSms.objects.get().holat, "jonatildi")
