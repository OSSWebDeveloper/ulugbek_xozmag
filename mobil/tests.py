"""Mobil kuzatuv: hisoblar sayt bilan bir xilmi, sahifalash, faqat GET, so'rovlar soni."""
from datetime import timedelta
from decimal import Decimal as D
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from config.akkaunt import MOBIL_GURUH
from config.sinov import KirganTest
from ombor.models import AiSorov, Mahsulot
from ombor.xizmat import Kurs
from qarz.models import Hudud, Qarz, Qarzdor, QarzQator, Tolov
from sotuv.foyda import hisobla
from sotuv.models import Sotuv, SotuvQator

from .templatetags.mobil import ai_pul, mayda, qisqa
from .urls import urlpatterns
from .views import SAHIFA, grafiklar, kunlik_tushum

NOMLAR = [p.name for p in urlpatterns if p.name != "parol"]      # parol: config/test_mobil_himoya.py


class Asos(KirganTest):
    def setUp(self):
        super().setUp()
        User = get_user_model()
        User.objects.get(username=self.LOGIN).groups.add(Group.objects.get_or_create(name=MOBIL_GURUH)[0])
        self.dokon = self.client_class()        # asosiy sayt bilan solishtirish uchun
        self.dokon.force_login(User.objects.create_user("dokon"))
        self.bugun = timezone.localdate()
        self.hudud = Hudud.objects.create(nom="Markaz")

    def ol(self, nom, **shart):
        return self.client.get(reverse(f"mobil:{nom}"), shart)

    def tovar(self, nom, **k):
        return Mahsulot.objects.create(nom=nom, **{"narx": 30000, "kelish_narxi": 20000, "qoldiq": 100, **k})

    def sotuv(self, jami, kun=0, qatorlar=(), **k):
        s = Sotuv.objects.create(**{"jami": jami, "yakunlangan": True, **k})
        for m, n in qatorlar:
            SotuvQator.objects.create(sotuv=s, mahsulot=m, miqdor=n)
        if kun:
            Sotuv.objects.filter(pk=s.pk).update(sana=timezone.now() - timedelta(days=kun))
        return s

    def qarzdor(self, ism, som=0, dollar=0, telefon=""):
        q = Qarzdor.objects.create(ism=ism, familiya="Sinov", hudud=self.hudud, telefon=telefon)
        Qarz.objects.create(qarzdor=q, jami=som, jami_dollar=dollar, yakunlangan=True)
        return q


class RuxsatTests(Asos):
    def test_faqat_get(self):
        for nom in NOMLAR:
            for usul in ("post", "put", "patch", "delete"):
                self.assertEqual(getattr(self.client, usul)(reverse(f"mobil:{nom}")).status_code, 403, (nom, usul))

    def test_login_kerak(self):
        self.client.logout()
        for nom in NOMLAR:
            r = self.ol(nom)
            self.assertEqual(r.status_code, 302, nom)
            self.assertIn(reverse("kirish"), r.url)


class BoshBazaTests(Asos):
    def test_hamma_sahifa_ochiladi(self):
        for nom in ("bosh", "ombor", "statistika", "qarzlar", "ai", "parollar"):
            self.assertEqual(self.ol(nom).status_code, 200, nom)
        for davr in ("kecha", "7", "30", "oy", "tanlov", "yo'q"):
            self.assertEqual(self.ol("statistika", davr=davr).status_code, 200, davr)

    def test_chegaradan_tashqari_sanalar(self):
        for dan, gacha in (("0001-01-01", "9999-12-31"), ("x", ""), ("2026-13-40", "0001-01-01")):
            r = self.ol("statistika", davr="tanlov", dan=dan, gacha=gacha)
            self.assertEqual(r.status_code, 200)
            self.assertLessEqual(r.context["dan"], r.context["gacha"])
        self.assertEqual(self.ol("foyda", dan="0001-01-01", gacha="9999-12-31", kurs="12000").status_code, 200)
        self.assertEqual(self.ol("foyda", dan="x", gacha="").status_code, 400)

    def test_notogri_sahifa_raqami(self):
        for page in ("0", "-1", "abc", "99999999999", "²"):
            self.assertEqual(self.ol("ombor", page=page).status_code, 200, page)


class TushumTests(Asos):
    def test_hisobot_bilan_bir_xil(self):
        self.sotuv(100, qaytarilgan_summa=25, jami_dollar=10)
        self.sotuv(70)
        self.sotuv(500, yakunlangan=False)
        self.sotuv(600, bekor_qilingan=True)
        self.sotuv(40, kun=1)
        hisobot = self.dokon.get(reverse("sotuv:hisobot")).context
        jami = self.ol("bosh").context["jami"]
        self.assertEqual((jami["som"], jami["dollar"], jami["soni"]),
                         (hisobot["jami_som"], hisobot["jami_dollar"], hisobot["soni"]))
        self.assertEqual((jami["som"], jami["dollar"], jami["soni"]), (145, 10, 2))

    def test_ortacha_har_valyutaga_alohida(self):
        self.sotuv(100)
        self.sotuv(0, jami_dollar=30)
        jami = self.ol("statistika").context["jami"]
        self.assertEqual((jami["som_ortacha"], jami["dollar_ortacha"], jami["soni"]), (100, 30, 2))

    def test_davrlar(self):
        for kun, summa in ((0, 1), (1, 10), (6, 100), (7, 1000), (29, 10000), (30, 100000)):
            self.sotuv(summa, kun=kun)
        for davr, kutilgan in (("bugun", 1), ("kecha", 10), ("7", 111), ("30", 11111)):
            self.assertEqual(self.ol("statistika", davr=davr).context["jami"]["som"], kutilgan, davr)
        k = self.bugun - timedelta(days=7)
        r = self.ol("statistika", davr="tanlov", dan=k.isoformat(), gacha=k.isoformat())
        self.assertEqual(r.context["jami"]["som"], 1000)

    def test_grafik_valyutalar_qoshilmaydi(self):
        self.sotuv(200, jami_dollar=5)
        self.sotuv(100, kun=2)
        som, dollar = self.ol("bosh").context["grafiklar"]
        self.assertEqual([u["qiymat"] for u in som["ustunlar"]], [0, 0, 0, 0, 100, 0, 200])
        self.assertEqual([u["foiz"] for u in som["ustunlar"]][-3:], ["50.0", "0.0", "100.0"])
        self.assertEqual(dollar["ustunlar"][-1]["qiymat"], 5)

    def test_uzun_davr_oylar_boyicha(self):
        self.sotuv(100)
        self.sotuv(50, kun=70)
        dan = self.bugun - timedelta(days=3000)
        g, = grafiklar(kunlik_tushum(dan, self.bugun), dan, self.bugun)
        self.assertTrue(g["oylik"])
        self.assertLessEqual(len(g["ustunlar"]), 4)     # birinchi savdodan boshlanadi
        self.assertEqual(sum(u["qiymat"] for u in g["ustunlar"]), 150)


class FoydaTests(Asos):
    def shart(self, **k):
        return {"dan": self.bugun.isoformat(), "gacha": self.bugun.isoformat(), **k}

    def test_sayt_hisobi_bilan_bir_xil(self):
        self.sotuv(60000, qatorlar=[(self.tovar("A"), 2), (self.tovar("B", kelish_narxi=None), 1)])
        h = hisobla(self.bugun, self.bugun, D("12000"))
        r = self.ol("foyda", **self.shart(kurs="12000"))
        self.assertEqual(r.context["foyda"], h["foyda"])
        self.assertContains(r, "1 xil tovar hisobga kirmadi")
        self.assertNotContains(r, "foizi")

    def test_kurssiz(self):
        self.assertContains(self.ol("foyda", **self.shart()), "Dollar kursi noma'lum")
        tovar = self.tovar("Dollarda olingan", kelish_narxi=1, kelish_valyutasi="dollar")
        self.sotuv(30000, kurs=11500, qatorlar=[(tovar, 1)])        # oxirgi qo'lda yozilgan kurs
        r = self.ol("foyda", **self.shart(kurs="NaN"))
        self.assertEqual(r.context["foyda"], 30000 - 11500)

    def test_sahifa_bankni_kutmaydi(self):
        with patch("ombor.markaziy_bank.bankdan_sora") as bank:
            self.ol("bosh")
            self.ol("statistika")
            self.ol("foyda", **self.shart(kurs="12000"))
        bank.assert_not_called()


class KopSotilganTests(Asos):
    def test_savdo_soni_qarz_va_qaytarish(self):
        a, b, c = self.tovar("A"), self.tovar("B"), self.tovar("C")
        self.sotuv(1, qatorlar=[(a, 500)])
        self.sotuv(1, qatorlar=[(b, 2)])
        qarz = Qarz.objects.create(qarzdor=self.qarzdor("Ali"), jami=1, yakunlangan=True)
        QarzQator.objects.create(qarz=qarz, mahsulot=b, miqdor=1)
        s = self.sotuv(1, qatorlar=[(c, 3)])
        s.qatorlar.update(qaytarilgan=3)
        top = self.ol("statistika").context["top"]
        self.assertEqual([(t["m"], t["savdo"], t["miqdor"]) for t in top], [(b, 2, 3), (a, 1, 500)])


class OmborTests(Asos):
    def test_sahifalash_hammasini_bir_martadan_beradi(self):
        for i in range(SAHIFA * 2 + 5):
            self.tovar(f"Tovar {i}")
        nomlar, manzil = [], reverse("mobil:ombor")
        while manzil:
            r = self.client.get(manzil + ("&" if "?" in manzil else "?") + "qism=qatorlar")
            nomlar += [m.pk for m in r.context["qatorlar"]]
            manzil = r.context["keyingi"] and reverse("mobil:ombor") + r.context["keyingi"]
        self.assertEqual(len(nomlar), SAHIFA * 2 + 5)
        self.assertEqual(len(set(nomlar)), len(nomlar))

    def test_qidiruv_va_toifa(self):
        m = self.tovar("Sement M400", qoldiq=2, chegara=5, shtrix_kod="4780000000017")
        self.tovar("Gips", qoldiq=0)
        for q in ("sement m400", m.kod, "4780000000017"):
            self.assertEqual([x.pk for x in self.ol("ombor", q=q).context["qatorlar"]], [m.pk], q)
        self.assertEqual([x.pk for x in self.ol("ombor", toifa="qizil").context["qatorlar"]], [m.pk])
        sonlar = self.ol("bosh").context["sonlar"]
        self.assertEqual((sonlar["qizil"], sonlar["yoq"]), (1, 1))

    def test_narxlar_oz_valyutasida(self):
        self.tovar("Kley", narx=43000, kelish_narxi=D("3.5"), kelish_valyutasi="dollar")
        r = self.ol("ombor")
        self.assertContains(r, "43 000 so&#x27;m")
        self.assertContains(r, "3,5 $")

    def test_nom_escape_qilinadi(self):
        self.tovar("<script>x</script>")
        self.assertNotContains(self.ol("ombor", q="<script>"), "<script>x")

    def test_sorovlar_soni_tovar_soniga_boglanmaydi(self):
        self.tovar("Birinchi")
        with self.assertNumQueries(7):      # seans, foydalanuvchi, mobil hisobmi, tovarlar, toifa sonlari, qo'ng'iroq (2)
            self._ol_seanssiz("ombor")
        for i in range(SAHIFA):
            self.tovar(f"Tovar {i}")
        with self.assertNumQueries(7):
            self._ol_seanssiz("ombor")

    def _ol_seanssiz(self, nom):
        # Seansni har so'rovda qayta yozish (SESSION_SAVE_EVERY_REQUEST) sanoqqa kirmasin
        with self.settings(SESSION_SAVE_EVERY_REQUEST=False):
            self.ol(nom)


class QarzlarTests(Asos):
    def test_tartib_jami_va_tolov(self):
        kam = self.qarzdor("Kam", som=100)
        kop = self.qarzdor("Kop", som=900)
        usd = self.qarzdor("Usd", dollar=50)
        yopgan = self.qarzdor("Yopgan", som=70)
        Tolov.objects.create(qarzdor=yopgan, summa=70)
        Tolov.objects.create(qarzdor=kop, summa=200)
        r = self.ol("qarzlar")
        self.assertEqual([o.pk for o in r.context["qatorlar"]], [kop.pk, kam.pk, usd.pk])
        self.assertEqual((r.context["jami_som"], r.context["jami_dollar"]), (800, 50))
        r = self.ol("qarzlar", tartib="dollar")
        self.assertEqual(r.context["qatorlar"][0].pk, usd.pk)
        self.assertEqual(self.ol("bosh").context["qarz_som"], 800)

    def test_faqat_dollar_qarzi(self):
        self.qarzdor("Kam", dollar=5)
        kop = self.qarzdor("Kop", dollar=50)
        self.assertEqual(self.ol("qarzlar").context["qatorlar"][0].pk, kop.pk)

    def test_qidiruv(self):
        ali = self.qarzdor("G'ulom", som=1, telefon="90 000 11 22")
        self.qarzdor("Vali", som=2, telefon="yo'q")
        for q in ("g’ulom", "sinov g'ul", "90000", "+998 90 000"[5:], "0011"):
            self.assertEqual([o.pk for o in self.ol("qarzlar", q=q).context["qatorlar"]], [ali.pk], q)
        self.assertEqual(len(self.ol("qarzlar", q="markaz").context["qatorlar"]), 2)
        r = self.ol("qarzlar")
        self.assertContains(r, 'href="tel:+998900001122"')
        self.assertEqual(r.content.count(b'href="tel:'), 1)

    def test_sahifalash(self):
        for i in range(SAHIFA + 3):
            self.qarzdor(f"Q{i}", som=i + 1)
        r = self.ol("qarzlar")
        self.assertEqual(len(r.context["qatorlar"]), SAHIFA)
        r = self.client.get(reverse("mobil:qarzlar") + r.context["keyingi"] + "&qism=qatorlar")
        self.assertEqual(len(r.context["qatorlar"]), 3)
        self.assertEqual(r.context["keyingi"], "")


class OmborPuliTests(Asos):
    def test_valyutalar_aralashmaydi(self):
        self.tovar("Bir", qoldiq=2)                                                     # 20000 dan olinib, 30000 dan sotiladi
        self.tovar("Dollarda olingan", qoldiq=3, kelish_narxi=2, kelish_valyutasi="dollar")
        self.tovar("Kelishi yo'q", qoldiq=1, kelish_narxi=None)
        self.tovar("Tugagan", qoldiq=0)
        self.assertContains(self.ol("statistika"), reverse("mobil:ombor_puli"))
        r = self.ol("ombor_puli", kurs="12000")
        self.assertEqual((r.context["kelish"]["som"], r.context["kelish"]["dollar"], r.context["sotish"]["som"]),
                         (40000, 6, 180000))
        self.assertContains(r, "1 ta tovarning kelish narxi")
        self.assertEqual((r.context["kelish_jami"], r.context["sotish_jami"]), (40000 + 6 * 12000, 180000))
        self.assertNotContains(r, "Siz yozgan kurs")

    def test_kursni_ozi_yozadi(self):
        self.tovar("Dollarda olingan", qoldiq=3, kelish_narxi=2, kelish_valyutasi="dollar")
        r = self.ol("ombor_puli", kurs="12500.5", ozi="1")
        self.assertEqual(r.context["kelish_jami"], 75003)
        self.assertContains(r, "Siz yozgan kurs")


class AiTests(Asos):
    def setUp(self):
        super().setUp()
        p = patch("mobil.ai.oxirgi_kurs", return_value=Kurs(D(12000), "sinov"))
        p.start()
        self.addCleanup(p.stop)

    def sorov(self, kun=0, narx="0.001", **k):
        return AiSorov.objects.create(**{"matn": "suv otkazmas", "kirish": 900, "chiqish": 100, "muddat": 1500,
                                         "topdi": True, "narx": narx and D(narx),
                                         "vaqt": timezone.now() - timedelta(days=kun), **k})

    def test_bosh_va_ochiq(self):
        r = self.ol("ai")
        self.assertContains(r, "AI hali ulanmagan")
        self.assertNotContains(r, "Kelajak prognozi")

    def test_jami_va_ortacha(self):
        self.sorov()
        self.sorov(kun=2, narx="0.003", topdi=False)
        self.sorov(kun=2, narx=None, kirish=0, chiqish=0, muddat=None, topdi=False)     # javob kelmagan
        self.sorov(kun=40)                                                               # davrdan tashqarida
        c = self.ol("ai", davr="7").context
        self.assertEqual((c["jami"]["soni"], c["token"], c["jami"]["pul"], c["jami"]["xato"]), (3, 2000, D("0.004"), 1))
        self.assertEqual((c["ortacha"]["narx"], c["ortacha"]["token"], c["ortacha"]["topdi"], c["ortacha"]["soniya"]),
                         (D("0.002"), 1000, 50, D("1.5")))
        self.assertEqual([(q["soni"], q["token"]) for q in c["kunlar"]], [(1, 1000), (2, 1000)])
        self.assertEqual(sum(u["qiymat"] for u in c["grafiklar"][0]["ustunlar"]), 48)
        self.assertEqual(self.ol("ai", davr="30").context["ortacha"]["kuniga"], D(3) / 30)
        AiSorov.objects.filter(vaqt__lt=timezone.now() - timedelta(days=30)).delete()
        self.assertEqual(self.ol("ai", davr="30").context["ortacha"]["kuniga"], 1)       # birinchi so'rovdan beri 3 kun

    def test_prognoz(self):
        self.sorov(kun=1)
        self.assertEqual(self.ol("ai").context["prognoz"], {"yana_kun": 2})
        self.sorov(kun=4, narx="0.003")
        self.sorov(narx="9")        # bugun tugamagan: o'rtachaga kirmaydi
        p = self.ol("ai").context["prognoz"]
        self.assertEqual((p["kunlar"], p["soni"], p["token"], p["narx"], p["kredit_kun"]),
                         (4, 15, 15000, D("0.03"), 5000))

    def test_tarifi_nomalum_ogohlantiradi(self):
        self.sorov(narx=None)
        self.assertContains(self.ol("ai"), "tarifi noma'lum")

    def test_kurssiz_dollarda(self):
        self.sorov()
        with patch("mobil.ai.oxirgi_kurs", return_value=None):
            r = self.ol("ai", davr="7")
        self.assertContains(r, "0,001 $")
        self.assertEqual(r.context["grafiklar"], [])

    def test_mayda_pul(self):
        for son, matn in (("0.00083", "0,0008"), ("1.234", "1,23"), ("10.44", "10,4"), ("1234.5", "1 235"), ("0", "0")):
            self.assertEqual(mayda(D(son)).replace("\xa0", " "), matn)
        self.assertEqual(ai_pul(None, 12000), "—")


class QisqaSonTests(TestCase):
    def test_qisqa(self):
        for son, matn in ((950, "950"), (350000, "350 ming"), (12400000, "12,4 mln"), (9999999999, "10 mlrd")):
            self.assertEqual(qisqa(D(son)), matn)
