"""Eskirgan Excel fayl: olingandan keyingi sotuv va to'lovlar bekor bo'lib ketmasin."""
import io

from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse
from openpyxl import Workbook, load_workbook

from config.sinov import KirganTest
from ombor import excel
from ombor.models import Mahsulot, Valyuta
from ombor.test_excel_qarzdor import yangi_qarzdor
from ombor.xizmat import ayir
from qarz.models import Tolov


class EskirganFaylTest(KirganTest):
    def setUp(self):
        super().setUp()
        self.m = Mahsulot.objects.create(kod="0001", nom="Mix", qoldiq=100, narx=1000)
        self.b = Mahsulot.objects.create(kod="0002", nom="Bolg'a", qoldiq=10, narx=1000)
        self.q = yangi_qarzdor("Aliyev", "Vali", "901234567", qarz=100000)
        r = self.client.get(reverse("ombor:eksport"))
        self.wb = load_workbook(io.BytesIO(b"".join(r.streaming_content) if r.streaming else r.content))
        # Fayl olingandan keyin: sotuv va to'lov
        ayir(self.m.pk, 30, "sotuv")
        Tolov.objects.create(qarzdor=self.q, summa=70000, valyuta=Valyuta.SOM)

    def yoz(self, qator, ustun, qiymat):
        self.wb["Ombor"].cell(row=qator, column=excel.USTUNLAR.index(ustun) + 1, value=qiymat)

    def yukla(self, wb=None):
        b = io.BytesIO()
        (wb or self.wb).save(b)
        return excel.fayldan_qoralama(SimpleUploadedFile("ombor.xlsx", b.getvalue()), True)

    def amal(self, y, **d):
        return self.client.post(reverse("ombor:yangilanish_amal", args=[y.pk]), {"amal": "qollash", **d}, follow=True)

    def holat(self):
        self.m.refresh_from_db()
        self.b.refresh_from_db()
        return self.m.qoldiq, self.m.narx, self.b.qoldiq, self.q.balans

    def test_sotuv_va_tolov_saqlanadi(self):
        self.yoz(2, "narx", 1200)
        self.yoz(3, "qoldiq", 8)             # odam ataylab o'zgartirgan
        y = self.yukla()
        self.assertEqual(excel.eskirgan_soni(y), (1, 1))
        sahifa = self.client.get(reverse("ombor:yangilanish", args=[y.pk]))
        self.assertContains(sahifa, "Bu fayl eskirgan")
        self.assertContains(sahifa, "100 → 70")
        self.assertContains(self.amal(y), "tugmalardan birini tanlang")
        self.assertEqual(self.holat(), (70, 1000, 10, 30000))
        self.amal(y, saqla="1")
        self.assertEqual(self.holat(), (70, 1200, 8, 30000))
        y.refresh_from_db()
        excel.bekor_qil(y)
        self.assertEqual(self.holat(), (70, 1000, 10, 30000))

    def test_zaxirani_tiklash_ham_mumkin(self):
        self.amal(self.yukla(), saqla="0")
        self.assertEqual(self.holat(), (100, 1000, 10, 100000))

    def test_yangi_fayl_bitta_tugma(self):
        self.yoz(2, "qoldiq", 70)
        self.wb["Qarzdorlar"]["F2"] = 30000
        self.yoz(2, "narx", 1500)
        y = self.yukla()
        self.assertEqual(excel.eskirgan_soni(y), (0, 0))
        self.amal(y)
        self.assertEqual(self.holat(), (70, 1500, 10, 30000))

    def test_qoralamadan_keyingi_tolov_bekor_bolmaydi(self):
        self.wb["Qarzdorlar"]["F2"] = 30000          # saytdagi bilan bir xil
        self.wb["Qarzdorlar"]["E2"] = "yangi izoh"
        y = self.yukla()
        Tolov.objects.create(qarzdor=self.q, summa=10000, valyuta=Valyuta.SOM)
        self.amal(y, saqla="1")
        self.q.refresh_from_db()
        self.assertEqual((self.q.balans, self.q.izoh), (20000, "yangi izoh"))


class QarzUstunsizTest(KirganTest):
    def yukla(self, *satrlar):
        wb = Workbook()
        wb.active.title = "Ombor"
        wb.active.append(["Kod", "Narxi"])
        wb.active.append(["0001", 1000])
        w = wb.create_sheet("Qarzdorlar")
        for s in satrlar:
            w.append(s)
        b = io.BytesIO()
        wb.save(b)
        return excel.qollash(excel.fayldan_qoralama(SimpleUploadedFile("a.xlsx", b.getvalue())))

    def setUp(self):
        super().setUp()
        Mahsulot.objects.create(kod="0001", nom="Mix", narx=900)
        self.q = yangi_qarzdor("Aliyev", "Vali", "901234567", qarz=100000, dollar=5)

    def test_ustun_yoq_yoki_katak_bosh_qarzga_tegilmaydi(self):
        self.yukla(["Familiya", "Ism", "Telefon"], ["Aliyev", "Vali", "901234567"])
        self.assertEqual((self.q.balans, self.q.balans_dollar), (100000, 5))
        self.yukla(["Familiya", "Ism", "Telefon", "Qarz (so'm)", "Qarz ($)"], ["Aliyev", "Vali", "901234567", None, 3])
        self.assertEqual((self.q.balans, self.q.balans_dollar), (100000, 3))

    def test_nol_yozilsa_qarz_yopiladi_va_yangi_qarzdor_qarzsiz(self):
        self.yukla(["Familiya", "Ism", "Telefon", "Qarz (so'm)"], ["Aliyev", "Vali", "901234567", 0], ["Karimov", "Ali", "1", None])
        self.assertEqual((self.q.balans, self.q.balans_dollar), (0, 5))
        self.assertEqual(type(self.q).objects.get(familiya="Karimov").balans, 0)

    def test_bekor_qilish_tolangan_qarzni_manfiy_qilmaydi(self):
        b = yangi_qarzdor("Karimov", "Ali", "907654321", qarz=10000)
        y = self.yukla(["Familiya", "Ism", "Telefon", "Qarz (so'm)"], ["Aliyev", "Vali", "901234567", 300000],
                       ["Karimov", "Ali", "907654321", 50000])
        Tolov.objects.create(qarzdor=self.q, summa=250000, valyuta=Valyuta.SOM)
        r = self.client.post(reverse("ombor:yangilanish_amal", args=[y.pk]), {"amal": "bekor"}, follow=True)
        self.assertContains(r, "qarzi o&#x27;zgartirilmadi")
        self.assertContains(r, self.q.toliq_ism)
        self.assertEqual((self.q.balans, b.balans), (50000, 10000))
