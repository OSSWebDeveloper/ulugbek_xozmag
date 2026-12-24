"""Tovarni butunlay o'chirish (v3.26.0)."""
import json
from decimal import Decimal

from django.contrib.admin.models import LogEntry
from django.db.models import ProtectedError
from django.urls import reverse

from config.sinov import KirganTest
from ombor.models import HarakatTuri, Mahsulot, OmborHarakati
from qarz.models import Hudud, Qarz, Qarzdor, QarzQator
from sotuv.models import Sotuv, SotuvQator


class OchirishTest(KirganTest):
    def setUp(self):
        super().setUp()
        self.a = Mahsulot.objects.create(nom="Keraksiz", qoldiq=5)
        OmborHarakati.objects.create(mahsulot=self.a, tur=HarakatTuri.KIRIM, miqdor=5)
        self.sotilgan = Mahsulot.objects.create(nom="Sotilgan", narx=100)
        SotuvQator.objects.create(sotuv=Sotuv.objects.create(yakunlangan=True, jami=100),
                                  mahsulot=self.sotilgan, miqdor=1)
        self.manzil = reverse("ombor:ochirish")

    def yubor(self, *tovarlar, **q):
        return self.client.post(self.manzil, {"tovar": [t.pk for t in tovarlar], **q}, follow=True)

    def test_avval_tasdiq_soraladi(self):
        javob = self.yubor(self.a, self.sotilgan)
        self.assertContains(javob, "1 ta tovar butunlay o'chadi")
        self.assertContains(javob, "1 ta tovar o'chmaydi")
        self.assertContains(javob, "qoldig'i bor")
        self.assertEqual(Mahsulot.objects.count(), 2)

    def test_tasdiqdan_keyin_ochadi_kod_boshaydi(self):
        kod = self.a.kod
        javob = self.yubor(self.a, tasdiq="1", qayt="q=abc")
        self.assertEqual(javob.redirect_chain[0][0], reverse("ombor:royxat") + "?q=abc")
        self.assertContains(javob, "Keraksiz o&#x27;chirildi")
        self.assertFalse(Mahsulot.objects.filter(pk=self.a.pk).exists())
        self.assertFalse(OmborHarakati.objects.filter(mahsulot_id=self.a.pk).exists())
        self.assertEqual(Mahsulot.objects.create(nom="Yangi", kod=kod).kod, kod)

    def test_jurnalda_oxirgi_holati_qoladi(self):
        self.yubor(self.a, tasdiq="1")
        yozuv = LogEntry.objects.get()
        self.assertEqual(yozuv.user.username, self.LOGIN)
        holat = json.loads(yozuv.change_message)
        self.assertEqual((holat["nom"], Decimal(holat["qoldiq"])), ("Keraksiz", 5))

    def test_sotilgan_va_qarzdagi_tovar_ochmaydi(self):
        qarzda = Mahsulot.objects.create(nom="Qarzda", narx=100)
        qarz = Qarz.objects.create(qarzdor=Qarzdor.objects.create(
            ism="Ali", familiya="Vali", hudud=Hudud.objects.create(nom="Hudud 1", tartib=1)), jami=100)
        QarzQator.objects.create(qarz=qarz, mahsulot=qarzda, miqdor=1)
        javob = self.yubor(self.a, self.sotilgan, qarzda, tasdiq="1")
        self.assertContains(javob, "2 ta tovar o&#x27;chmadi")
        self.assertEqual(set(Mahsulot.objects.values_list("nom", flat=True)), {"Sotilgan", "Qarzda"})
        self.assertEqual(SotuvQator.objects.count(), 1)
        with self.assertRaises(ProtectedError):
            self.sotilgan.delete()

    def test_notogri_sorovlar(self):
        self.assertEqual(self.client.get(self.manzil).status_code, 405)
        self.assertContains(self.yubor(tasdiq="1"), "belgilang")
        self.client.post(self.manzil, {"tovar": ["abc", "-1", "9" * 30], "tasdiq": "1"})
        self.client.post(self.manzil, {"tovar": [str(i) for i in range(1, 400)], "tasdiq": "1"})
        self.assertEqual(Mahsulot.objects.count(), 2)
        self.client.logout()
        self.client.post(self.manzil, {"tovar": [self.a.pk], "tasdiq": "1"})
        self.assertEqual(Mahsulot.objects.count(), 2)

    def test_sahifalarda_tugma_bor(self):
        self.assertContains(self.client.get(reverse("ombor:royxat")), 'form="ochirish-forma"', count=2)
        self.assertContains(self.client.get(reverse("ombor:mahsulot_tahrir", args=[self.a.pk])), 'form="ochirish-forma"')
        self.assertNotContains(self.client.get(reverse("ombor:mahsulot_yangi")), 'ochirish-forma')
