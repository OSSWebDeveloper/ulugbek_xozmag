"""Pul va qoldiq hisobi: oxirgi qoldiq, takror to'lov, qaytarish, eskirgan forma."""
import json
import re
import uuid
from datetime import timedelta
from decimal import Decimal as D
from importlib import import_module
from unittest.mock import patch

from django.apps import apps
from django.contrib.auth import get_user_model
from django.contrib.messages import get_messages
from django.db import connection
from django.urls import reverse
from django.utils import timezone

from config.sinov import KirganTest
from ombor.models import Mahsulot
from qarz.models import Hudud, Qarz, Qarzdor
from sotuv.foyda import hisobla
from sotuv.models import Sotuv


class Asos(KirganTest):
    def setUp(self):
        super().setUp()
        self.kassir = get_user_model().objects.get(username=self.LOGIN)
        self.qarzdor = Qarzdor.objects.create(ism="Vali", familiya="Aliyev", hudud=Hudud.objects.create(nom="H"))

    def tovar(self, nom="Mix", qoldiq="100", narx="10000", **k):
        return Mahsulot.objects.create(nom=nom, qoldiq=D(qoldiq), narx=D(narx), **k)

    def post(self, nom, pk, /, **d):
        j = self.client.post(reverse(nom, args=[pk]), d)
        self.xabar = " ".join(str(x) for x in get_messages(j.wsgi_request))
        return j

    def chek(self, m, miqdor, jami, **k):
        s = Sotuv.objects.create(kassir=self.kassir)
        self.post("sotuv:qator_qoshish", s.pk, mahsulot=m.pk, miqdor=miqdor)
        self.post("sotuv:yakunlash", s.pk, jami=jami, **k)
        s.refresh_from_db()
        return s

    def qarz(self, m, miqdor, **k):
        q = Qarz.objects.create(kassir=self.kassir, qarzdor=self.qarzdor)
        self.post("qarz:qator_qoshish", q.pk, mahsulot=m.pk, miqdor=miqdor)
        self.post("qarz:qarz_yakunlash", q.pk, **k)
        q.refresh_from_db()
        return q

    def tolov(self, summa, valyuta="som", **k):
        return self.post("qarz:tolov_qoshish", self.qarzdor.pk, summa=summa, valyuta=valyuta, **k)


def bazadagi(m):
    with connection.cursor() as c:
        c.execute("SELECT qoldiq FROM ombor_mahsulot WHERE id = %s", [m.pk])
        return c.fetchone()[0]


class QoldiqAniqligiTest(Asos):
    def test_kasrli_tovar_oxirigacha_sotiladi(self):
        m = self.tovar(qoldiq="0.3", birlik="kg")
        self.chek(m, "0.1", "1000")
        self.assertEqual(bazadagi(m), 0.2)
        self.assertTrue(self.chek(m, "0.2", "2000").yakunlangan)
        self.assertEqual(bazadagi(m), 0)

    def test_oldin_buzilgan_qoldiq_ham_sotiladi_va_tuzatiladi(self):
        m = self.tovar(birlik="kg")
        buz = "UPDATE ombor_mahsulot SET qoldiq = 0.3 - 0.1 WHERE id = %s"
        with connection.cursor() as c:
            c.execute(buz, [m.pk])
        self.assertNotEqual(bazadagi(m), 0.2)
        self.post("ombor:qoldiq_tuzatish", m.pk, eski_qoldiq="0.200", qoldiq="5")
        self.assertEqual(bazadagi(m), 5)
        with connection.cursor() as c:
            c.execute(buz, [m.pk])
            c.execute(import_module("ombor.migrations.0025_qoldiq_aniq").Migration.operations[0].sql)
        self.assertEqual(bazadagi(m), 0.2)


class TahrirTest(Asos):
    def forma(self, m):
        f = self.client.get(reverse("ombor:mahsulot_tahrir", args=[m.pk])).context["form"]
        d = {n: "" if f[n].value() is None else f[n].value() for n in f.fields if n != "birlik_ozgaradi"}
        return {**d, "faol": "on"}

    def test_narx_saqlansa_oradagi_sotuv_yoqolmaydi(self):
        m = self.tovar()
        d = self.forma(m)
        self.chek(m, "30", "300000")
        self.post("ombor:mahsulot_tahrir", m.pk, **{**d, "narx": "11000"})
        m.refresh_from_db()
        self.assertEqual((m.qoldiq, m.narx), (70, 11000))
        self.assertFalse(m.harakatlar.filter(tur="tuzatish").exists())

    def test_eskirgan_qoldiq_ustiga_yozilmaydi(self):
        m = self.tovar()
        d = self.forma(m)
        self.chek(m, "30", "300000")
        j = self.post("ombor:mahsulot_tahrir", m.pk, **{**d, "qoldiq": "90"})
        self.assertContains(j, "Qoldiq bu orada o&#x27;zgardi: hozir 70")
        m.refresh_from_db()
        self.assertEqual(m.qoldiq, 70)

    def test_qoldiqni_ozgartirish_ishlayveradi(self):
        m = self.tovar()
        self.post("ombor:mahsulot_tahrir", m.pk, **{**self.forma(m), "qoldiq": "90"})
        m.refresh_from_db()
        self.assertEqual(m.qoldiq, 90)
        self.assertEqual(m.harakatlar.get().miqdor, -10)


class TolovTest(Asos):
    def test_bir_forma_ikki_marta_yozilmaydi(self):
        self.qarz(self.tovar(), "10", jami="100000")
        sahifa = self.client.get(reverse("qarz:qarzdor_karta", args=[self.qarzdor.pk])).content.decode()
        self.assertIn("data-bir-marta", sahifa[sahifa.index("/tolov/"):][:40])
        kalit = re.search(r'name="kalit" value="([^"]+)"', sahifa).group(1)
        self.tolov("30000", kalit=kalit)
        self.tolov("30000", kalit=kalit)
        self.assertIn("allaqachon yozilgan", self.xabar)
        self.assertEqual(self.qarzdor.balans, 70000)
        self.tolov("30000", kalit=uuid.uuid4())     # haqiqiy ikkinchi to'lov
        self.assertEqual(self.qarzdor.balans, 40000)

    def test_dollar_yaxlitlanmaydi(self):
        self.qarz(self.tovar(valyuta="dollar", narx="1"), "1", jami_dollar="10.50", kurs="12000")
        self.tolov("5", "dollar")
        self.assertIn("qarzi 5,5.", self.xabar)
        self.tolov("5.6", "dollar")
        self.assertIn("qarzi 5,5.", self.xabar)
        self.tolov("0.3", "dollar")
        self.assertContains(self.client.get(reverse("qarz:qarzdor_karta", args=[self.qarzdor.pk])), "<b>0,3</b>")

    def test_yopilgan_kun_savdosi(self):
        m = self.tovar(kelish_narxi=D("6000"))
        q = Qarz.objects.create(kassir=self.kassir, qarzdor=self.qarzdor)
        Qarz.objects.filter(pk=q.pk).update(sana=timezone.now() - timedelta(days=1))
        self.post("qarz:qator_qoshish", q.pk, mahsulot=m.pk, miqdor="10")
        self.post("qarz:qarz_yakunlash", q.pk, jami="100000")
        bugun = timezone.localdate()
        self.assertEqual(hisobla(bugun, bugun, D(12000))["foyda"], 40000)


class QaytarishTest(Asos):
    def test_tolangan_qarzdan_qaytsa_balans_manfiy_bolmaydi(self):
        q = self.qarz(self.tovar(), "10", jami="100000")
        self.tolov("100000")
        self.post("qarz:qator_qaytarish", q.qatorlar.get().pk, miqdor="5", summa="50000")
        self.assertIn("qo'lga qaytarildi: 50 000 so'm", self.xabar)
        self.assertEqual(self.qarzdor.balans, 0)
        self.assertEqual(q.oldindan, 0)
        self.qarz(self.tovar("B"), "8", jami="80000")
        self.assertEqual(self.qarzdor.balans, 80000)

    def test_qisman_tolangan_qarz(self):
        q = self.qarz(self.tovar(), "10", jami="100000")
        self.tolov("70000")
        self.post("qarz:qator_qaytarish", q.qatorlar.get().pk, miqdor="5", summa="50000")
        self.assertIn("qo'lga qaytarildi: 20 000 so'm", self.xabar)
        self.assertEqual(self.qarzdor.balans, 0)
        qaytgan = self.qarzdor.tolovlar.get(summa__lt=0)
        self.post("qarz:tolov_ochirish", qaytgan.pk)
        self.assertEqual(self.qarzdor.balans, 0)

    def test_tolanmagan_qarz_oldingidek_kamayadi(self):
        q = self.qarz(self.tovar(), "10", jami="100000")
        self.post("qarz:qator_qaytarish", q.qatorlar.get().pk, miqdor="5", summa="50000")
        self.assertEqual((self.qarzdor.balans, self.qarzdor.tolovlar.count()), (50000, 0))

    def test_qarzi_tolangan_chek_toliq_qaytadi(self):
        m = self.tovar()
        s = self.chek(m, "10", "100000", qarzdor=self.qarzdor.pk, tolandi="60000")
        self.tolov("40000")
        self.post("sotuv:qaytarish", s.qatorlar.get().pk, miqdor="10", summa="100000")
        self.assertIn("Qo'lga qaytarildi: 100 000 so'm", self.xabar)
        s.refresh_from_db()
        m.refresh_from_db()
        self.assertEqual((s.sof_jami, s.qarz.sof_jami, self.qarzdor.balans, m.qoldiq), (0, 0, 0, 100))

    def test_chek_summasidan_kop_qaytmaydi(self):
        s = self.chek(self.tovar(), "10", "100000", qarzdor=self.qarzdor.pk, tolandi="60000")
        self.post("sotuv:qaytarish", s.qatorlar.get().pk, miqdor="10", summa="100001")
        self.assertIn("ko'p bo'lmasin", self.xabar)

    def test_narxidan_kop_pul_tasdiq_soraydi(self):
        for nom, qator in (("sotuv:qaytarish", self.chek(self.tovar(), "10", "100000").qatorlar.get()),
                           ("qarz:qator_qaytarish", self.qarz(self.tovar("B"), "10", jami="100000").qatorlar.get())):
            d = {"miqdor": "1", "summa": "100000"}
            j = self.post(nom, qator.pk, **d)
            self.assertContains(j, "narxi 10 000 so&#x27;m, siz 100 000 so&#x27;m qaytaryapsiz")
            qator.refresh_from_db()
            self.assertEqual(qator.qaytarilgan, 0)
            tasdiq = j.context["tasdiq"]
            # Tasdiqdan keyin summa o'zgarsa yana so'raladi
            self.assertEqual(self.post(nom, qator.pk, **{**d, "summa": "90000"}, tasdiq=tasdiq).status_code, 200)
            self.assertEqual(self.post(nom, qator.pk, **d, tasdiq=tasdiq).status_code, 302)
            qator.refresh_from_db()
            self.assertEqual(qator.qaytarilgan, 1)

    def test_dollarlik_tovar_somda_qaytsa_kurs_bilan_solishtiriladi(self):
        m = self.tovar(valyuta="dollar", narx="10")
        s = self.chek(m, "5", "600000", kurs="12000")
        self.assertEqual(self.post("sotuv:qaytarish", s.qatorlar.get().pk, miqdor="1", summa="120000").status_code, 302)
        self.assertEqual(self.post("sotuv:qaytarish", s.qatorlar.get().pk, miqdor="1", summa="130000").status_code, 200)


class QismanQaytishTest(Asos):
    """20 qopdan 10 tasi qaytdi: chek ochiq qoladi, qolgani hamma joyda ko'rinadi."""

    HOLAT = "10 qop qaytdi, mijozda 10 qop qoldi"

    def setUp(self):
        super().setUp()
        self.m = self.tovar("Sement", birlik="qop")
        self.s = self.chek(self.m, "20", "200000")
        self.q = self.s.qatorlar.get()
        self.d = {"miqdor": "10", "summa": "100000", "eski_qaytarilgan": "0.000"}

    def holat(self):
        for x in (self.m, self.s, self.q):
            x.refresh_from_db()
        return self.m.qoldiq, self.q.qaytarilgan, self.s.sof_jami

    def test_chek_yopilmaydi_va_qayta_skanerda_qolgani_chiqadi(self):
        from sotuv.chek import kod, malumot
        self.post("sotuv:qaytarish", self.q.pk, **self.d)
        self.assertIn(f"Sement: {self.HOLAT}", self.xabar)
        self.assertEqual(self.holat(), (90, 10, 100000))
        j = self.client.get(reverse("sotuv:chek_izla"), {"k": kod(self.s.pk)}, follow=True)
        self.assertContains(j, f"Sement: {self.HOLAT}")
        self.assertContains(j, reverse("sotuv:qaytarish", args=[self.q.pk]))       # yana qaytarsa bo'ladi
        self.assertContains(self.client.get(reverse("sotuv:royxat")), self.HOLAT)
        bosma = [(b.get("text"), b.get("right")) for b in malumot(self.s)["blocks"]]
        self.assertIn(("Qaytdi: 10 qop", "Mijozda: 10 qop"), bosma)
        self.assertIn(("Qaytarilgan pul", "100 000 so'm"), bosma)

    def test_qolgani_ham_qaytsa_hammasi_qaytdi(self):
        self.post("sotuv:qaytarish", self.q.pk, **self.d)
        self.post("sotuv:qaytarish", self.q.pk, **{**self.d, "eski_qaytarilgan": "10.000"})
        self.assertIn("hammasi qaytdi (20 qop)", self.xabar)
        self.assertEqual(self.holat(), (100, 20, 0))

    def test_takror_sorov_ikki_marta_qaytarmaydi(self):
        sahifa = self.client.get(reverse("sotuv:qaytarish", args=[self.q.pk]))
        self.assertContains(sahifa, 'name="eski_qaytarilgan" value="0.000"')
        for _ in "ab":
            self.post("sotuv:qaytarish", self.q.pk, **self.d)
        self.assertIn(f"allaqachon yozilgan — Sement: {self.HOLAT}", self.xabar)
        self.assertEqual(self.holat(), (90, 10, 100000))

    def test_qarzda_ham_shunday(self):
        q = self.qarz(self.tovar("B", birlik="qop"), "20", jami="200000").qatorlar.get()
        for _ in "ab":
            self.post("qarz:qator_qaytarish", q.pk, **self.d)
        self.assertIn(self.HOLAT, self.xabar)
        self.assertEqual(self.qarzdor.balans, 100000)
        self.assertContains(self.client.get(reverse("qarz:qarzdor_karta", args=[self.qarzdor.pk])), self.HOLAT)

    def test_summa_yozilmasa_tasdiq_soraydi(self):
        d = {**self.d, "summa": ""}
        j = self.post("sotuv:qaytarish", self.q.pk, **d)
        self.assertContains(j, "Qaytariladigan pul yozilmagan")
        self.assertEqual(self.holat(), (80, 0, 200000))
        self.post("sotuv:qaytarish", self.q.pk, **d, tasdiq=j.context["tasdiq"])
        self.assertEqual(self.holat(), (90, 10, 200000))


class NotogriSonTest(Asos):
    def test_miqdor(self):
        s = Sotuv.objects.create(kassir=self.kassir)
        m = self.tovar()
        for v in ("NaN", "Infinity", "-Infinity", "0.0004", "1e30", "abc"):
            self.assertEqual(self.post("sotuv:qator_qoshish", s.pk, mahsulot=m.pk, miqdor=v).status_code, 302, v)
            self.assertFalse(s.qatorlar.exists(), v)
        self.post("sotuv:qator_qoshish", s.pk, mahsulot=m.pk, miqdor="1,5")
        self.assertEqual(s.qatorlar.get().miqdor, D("1.5"))
        for v in ("NaN", "Infinity", "1e30"):
            for maydon in ("jami", "jami_dollar", "kurs"):
                self.post("sotuv:yakunlash", s.pk, **{"jami": "1000", "jami_dollar": "1", "kurs": "12000", maydon: v})
                s.refresh_from_db()
                self.assertFalse(s.yakunlangan, (maydon, v))

    def test_yashirilgan_tovar_savatga_tushmaydi(self):
        s = Sotuv.objects.create(kassir=self.kassir)
        self.post("sotuv:qator_qoshish", s.pk, mahsulot=self.tovar(faol=False).pk, miqdor="1")
        self.assertIn("yashirilgan", self.xabar)
        self.assertFalse(s.qatorlar.exists())


class KirimTakroriTest(Asos):
    def test_bir_forma_bir_marta_ikkinchisi_ogohlantiradi(self):
        m = self.tovar()
        kalit = self.client.get(reverse("ombor:kirim", args=[m.pk]), {"oyna": "1"}).context["form"]["kalit"].value()
        for _ in "ab":
            self.post("ombor:kirim", m.pk, miqdor="10", kalit=kalit)
        self.assertIn("allaqachon yozilgan", self.xabar)
        m.refresh_from_db()
        self.assertEqual(m.qoldiq, 110)
        # Yangi formadan yana shuncha kirim: to'silmaydi, faqat ogohlantiriladi
        self.post("ombor:kirim", m.pk, miqdor="10", kalit=uuid.uuid4())
        self.assertIn("da ham +10 dona kirim qilingan", self.xabar)
        m.refresh_from_db()
        self.assertEqual(m.qoldiq, 120)
        self.post("ombor:kirim", m.pk, miqdor="7", kalit=uuid.uuid4())     # boshqa son — odatiy hol
        self.assertEqual(self.xabar.count("da ham"), 1)

    def test_kirimda_standart_tanlov_sotuv_birligi(self):
        """«10» yozib yuborilsa 10 kg tushadi, 10 pachka (270 kg) emas; pachkani xodim o'zi tanlaydi."""
        m = self.tovar(birlik="kg", olish_birligi="pachka", olish_miqdori=D("27"), qoldiq="0")
        forma = self.client.get(reverse("ombor:kirim", args=[m.pk]), {"oyna": "1"}).context["form"]
        self.assertEqual(forma["birlik"].value(), "kg")
        for birlik, qoldiq in (("kg", 10), ("pachka", 280)):
            self.post("ombor:kirim", m.pk, miqdor="10", birlik=birlik, kalit=uuid.uuid4())
            m.refresh_from_db()
            self.assertEqual(m.qoldiq, qoldiq)


class OlishBirligiMigratsiyaTest(Asos):
    def test_faqat_mos_va_bosh_tovarga_yoziladi(self):
        mig = import_module("ombor.migrations.0027_olish_birligi")
        k = {"birlik": "kg", "qoldiq": "5", "narx": "32000"}
        mos, nomi, birligi, bor = (self.tovar(nom, kod=kod, **{**k, **b}) for nom, kod, b in (
            ("shefir  Shurub 40", "0001", {}), ("Boshqa tovar", "0002", {}), ("Mix", "0003", {"birlik": "dona"}),
            ("Sim", "0004", {"olish_birligi": "rulon", "olish_miqdori": D("100")})))
        royxat = [["0001", mig.izi("shefir shurub 40", "kg"), "pachka", "27"], ["0002", mig.izi("Mix", "kg"), "pachka", "9"],
                  ["0003", mig.izi("Mix", "kg"), "pachka", "9"], ["0004", mig.izi("Sim", "kg"), "pachka", "9"]]
        with patch.object(mig, "ROYXAT") as fayl:
            fayl.read_text.return_value = json.dumps(royxat)
            mig.yoz(apps, None)
        for m, kutilgan in ((mos, ("pachka", 27)), (nomi, ("", 1)), (birligi, ("", 1)), (bor, ("rulon", 100))):
            m.refresh_from_db()
            self.assertEqual((m.olish_birligi, m.olish_miqdori), kutilgan, m.nom)
            self.assertEqual((m.qoldiq, m.narx), (5, 32000))
