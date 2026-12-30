"""PDF nakladnoydan kirim: jadvalni o'qish, tovarni topish, qo'shish, bekor qilish.

Haqiqiy PDF omborga qo'yilmaydi (unda mijoz ismi, telefoni va qarzi bor, ombor ochiq) —
sahifa chiziqlari va harflari shu yerda yasaladi.
"""
from datetime import timedelta
from decimal import Decimal as D
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings
from django.urls import reverse

from config.sinov import KirganTest

from . import nakladnoy as nk, nakladnoy_pdf as pdf
from .models import HarakatTuri, Mahsulot, Nakladnoy, OmborHarakati

XLAR = [70, 96, 214, 248, 325, 372, 437, 515]
SARLAVHA = ["№", "Товар", "Кол-во", "", "Ед. изм.", "Цена", "Сумма"]


def sahifa(qatorlar, bosh=(), oxiri=(), sarlavha=True, jami=None):
    s = pdf.Sahifa([], [], [])

    def yoz(x, y, matn):
        for i, h in enumerate(matn):
            s.belgilar.append((x + i * 2, y, x + i * 2 + 2, y + 7, h))

    y = 800
    for b in bosh:
        yoz(70, y, b)
        y -= 12
    jadval = ([SARLAVHA] if sarlavha else []) + qatorlar
    if jami:
        jadval = jadval + [["", "Итог", "", jami, "", "", "999"]]
    y -= 10
    s.yotiq.append((y, XLAR[0], XLAR[-1]))
    for q in jadval:
        past = y - 24
        s.yotiq.append((past, XLAR[0], XLAR[-1]))
        for x in XLAR:
            s.tik.append((x, past, y))
        for x, matn in zip(XLAR, q):
            for i, satr in enumerate(matn.split("\n")):
                yoz(x + 1, y - 9 - i * 10, satr)
        y = past
    for o in oxiri:
        y -= 14
        yoz(70, y, o)
    return s


BOSH = ["Megamir", "Отгрузка №101 от 23-12-2026 15:01", "курс: 12100"]


def qator(i, nom, soni, narx, summa, birlik="шт"):
    return [str(i), nom, soni, "Asosiy ombor", birlik, narx, summa]


def hujjat(qatorlar, jami):
    """`jami` — «Итог» dagi son; narx ustunlari o'qilmasligi kerak."""
    return [sahifa(qatorlar, BOSH, jami=jami)]


def pdf_baytlari(qatorlar):
    """Eng sodda haqiqiy PDF (lotin sarlavhali) — fayl yuklashdan boshlab to'liq sinash uchun."""
    b, y = ["BT /F1 9 Tf 71 800 Td (Megamir) Tj ET", "BT /F1 9 Tf 71 780 Td (Chek) Tj ET"], 740
    for q in [["No", "Tovar", "Soni", "", "Birlik", "Narxi", "Summa"]] + qatorlar:
        for x0, x1, matn in zip(XLAR, XLAR[1:], q):
            b.append(f"{x0} {y} {x1 - x0} 14 re S BT /F1 9 Tf {x0 + 2} {y + 4} Td ({matn}) Tj ET")
        y -= 14
    oqim = "\n".join(b).encode()
    qismlar = [b"<</Type/Catalog/Pages 2 0 R>>", b"<</Type/Pages/Kids[3 0 R]/Count 1>>",
               b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 595 842]/Contents 4 0 R"
               b"/Resources<</Font<</F1 5 0 R>>>>>>",
               b"<</Length %d>>stream\n%s\nendstream" % (len(oqim), oqim),
               b"<</Type/Font/Subtype/Type1/BaseFont/Helvetica>>"]
    natija, joylar = b"%PDF-1.4\n", []
    for i, q in enumerate(qismlar, start=1):
        joylar.append(len(natija))
        natija += b"%d 0 obj%s endobj\n" % (i, q)
    xref = len(natija)
    natija += b"xref\n0 6\n0000000000 65535 f \n" + b"".join(b"%010d 00000 n \n" % j for j in joylar)
    return natija + b"trailer<</Size 6/Root 1 0 R>>\nstartxref\n%d\n%%%%EOF" % xref


class PdfOqishTest(KirganTest):
    def test_nomdagi_son_miqdorga_qoshilmaydi_va_uzun_nom_butun(self):
        d = pdf.tahlil(hujjat([qator(1, "Zaglushka Best 100", "20", "0.314", "6.28"),
                               qator(2, "Truba kanal\nuzun nomli 50", "1 200", "1.5", "1 800")],
                              "1 220"))
        self.assertEqual([(q["nom"], q["miqdor"], q["birlik"]) for q in d["qatorlar"]],
                         [("Zaglushka Best 100", D("20"), "шт"),
                          ("Truba kanal uzun nomli 50", D("1200"), "шт")])
        self.assertEqual((d["yetkazuvchi"], d["raqam"], d["ogohlar"]), ("Megamir", "101", []))
        self.assertEqual(d["sana"].isoformat(), "2026-12-23T15:01:00")

    def test_ikki_sahifali_jadval(self):
        s = [sahifa([qator(1, "A 1", "1", "2", "2")], BOSH),
             sahifa([qator(2, "B 2", "1", "3", "3")], sarlavha=False, jami="2")]
        self.assertEqual([q["nom"] for q in pdf.tahlil(s)["qatorlar"]], ["A 1", "B 2"])

    def test_oqilmagan_qator_jimgina_tashlanmaydi(self):
        with self.assertRaisesMessage(pdf.PdfXatosi, "2-qatorini"):
            pdf.tahlil(hujjat([qator(1, "A", "1", "2", "2"), qator(2, "B", "?", "2", "2")], "4"))

    def test_jami_son_mos_kelmasa_ogohlantiradi(self):
        d = pdf.tahlil(hujjat([qator(1, "A", "1", "2", "2")], "9"))
        self.assertIn("Итог", d["ogohlar"][0])

    def test_pdf_emas(self):
        with self.assertRaises(pdf.PdfXatosi):
            pdf.oqi(SimpleUploadedFile("a.pdf", b"salom"))


class KirimTest(KirganTest):
    def setUp(self):
        super().setUp()
        self.m = Mahsulot.objects.create(nom="Zaglushka kanal Best 100", qoldiq=3, narx=5000,
                                         kelish_narxi=3800, kelish_valyutasi="som")

    def yukla(self, *a):
        with patch.object(pdf, "sahifalarni_oqi", return_value=hujjat(*a)):
            return nk.fayldan_qoralama(SimpleUploadedFile("chek.pdf", b"x"))

    def bitta(self, nom="ZAGLUSHKA kanal «Best»  100", soni="20", narx="0.314", summa="6.28", **kw):
        n, _ = self.yukla([qator(1, nom, soni, narx, summa, **kw)], soni)
        return n, n.qatorlar.get()

    def test_ozi_topadi_qoshadi_va_bekor_qiladi(self):
        n, q = self.bitta()
        self.assertEqual((q.mahsulot, q.moslik, q.tasdiqlangan), (self.m, "aniq", True))
        self.m.refresh_from_db()
        self.assertEqual(self.m.qoldiq, 3)                  # qoralama omborga tegmaydi
        Mahsulot.objects.filter(pk=self.m.pk).update(qoldiq=1)      # orada 2 tasi sotildi
        nk.qollash(n)
        self.m.refresh_from_db()
        self.assertEqual(self.m.qoldiq, 21)                 # almashtirmaydi, qo'shadi
        self.assertEqual((self.m.kelish_narxi, self.m.kelish_valyutasi), (3800, "som"))  # narxga tegilmaydi
        h = OmborHarakati.objects.get(mahsulot=self.m)
        self.assertEqual((h.tur, h.miqdor), (HarakatTuri.KIRIM, 20))
        nk.bekor_qil(Nakladnoy.objects.get(pk=n.pk))
        self.m.refresh_from_db()
        self.assertEqual(self.m.qoldiq, 1)

    def test_yozilishi_boshqacha_nom_topiladi_olchami_boshqasi_yoq(self):
        a = Mahsulot.objects.create(nom="Rveziya 100x75 (36sht) ELTN")
        Mahsulot.objects.create(nom="Karonka 6mm")
        _, q = self.bitta(nom="Rveziya ELTN 100X75 (36 шт)".replace("шт", "sht"))
        self.assertEqual(q.mahsulot, a)
        izla = nk.Izlovchi()
        self.assertEqual(izla.aniq(nk.kalit("karonka 6 mm")).nom, "Karonka 6mm")
        for boshqa in ("Rveziya 75x100 (36sht) ELTN", "Karonka 60mm", "Zaglushka kanal Best 50"):
            self.assertIsNone(izla.aniq(nk.kalit(boshqa)), boshqa)

    def test_ikki_marta_qoshilmaydi(self):
        n, _ = self.bitta()
        nk.qollash(n)
        with self.assertRaises(nk.NakladnoyXatosi):
            nk.qollash(n)

    BEST = "Zaglushka kanal Best 100"

    def qoldiq(self, m=None):
        return Mahsulot.objects.get(pk=(m or self.m).pk).qoldiq

    def test_qayta_yuklansa_ustiga_yoziladi_va_bekor_boladi(self):
        tetra = Mahsulot.objects.create(nom="Zaglushka TETRA 50", qoldiq=1)
        ikki = [qator(1, self.BEST, "20", "1", "1"), qator(2, "Zaglushka TETRA 50", "6", "1", "1")]
        n1, _ = self.yukla(ikki, "26")
        self.assertEqual(self.yukla(ikki, "26"), (n1, False))       # qoralama turibdi — o'zi ochiladi
        self.assertEqual(nk.qollash(n1), (2, 0))
        self.assertEqual((self.qoldiq(), self.qoldiq(tetra)), (23, 7))

        n2, yangimi = self.yukla([qator(1, self.BEST, "25", "1", "1")], "25")       # TETRA yo'q
        self.assertTrue(yangimi)
        self.assertEqual(nk.takrorlar(n2), {})
        self.assertContains(self.client.get(reverse("ombor:nakladnoy", args=[n2.pk])), "ustiga yoziladi")
        nk.qollash(n2)
        self.assertEqual((self.qoldiq(), self.qoldiq(tetra)), (28, 7))      # +5; TETRA joyida

        n3, _ = self.yukla([qator(1, self.BEST, "15", "1", "1")], "15")
        nk.qollash(n3)
        self.assertEqual(self.qoldiq(), 18)                         # kamaysa ham ustiga yoziladi
        n4, _ = self.yukla([qator(1, self.BEST, "15", "1", "1")], "15")
        nk.qollash(n4)
        self.assertEqual(self.qoldiq(), 18)                         # bir xili — o'zgarmaydi
        self.assertContains(self.client.get(reverse("ombor:nakladnoylar")), "Ustiga yozilgan")

        with self.assertRaisesMessage(nk.NakladnoyXatosi, "ustiga yozilgan"):
            nk.bekor_qil(n1)
        kutilgan = [18, 28, 23, 3]
        for n, son in zip((n4, n3, n2, n1), kutilgan):
            nk.bekor_qil(n)
            self.assertEqual(self.qoldiq(), son)
        self.assertEqual(self.qoldiq(tetra), 1)

    def test_konfliktli_tovar_tashlanadi_qolgani_kiradi(self):
        tetra = Mahsulot.objects.create(nom="Zaglushka TETRA 50")
        n1, _ = self.yukla([qator(1, self.BEST, "20", "1", "1"),
                            qator(2, "Zaglushka TETRA 50", "6", "1", "1")], "26")
        nk.qollash(n1)
        Mahsulot.objects.filter(pk=self.m.pk).update(qoldiq=4)      # 19 tasi sotildi
        n2, _ = self.yukla([qator(1, self.BEST, "10", "1", "1"), qator(2, "Zaglushka TETRA 50", "9", "1", "1"),
                            qator(3, "Nomalum narsa", "1", "1", "1")], "20")
        url = reverse("ombor:nakladnoy_amal", args=[n2.pk])
        with self.captureOnCommitCallbacks() as yozish:
            j = self.client.post(url, {"amal": "qollash"}, follow=True)
        self.assertRedirects(j, reverse("ombor:royxat"))
        self.assertEqual(len(yozish), 1)
        self.assertEqual((self.qoldiq(), self.qoldiq(tetra)), (4, 9))
        self.assertIn("sotilgan", n2.qatorlar.get(tartib=1).tashlandi)
        self.assertIn("tanlanmagan", n2.qatorlar.get(tartib=3).tashlandi)
        # Sotuvchi har qanday sahifada ko'radi, «Ko'rdim» deguncha
        self.assertContains(self.client.get(reverse("ombor:nakladnoylar")), "2 ta tovar tashlab ketildi.")
        self.assertEqual(self.client.post(reverse("ombor:jurnal_korildi", args=[n2.pk])).status_code, 204)
        self.assertNotContains(self.client.get(reverse("ombor:nakladnoylar")), "tashlab ketildi.")
        darajalar = list(n2.jurnal.values_list("daraja", flat=True))
        self.assertEqual((darajalar.count("ogoh"), darajalar.count("info")), (2, 2))
        # Tashlangani hisobga kirmagan: bekorda faqat TETRA qaytadi
        nk.bekor_qil(n2)
        self.assertEqual((self.qoldiq(), self.qoldiq(tetra)), (4, 6))

    def test_tasdiqlanmagan_birlik_keyin_ozi_tasdiqlanib_qolmaydi(self):
        Mahsulot.objects.create(nom="Sim 2x1.5", narx=9000, birlik="metr")
        n, _ = self.yukla([qator(1, self.BEST, "20", "1", "1"), qator(2, "Sim 2x1.5", "1", "1", "1")], "21")
        self.assertEqual(nk.qollash(n), (1, 1))
        n, _ = self.yukla([qator(1, self.BEST, "20", "1", "1"), qator(2, "Sim 2x1.5", "1", "1", "1")], "21")
        self.assertFalse(n.qatorlar.get(tartib=2).tasdiqlangan)

    def test_jurnal_kompyuterga_yoziladi(self):
        n, _ = self.bitta()
        with TemporaryDirectory() as papka, override_settings(MALUMOT_DIR=Path(papka)):
            with self.captureOnCommitCallbacks(execute=True):
                nk.qollash(n, kim="kassa")
            fayl, = (Path(papka) / "loglar").glob("ombor_*.log")
            matn = fayl.read_text(encoding="utf-8")
        self.assertIn("| kassa | Megamir №101 | 0001 Zaglushka kanal Best 100: +20 dona, qoldiq 23 dona.", matn)

    def test_takror_tovar_sanaga_qarab(self):
        n, q = self.bitta()
        # Boshqa PDF, sanasi shu kun
        b = Nakladnoy.objects.create(yetkazuvchi="Megamir", raqam="99", holat=Nakladnoy.QOLLANDI,
                                     hujjat_sanasi=n.hujjat_sanasi - timedelta(hours=3),
                                     qollangan=n.yaratilgan)
        b.qatorlar.create(tartib=1, nom="x", miqdor=5, birlik="шт", qoshiladi=5, mahsulot=self.m)
        self.assertIn("23.12.2026 sanali Megamir №99 bilan 5 dona", nk.takrorlar(n)[q.pk])
        # Boshqa kungi hujjat — odatiy hol
        Nakladnoy.objects.filter(pk=b.pk).update(hujjat_sanasi=n.hujjat_sanasi - timedelta(days=1))
        self.assertEqual(nk.takrorlar(n), {})
        # Qo'lda kirim: PDF sanasidan oldingisi hisobmas, keyingisi — ogohlantirish
        h = OmborHarakati.objects.create(mahsulot=self.m, tur=HarakatTuri.KIRIM, miqdor=20)
        OmborHarakati.objects.filter(pk=h.pk).update(sana=n.hujjat_sanasi - timedelta(days=2))
        self.assertEqual(nk.takrorlar(n), {})
        OmborHarakati.objects.filter(pk=h.pk).update(sana=n.hujjat_sanasi + timedelta(days=1))
        self.assertIn("24.12.2026 da qo'lda 20 dona", nk.takrorlar(n)[q.pk])
        self.assertContains(self.client.get(reverse("ombor:nakladnoy", args=[n.pk])), "Takror?")

    def test_takror_kirim_tosilmaydi_faqat_ogohlantiriladi(self):
        n, _ = self.bitta()
        # Sahifa ochilgandan keyin xodim shu tovarni qo'lda ham kirim qildi
        OmborHarakati.objects.create(mahsulot=self.m, tur=HarakatTuri.KIRIM, miqdor=20)
        r = self.client.post(reverse("ombor:nakladnoy_amal", args=[n.pk]), {"amal": "qollash"}, follow=True)
        self.assertContains(r, "1 ta tovar oldin ham kirim qilinganga o&#x27;xshaydi")
        self.assertEqual(self.qoldiq(), 23)

    def test_bitta_pdfda_ikki_marta(self):
        n, _ = self.yukla([qator(1, "Zaglushka kanal Best 100", "20", "0.314", "6.28"),
                           qator(2, "Zaglushka kanal Best 100", "5", "0.314", "1.57")], "25")
        ikkinchi = n.qatorlar.get(tartib=2)
        self.assertEqual(nk.takrorlar(n), {ikkinchi.pk: "Shu PDF'ning 1-qatorida ham bor."})
        ikkinchi.chiqarilgan = True
        ikkinchi.save()
        self.assertEqual(nk.takrorlar(n), {})

    def test_oxshash_tovar_ozi_tanlanmaydi_keyin_eslab_qoladi(self):
        n, q = self.bitta(nom="Zaglushka knal Best 100")
        self.assertIsNone(q.mahsulot)
        self.assertEqual(q.takliflar, [self.m.pk])
        with self.assertRaisesMessage(nk.NakladnoyXatosi, "tayyor qator yo'q"):
            nk.qollash(n)
        url = reverse("ombor:nakladnoy_qator", args=[q.pk])
        self.client.post(url, {"amal": "tanla", "mahsulot": self.m.pk})
        self.client.post(reverse("ombor:nakladnoy_amal", args=[n.pk]), {"amal": "qollash"})
        self.m.refresh_from_db()
        self.assertEqual(self.m.qoldiq, 23)
        with patch.object(nk, "bir_hujjat", return_value=Nakladnoy.objects.none()):
            _, q2 = self.bitta(nom="Zaglushka knal Best 100")
        self.assertEqual((q2.mahsulot, q2.moslik, q2.tasdiqlangan), (self.m, "eslangan", True))

    def test_olish_birligidan_sotuv_birligiga_ozi_aylanadi(self):
        m = Mahsulot.objects.create(nom="Plyonka 200 mkr", birlik="metr", olish_birligi="rulon",
                                    olish_miqdori=100)
        for birlik in ("рулон", "рул.", "Рул", "шт", ""):
            n, q = self.bitta(nom="Plyonka 200 mkr", soni="3", birlik=birlik)
            self.assertEqual((q.qoshiladi, q.tasdiqlangan, q.ogohlantirish), (300, True, ""), birlik)
            self.assertEqual(q.hisobi, "3 rulon × 100 = 300 metr")
            n.delete()
        n, q = self.bitta(nom="Plyonka 200 mkr", soni="3")
        self.assertContains(self.client.get(reverse("ombor:nakladnoy", args=[n.pk])), "3 rulon × 100 = 300 metr")
        nk.qollash(n)
        m.refresh_from_db()
        self.assertEqual(m.qoldiq, 300)
        self.assertEqual(m.harakatlar.get().korinish, "3 rulon = 300 metr")

    def test_sotuv_birligida_yozilgani_kopaytirilmaydi(self):
        Mahsulot.objects.create(nom="Plyonka 200 mkr", birlik="metr", olish_birligi="rulon",
                                olish_miqdori=100)
        for birlik in ("м", "пог. м", "м.п."):
            n, q = self.bitta(nom="Plyonka 200 mkr", soni="300", birlik=birlik)
            self.assertEqual((q.qoshiladi, q.tasdiqlangan, q.hisobi), (300, True, ""), birlik)
            n.delete()

    def test_tushunarsiz_birlik_tasdiq_soraydi(self):
        Mahsulot.objects.create(nom="Plyonka 200 mkr", birlik="metr", olish_birligi="rulon",
                                olish_miqdori=100)
        Mahsulot.objects.create(nom="Mix 70", birlik="kg")
        for nom, birlik, qoshiladi in (("Plyonka 200 mkr", "кг", 4), ("Plyonka 200 mkr", "коробка", 400),
                                       ("Mix 70", "пач", 4), ("Mix 70", "бухта", 4)):
            n, q = self.bitta(nom=nom, soni="4", birlik=birlik)
            self.assertEqual((q.qoshiladi, q.tasdiqlangan), (qoshiladi, False), (nom, birlik))
            self.assertIn(birlik, q.ogohlantirish)
            n.delete()

    def test_sht_dona_deb_tuzatilsa_eslab_qoladi(self):
        g = Mahsulot.objects.create(nom="Bolt 8", birlik="dona", olish_birligi="pachka", olish_miqdori=100)
        n, q = self.bitta(nom="Bolt 8", soni="30")
        self.assertEqual(q.qoshiladi, 3000)
        self.client.post(reverse("ombor:nakladnoy_qator", args=[q.pk]), {"amal": "saqla", "qoshiladi": "30"})
        nk.qollash(n)
        g.refresh_from_db()
        self.assertEqual(g.qoldiq, 30)
        with patch.object(nk, "bir_hujjat", return_value=Nakladnoy.objects.none()):
            _, q = self.bitta(nom="Bolt 8", soni="50")
        self.assertEqual((q.qoshiladi, q.tasdiqlangan), (50, True))
        with patch.object(nk, "bir_hujjat", return_value=Nakladnoy.objects.none()):
            _, q = self.bitta(nom="Bolt 8", soni="2", birlik="пач")     # aniq pachka — baribir ko'payadi
        self.assertEqual((q.qoshiladi, q.tasdiqlangan), (200, True))

    def test_qadoqli_tovar_ozi_aylanadi_keyin_ham(self):
        g = Mahsulot.objects.create(nom="Gvozd 50", birlik="dona", olish_birligi="pachka",
                                    olish_miqdori=100)
        n, q = self.bitta(nom="Gvozd 50", soni="2")
        self.assertEqual((q.mahsulot, q.qoshiladi, q.tasdiqlangan), (g, 200, True))
        nk.qollash(n)
        g.refresh_from_db()
        self.assertEqual(g.qoldiq, 200)
        with patch.object(nk, "bir_hujjat", return_value=Nakladnoy.objects.none()):
            _, q = self.bitta(nom="Gvozd 50", soni="3")
        self.assertEqual((q.qoshiladi, q.tasdiqlangan), (300, True))

    def test_bir_martalik_son_tuzatishi_eslab_qolinmaydi(self):
        g = Mahsulot.objects.create(nom="Gvozd 50", birlik="dona", olish_birligi="pachka",
                                    olish_miqdori=100)
        for nom, soni, tuzatilgan, keyin in (("Zaglushka kanal Best 100", "40", 33, (40, True)),
                                             ("Gvozd 50", "2", 195, (200, True))):
            n, q = self.bitta(nom=nom, soni=soni)
            q.qoshiladi, q.tasdiqlangan = tuzatilgan, True      # kam keldi
            q.save()
            nk.qollash(n)
            yana, q = self.bitta(nom=nom, soni=soni)
            self.assertEqual((q.moslik, q.qoshiladi, q.tasdiqlangan), ("eslangan", *keyin))
            yana.delete()                                   # keyingi yuklash shu qoralamani ochmasin
        self.assertEqual(q.mahsulot, g)

    def test_birlik_boshqa_bolsa_tasdiq_soraydi(self):
        Mahsulot.objects.create(nom="Sim 2x1.5", narx=9000, birlik="metr")
        _, q = self.bitta(nom="Sim 2х1,5", soni="1", narx="0.5", summa="0.5")    # kirill «х»
        self.assertFalse(q.tasdiqlangan)
        self.assertIn("metr", q.ogohlantirish)

    def test_yangi_tovar_bekorda_ochirilmaydi(self):
        n, q = self.bitta(nom="Mutlaqo yangi narsa")
        self.client.post(reverse("ombor:nakladnoy_qator", args=[q.pk]),
                         {"amal": "yangi", "qoshiladi": "20"})
        nk.qollash(n)
        m = Mahsulot.objects.get(nom="Mutlaqo yangi narsa")
        self.assertEqual((m.kod, m.qoldiq, m.narx, m.kelish_narxi), ("0002", 20, 0, None))
        nk.bekor_qil(n)
        m.refresh_from_db()
        self.assertEqual(m.qoldiq, 0)

    def test_sotilgan_bolsa_bekor_qilinmaydi(self):
        n, _ = self.bitta()
        nk.qollash(n)
        Mahsulot.objects.filter(pk=self.m.pk).update(qoldiq=5)
        self.assertEqual(nk.bekor_qil(n), (0, 1))
        self.assertEqual(self.qoldiq(), 5)
        # Ayrilmagani hisobda qoladi: qayta yuklansa ikki marta qo'shilmaydi
        yana, _ = self.yukla([qator(1, self.BEST, "20", "1", "1")], "20")
        nk.qollash(yana)
        self.assertEqual(self.qoldiq(), 5)
        nk.bekor_qil(yana)
        Mahsulot.objects.filter(pk=self.m.pk).update(qoldiq=30)
        self.assertEqual(nk.bekor_qil(n), (1, 0))                   # tovar kelgach yana urinildi
        self.assertEqual(self.qoldiq(), 10)

    def test_chiqarilgan_qator_qoshilmaydi(self):
        n, _ = self.yukla([qator(1, "Zaglushka kanal Best 100", "20", "0.314", "6.28"),
                           qator(2, "Nomalum", "1", "1", "1")], "21")
        q = n.qatorlar.get(tartib=2)
        self.client.post(reverse("ombor:nakladnoy_qator", args=[q.pk]), {"amal": "chiqar"})
        nk.qollash(n)
        self.assertEqual(Mahsulot.objects.count(), 1)

    def test_haqiqiy_pdf_yuklashdan_kirimgacha(self):
        fayl = SimpleUploadedFile("chek.pdf", pdf_baytlari([
            qator(1, "Zaglushka kanal Best 100", "20", "0.314", "6.28", "dona"),
            ["", "Jami", "", "20", "", "", "6.28"]]))
        j = self.client.post(reverse("ombor:nakladnoylar"), {"fayl": fayl}, follow=True)
        self.assertContains(j, "Nomi bir xil")
        n = Nakladnoy.objects.get()
        self.assertEqual((n.yetkazuvchi, n.qatorlar.get().miqdor), ("Megamir", 20))
        self.client.post(reverse("ombor:nakladnoy_amal", args=[n.pk]), {"amal": "qollash"})
        self.m.refresh_from_db()
        self.assertEqual(self.m.qoldiq, 23)

    def test_saqlash_tuzatilgan_sonni_qoshib_omborga_otadi(self):
        n, q = self.bitta()
        url = reverse("ombor:nakladnoy_amal", args=[n.pk])
        j = self.client.post(url, {"amal": "qollash", f"son-{q.pk}": "abc"})
        self.assertRedirects(j, reverse("ombor:nakladnoy", args=[n.pk]))     # xato son — kirim yo'q
        self.m.refresh_from_db()
        self.assertEqual(self.m.qoldiq, 3)
        j = self.client.post(url, {"amal": "qollash", f"son-{q.pk}": "15"}, follow=True)
        self.assertRedirects(j, reverse("ombor:royxat"))
        self.assertContains(j, "1 ta tovar omborga qo&#x27;shildi")
        self.m.refresh_from_db()
        self.assertEqual(self.m.qoldiq, 18)

    def test_boshqa_qator_tugmasi_tuzatilgan_sonni_yoqotmaydi(self):
        n, _ = self.yukla([qator(1, "Zaglushka kanal Best 100", "20", "0.314", "6.28"),
                           qator(2, "Nomalum", "1", "1", "1")], "21")
        q1, q2 = n.qatorlar.order_by("tartib")
        self.client.post(reverse("ombor:nakladnoy_qator", args=[q2.pk]),
                         {"amal": "chiqar", f"son-{q1.pk}": "7"})
        q1.refresh_from_db()
        q2.refresh_from_db()
        self.assertEqual((q1.qoshiladi, q2.chiqarilgan), (7, True))

    def test_sahifalar_ochiladi(self):
        n, _ = self.bitta(nom="Zaglushka knal Best 100")
        for url in (reverse("ombor:nakladnoylar"), reverse("ombor:nakladnoy", args=[n.pk]),
                    reverse("ombor:royxat")):
            self.assertEqual(self.client.get(url).status_code, 200)
        j = self.client.post(reverse("ombor:nakladnoylar"),
                             {"fayl": SimpleUploadedFile("a.txt", b"x")}, follow=True)
        self.assertContains(j, "Faqat .pdf")
