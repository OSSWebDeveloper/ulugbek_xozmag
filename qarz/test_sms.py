"""Qarzdorlarga oylik SMS (qarz/sms.py): kimga, qachon va ikki marta bormasligi."""
import hashlib
import json
import tempfile
from datetime import datetime, timedelta
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import Client, SimpleTestCase, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from config import brend
from ombor.models import Valyuta

from . import sms
from .models import Hudud, Qarz, Qarzdor, SmsTelefon, SmsXabar, Tolov

GSM7 = set("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789 '.,()/-$!")


def vaqt(yil, oy, kun, soat=10, daq=0):
    return timezone.make_aware(datetime(yil, oy, kun, soat, daq))


class MatnTest(SimpleTestCase):
    def test_telefon_raqami(self):
        for kirish, chiqish in [
            ("+998 90 123-45-67", "+998901234567"), ("901234567", "+998901234567"),
            ("998901234567", "+998901234567"), ("(90) 123 45 67", "+998901234567"),
            ("12345, 93 555 44 33", "+998935554433"), ("901234567/935554433", "+998901234567"),
            ("", ""), (None, ""), ("1234567", ""), ("+7 912 345 67 89", ""),
        ]:
            self.assertEqual(sms.telefon_raqami(kirish), chiqish, kirish)

    def test_harflar(self):
        self.assertEqual(sms.sms_harf("Ўктам Ғаниев"), "O'ktam G'aniev")
        self.assertEqual(sms.sms_harf("Шавкат  Чориев"), "Shavkat Choriev")
        self.assertEqual(sms.sms_harf("O‘tkir Gʻayrat"), "O'tkir G'ayrat")

    def test_matn_bitta_smsga_sigadi(self):
        q = Qarzdor(ism="Щ" * 60, familiya="Ғ" * 60)
        matn = sms.xabar_matni(q, Decimal("999999999999.50"), Decimal("9999999.25"))
        self.assertLessEqual(len(matn), 160)
        self.assertLessEqual(set(matn), GSM7)

    def test_matn(self):
        q = Qarzdor(ism="Vali", familiya="Aliyev")
        self.assertEqual(
            sms.xabar_matni(q, Decimal("550000"), Decimal("20.50")),
            f"Hurmatli Aliyev Vali, {brend.SMS_DOKON}dan qarzingiz 550 000 so'm va 20.50 $. "
            "Iltimos, qarzingizni to'lang.")
        self.assertNotIn("$", sms.xabar_matni(q, Decimal("550000"), Decimal("0")))

    def test_oyna_va_keyingi_sana(self):
        for v, ochiq, keyingi in [
            (vaqt(2027, 1, 2, 12), False, "2027-01-03"), (vaqt(2027, 1, 3, 9, 59), False, "2027-01-03"),
            (vaqt(2027, 1, 3, 10), True, "2027-01-03"), (vaqt(2027, 1, 5, 19, 59), True, "2027-01-03"),
            (vaqt(2027, 1, 5, 20), False, "2027-02-03"), (vaqt(2026, 12, 23), False, "2027-01-03"),
            (vaqt(2027, 1, 31), False, "2027-02-03"),
        ]:
            self.assertEqual((sms.oyna_ochiq(v), sms.keyingi_sana(v).isoformat()), (ochiq, keyingi), v)


class SmsAsos(TestCase):
    """Vaqti to'xtatilgan, telefoni tanlangan holat (sinovlarsiz)."""

    kalit = "a" * 64

    def setUp(self):
        papka = tempfile.TemporaryDirectory()
        self.addCleanup(papka.cleanup)
        self.fayl = Path(papka.name) / ".sms_telefon"
        soz = override_settings(MALUMOT_DIR=Path(papka.name))
        soz.enable()
        self.addCleanup(soz.disable)
        self.hudud = Hudud.objects.create(nom="Hudud 1")
        self.soat = vaqt(2027, 1, 3)
        p = patch("django.utils.timezone.now", side_effect=lambda: self.soat)
        p.start()
        self.addCleanup(p.stop)
        self.tanla(self.kalit)

    def tanla(self, kalit):
        self.kalit = kalit
        self.fayl.write_text(hashlib.sha256(kalit.encode()).hexdigest()[:16] + "\n")

    def post(self, nom, tana=None, kalit=None):
        return Client().post(reverse("qarz:sms_" + nom), json.dumps(tana or {}),
                             content_type="application/json",
                             HTTP_AUTHORIZATION="Bearer " + (kalit or self.kalit))

    def navbat(self):
        j = self.post("navbat")
        self.assertEqual(j.status_code, 200)
        return j.json()

    def natija(self, x, holat="jonatildi", xato=""):
        j = self.post("natija", {"natijalar": [
            {"id": x["id"], "urinish": x["urinish"], "holat": holat, "xato": xato}]})
        self.assertEqual(j.status_code, 200)

    def qarzdor(self, ism="Vali", telefon="901234567", som=100000, dollar=0):
        q = Qarzdor.objects.create(ism=ism, familiya="Aliyev", telefon=telefon, hudud=self.hudud)
        Qarz.objects.create(qarzdor=q, jami=som, jami_dollar=dollar, yakunlangan=True)
        return q

    def ulan(self, harf, agent):
        agent = agent.replace(brend.SMS_ILOVA, brend.SMS_ILOVA)     # boshqa do'konda ilovaning nomi boshqa
        return Client().post(reverse("qarz:sms_ulash"), "{}", content_type="application/json",
                             HTTP_AUTHORIZATION="Bearer " + harf * 64, HTTP_USER_AGENT=agent)

    def kir(self):
        self.client.force_login(get_user_model().objects.create_user("xodim", password="x"))


class SmsTest(SmsAsos):
    def test_tanlanmagan_telefon_hech_narsa_olmaydi(self):
        self.qarzdor("Maxfiy")
        for kalit in ("b" * 64, "ў", "A" * 64, "qisqa"):
            for nom in ("ulash", "navbat", "natija"):
                j = self.post(nom, kalit=kalit)
                self.assertEqual((j.status_code, j.json()), (403, {"xato": "Bu telefon tanlanmagan."}))
        for ichi in (None, "", "qisqa", "z" * 16):  # fayl yo'q yoki buzuq — hech kimga
            self.fayl.unlink(missing_ok=True)
            if ichi is not None:
                self.fayl.write_text(ichi)
            self.assertEqual(self.post("navbat").status_code, 403)
            self.assertEqual(Client().post(reverse("qarz:sms_navbat")).status_code, 403)
        self.assertFalse(SmsXabar.objects.exists())

    def test_sahifa_telefonlar_va_tanlash(self):
        self.fayl.unlink()
        self.assertEqual(self.client.get(reverse("qarz:sms")).status_code, 302)  # login kerak
        self.kir()
        self.assertContains(self.client.get(reverse("qarz:sms")), "Hali telefon yo'q")
        self.assertEqual(self.ulan("a", f"{brend.SMS_ILOVA}/1.2.0 (TECNO LH6n)").status_code, 403)
        self.ulan("b", brend.SMS_ILOVA)
        j = self.client.get(reverse("qarz:sms"))
        for matn in ("telefonlar: 2 ta", "TECNO LH6n", "1.2.0", "eski, yangilang", "hech qaysi telefondan ketmaydi"):
            self.assertContains(j, matn)
        t = SmsTelefon.objects.get(nom="TECNO LH6n")
        j = self.client.post(reverse("qarz:sms_tanlash"), {"belgi": t.belgi}, follow=True)
        self.assertContains(j, "SMS ketadigan telefon: TECNO LH6n")
        self.assertContains(j, "Shu telefondan ketadi", count=1)
        self.assertEqual(self.fayl.read_text(), t.belgi)
        self.assertEqual(self.ulan("a", f"{brend.SMS_ILOVA}/1.2.0 (TECNO LH6n)").status_code, 200)
        self.assertEqual(self.ulan("b", brend.SMS_ILOVA).status_code, 403)

    def test_royxatda_yoq_belgi_tanlanmaydi(self):
        oldin = self.fayl.read_text()
        self.assertEqual(self.client.post(reverse("qarz:sms_tanlash"), {"belgi": "c" * 16}).status_code, 302)
        self.kir()
        for belgi in ("c" * 16, "", "../x"):
            self.assertEqual(self.client.post(reverse("qarz:sms_tanlash"), {"belgi": belgi}).status_code, 404)
        self.assertEqual(self.client.get(reverse("qarz:sms_tanlash")).status_code, 405)
        self.assertEqual(self.fayl.read_text(), oldin)

    def test_royxat_yangilanadi_va_osmaydi(self):
        self.ulan("a", brend.SMS_ILOVA)
        self.ulan("a", f"{brend.SMS_ILOVA}/1.2.0 (TECNO LH6n)")
        self.assertEqual(SmsTelefon.objects.get().versiya, "1.2.0")
        for agent in ("Mozilla/5.0", brend.SMS_ILOVA + "/1.2.0 (" + "x" * 61 + ")", f"{brend.SMS_ILOVA}/1.2.0 (\u0451)", ""):
            self.ulan("b", agent)
        self.assertEqual(SmsTelefon.objects.count(), 1)
        for i in range(sms.TELEFON_CHEGARA + 5):  # tanlangani («a») hech qachon siqib chiqarilmaydi
            self.soat += timedelta(minutes=1)
            Client().post(reverse("qarz:sms_ulash"), "{}", content_type="application/json",
                          HTTP_AUTHORIZATION=f"Bearer {i:064x}", HTTP_USER_AGENT=f"{brend.SMS_ILOVA}/1.2.0 (N)")
        self.assertEqual(SmsTelefon.objects.count(), sms.TELEFON_CHEGARA + 1)
        self.assertTrue(SmsTelefon.objects.filter(nom="TECNO LH6n").exists())
        self.soat += timedelta(days=31)
        self.kir()
        self.assertContains(self.client.get(reverse("qarz:sms")), "telefonlar: 1 ta")

    def test_sahifada_nom_kodga_aylanmaydi(self):
        self.ulan("a", f"{brend.SMS_ILOVA}/1.2.0 (<script>x</script>)")
        self.kir()
        self.assertNotContains(self.client.get(reverse("qarz:sms")), "<script>x")

    def royxat(self):
        self.client.force_login(get_user_model().objects.get())     # soat surilgach seans tugaydi
        return {t.belgi: t.amaldagisi for t in self.client.get(reverse("qarz:sms")).context["telefonlar"]}

    def test_eski_nusxa_aniqlanadi(self):
        self.kir()
        a, b, c, d = (hashlib.sha256((h * 64).encode()).hexdigest()[:16] for h in "abcd")
        tecno, boshqa = f"{brend.SMS_ILOVA}/1.3.1 (TECNO X)", f"{brend.SMS_ILOVA}/1.3.1 (Samsung Y)"
        self.ulan("a", tecno)
        self.ulan("d", boshqa)              # nomi boshqa: jim bo'lsa ham dublikat emas
        self.soat += timedelta(hours=1)
        self.ulan("b", tecno)
        self.soat += timedelta(hours=22)
        self.ulan("b", tecno)
        self.assertEqual(self.royxat(), {a: None, b: None, d: None})     # «a» hali bir kun jim emas
        self.assertNotContains(self.client.get(reverse("qarz:sms")), "Eski nusxa")
        self.soat += timedelta(hours=1)
        self.ulan("b", tecno)
        self.assertEqual({k: v and v.belgi for k, v in self.royxat().items()}, {a: b, b: None, d: None})
        j = self.client.get(reverse("qarz:sms"))
        self.assertContains(j, "Eski nusxa bo'lishi mumkin", count=1)
        self.assertContains(j, "-".join(b[i:i + 4] for i in range(0, 16, 4)) + "</span></div>")
        self.soat += timedelta(days=2)      # yana qayta o'rnatildi: ikkala eskisi ham oxirgisiga ishora qiladi
        self.ulan("c", tecno)
        self.assertEqual({k: v and v.belgi for k, v in self.royxat().items()}, {a: c, b: c, c: None, d: None})
        self.assertEqual(SmsTelefon.objects.count(), 4)                  # hech narsa o'zi o'chmaydi

    def test_tanlangani_eski_nusxa_bolsa_aytiladi(self):
        self.kir()
        self.ulan("a", f"{brend.SMS_ILOVA}/1.3.1 (TECNO X)")         # tanlangani, keyin ilova qayta o'rnatildi
        self.soat += timedelta(days=2)
        self.ulan("b", f"{brend.SMS_ILOVA}/1.3.1 (TECNO X)")
        self.royxat()
        self.assertContains(self.client.get(reverse("qarz:sms")), "SMS ketishi uchun amaldagisini tanlang", count=1)

    def test_ikkita_bir_xil_telefon_dublikat_emas(self):
        self.kir()
        for _ in range(4):                  # ikkalasi ham ulanib turibdi
            self.ulan("a", f"{brend.SMS_ILOVA}/1.3.1 (TECNO X)")
            self.soat += timedelta(hours=11)
            self.ulan("b", f"{brend.SMS_ILOVA}/1.3.1 (TECNO X)")
            self.soat += timedelta(hours=11)
            self.assertEqual(set(self.royxat().values()), {None})
        for _ in range(3):                  # keyin tushgani jim bo'lsa, u eski nusxa bo'la olmaydi
            self.soat += timedelta(days=1)
            self.ulan("a", f"{brend.SMS_ILOVA}/1.3.1 (TECNO X)")
        self.assertEqual(set(self.royxat().values()), {None})

    def test_nomsiz_telefonlar_solishtirilmaydi(self):
        self.kir()
        self.ulan("a", brend.SMS_ILOVA)
        self.soat += timedelta(days=3)
        self.ulan("b", brend.SMS_ILOVA)
        self.assertEqual(list(self.royxat().values()), [None, None])

    def test_royxatdan_chiqarish_va_qayta_aloqa(self):
        self.qarzdor("Maxfiy")
        self.kir()
        self.ulan("a", f"{brend.SMS_ILOVA}/1.3.1 (TECNO X)")         # tanlangani
        self.ulan("b", f"{brend.SMS_ILOVA}/1.3.1 (TECNO X)")
        b = SmsTelefon.objects.last()
        self.assertContains(self.client.get(reverse("qarz:sms")), reverse("qarz:sms_chiqarish"), count=1)
        j = self.client.post(reverse("qarz:sms_chiqarish"), {"belgi": b.belgi}, follow=True)
        self.assertContains(j, "chiqarildi: TECNO X (" + b.belgi_korinishi)
        self.assertContains(j, "telefonlar: 1 ta")
        self.assertNotContains(j, reverse("qarz:sms_chiqarish"))
        # Ilova ishlab turibdi: yana ko'rinadi, lekin ma'lumot ham, SMS ham berilmaydi
        self.assertEqual(self.ulan("b", f"{brend.SMS_ILOVA}/1.3.1 (TECNO X)").status_code, 403)
        self.assertEqual(self.post("navbat", kalit="b" * 64).status_code, 403)
        self.assertContains(self.client.get(reverse("qarz:sms")), "telefonlar: 2 ta")
        self.assertEqual(len(self.navbat()["xabarlar"]), 1)

    def test_sms_ketayotgan_telefon_chiqarilmaydi(self):
        self.kir()
        self.ulan("a", f"{brend.SMS_ILOVA}/1.3.1 (TECNO X)")
        oldin = self.fayl.read_text()
        j = self.client.post(reverse("qarz:sms_chiqarish"), {"belgi": SmsTelefon.objects.get().belgi}, follow=True)
        self.assertContains(j, "Avval boshqa telefonni tanlang")
        self.assertEqual((SmsTelefon.objects.count(), self.fayl.read_text()), (1, oldin))

    def test_chiqarish_ruxsati(self):
        self.ulan("b", f"{brend.SMS_ILOVA}/1.3.1 (TECNO X)")
        yol, tana = reverse("qarz:sms_chiqarish"), {"belgi": SmsTelefon.objects.get().belgi}
        self.assertIn("/kirish/", self.client.post(yol, tana).url)      # login kerak
        self.assertIn("/kirish/", Client().post(yol, tana, HTTP_AUTHORIZATION="Bearer " + self.kalit).url)
        self.kir()
        self.assertEqual(self.client.get(yol).status_code, 405)
        self.assertEqual(self.client.post(yol, {"belgi": "c" * 16}).status_code, 404)
        qatiq = Client(enforce_csrf_checks=True)
        qatiq.force_login(get_user_model().objects.get())
        self.assertEqual(qatiq.post(yol, tana).status_code, 403)
        self.assertEqual(SmsTelefon.objects.count(), 1)

    # ---------- SIM karta ----------

    SIMLAR = [{"id": 3, "orin": 1, "nom": "Uzmobile"}, {"id": 7, "orin": 2, "nom": "Beeline"}]

    def yangi_ilova(self, nom="navbat", harf="a", agent=f"{brend.SMS_ILOVA}/1.4.0 (TECNO X)", **tana):
        return Client().post(reverse("qarz:sms_" + nom), json.dumps(tana), content_type="application/json",
                             HTTP_AUTHORIZATION="Bearer " + harf * 64, HTTP_USER_AGENT=agent)

    def sim_tanla(self, sim):
        return self.client.post(reverse("qarz:sms_sim"), {"belgi": SmsTelefon.objects.first().belgi, "sim": sim},
                                follow=True)

    def test_sim_saytda_tanlanadi(self):
        self.qarzdor()
        self.kir()
        self.assertIsNone(self.yangi_ilova("ulash", simlar=self.SIMLAR).json()["sim"])
        j = self.client.get(reverse("qarz:sms"))
        for matn in ("SIM 1: Uzmobile", "SIM 2: Beeline", "Telefonning o'zida belgilangani"):
            self.assertContains(j, matn)
        self.assertContains(self.sim_tanla("7"), '<option value="7" selected>')
        j = self.yangi_ilova(simlar=self.SIMLAR).json()
        self.assertEqual((j["sim"], len(j["xabarlar"])), (7, 1))
        self.assertEqual(self.yangi_ilova("ulash", simlar=self.SIMLAR).json()["sim"], 7)
        self.sim_tanla("")
        self.assertIsNone(self.yangi_ilova("ulash", simlar=self.SIMLAR).json()["sim"])

    def test_tanlangan_sim_yoq_bolsa_sms_berilmaydi(self):
        self.qarzdor()
        self.kir()
        self.yangi_ilova("ulash", simlar=self.SIMLAR)
        self.sim_tanla("7")
        almashgan = [self.SIMLAR[0], {"id": 9, "orin": 2, "nom": "Beeline"}]    # o'rni o'sha, SIM boshqa
        for simlar, sabab in ((self.SIMLAR[:1], "telefonda yo'q."), (almashgan, "telefonda yo'q."),
                              ([], "telefonda yo'q."), (None, "«Telefon» ruxsatini bering")):
            j = self.yangi_ilova(simlar=simlar).json()
            self.assertEqual((j["xabarlar"], j["qolgan"]), ([], 1), simlar)
            j = self.client.get(reverse("qarz:sms"))
            self.assertContains(j, "SMS to'xtab turibdi: tanlangan SIM karta (SIM 2: Beeline)")
            self.assertContains(j, sabab)
        self.assertEqual(SmsXabar.objects.get().urinish, 0)                     # urinish behuda ketmaydi
        self.assertContains(self.sim_tanla("7"), "Bu SIM karta telefonda yo&#x27;q")
        j = self.yangi_ilova(simlar=self.SIMLAR).json()                         # SIM qaytarildi
        self.assertEqual((j["sim"], len(j["xabarlar"])), (7, 1))
        self.assertNotContains(self.client.get(reverse("qarz:sms")), "SMS to'xtab turibdi")

    def test_eski_ilova_avvalgidek(self):
        self.qarzdor()
        self.kir()
        j = self.yangi_ilova(agent=f"{brend.SMS_ILOVA}/1.3.1 (TECNO X)").json()
        self.assertEqual((j["ochiq"], len(j["xabarlar"]), j["qolgan"]), (True, 1, 0))
        j = self.client.get(reverse("qarz:sms"))
        self.assertContains(j, "ilovani 1.4.0 ga yangilang")
        self.assertNotContains(j, reverse("qarz:sms_sim"))

    def test_bitta_simda_tanlov_yoq_ruxsatsizda_aytiladi(self):
        self.kir()
        self.yangi_ilova("ulash", simlar=self.SIMLAR[:1])
        self.assertNotContains(self.client.get(reverse("qarz:sms")), reverse("qarz:sms_sim"))
        self.yangi_ilova("ulash", simlar=None)
        self.assertContains(self.client.get(reverse("qarz:sms")), "SIM kartalar ko'rinmayapti")

    def test_buzuq_simlar_va_raqam_saqlanmaydi(self):
        self.yangi_ilova("ulash", simlar=[{"id": 3, "orin": 1, "nom": "+998 90 000 00 00"},
                                          {"id": 7, "orin": 2, "nom": "Bee\ud800line" + "x" * 99}])
        toza = [{"id": 3, "orin": 1, "nom": ""}, {"id": 7, "orin": 2, "nom": ("Beeline" + "x" * 99)[:30]}]
        self.assertEqual(SmsTelefon.objects.get().simlar, toza)
        for buzuq in (5, {}, "ab", [1], [{"id": "3", "orin": 1, "nom": ""}], [{"id": 3, "orin": 99, "nom": ""}],
                      [{"id": 2**40, "orin": 1, "nom": ""}], [{"id": True, "orin": 1, "nom": ""}]):
            self.assertEqual(self.yangi_ilova("ulash", simlar=buzuq).status_code, 200, buzuq)
        for tana in ("", "%%", "[]", "[" * 100000):
            Client().post(reverse("qarz:sms_ulash"), tana, content_type="application/json",
                          HTTP_AUTHORIZATION="Bearer " + "a" * 64, HTTP_USER_AGENT=f"{brend.SMS_ILOVA}/1.4.0 (TECNO X)")
        self.assertEqual(SmsTelefon.objects.get().simlar, toza)

    def test_sim_ruxsati(self):
        self.yangi_ilova("ulash", simlar=self.SIMLAR)
        t = SmsTelefon.objects.get()
        yol, tana = reverse("qarz:sms_sim"), {"belgi": t.belgi, "sim": "7"}
        self.assertIn("/kirish/", self.client.post(yol, tana).url)
        self.kir()
        self.assertEqual(self.client.get(yol).status_code, 405)
        self.assertEqual(self.client.post(yol, {**tana, "belgi": "c" * 16}).status_code, 404)
        qatiq = Client(enforce_csrf_checks=True)
        qatiq.force_login(get_user_model().objects.get())
        self.assertEqual(qatiq.post(yol, tana).status_code, 403)
        for yoq in ({"sim": "8"}, {"sim": "x"}, {}):
            self.client.post(yol, {"belgi": t.belgi, **yoq})
        t.refresh_from_db()
        self.assertIsNone(t.sim)

    def test_faqat_uchinchi_sanadan(self):
        self.qarzdor()
        self.soat = vaqt(2027, 1, 2)
        self.assertEqual(self.navbat(), {"ochiq": False, "xabarlar": [], "qolgan": 0})
        self.assertFalse(SmsXabar.objects.exists())
        self.soat = vaqt(2027, 1, 3)
        x, = self.navbat()["xabarlar"]
        self.assertEqual(x["telefon"], "+998901234567")
        self.assertIn("100 000 so'm", x["matn"])

    def test_faqat_qarzi_borlarga(self):
        self.qarzdor("Bor")
        toladi = self.qarzdor("Toladi")
        Tolov.objects.create(qarzdor=toladi, summa=100000)
        qaytardi = self.qarzdor("Qaytardi")
        qaytardi.qarzlar.update(qaytarilgan_summa=100000)
        self.qarzdor("Raqamsiz", telefon="")
        dollarli = self.qarzdor("Dollarli", som=50000, dollar=30)
        Tolov.objects.create(qarzdor=dollarli, summa=80000)  # so'mda ortiqcha to'lagan
        Tolov.objects.create(qarzdor=dollarli, summa=10, valyuta=Valyuta.DOLLAR)
        matnlar = [x["matn"] for x in self.navbat()["xabarlar"]]
        self.assertEqual(len(matnlar), 2)
        self.assertIn("Aliyev Bor", matnlar[0])
        self.assertIn("qarzingiz 20 $.", matnlar[1])
        self.assertEqual(SmsXabar.objects.get(holat="raqamsiz").qarzdor.ism, "Raqamsiz")

    def test_hisob_kartadagi_balans_bilan_bir_xil(self):
        a, b = self.qarzdor("A", som=70000, dollar=5), self.qarzdor("B", som=0, dollar=7)
        Tolov.objects.create(qarzdor=a, summa=20000)
        for q in (a, b):
            self.assertEqual(sms.qarzi_borlar()[q.pk], (q.balans, q.balans_dollar))

    def test_oyiga_bir_marta(self):
        self.qarzdor()
        x, = self.navbat()["xabarlar"]
        self.natija(x)
        for v in (vaqt(2027, 1, 3, 15), vaqt(2027, 1, 5, 12)):
            self.soat = v
            self.assertEqual(self.navbat(), {"ochiq": True, "sim": None, "xabarlar": [], "qolgan": 0})
        self.soat = vaqt(2027, 2, 3)
        self.assertEqual(len(self.navbat()["xabarlar"]), 1)

    def test_boliblab_beriladi(self):
        for i in range(sms.LIMIT + 3):
            self.qarzdor(f"N{i}")
        a = self.navbat()
        b = self.navbat()
        self.assertEqual([len(a["xabarlar"]), a["qolgan"], len(b["xabarlar"])], [sms.LIMIT, 3, 3])
        self.assertFalse({x["id"] for x in a["xabarlar"]} & {x["id"] for x in b["xabarlar"]})

    def test_natija_yetmasa_osha_urinish_qayta_beriladi(self):
        self.qarzdor()
        x, = self.navbat()["xabarlar"]
        self.assertEqual(self.navbat()["qolgan"], 1)
        self.soat += timedelta(minutes=31)
        self.assertEqual(self.navbat()["xabarlar"], [x])

    def test_xatodan_keyin_qayta_urinadi_va_toxtaydi(self):
        self.qarzdor()
        for i in range(1, sms.URINISH_CHEGARA + 1):
            x, = self.navbat()["xabarlar"]
            self.assertEqual(x["urinish"], i)
            self.natija(x, "xato", "Tarmoq yo'q")
            self.assertEqual(self.navbat()["xabarlar"], [])
            self.soat += timedelta(hours=2)
            if self.soat.astimezone(timezone.get_default_timezone()).hour >= 18:
                self.soat += timedelta(hours=16)
        x = SmsXabar.objects.get()
        self.assertEqual((x.holat, x.xato), ("xato", "Tarmoq yo'q"))
        self.assertEqual(self.navbat()["xabarlar"], [])

    def test_nomalum_natija_qayta_jonatilmaydi(self):
        self.qarzdor()
        x, = self.navbat()["xabarlar"]
        self.natija(x, "nomalum")
        self.soat = vaqt(2027, 1, 4)
        self.assertEqual(self.navbat()["xabarlar"], [])

    def test_eskirgan_natija_hisobga_olinmaydi(self):
        self.qarzdor()
        x, = self.navbat()["xabarlar"]
        self.natija(x, "xato")
        self.soat += timedelta(hours=2)
        y, = self.navbat()["xabarlar"]
        self.natija(x)
        self.assertEqual(SmsXabar.objects.get().holat, "berildi")
        self.natija(y)
        self.natija(y, "xato")
        self.assertEqual(SmsXabar.objects.get().holat, "jonatildi")

    def test_keyin_tolagan_va_raqami_kiritilgan(self):
        for i in range(sms.LIMIT):
            self.qarzdor(f"N{i}")
        toladi, raqamsiz = self.qarzdor("Toladi"), self.qarzdor("Raqamsiz", telefon="")
        self.navbat()
        Tolov.objects.create(qarzdor=toladi, summa=100000)
        self.assertEqual(self.navbat()["xabarlar"], [])
        self.assertEqual(toladi.smslar.get().holat, "tolangan")
        raqamsiz.telefon = "935554433"
        raqamsiz.save()
        yangi = self.qarzdor("Yangi")  # ro'yxat tuzilgandan keyin qarz olgan
        x, = self.navbat()["xabarlar"]
        self.assertEqual(x["telefon"], "+998935554433")
        self.assertFalse(yangi.smslar.exists())

    def test_boshqa_telefon_tanlansa_takror_ketmaydi(self):
        self.qarzdor()
        x, = self.navbat()["xabarlar"]
        self.tanla("b" * 64)
        self.assertEqual(self.post("navbat", kalit="a" * 64).status_code, 403)
        self.soat = vaqt(2027, 1, 4)
        self.assertEqual(self.navbat(), {"ochiq": True, "sim": None, "xabarlar": [], "qolgan": 0})
        self.assertEqual(SmsXabar.objects.get(pk=x["id"]).holat, "xato")

    def test_holat(self):
        self.qarzdor("Bor")
        self.qarzdor("Raqamsiz", telefon="")
        self.soat = vaqt(2026, 12, 23)
        d = self.post("ulash").json()
        self.assertEqual((d["ochiq"], d["keyingi"], d["oladi"], d["raqamsiz"]),
                         (False, "2027-01-03", 1, ["Aliyev Raqamsiz"]))
        self.assertFalse(SmsXabar.objects.exists())

    def test_buzuq_natija(self):
        for tana in ([], {"natijalar": 5}, {"natijalar": [{"id": "x"}]}):
            j = Client().post(reverse("qarz:sms_natija"), json.dumps(tana), content_type="application/json",
                              HTTP_AUTHORIZATION="Bearer " + self.kalit)
            self.assertEqual(j.status_code, 400, tana)
