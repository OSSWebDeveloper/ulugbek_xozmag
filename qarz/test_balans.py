"""Qarzdor balansi: yaxlitlash va ro'yxat uchun bir yo'la hisoblash."""
from decimal import Decimal as D

from django.contrib.auth import get_user_model
from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from ombor.models import Valyuta
from sotuv.models import Sotuv

from .models import Hudud, Qarz, Qarzdor, Tolov, balansli
from .sms import qarzi_borlar


class BalansTest(TestCase):
    def setUp(self):
        self.hudud = Hudud.objects.create(nom="Markaz")
        self.user = get_user_model().objects.create_user("sotuvchi", password="Uzun-Parol-77")
        self.client.force_login(self.user)

    def qarzdor(self, ism, qarzlar=(), tolovlar=()):
        q = Qarzdor.objects.create(ism=ism, familiya="F", hudud=self.hudud)
        for som, dollar, qaytgan, qaytgan_d in qarzlar:
            Qarz.objects.create(qarzdor=q, jami=som, jami_dollar=dollar, yakunlangan=True,
                                qaytarilgan_summa=qaytgan, qaytarilgan_summa_dollar=qaytgan_d)
        for summa, valyuta in tolovlar:
            Tolov.objects.create(qarzdor=q, summa=summa, valyuta=valyuta)
        return q

    def test_royxat_hisobi_bittalab_hisob_bilan_bir_xil(self):
        self.qarzdor("bosh")
        self.qarzdor("som", [(D("50000"), 0, D("12000.50"), 0)], [(D("8000"), Valyuta.SOM)])
        self.qarzdor("ikki", [(100, D("10.10"), 0, D("0.35")), (0, D("5.05"), 0, 0)],
                     [(D("3.3"), Valyuta.DOLLAR), (D("40"), Valyuta.SOM)])
        self.qarzdor("avans", [], [(D("700"), Valyuta.SOM), (D("-200"), Valyuta.SOM)])
        with self.assertNumQueries(3):
            tez = [(q.balans, q.balans_dollar, q.qarzi_bormi) for q in balansli(Qarzdor.objects.order_by("pk"))]
        bittalab = [(q.balans, q.balans_dollar, q.qarzi_bormi) for q in Qarzdor.objects.order_by("pk")]
        self.assertEqual(tez, bittalab)
        self.assertEqual(tez[1][0], D("29999.50") - D("0"))
        self.assertEqual(tez[3][0], D("-500"))

    def test_oxirgi_tiyinni_tolab_bolmay_qolmaydi(self):
        # SQLite: 0.3 - 0.1 = 0.19999999999999998
        q = self.qarzdor("tiyin", [(0, D("0.30"), 0, D("0.10"))])
        self.assertEqual(q.balans_dollar, D("0.20"))
        self.assertEqual(qarzi_borlar()[q.pk][1], D("0.20"))
        self.client.post(reverse("qarz:tolov_qoshish", args=[q.pk]), {"summa": "0.2", "valyuta": Valyuta.DOLLAR})
        self.assertEqual(q.tolovlar.count(), 1)
        self.assertEqual(q.balans_dollar, 0)
        self.assertEqual(qarzi_borlar(), {})        # «0 $ qarzingiz bor» degan SMS ketmaydi

    def test_kassa_sahifasi_qarzdorlar_soniga_bogliq_emas(self):
        chek = Sotuv.objects.create(kassir=self.user)

        def sorovlar():
            with CaptureQueriesContext(connection, ) as s:
                javob = self.client.get(reverse("sotuv:tahrir", args=[chek.pk]))
            self.assertEqual(javob.status_code, 200)
            return len(s)
        self.qarzdor("a", [(1000, 0, 0, 0)])
        sorovlar()
        bitta = sorovlar()
        for i in range(20):
            self.qarzdor(f"q{i}", [(1000, 2, 0, 0)], [(500, Valyuta.SOM)])
        self.assertEqual(sorovlar(), bitta)
