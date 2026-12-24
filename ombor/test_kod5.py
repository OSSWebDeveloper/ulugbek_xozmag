"""9999 ta kod to'lgach 5 xonali kod beriladi; tarozi 4 xonali qoladi (v3.24.2)."""
from decimal import Decimal
from unittest.mock import patch

from django.urls import reverse

from config import rongta
from config.sinov import KirganTest
from ombor import excel
from ombor.kod import ichki_shtrix, topish
from ombor.models import Mahsulot, keyingi_kod


class BeshXonaliKodTest(KirganTest):
    def setUp(self):
        super().setUp()
        self.oxirgi = Mahsulot.objects.create(nom="Oxirgi", kod="9999")

    def yangi(self, **q):
        return self.client.post(reverse("ombor:mahsulot_yangi"), {
            "nom": "Yangi tovar", "valyuta": "som", "birlik": "dona", "narx": "1000",
            "qoldiq": "3", "faol": "on", **q}, follow=True)

    def test_toliq_omborga_tovar_qoshiladi(self):
        Mahsulot.objects.bulk_create([Mahsulot(nom=f"T{i}", kod=f"{i:04d}", tarozi_kodi=f"{i:06d}")
                                      for i in range(1, 9999)], batch_size=300)
        self.assertEqual(self.yangi().status_code, 200)
        m = Mahsulot.objects.get(nom="Yangi tovar")
        self.assertEqual(m.kod, "10000")
        self.assertEqual(keyingi_kod(), "10001")
        self.oxirgi.refresh_from_db()
        self.assertEqual(self.oxirgi.kod, "9999")

    def test_kassa_va_etiketka(self):
        m = Mahsulot.objects.create(nom="Besh")
        for k in ("10000", "010000", "0000010000", m.etiketka_kodi):
            self.assertEqual(topish(k).mahsulot, m, k)
        self.assertEqual(self.client.get(reverse("ombor:etiketka", args=[m.pk])).status_code, 200)
        self.assertContains(self.client.get(reverse("ombor:royxat"), {"q": "10000"}), "Besh")

    def test_eski_tarozi_yorligi_5_xonaliga_tushmaydi(self):
        Mahsulot.objects.create(nom="Besh")
        self.assertIsNone(topish(ichki_shtrix("10000", Decimal("1.5"))).mahsulot)

    def test_taroziga_faqat_4_xonali_boradi(self):
        Mahsulot.objects.create(nom="Mix", kod="0005", birlik="kg", narx=100)
        Mahsulot.objects.create(nom="Mix katta", kod="10000", birlik="kg", narx=100)
        rows, skipped = rongta.prepare()
        self.assertEqual([r["LFCode"] for r in rows], [5])
        self.assertEqual([s["kod"] for s in skipped], ["10000"])
        self.assertIn("4 xonali", skipped[0]["sabab"])
        self.assertContains(self.yangi(birlik="kg", kod="10001"), "taroziga bormaydi")

    def test_tartib_son_boyicha(self):
        Mahsulot.objects.create(nom="Besh")
        Mahsulot.objects.create(nom="Ming", kod="1001")
        self.assertEqual([m.kod for m in excel.tovarlar()], ["1001", "9999", "10000"])

    def test_excel_5_xonali(self):
        self.assertEqual(excel._kod("10000"), "10000")
        self.assertEqual(excel._KodBeruvchi({"9999"}).ber(), "10000")
        with self.assertRaises(ValueError):
            excel._kod("100000")

    def test_kod_qolmasa_tushunarli_xato(self):
        with patch("ombor.forms.keyingi_kod", return_value=None):
            javob = self.yangi()
        self.assertContains(javob, "kod qolmadi")
        self.assertFalse(Mahsulot.objects.filter(nom="Yangi tovar").exists())

    def test_kg_tovarga_boshagan_4_xonali_kod(self):
        Mahsulot.objects.bulk_create([Mahsulot(nom=f"T{i}", kod=f"{i:04d}", tarozi_kodi=f"{i:06d}")
                                      for i in range(1, 9999) if i not in (207, 300)], batch_size=300)
        self.assertEqual(Mahsulot.objects.create(nom="Dona").kod, "10000")
        beruvchi = excel._KodBeruvchi(Mahsulot.objects.values_list("kod", flat=True))
        self.assertEqual([beruvchi.ber(kg=True), beruvchi.ber(), beruvchi.ber(kg=True), beruvchi.ber(kg=True)],
                         ["0207", "10001", "0300", "10002"])
        self.assertNotContains(self.yangi(birlik="kg"), "taroziga bormaydi")
        self.assertEqual(Mahsulot.objects.get(nom="Yangi tovar").kod, "0207")
        self.assertEqual([r["LFCode"] for r in rongta.prepare()[0]], [207])
        self.assertEqual(Mahsulot.objects.create(nom="K2", birlik="kg").kod, "0300")
        self.assertEqual(Mahsulot.objects.create(nom="K3", birlik="kg").kod, "10001")

    def test_kg_oddiy_omborda_navbatdagi_kod(self):
        self.oxirgi.delete()
        Mahsulot.objects.create(nom="A", kod="0005")
        self.assertEqual(Mahsulot.objects.create(nom="B", birlik="kg").kod, "0006")
