"""«Sof foyda» hisobi: valyuta, qarz, qaytarish, qadoq narxi va shubhali narxlar."""
from datetime import timedelta
from decimal import Decimal as D

from django.urls import reverse
from django.utils import timezone

from config.sinov import KirganTest
from ombor.models import Mahsulot
from qarz.models import Hudud, Qarz, Qarzdor, QarzQator, Tolov
from qarz.sms_hisobot import ombor_puli
from sotuv.foyda import hisobla
from sotuv.models import Sotuv, SotuvQator

KURS = D("12000")


class FoydaTests(KirganTest):
    def setUp(self):
        super().setUp()
        self.bugun = timezone.localdate()
        self.som = self.tovar("Bolg'a", narx=30000, kelish_narxi=20000, kelish_valyutasi="som")
        self.usd = self.tovar("Kley", narx=43000, kelish_narxi=3, kelish_valyutasi="dollar")
        self.qarzdor = Qarzdor.objects.create(
            ism="A", familiya="B", hudud=Hudud.objects.create(nom="Sinov hududi"))

    def tovar(self, nom, **k):
        return Mahsulot.objects.create(nom=nom, qoldiq=100, **k)

    def sotuv(self, qatorlar, jami, **k):
        s = Sotuv.objects.create(jami=jami, yakunlangan=True, **k)
        for m, n in qatorlar:
            SotuvQator.objects.create(sotuv=s, mahsulot=m, miqdor=n)
        return s

    def hisob(self, dan=None, gacha=None, kurs=KURS):
        return hisobla(dan or self.bugun, gacha or self.bugun, kurs)

    def test_som_va_dollar_kelishi(self):
        self.sotuv([(self.som, 2), (self.usd, 1)], 100000)      # 103 000 dan savdolashilgan
        h = self.hisob()
        self.assertEqual((h["tushum"], h["tannarx"], h["foyda"]), (100000, 76000, 24000))
        self.assertEqual(self.hisob(kurs=D("13000"))["foyda"], 21000)

    def test_dollarda_olingan_pul(self):
        self.sotuv([(self.usd, 1)], 7000, jami_dollar=3)
        self.assertEqual(self.hisob()["foyda"], 7000)

    def test_qarzga_qolgani_kiradi_undiruv_kirmaydi(self):
        s = self.sotuv([(self.som, 1)], 10000)
        Qarz.objects.create(qarzdor=self.qarzdor, sotuv=s, jami=20000, yakunlangan=True)
        Tolov.objects.create(qarzdor=self.qarzdor, summa=20000)
        self.assertEqual(self.hisob()["foyda"], 10000)

    def test_alohida_qarz_kiradi_eski_balans_kirmaydi(self):
        q = Qarz.objects.create(qarzdor=self.qarzdor, jami=60000, yakunlangan=True)
        for _ in range(2):
            QarzQator.objects.create(qarz=q, mahsulot=self.som, miqdor=1)
        Qarz.objects.create(qarzdor=self.qarzdor, jami=900000, yakunlangan=True)   # Excel balansi
        h = self.hisob()
        self.assertEqual((h["cheklar"], h["tushum"], h["foyda"]), (1, 60000, 20000))

    def test_qaytarish(self):
        s = self.sotuv([(self.som, 3)], 90000, qaytarilgan_summa=30000)
        s.qatorlar.update(qaytarilgan=1)
        self.assertEqual(self.hisob()["foyda"], 20000)
        s.qatorlar.update(qaytarilgan=3)
        Sotuv.objects.update(qaytarilgan_summa=90000)
        h = self.hisob()
        self.assertEqual((h["foyda"], h["foiz"]), (0, None))

    def test_ochiq_bekor_va_boshqa_kun(self):
        self.sotuv([(self.som, 1)], 30000, bekor_qilingan=True)
        ochiq = self.sotuv([(self.som, 1)], 30000)
        Sotuv.objects.filter(pk=ochiq.pk).update(yakunlangan=False)
        kecha = self.sotuv([(self.som, 1)], 30000)
        Sotuv.objects.filter(pk=kecha.pk).update(sana=timezone.now() - timedelta(days=1))
        self.assertEqual(self.hisob()["cheklar"], 0)
        self.assertEqual(self.hisob(dan=self.bugun - timedelta(days=1))["foyda"], 10000)

    def test_qadoq_narxi_bolinadi(self):
        kabel = self.tovar("Kabel", birlik="metr", olish_birligi="rulon", olish_miqdori=250,
                           narx=5500, kelish_narxi=1000000, kelish_valyutasi="som")
        self.sotuv([(kabel, 10)], 55000)
        h = self.hisob()
        self.assertEqual((h["tannarx"], h["foyda"], h["qadoqli_soni"]), (40000, 15000, 1))

    def test_sotuv_narxi_yoq_qadoqli_tovar_chiqariladi(self):
        """270 000 butun pachkaniki (27 kg) bo'lsa ham 1 kg niki deb olinib, foyda katta minus chiqardi."""
        qum = self.tovar("Qum", birlik="kg", olish_birligi="pachka", olish_miqdori=27,
                         narx=0, kelish_narxi=270000, kelish_valyutasi="som")
        self.sotuv([(qum, 10)], 120000)
        self.sotuv([(self.som, 1), (qum, 1)], 42000)
        h = self.hisob()
        self.assertEqual((h["tushum"], h["foyda"], h["chiqarilgan"]), (30000, 10000, 132000))
        self.assertEqual(h["kirmagan_soni"], 1)
        self.assertIn("sotuv narxi", h["kirmagan"][0][1])
        # Ombor puli (egasining SMS i) ham 100 kg ni 270 000 dan hisoblamasin
        pul = ombor_puli(KURS)
        self.assertEqual((pul["kelish"]["som"], pul["kirmagan"]), (2000000, 1))
        # Qatorning o'zida narx yozilgan bo'lsa odatdagidek bo'linadi
        SotuvQator.objects.filter(mahsulot=qum).update(narx=12000)
        h = self.hisob()
        self.assertEqual((h["tushum"], h["tannarx"], h["kirmagan_soni"]), (162000, 130000, 0))

    def test_sotuv_narxi_yoq_bir_birlikli_tovar_avvalgidek(self):
        mix = self.tovar("Mix", narx=0, kelish_narxi=8000, kelish_valyutasi="som")
        self.sotuv([(mix, 2)], 20000)
        h = self.hisob()
        self.assertEqual((h["tushum"], h["foyda"], h["kirmagan_soni"]), (20000, 4000, 0))

    def test_narxi_yoq_yoki_shubhali_tovar_chiqariladi(self):
        yoq = self.tovar("Narxsiz", narx=30000)
        shubhali = self.tovar("Shubhali", narx=30000, kelish_narxi=500000, kelish_valyutasi="som")
        self.sotuv([(self.som, 1), (yoq, 1), (shubhali, 1)], 90000)
        h = self.hisob()
        self.assertEqual((h["tushum"], h["foyda"], h["chiqarilgan"]), (30000, 10000, 60000))
        self.assertEqual(h["kirmagan_soni"], 2)
        kun = self.bugun.isoformat()
        r = self.client.get(reverse("sotuv:hisobot_foyda"), {"dan": kun, "gacha": kun, "kurs": "12000"})
        self.assertContains(r, reverse("ombor:mahsulot_tahrir", args=[yoq.pk]))

    def test_narxi_umuman_yoq_tovar_tushumga_kirmaydi(self):
        """Na sotuv, na kelish narxi bor tovarning puli foydaga qo'shilmaydi."""
        nomsiz = self.tovar("Nomsiz", narx=0)
        self.sotuv([(self.som, 1), (nomsiz, 1)], 510000)
        h = self.hisob()
        self.assertEqual((h["tushum"], h["foyda"], h["chiqarilgan"]), (30000, 10000, 480000))
        self.assertEqual(h["kirmagan_soni"], 1)
        Sotuv.objects.all().delete()
        self.sotuv([(nomsiz, 1)], 500000)
        h = self.hisob()
        self.assertEqual((h["tushum"], h["foyda"], h["chiqarilgan"]), (0, 0, 500000))

    def test_narxsiz_tovarli_chekda_savdolashish(self):
        nomsiz = self.tovar("Nomsiz", narx=0)
        self.sotuv([(self.som, 1), (nomsiz, 1)], 25000)
        h = self.hisob()
        self.assertEqual((h["tushum"], h["foyda"], h["chiqarilgan"]), (25000, 5000, 0))

    def test_narxsiz_va_narxli_chiqarilgan_tovar_birga(self):
        """Narxlilar orasida nisbat saqlanadi, ortig'i narxsiz tovarga ketadi."""
        nomsiz = self.tovar("Nomsiz", narx=0)
        yoq = self.tovar("Kelishsiz", narx=30000)
        qatorlar = [(self.som, 1), (yoq, 1), (nomsiz, 1)]
        self.sotuv(qatorlar, 500000)
        h = self.hisob()
        self.assertEqual((h["tushum"], h["foyda"], h["chiqarilgan"]), (30000, 10000, 470000))
        Sotuv.objects.all().delete()
        self.sotuv(qatorlar, 50000)
        h = self.hisob()
        self.assertEqual((h["tushum"], h["foyda"], h["chiqarilgan"]), (25000, 5000, 25000))

    def test_qaytgan_narxsiz_tovar_hisobga_tasir_qilmaydi(self):
        nomsiz = self.tovar("Nomsiz", narx=0)
        s = self.sotuv([(self.som, 1), (nomsiz, 1)], 50000)
        s.qatorlar.filter(mahsulot=nomsiz).update(qaytarilgan=1)
        h = self.hisob()
        self.assertEqual((h["tushum"], h["foyda"], h["chiqarilgan"]), (50000, 30000, 0))

    def test_biroz_zararga_sotish_yashirilmaydi(self):
        m = self.tovar("Arzon", narx=18000, kelish_narxi=20000, kelish_valyutasi="som")
        self.sotuv([(m, 1)], 18000)
        self.assertEqual(self.hisob()["foyda"], -2000)

    def test_oyna_va_javob(self):
        self.sotuv([(self.som, 1)], 30000, kurs=11900)
        r = self.client.get(reverse("sotuv:hisobot"))
        self.assertContains(r, 'id="foyda-oyna"')
        self.assertContains(r, 'value="%s"' % self.bugun.isoformat())
        self.assertContains(r, 'value="11 900"')
        url = reverse("sotuv:hisobot_foyda")
        kun = self.bugun.isoformat()
        r = self.client.get(url, {"dan": kun, "gacha": kun, "kurs": "12 058"})
        self.assertContains(r, "10 000 so'm")
        for xato in ({"kurs": "0"}, {"kurs": ""}, {"kurs": "abc"}, {"kurs": "NaN"}, {"kurs": "Infinity"}, {"kurs": "1e99"},
                     {"dan": "x"}):
            r = self.client.get(url, {"dan": kun, "gacha": kun, "kurs": "12000", **xato})
            self.assertEqual(r.status_code, 400, xato)
        self.client.logout()
        self.assertEqual(self.client.get(url).status_code, 302)
