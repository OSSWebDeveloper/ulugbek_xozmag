"""Yakuniy summa tovarlar yig'indisidan kam bo'lsa tasdiqsiz yopilmaydi (ombor/chegirma.py)."""
from decimal import Decimal as D

from django.urls import reverse

from ombor.chegirma import kami
from qarz.models import Qarz
from sotuv.models import Sotuv
from sotuv.test_pul_hisobi import Asos


class ChegirmaTest(Asos):
    def setUp(self):
        super().setUp()
        self.a, self.b = self.tovar("Rastvoritel", narx="33000"), self.tovar("Zontik", narx="25000")
        self.s = Sotuv.objects.create(kassir=self.kassir)
        self.qosh(self.a, 2)

    def qosh(self, m, miqdor):
        self.post("sotuv:qator_qoshish", self.s.pk, mahsulot=m.pk, miqdor=miqdor)

    def yakunla(self, jami, **k):
        j = self.post("sotuv:yakunlash", self.s.pk, jami=jami, **k)
        self.s.refresh_from_db()
        for m in (self.a, self.b):
            m.refresh_from_db()
        return j

    def test_boshqa_oynada_qoshilgan_tovar_puli_yoqolmaydi(self):
        """Jonli saytdagi №1032: 11 ta zontik ombordan ketgan, puli yozilmagan edi."""
        eski = self.client.get(reverse("sotuv:tahrir", args=[self.s.pk])).context["auto_hisob"]["som"]
        self.qosh(self.b, 11)                                   # ikkinchi oynada
        j = self.yakunla(eski)                                  # birinchi oynada eski «Jami» turibdi
        self.assertContains(j, "275 000 so&#x27;m kam. Chegirmami?")
        self.assertContains(j, "Zontik")
        self.assertFalse(self.s.yakunlangan)
        self.assertEqual((self.a.qoldiq, self.b.qoldiq), (100, 100))
        self.yakunla("341000")
        self.assertEqual((self.s.yakunlangan, self.s.jami, self.s.izoh), (True, 341000, ""))

    def test_qoshish_ayirish_yakuniy_summada_tekshiriladi(self):
        """«+» bosilgan, lekin sahifadagi «Jami» eski; «−» dan keyin to'g'ri summa savolsiz o'tadi."""
        q = self.s.qatorlar.get()
        self.post("sotuv:qator_miqdor", q.pk, amal="oshir", miqdor="1", eski_miqdor="2")
        self.assertContains(self.yakunla("66000"), "33 000 so&#x27;m kam")
        self.assertFalse(self.s.yakunlangan)
        self.post("sotuv:qator_miqdor", q.pk, amal="kamaytir", miqdor="1", eski_miqdor="3")
        self.yakunla("66000")
        self.assertEqual((self.s.yakunlangan, self.a.qoldiq), (True, 98))

    def test_tasdiqlangan_chegirma_chekka_yoziladi(self):
        j = self.yakunla("60000")
        self.assertIn(("jami", "60000"), j.context["maydonlar"])
        self.yakunla("60000", chegirma=j.context["tasdiq"])
        self.assertEqual((self.s.yakunlangan, self.s.jami, self.s.izoh), (True, 60000, "Chegirma 6 000 so'm"))
        self.assertContains(self.client.get(reverse("sotuv:royxat")), "Chegirma 6 000 so&#x27;m")

    def test_tasdiq_faqat_shu_savatga(self):
        tasdiq = self.yakunla("60000").context["tasdiq"]
        self.qosh(self.b, 1)
        self.assertContains(self.yakunla("60000", chegirma=tasdiq), "31 000 so&#x27;m kam")
        self.assertFalse(self.s.yakunlangan)

    def test_teng_yoki_kop_summa_savolsiz_yopiladi(self):
        self.yakunla("70000")
        self.assertEqual((self.s.yakunlangan, self.s.izoh), (True, ""))

    def test_bir_qismi_qarzga(self):
        """Qarzga qolgan pul kamomad emas; tasdiq sahifasi qarz tanlovini ham saqlaydi."""
        k = {"qarzdor": self.qarzdor.pk, "tolandi": "10000", "tolandi_dollar": ""}
        j = self.yakunla("60000", **k)
        yuborildi = dict(j.context["maydonlar"], chegirma=j.context["tasdiq"])
        self.yakunla(yuborildi.pop("jami"), **yuborildi)
        self.assertEqual((self.s.jami, self.s.qarz.jami), (10000, 50000))

        self.s = Sotuv.objects.create(kassir=self.kassir)
        self.qosh(self.a, 2)
        self.yakunla("66000", **k)
        self.assertEqual((self.s.yakunlangan, self.s.jami, self.s.qarz.jami), (True, 10000, 56000))

    def test_nasiya_hujjati(self):
        q = self.qarz(self.a, 2, jami="33000", izoh="tog'asi oldi")
        self.assertFalse(q.yakunlangan)
        j = self.post("qarz:qarz_yakunlash", q.pk, jami="33000", izoh="tog'asi oldi")
        self.post("qarz:qarz_yakunlash", q.pk, jami="33000", izoh="tog'asi oldi", chegirma=j.context["tasdiq"])
        q = Qarz.objects.get(pk=q.pk)
        self.assertEqual((q.yakunlangan, q.jami, q.izoh), (True, 33000, "Chegirma 33 000 so'm · tog'asi oldi"))

    def test_boshqa_valyutada_tolansa_kurs_boyicha(self):
        def k(som, dollar, jami, jami_dollar, kurs=12000):
            return kami({"som": D(som), "dollar": D(dollar)}, D(jami), D(jami_dollar), D(kurs))
        self.assertEqual(k(120500, 0, 0, 10), (0, 0))           # 500 so'm — kurs yaxlitlashi
        self.assertEqual(k(0, 10, 120000, 0), (0, 0))
        self.assertEqual(k(240000, 0, 0, 10), (120000, 0))
        self.assertEqual(k(100000, 10, 100000, 8), (0, 2))      # so'mi to'liq, dollari kam
        self.assertEqual(k(100000, 10, 90000, 8), (10000, 2))
        self.assertEqual(k(240000, 0, 0, 10, kurs=0), (240000, 0))
