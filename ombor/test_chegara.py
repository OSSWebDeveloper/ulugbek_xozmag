from decimal import Decimal as D
from io import BytesIO

from django.test import TestCase
from django.urls import reverse
from openpyxl import load_workbook

from config.sinov import KirganTest

from . import chegara as ch
from .models import Mahsulot


class ChegaraTest(TestCase):
    def test_toifa_va_baza_sharti_bir_xil(self):
        kutilgan = {(D("0"), D("5")): ch.YOQ, (D("0"), None): ch.YOQ, (D("7"), None): ch.CHIZIQSIZ,
                    (D("4"), D("5")): ch.QIZIL, (D("5"), D("5")): ch.QIZIL, (D("5.5"), D("5")): ch.SARIQ,
                    (D("8"), D("5")): ch.SARIQ, (D("8.001"), D("5")): ch.YASHIL, (D("9"), D("5")): ch.YASHIL,
                    (D("1"), D("0")): ch.SARIQ}
        for i, ((qoldiq, chegara), nom) in enumerate(kutilgan.items()):
            m = Mahsulot.objects.create(nom=f"T{i}", qoldiq=qoldiq, chegara=chegara)
            self.assertEqual(m.toifa, nom, (qoldiq, chegara))
            topildi = [t for t, _ in ch.TOIFALAR if Mahsulot.objects.filter(ch.shart(t), pk=m.pk).exists()]
            self.assertEqual(topildi, [nom], (qoldiq, chegara))


class ChegaraFormaTest(KirganTest):
    def setUp(self):
        super().setUp()
        self.m = Mahsulot.objects.create(nom="Lenta", birlik="metr", olish_birligi="rulon", olish_miqdori=100,
                                         qoldiq=50, chegara=D("7.5"))

    def yangila(self):
        self.m.refresh_from_db()
        return self.m.chegara

    def test_yangi_tovar_va_tahrir(self):
        maydonlar = {"nom": "Sim", "birlik": "metr", "qoldiq": "10", "faol": "on"}
        self.client.post(reverse("ombor:mahsulot_yangi"), {**maydonlar, "chegara": "2,5"})
        sim = Mahsulot.objects.get(nom="Sim")
        self.assertEqual(sim.chegara, D("2.5"))
        tahrir = reverse("ombor:mahsulot_tahrir", args=[sim.pk])
        self.assertContains(self.client.get(tahrir), 'name="chegara" value="2,5"')
        j = self.client.post(tahrir, {**maydonlar, "chegara": "-1"})
        self.assertContains(j, "Chiziq manfiy")
        self.client.post(tahrir, {**maydonlar, "chegara": ""})      # tahrirda bo'sh — o'chiradi
        sim.refresh_from_db()
        self.assertIsNone(sim.chegara)

    def test_kirimda_chiziq_yoqolmaydi(self):
        url = reverse("ombor:kirim", args=[self.m.pk])
        self.assertContains(self.client.get(url + "?oyna=1"), 'value="7,5"')
        self.client.post(url, {"miqdor": "1", "birlik": "metr"})
        self.assertEqual(self.yangila(), D("7.5"))
        self.client.post(url, {"miqdor": "1", "birlik": "metr", "chegara": ""})
        self.assertEqual(self.yangila(), D("7.5"))
        # Miqdor rulonda, chiziq baribir sotuv birligida (metr)
        self.client.post(url, {"miqdor": "1", "birlik": "rulon", "chegara": "20,5"})
        self.assertEqual((self.yangila(), self.m.qoldiq), (D("20.5"), D("152")))


class ToifaRoyxatTest(KirganTest):
    def setUp(self):
        super().setUp()
        for nom, qoldiq, chegara, valyuta in (
                ("Mix qizil", 2, 5, "som"), ("Mix sariq", 8, 5, "som"), ("Mix yashil", 9, 5, "dollar"),
                ("Mix yoq", 0, 5, "som"), ("Bolga chiziqsiz", 4, None, "som")):
            Mahsulot.objects.create(nom=nom, qoldiq=qoldiq, chegara=chegara, valyuta=valyuta)
        Mahsulot.objects.create(nom="Mix yashirin", qoldiq=1, chegara=5, faol=False)

    def och(self, **g):
        j = self.client.get(reverse("ombor:royxat"), g)
        return ([m.nom for m in j.context["mahsulotlar"]],
                {t["nom"]: t["soni"] for t in j.context["toifalar"]}, j)

    def test_toifa_va_sonlar(self):
        nomlar, sonlar, j = self.och()
        self.assertEqual(sonlar, {"": 5, "qizil": 1, "sariq": 1, "yashil": 1, "yoq": 1, "chiziqsiz": 1})
        for t in ("qizil", "sariq", "yashil", "yoq", "chiziqsiz"):
            self.assertContains(j, f'<tr class="bosiladi toifa-{t}"')
            self.assertEqual([n.split()[1] for n in self.och(toifa=t)[0]], [t])

    def test_boshqa_filtrlar_bilan(self):
        nomlar, sonlar, j = self.och(q="Mix", valyuta="som", toifa="qizil", kam="1")
        self.assertEqual(nomlar, ["Mix qizil"])
        self.assertEqual(sonlar, {"": 3, "qizil": 1, "sariq": 1, "yashil": 0, "yoq": 1, "chiziqsiz": 0})
        havola = {t["nom"]: t["satr"] for t in j.context["toifalar"]}
        self.assertEqual(havola["sariq"], "q=Mix&valyuta=som&kam=1&toifa=sariq")
        self.assertEqual(havola[""], "q=Mix&valyuta=som&kam=1")
        self.assertIn("toifa=qizil", j.context["qidiruv_satri"])     # sahifalash va Excel uchun
        self.assertContains(j, '<input type="hidden" name="toifa" value="qizil" form="ombor-filtr">')
        self.assertEqual(self.och(yashirilgan="1", toifa="qizil")[1]["qizil"], 2)

    def test_eski_havola_va_notanish_toifa(self):
        nomlar, _, j = self.och(tugagan="1")
        self.assertEqual((nomlar, j.context["qidiruv_satri"]), (["Mix yoq"], "toifa=yoq"))
        self.assertEqual(len(self.och(toifa="xato")[0]), 5)

    def test_excelga_ham_shu_toifa_tushadi(self):
        j = self.client.get(reverse("ombor:eksport"), {"toifa": "sariq"})
        varaq = load_workbook(BytesIO(b"".join(j) if j.streaming else j.content)).worksheets[0]
        matn = " ".join(str(v) for satr in varaq.iter_rows(values_only=True) for v in satr if v)
        self.assertIn("Mix sariq", matn)
        self.assertNotIn("Mix yashil", matn)
