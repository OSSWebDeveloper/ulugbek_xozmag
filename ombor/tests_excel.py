"""Omborni Excel orqali yangilash: o'qish, qoralama, qo'llash, bekor qilish (v3.0.0)."""
import io
from decimal import Decimal

from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse
from openpyxl import Workbook, load_workbook

from config import brend
from config.sinov import KirganTest, tarozili

from . import excel
from .models import (HarakatTuri, Mahsulot, OmborHarakati, OmborYangilanish, Valyuta,
                     YangilanishQatori as Qator)


def xlsx(satrlar, nom="ombor.xlsx"):
    wb = Workbook()
    ws = wb.active
    for s in satrlar:
        ws.append(s)
    buf = io.BytesIO()
    wb.save(buf)
    return SimpleUploadedFile(nom, buf.getvalue())


DOKON = ["Товар", "Остаток", "Sotish narxi", "Ko'cha fermachilar", "Diller narx",
         "internet zakaz", "Дата создания"]
SHABLON = ["Kod", "Tovar nomi", "Birlik", "Qoldiq", "Narxi", "Valyuta"]


class ExcelTest(KirganTest):
    def yukla(self, satrlar, **kw):
        return excel.fayldan_qoralama(xlsx(satrlar), **kw)

    def m(self, kod):
        return Mahsulot.objects.get(kod=kod)

    def test_dokon_fayli_kod_beriladi_valyuta_ajratiladi(self):
        y = self.yukla([DOKON,
                        ["Master tog'ora 25L", 68, "2.06 USD", "2.2 USD", "2.06 USD", None, "2026"],
                        ["Aaftamat 40A", None, "180726 UZS", "164296 UZS", None, None, "2024"],
                        ["Truba 50lik", 3, "3.5432 USD", "4 UZS", None, None, ""]])
        self.assertEqual(Mahsulot.objects.count(), 0)          # qoralama omborga tegmaydi
        self.assertEqual(y.sanoq()["yangi"], 3)
        excel.qollash(y)
        tog = self.m("0001")
        self.assertEqual((tog.nom, tog.qoldiq, tog.narx, tog.valyuta),
                         ("Master tog'ora 25L", Decimal("68"), Decimal("2.06"), Valyuta.DOLLAR))
        self.assertEqual((self.m("0002").valyuta, self.m("0002").qoldiq), (Valyuta.SOM, 0))
        self.assertEqual(self.m("0003").narx, Decimal("3.5432"))    # 4 xonali kasr saqlanadi
        # Boshlang'ich qoldiq tarixga kirim bo'lib yozildi
        self.assertEqual(OmborHarakati.objects.filter(tur=HarakatTuri.KIRIM).count(), 2)

    def test_qayta_yuklash_nom_boyicha_qoldiq_tuzatish_tarixda(self):
        excel.qollash(self.yukla([DOKON, ["A", 5, "10 USD"], ["B", 1, "100 UZS"]]))
        y = self.yukla([DOKON, ["A", 3, "10 USD"], ["B", 1, "100 UZS"], ["C", 2, "7 USD"]])
        s = y.sanoq()
        self.assertEqual((s["yangi"], s["ozgardi"], y.ozgarmagan), (1, 1, 1))
        excel.qollash(y)
        a = self.m("0001")
        self.assertEqual(a.qoldiq, 3)
        tuzatish = OmborHarakati.objects.get(mahsulot=a, tur=HarakatTuri.TUZATISH)
        self.assertEqual(tuzatish.miqdor, -2)
        self.assertEqual(self.m("0003").nom, "C")

    def test_faqat_kod_va_qoldiq_boshqasiga_tegmaydi(self):
        excel.qollash(self.yukla([SHABLON, ["0007", "Kran", "dona", 4, 15, "USD"]]))
        excel.qollash(self.yukla([["Kod", "Qoldiq"], [7, 9]]))
        k = self.m("0007")
        self.assertEqual((k.nom, k.qoldiq, k.narx, k.valyuta),
                         ("Kran", 9, 15, Valyuta.DOLLAR))

    def test_kelish_narxi_fayli_faqat_xarid_narxini_yozadi(self):
        excel.qollash(self.yukla([SHABLON, ["0001", "Mix", "kg", 4, 28000, "UZS"],
                                  ["0002", "Kran", "dona", 2, 15, "USD"],
                                  ["0003", "Yashirin", "dona", 0, 1, "UZS"]]))
        Mahsulot.objects.filter(kod="0003").update(faol=False)
        y = self.yukla([["Kod", "Tovar nomi", "Kelish narxi", "Kelish valyutasi"],
                        ["0001", "Mix", 1.9556, "USD"],
                        ["0002", "Kran", "12", None],             # valyuta — tovarniki
                        ["0003", "Yashirin", "800 UZS", None]])   # valyuta narx ichida
        self.assertEqual(y.sanoq()["ozgardi"], 3)
        excel.qollash(y)
        mix, kran, yashirin = self.m("0001"), self.m("0002"), self.m("0003")
        self.assertEqual((mix.kelish_narxi, mix.kelish_valyutasi), (Decimal("1.9556"), Valyuta.DOLLAR))
        self.assertEqual((mix.qoldiq, mix.narx, mix.valyuta), (4, 28000, Valyuta.SOM))
        self.assertEqual((kran.kelish_narxi, kran.kelish_valyutasi), (12, Valyuta.DOLLAR))
        self.assertEqual((yashirin.kelish_narxi, yashirin.kelish_valyutasi), (800, Valyuta.SOM))
        self.assertFalse(yashirin.faol)                           # yashirinligicha qoldi
        # Bekor qilish xarid narxini ham qaytaradi
        excel.bekor_qil(y)
        self.assertIsNone(self.m("0001").kelish_narxi)
        self.assertEqual(self.m("0001").kelish_valyutasi, "")

    def test_kelish_narxi_xatolari_va_eksport(self):
        excel.qollash(self.yukla([SHABLON, ["0001", "A", "dona", 1, 10, "UZS"]]))
        y = self.yukla([["Kod", "Kelish narxi", "Kelish valyutasi"],
                        ["0001", -5, "UZS"], ["0001", 5, "EUR"]])
        self.assertEqual(y.sanoq()["xato"], 2)
        excel.qollash(self.yukla([["Kod", "Xarid narxi"], ["0001", "8,5"]]))
        a = self.m("0001")
        self.assertEqual((a.kelish_narxi, a.kelish_valyutasi), (Decimal("8.5"), Valyuta.SOM))
        baytlar = excel.excel_yoz(excel.tovarlar())
        ws = load_workbook(io.BytesIO(baytlar)).active
        self.assertEqual(list(next(ws.iter_rows(min_row=1, max_row=1, values_only=True))),
                         SHABLON + ["Kelish narxi", "Kelish valyutasi", "Shtrix kod",
                                    *["Tarozi kodi"] * brend.TAROZI, "Olish birligi", "Bittasida", "Ko'rinadi"])
        self.assertEqual(list(next(ws.iter_rows(min_row=2, max_row=2, values_only=True)))[6:],
                         [8.5, "UZS", None, *[None] * brend.TAROZI, None, None, "Ha"])
        y = excel.fayldan_qoralama(SimpleUploadedFile("q.xlsx", baytlar))
        self.assertEqual(y.ozgarmagan, 1)
        # Bo'sh katak — kelish narxi o'chadi
        excel.qollash(self.yukla([["Kod", "Narxi", "Kelish narxi"], ["0001", 10, None]]))
        self.assertIsNone(self.m("0001").kelish_narxi)

    def test_eski_versiya_qatorini_bekor_qilish_mumkin(self):
        """Kelish narxi qo'shilishidan oldin qo'llangan yangilanishda bu maydonlar yo'q."""
        y = self.yukla([SHABLON, ["0001", "A", "dona", 5, 10, "UZS"]])
        excel.qollash(y)
        for q in y.qatorlar.all():
            for k in ("kelish_narxi", "kelish_valyutasi"):
                q.yangi.pop(k, None)
            q.save()
        self.assertEqual(excel.bekor_toqnashuvlari(y), [])
        excel.bekor_qil(y)
        self.assertEqual(Mahsulot.objects.count(), 0)

    def test_qator_formasi_kelish_narxi_va_faol(self):
        from .forms import QatorForm
        excel.qollash(self.yukla([SHABLON, ["0001", "A", "dona", 1, 10, "USD"]]))
        Mahsulot.objects.filter(kod="0001").update(faol=False)
        y = self.yukla([["Kod", "Kelish narxi"], ["0001", "abc"]])
        q = y.qatorlar.get()
        self.assertEqual(q.amal, Qator.XATO)
        boshi = excel.qator_formasi_uchun(q)
        f = QatorForm(dict(boshi, kelish_narxi="7"), initial=boshi)
        self.assertTrue(f.is_valid(), f.errors)
        self.assertIsNone(excel.qatorni_yangila(q, f.cleaned_data["holat"]))
        excel.qollash(y)
        a = self.m("0001")
        self.assertEqual((a.kelish_narxi, a.kelish_valyutasi, a.faol), (7, Valyuta.DOLLAR, False))
        self.assertContains(self.client.get(reverse("ombor:yangilanish", args=[y.pk])),
                            "Kelish narxi")

    def test_bekor_qilish_hammasini_qaytaradi(self):
        excel.qollash(self.yukla([SHABLON, ["0001", "A", "dona", 5, 10, "USD"],
                                  ["0002", "B", "kg", 1, 3, "UZS"]]))
        oldin = {m.kod: (m.nom, m.qoldiq, m.narx, m.valyuta, m.faol)
                 for m in Mahsulot.objects.all()}
        y = self.yukla([SHABLON, ["0001", "A2", "dona", 6, 11, "UZS"],
                        ["0009", "Yangi", "dona", 1, 1, "UZS"]], yoqlarini_yashir=True)
        self.assertEqual(y.sanoq()["yashirildi"], 1)               # B faylda yo'q
        excel.qollash(y)
        self.assertFalse(self.m("0002").faol)                     # o'chmaydi — yashiriladi
        excel.bekor_qil(y)
        self.assertEqual({m.kod: (m.nom, m.qoldiq, m.narx, m.valyuta, m.faol)
                          for m in Mahsulot.objects.all()}, oldin)
        y.refresh_from_db()
        self.assertEqual(y.holat, OmborYangilanish.BEKOR)

    def test_yuklash_sahifasi_standart_almashtiradi(self):
        excel.qollash(self.yukla([SHABLON, ["0001", "A", "dona", 5, 10, "UZS"],
                                  ["0002", "B", "dona", 1, 3, "UZS"]]))
        sahifa = self.client.get(reverse("ombor:excel_yuklash"))
        self.assertContains(sahifa, "Oldingi omborni almashtirish")
        self.assertContains(sahifa, 'id="id_yoqlarini_yashir" checked')
        javob = self.client.post(reverse("ombor:excel_yuklash"), {
            "fayl": xlsx([SHABLON, ["0001", "A", "dona", 7, 10, "UZS"]]), "yoqlarini_yashir": "on"})
        y = OmborYangilanish.objects.latest("pk")
        self.assertRedirects(javob, reverse("ombor:yangilanish", args=[y.pk]))
        self.assertEqual((y.sanoq()["ozgardi"], y.sanoq()["yashirildi"]), (1, 1))
        excel.qollash(y)
        self.assertEqual((self.m("0001").qoldiq, self.m("0001").faol, self.m("0002").faol), (7, True, False))

    def test_qisman_fayl_boshqalarni_yashirmaydi(self):
        excel.qollash(self.yukla([SHABLON, ["0001", "A", "dona", 5, 10, "UZS"],
                                  ["0002", "B", "dona", 1, 3, "UZS"]]))
        y = self.yukla([["Kod", "Qoldiq"], ["0001", 9]], yoqlarini_yashir=True)
        self.assertFalse(y.yoqlarini_yashir)
        self.assertEqual(y.sanoq()["yashirildi"], 0)

    def test_keyin_ozgargan_bolsa_bekor_qilinmaydi(self):
        y1 = self.yukla([SHABLON, ["0001", "A", "dona", 5, 10, "USD"]])
        excel.qollash(y1)
        y2 = self.yukla([SHABLON, ["0001", "A", "dona", 4, 10, "USD"]])
        excel.qollash(y2)
        self.assertEqual(excel.bekor_toqnashuvlari(y1)[0][2], y2)
        with self.assertRaises(excel.ExcelXatosi):
            excel.bekor_qil(y1)
        excel.bekor_qil(y2)                                        # avval keyingisi
        excel.bekor_qil(y1)
        self.assertEqual(Mahsulot.objects.count(), 0)

    def test_qoralamadan_keyingi_sotuv_yoqolmaydi(self):
        """Qoralama tuzilgach sotilgan bo'lsa, qo'llash faqat fayldagi o'zgarishni yozadi."""
        excel.qollash(self.yukla([SHABLON, ["0001", "A", "dona", 10, 5, "UZS"]]))
        y = self.yukla([["Kod", "Narxi"], ["0001", 6]])
        a = self.m("0001")
        a.qoldiq = 7                                               # oradagi sotuv
        a.save()
        excel.qollash(y)
        a.refresh_from_db()
        self.assertEqual((a.qoldiq, a.narx), (7, 6))

    def test_kod_almashinuvi_va_kochirish(self):
        excel.qollash(self.yukla([SHABLON, ["0001", "A", "dona", 1, 1, "UZS"],
                                  ["0002", "B", "dona", 1, 1, "UZS"]]))
        # Kod — joy: shu joydagi tovar nomlari almashadi
        excel.qollash(self.yukla([SHABLON, ["0001", "B", "dona", 1, 1, "UZS"],
                                  ["0002", "A", "dona", 1, 1, "UZS"]]))
        self.assertEqual(self.m("0001").nom, "B")
        # Nomi bo'yicha bo'sh kodga ko'chirish va qaytarish
        y = self.yukla([SHABLON, ["0050", "B", "dona", 1, 1, "UZS"]])
        excel.qollash(y)
        self.assertEqual(Mahsulot.objects.get(nom="B").kod, "0050")
        excel.bekor_qil(y)
        self.assertEqual(Mahsulot.objects.get(nom="B").kod, "0001")

    def test_xatolar_va_qatorni_tuzatish(self):
        y = self.yukla([SHABLON, ["123456", "Katta kod", "dona", 1, 1, "UZS"],
                        ["0003", "", "dona", 1, 1, "UZS"],
                        ["0004", "Narx", "dona", 1, "abc", "UZS"],
                        ["0005", "Valyuta", "dona", 1, 1, "EUR"],
                        ["0006", "Yaxshi", "dona", 1, 1, "USD"],
                        ["0006", "Takror", "dona", 1, 1, "USD"]])
        s = y.sanoq()
        self.assertEqual((s["yangi"], s["xato"]), (1, 5))
        q = y.qatorlar.get(excel_qator=2)
        holat, xato, ogoh = excel.qatorni_tekshir(
            {"kod": "12", "nom": "Katta kod", "birlik": "dona", "qoldiq": "1", "narx": "1",
             "valyuta": "UZS"})
        self.assertEqual(xato, "")
        self.assertIsNone(excel.qatorni_yangila(q, holat, ogoh))
        q.refresh_from_db()
        self.assertEqual((q.amal, q.kod), (Qator.YANGI, "0012"))
        holat["kod"] = "0006"                                     # band kod
        self.assertIn("0006", excel.qatorni_yangila(q, holat))
        excel.qollash(y)                                           # xatolar qo'llanmaydi
        self.assertEqual(set(Mahsulot.objects.values_list("kod", flat=True)), {"0006", "0012"})

    def test_eksport_kam_qolganlar_birinchi_va_qayta_import(self):
        excel.qollash(self.yukla([SHABLON, ["0001", "A", "metr", 2.5, 3.5432, "USD"],
                                  ["0002", "B", "dona", 0, 180726, "UZS"],
                                  ["0003", "C", "dona", 10, 5, "UZS"]]))
        baytlar = excel.excel_yoz(excel.tovarlar(kam_birinchi=True))
        ws = load_workbook(io.BytesIO(baytlar)).active
        self.assertEqual([r[0] for r in ws.iter_rows(min_row=2, max_row=4, values_only=True)],
                         ["0002", "0001", "0003"])               # kam qolgani birinchi
        y = excel.fayldan_qoralama(SimpleUploadedFile("q.xlsx", baytlar))
        s = y.sanoq()
        self.assertEqual((s["ozgardi"], s["yangi"], y.ozgarmagan), (0, 0, 3))

    def test_toliq_kochirish_boshqa_bazaga(self):
        """Yuklab olingan fayl bo'sh bazaga yuklansa tovarlar barcha maydonlari bilan tiklanadi."""
        Mahsulot.objects.create(nom="Lenta", kod="0007", birlik="metr", olish_birligi="rulon",
                                olish_miqdori=Decimal("100"), qoldiq=Decimal("250"),
                                narx=Decimal("1.5"), valyuta=Valyuta.DOLLAR,
                                kelish_narxi=Decimal("1.1"), kelish_valyutasi=Valyuta.DOLLAR,
                                shtrix_kod="4780001234567")
        Mahsulot.objects.create(nom="Mix", kod="0012", birlik="kg", qoldiq=Decimal("12.5"),
                                narx=Decimal("18000"))
        Mahsulot.objects.filter(kod="0012").update(tarozi_kodi="000003")
        Mahsulot.objects.create(nom="Eski", kod="0020", faol=False, qoldiq=Decimal("2"))
        oldin = {m.kod: excel.mahsulot_holati(m) for m in Mahsulot.objects.all()}

        javob = self.client.get(reverse("ombor:eksport"))        # filtrsiz: yashirilgan ham
        baytlar = b"".join(javob) if javob.streaming else javob.content
        Mahsulot.objects.all().delete()
        y = excel.fayldan_qoralama(SimpleUploadedFile("ombor.xlsx", baytlar))
        self.assertEqual((y.sanoq()["yangi"], y.sanoq()["xato"]), (3, 0))
        excel.qollash(y)
        keyin = {m.kod: excel.mahsulot_holati(m) for m in Mahsulot.objects.all()}
        self.assertEqual(keyin, oldin)
        self.assertEqual(Mahsulot.objects.get(kod="0007").olish_miqdori, Decimal("100"))
        # Qayta yuklash hech narsani o'zgartirmaydi
        y = excel.fayldan_qoralama(SimpleUploadedFile("ombor.xlsx", baytlar))
        self.assertEqual((y.sanoq()["ozgardi"], y.ozgarmagan), (0, 3))

    @tarozili
    def test_shtrix_va_tarozi_kodi_xatolari(self):
        sar = SHABLON + ["Shtrix kod", "Tarozi kodi", "Ko'rinadi"]
        y = self.yukla([sar, ["0001", "A", "dona", 1, 2, "UZS", "123", None, "Ha"],
                        ["0002", "B", "dona", 1, 2, "UZS", None, 5, "balki"],
                        ["0003", "C", "dona", 1, 2, "UZS", None, 5, None],
                        ["0004", "D", "dona", 1, 2, "UZS", 4780001234567, "000005", "Yo'q"]])
        xatolar = {q.kod: q.xato for q in y.qatorlar.filter(amal=Qator.XATO)}
        self.assertIn("Shtrix kod", xatolar["0001"])
        self.assertIn("Ko'rinadi", xatolar["0002"])
        self.assertIn("takrorlangan", xatolar["0004"])          # 000005 3-qatorda ham bor
        excel.qollash(y)
        self.assertEqual(Mahsulot.objects.get(kod="0003").tarozi_kodi, "000005")

    def test_sahifalar(self):
        javob = self.client.post(reverse("ombor:excel_yuklash"),
                                 {"fayl": xlsx([SHABLON, ["0001", "A", "dona", 1, 2, "USD"]])})
        y = OmborYangilanish.objects.get()
        self.assertRedirects(javob, reverse("ombor:yangilanish", args=[y.pk]))
        for nom in ("ombor:royxat", "ombor:yangilanishlar", "ombor:excel_yuklash"):
            self.assertEqual(self.client.get(reverse(nom)).status_code, 200)
        self.assertContains(self.client.get(reverse("ombor:yangilanish", args=[y.pk])), "Qo'llash")
        q = y.qatorlar.get()
        self.assertEqual(self.client.get(reverse("ombor:qator", args=[q.pk])).status_code, 200)
        self.client.post(reverse("ombor:yangilanish_amal", args=[y.pk]), {"amal": "qollash"})
        self.assertEqual(Mahsulot.objects.get().kod, "0001")
        javob = self.client.get(reverse("ombor:royxat"), {"kam": "1"})
        self.assertContains(javob, "Kam qolganlar birinchi")
        javob = self.client.get(reverse("ombor:eksport"), {"kam": "1"})
        self.assertTrue(javob.content.startswith(b"PK"))
        self.assertTrue(self.client.get(reverse("ombor:shablon")).content.startswith(b"PK"))
        self.client.post(reverse("ombor:yangilanish_amal", args=[y.pk]), {"amal": "bekor"})
        self.assertEqual(Mahsulot.objects.count(), 0)

    def test_sahifalash(self):
        Mahsulot.objects.bulk_create([Mahsulot(nom=f"T{i}", kod=f"{i:05d}") for i in range(1, 121)])
        javob = self.client.get(reverse("ombor:royxat"), {"page": "3"})
        self.assertContains(javob, "3 / 3")
        self.assertContains(javob, "0101")
        self.assertNotContains(javob, "0050")


class TovarOynasiTest(KirganTest):
    """Kassadagi tovar oynasi: 60 ta karta, qolgani server qidiruvi orqali."""

    def setUp(self):
        super().setUp()
        Mahsulot.objects.bulk_create([Mahsulot(nom=f"Tovar {i:03d}", kod=f"{i:04d}",
                                               qoldiq=Decimal("5")) for i in range(1, 151)])

    def test_kassada_faqat_60_ta_karta(self):
        from .xizmat import OYNA_SONI
        javob = self.client.get(reverse("sotuv:boshlash"), follow=True)
        self.assertEqual(len(javob.context["mahsulotlar"]), OYNA_SONI)
        self.assertContains(javob, 'data-qidir-manzil="/ombor/tovar-qidir/"')

    def test_oynada_kop_sotilgani_birinchi(self):
        from django.contrib.auth import get_user_model
        from sotuv.models import Sotuv, SotuvQator
        from .xizmat import OYNA_SONI, oyna_tovarlari
        # Hali hech narsa sotilmagan: nomi bo'yicha
        self.assertEqual([m.kod for m in oyna_tovarlari()][:2], ["0001", "0002"])
        kassir = get_user_model().objects.create_user("oyna-kassir", password="x")
        tovarlar = list(Mahsulot.objects.order_by("-nom"))
        qatorlar = []
        for i, m in enumerate(tovarlar[:90]):         # 60-o'rinda bir xil songa sotilganlar ko'p
            for _ in range(3 if i < 10 else 2 if i < 40 else 1):
                s = Sotuv.objects.create(kassir=kassir)
                qatorlar.append(SotuvQator(sotuv=s, mahsulot=m, mahsulot_nomi=m.nom, miqdor=1, narx=1))
        SotuvQator.objects.bulk_create(qatorlar)
        soni = {m.pk: 3 if i < 10 else 2 if i < 40 else 1 for i, m in enumerate(tovarlar[:90])}
        kutilgan = sorted(tovarlar[:90], key=lambda m: (-soni[m.pk], m.nom))[:OYNA_SONI]
        with self.assertNumQueries(3):                # butun ombor o'qilmaydi
            self.assertEqual([m.pk for m in oyna_tovarlari()], [m.pk for m in kutilgan])
        # Faol bo'lmagani chiqmaydi, oyna baribir to'la
        Mahsulot.objects.filter(pk=kutilgan[0].pk).update(faol=False)
        natija = [m.pk for m in oyna_tovarlari()]
        self.assertEqual(len(natija), OYNA_SONI)
        self.assertNotIn(kutilgan[0].pk, natija)

    def test_kod_va_qidiruv_bazaga_yozmaydi(self):
        from django.db import connection
        from django.test.utils import CaptureQueriesContext
        for url, q in ((reverse("ombor:tovar_qidir"), {"q": "Tovar 14"}), (reverse("ombor:kod_qidir"), {"k": "0137"})):
            with CaptureQueriesContext(connection) as sorovlar:
                self.assertEqual(self.client.get(url, q).status_code, 200)
            self.assertFalse([s["sql"] for s in sorovlar if s["sql"].startswith(("UPDATE", "INSERT", "DELETE"))])

    def test_qidiruv_ong_panelda_kod_ustida(self):
        html = self.client.get(reverse("sotuv:boshlash"), follow=True).content.decode("utf-8")
        self.assertEqual(html.count('id="tovar-qidiruv"'), 1)
        joylar = [html.index(f'id="{i}"') for i in
                  ("yangi-tovar", "tovar-qidiruv", "qator-forma", "kod-kirish", "tovar-oyna")]
        self.assertEqual(joylar, sorted(joylar))

    def test_qidiruvda_bor_tovar_birinchi(self):
        url = reverse("ombor:tovar_qidir")
        Mahsulot.objects.filter(kod__in=[f"{i:04d}" for i in range(1, 41)]).update(qoldiq=0)
        javob = self.client.get(url, {"q": "Tovar"}).json()
        self.assertEqual(javob["tovarlar"][0]["kod"], "0041")
        self.assertFalse(any(t["yoq"] for t in javob["tovarlar"]))
        # Tugagan bo'lsa ham kodga aniq moslik birinchi: nomida 5 borlardan oldin
        javob = self.client.get(url, {"q": "5"}).json()
        self.assertEqual((javob["tovarlar"][0]["kod"], javob["tovarlar"][0]["yoq"]), ("0005", True))
        self.assertFalse(javob["tovarlar"][1]["yoq"])
        # Ombor ro'yxati tartibi o'zgarmagan
        from .excel import tovarlar
        self.assertEqual(tovarlar(q="Tovar").first().kod, "0001")

    def test_qidiruv_nom_va_kod(self):
        url = reverse("ombor:tovar_qidir")
        javob = self.client.get(url, {"q": "Tovar 14"}).json()     # so'zlar alohida izlanadi
        self.assertEqual(len(javob["tovarlar"]), 12)                 # 014, 114, 140-149
        self.assertEqual(javob["tovarlar"][0]["nom"], "Tovar 014")
        self.assertEqual(self.client.get(url, {"q": "137"}).json()["tovarlar"][0]["kod"], "0137")
        javob = self.client.get(url, {"q": "Tovar"}).json()
        self.assertEqual((len(javob["tovarlar"]), javob["yana"]), (30, True))
        self.assertEqual(self.client.get(url, {"q": ""}).json()["tovarlar"], [])
