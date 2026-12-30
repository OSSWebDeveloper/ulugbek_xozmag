"""Excel importidagi tuzatishlar: xato qator, qatorni tahrirlash, yozish tezligi."""
from decimal import Decimal

from django.db import connection
from django.test.utils import CaptureQueriesContext

from config.sinov import KirganTest, tarozili

from . import excel
from .forms import QatorForm
from .models import HarakatTuri, Mahsulot, OmborHarakati, YangilanishQatori as Qator
from .tests_excel import SHABLON, xlsx

TOLIQ = SHABLON + ["Shtrix kod", "Olish birligi", "Bittasida"]
SHTRIX_A, SHTRIX_B = "4780000000013", "4780000000020"


class Asos(KirganTest):
    def tovar(self, kod="0001", nom="A", **kw):
        kw.setdefault("qoldiq", Decimal("10"))
        kw.setdefault("narx", Decimal("5"))
        return Mahsulot.objects.create(kod=kod, nom=nom, **kw)

    def yukla(self, satrlar, yashir=False):
        return excel.fayldan_qoralama(xlsx(satrlar), yoqlarini_yashir=yashir)

    def tahrirla(self, q, **ozgarish):
        """Sahifadagi kabi: forma ochiladi va (o'zgartirib) saqlanadi."""
        boshi = excel.qator_formasi_uchun(q)
        malumot = {m: boshi.get(m, "") for m in QatorForm.MAYDONLAR} | ozgarish
        f = QatorForm(malumot, initial=boshi)
        self.assertTrue(f.is_valid(), f.errors)
        xato = excel.qatorni_yangila(q, f.cleaned_data["holat"], f.cleaned_data["ogohlantirish"])
        self.assertIsNone(xato)
        q.refresh_from_db()
        return q

    def faollar(self):
        return set(Mahsulot.objects.filter(faol=True).values_list("kod", flat=True))


class XatoQatorYashirmaydiTest(Asos):
    def setUp(self):
        super().setUp()
        self.a = self.tovar()
        self.tovar("0002", "B")
        self.tovar("0003", "C")

    def yashirilgan(self, y):
        return {q.kod for q in y.qatorlar.filter(amal=Qator.YASHIRILDI)}

    def test_kod_boyicha(self):
        y = self.yukla([SHABLON, ["0001", "Boshqa", "dona", "12 dona", 5, "UZS"],
                        ["0002", "B", "dona", 10, 5, "UZS"]], yashir=True)
        self.assertEqual(self.yashirilgan(y), {"0003"})
        excel.qollash(y)
        self.assertEqual(self.faollar(), {"0001", "0002"})

    def test_nom_boyicha(self):
        y = self.yukla([SHABLON, ["", "A", "dona", "abc", 5, "UZS"],
                        ["0099", "B", "dona", "abc", 5, "UZS"]], yashir=True)
        self.assertEqual(self.yashirilgan(y), {"0003"})

    def test_xato_qator_togri_qatorga_xalaqit_bermaydi(self):
        y = self.yukla([SHABLON, ["", "A", "dona", "abc", 5, "UZS"],
                        ["0001", "A", "dona", 7, 5, "UZS"],
                        ["0002", "B", "dona", 8, 5, "UZS"],
                        ["0002", "B", "dona", 9, 5, "UZS"]], yashir=True)
        ozgargan = {q.kod: q.yangi["qoldiq"] for q in y.qatorlar.filter(amal=Qator.OZGARDI)}
        self.assertEqual(ozgargan, {"0001": "7", "0002": "8"})
        self.assertEqual(self.yashirilgan(y), {"0003"})

    def test_keyin_xato_bolgan_qator_ham(self):
        """Kodi omborda yo'q va nomsiz — 2-o'tishda xato bo'ladi; hech kimni asramaydi."""
        y = self.yukla([SHABLON, ["0099", "", "dona", 1, 5, "UZS"]], yashir=True)
        self.assertEqual(self.yashirilgan(y), {"0001", "0002", "0003"})

    def test_chiqarilsa_ham_tahrirlansa_ham_yashirilmaydi(self):
        y = self.yukla([SHABLON, ["0001", "A", "dona", "abc", 5, "UZS"],
                        ["0002", "B", "dona", "abc", 5, "UZS"],
                        ["0003", "C", "dona", 10, 5, "UZS"]], yashir=True)
        self.tahrirla(y.qatorlar.get(excel_qator=2), qoldiq="4")
        y.qatorlar.filter(excel_qator=3).update(chiqarilgan=True)
        excel.qollash(y)
        self.assertEqual(self.faollar(), {"0001", "0002", "0003"})
        self.a.refresh_from_db()
        self.assertEqual(self.a.qoldiq, 4)


class QatorTahririTest(Asos):
    def qator(self, *satr, sarlavha=TOLIQ):
        return self.yukla([sarlavha, list(satr)]).qatorlar.get()

    def fayl_ustunlari(self, q):
        return tuple(q.yangi.get(m) for m in ("shtrix_kod", "olish_birligi", "olish_miqdori"))

    def test_yangi_tovar_fayl_ustunlari_saqlanadi(self):
        q = self.qator("0005", "Mix", "kg", 270, 5, "UZS", SHTRIX_A, "pachka", 27)
        for _ in range(2):
            q = self.tahrirla(q)
            self.assertEqual(self.fayl_ustunlari(q), (SHTRIX_A, "pachka", "27"))
        excel.qollash(q.yangilanish)
        m = Mahsulot.objects.get(kod="0005")
        self.assertEqual((m.shtrix_kod, m.olish_birligi, m.olish_miqdori), (SHTRIX_A, "pachka", 27))

    def test_mavjud_tovar_fayl_ustunlari_saqlanadi(self):
        self.tovar(birlik="kg")
        q = self.qator("0001", "A", "kg", 270, 5, "UZS", SHTRIX_A, "pachka", 27)
        q = self.tahrirla(q, qoldiq="300")
        self.assertEqual(self.fayl_ustunlari(q), (SHTRIX_A, "pachka", "27"))

    @tarozili
    def test_tarozi_kodi_saqlanadi(self):
        q = self.qator("0005", "Mix", "kg", 1, 5, "UZS", "000007",
                       sarlavha=SHABLON + ["Tarozi kodi"])
        self.assertEqual(self.tahrirla(q).yangi["tarozi_kodi"], "000007")

    def test_boshqa_tovarga_kochsa_eski_tovarniki_kochmaydi(self):
        self.tovar(shtrix_kod=SHTRIX_A)
        self.tovar("0002", "B", shtrix_kod=SHTRIX_B)
        q = self.qator("0001", "A", "dona", 3, 5, "UZS", sarlavha=SHABLON)
        q = self.tahrirla(q, kod="0002", nom="B")
        self.assertEqual((q.mahsulot.kod, q.yangi["shtrix_kod"], q.ogohlantirish),
                         ("0002", SHTRIX_B, ""))

    def test_yangi_qator_mavjud_tovarga_kochsa_boshlari_ochirmaydi(self):
        self.tovar("0002", "B", shtrix_kod=SHTRIX_B, birlik="kg", olish_birligi="pachka",
                   olish_miqdori=Decimal("27"))
        q = self.qator("0009", "Yangi", "kg", 3, 5, "UZS", sarlavha=SHABLON)
        q = self.tahrirla(q, kod="0002", nom="B")
        self.assertEqual(self.fayl_ustunlari(q), (SHTRIX_B, "pachka", "27"))

    def test_notogri_shtrix_olinmaydi(self):
        self.tovar(shtrix_kod=SHTRIX_A)
        for yomon in ("123", "478000000001312345"):   # uzuni kesilib to'g'ri bo'lib qolmasin
            q = self.qator("0001", "A", "dona", 3, 5, "UZS", yomon, "quti?", 5)
            self.assertEqual(q.amal, Qator.XATO)
            q = self.tahrirla(q)
            self.assertEqual(self.fayl_ustunlari(q), (SHTRIX_A, "", "1"))
            self.assertIn("Shtrix kod", q.ogohlantirish)
            self.assertIn("olish birligi", q.ogohlantirish)

    def test_takror_shtrix_olinmaydi_va_qollanadi(self):
        self.tovar("0003", "C", shtrix_kod=SHTRIX_B)
        y = self.yukla([TOLIQ, ["0001", "A", "dona", 1, 5, "UZS", SHTRIX_A],
                        ["0002", "B", "dona", 1, 5, "UZS", SHTRIX_A],       # faylda takror
                        ["0004", "D", "dona", "x", 5, "UZS", SHTRIX_B]])    # omborda band
        for n in (3, 4):
            q = self.tahrirla(y.qatorlar.get(excel_qator=n), qoldiq="1")
            self.assertEqual(q.yangi["shtrix_kod"], "")
            self.assertIn("Shtrix kod", q.ogohlantirish)
        excel.qollash(y)
        self.assertEqual(Mahsulot.objects.get(kod="0001").shtrix_kod, SHTRIX_A)
        self.assertIsNone(Mahsulot.objects.get(kod="0002").shtrix_kod)
        self.assertIsNone(Mahsulot.objects.get(kod="0004").shtrix_kod)

    def test_sotuv_birligi_olish_birligiga_tenglashsa(self):
        q = self.qator("0005", "Mix", "kg", 270, 5, "UZS", None, "pachka", 27)
        q = self.tahrirla(q, birlik="pachka")
        self.assertEqual(self.fayl_ustunlari(q)[1:], ("", "1"))


class YozishTest(Asos):
    """`_holatlarni_yoz`: natija o'zgarmasin, faqat farqli ustunlar yozilsin."""

    def holat(self):
        return {m.pk: excel.mahsulot_holati(m) for m in Mahsulot.objects.all()}

    def test_almashinuv_qollash_va_bekor(self):
        a = self.tovar(shtrix_kod=SHTRIX_A)
        b = self.tovar("0002", "B", shtrix_kod=SHTRIX_B)
        oldin = self.holat()
        y = self.yukla([SHABLON + ["Shtrix kod", "Kelish narxi"],
                        ["0001", "B", "kg", 12, 7, "USD", SHTRIX_B, 3],
                        ["0002", "A", "dona", 10, 5, "UZS", SHTRIX_A, None]])
        excel.qollash(y)
        a.refresh_from_db(), b.refresh_from_db()
        self.assertEqual((a.nom, a.shtrix_kod, a.qoldiq, a.narx, a.kelish_narxi, a.birlik),
                         ("B", SHTRIX_B, 12, 7, 3, "kg"))
        self.assertEqual((b.nom, b.shtrix_kod, b.kelish_narxi), ("A", SHTRIX_A, None))
        tarix = OmborHarakati.objects.filter(tur=HarakatTuri.TUZATISH)
        self.assertEqual(list(tarix.values_list("mahsulot_id", "miqdor")), [(a.pk, 2)])
        for q in y.qatorlar.all():                       # «eski/yangi» ham saqlandi
            self.assertEqual(q.yangi, self.holat()[q.mahsulot_id])
        excel.bekor_qil(y)
        self.assertEqual(self.holat(), oldin)

    def test_faqat_ozgargan_ustun_yoziladi(self):
        self.tovar()
        y = self.yukla([["Kod", "Qoldiq"], ["0001", 12]])
        with CaptureQueriesContext(connection) as sorovlar:
            excel.qollash(y)
        yozuvlar = [s["sql"] for s in sorovlar if 'UPDATE "ombor_mahsulot"' in s["sql"]]
        self.assertEqual(len(yozuvlar), 1, yozuvlar)
        self.assertIn('"qoldiq"', yozuvlar[0])
        self.assertNotIn('"narx"', yozuvlar[0])
