"""9999 ta kod to'lgach 5 xonali kod beriladi, taroziga ham shu kod boradi (v3.24.2, v3.26.3)."""
from decimal import Decimal
from unittest.mock import patch

from django.urls import reverse

from config import rongta
from config.sinov import KirganTest, tarozili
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

    @tarozili
    def test_taroziga_5_xonali_ham_boradi(self):
        Mahsulot.objects.create(nom="Mix", kod="0005", birlik="kg", narx=100, tarozi_kodi="009999")
        Mahsulot.objects.create(nom="Dona")                                   # 10000
        self.yangi(birlik="kg")                                               # 10001
        rows, skipped = rongta.prepare()
        self.assertEqual(([r["LFCode"] for r in rows], skipped), ([5, 10001], []))
        self.assertEqual(self.client.get(reverse("tarozi_royxat")).json()["tayyor"][1]["kod"], "10001")
        # Yorliqdagi raqam (tarozi_kodi = 010000) boshqa tovarning kodiga teng bo'lsa ham adashmaydi
        yorliq = topish(ichki_shtrix(rows[1]["Code"], Decimal("1.25")))
        self.assertEqual((rows[1]["Code"], yorliq.mahsulot.kod, yorliq.miqdor), ("10000", "10001", Decimal("1.250")))

    def test_kodlar_ketma_ket_kg_ham_oxiridan(self):
        """Orada bo'sh kod bo'lsa ham sanoq oxiridan davom etadi (foydalanuvchi talabi)."""
        Mahsulot.objects.create(nom="Bir", kod="0001")
        self.assertEqual([Mahsulot.objects.create(nom=n, birlik=b).kod
                          for n, b in (("A", "dona"), ("B", "kg"), ("C", "metr"), ("D", "kg"))],
                         ["10000", "10001", "10002", "10003"])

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
