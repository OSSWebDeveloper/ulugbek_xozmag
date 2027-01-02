"""Mobil hisob faqat kuzatadi: ruxsat ro'yxati, terminal kaliti, kirish va login almashtirish."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core.cache import cache
from django.core.management import call_command
from django.test import TestCase, override_settings
from django.urls import get_resolver, resolve, reverse
from django.urls.resolvers import RegexPattern, URLResolver
from django.utils import timezone
from django.utils.regex_helper import normalize

from config import rongta
from config.akkaunt import MOBIL_BOSH, MOBIL_GURUH, MOBIL_SEANS, SERVER_GURUH, mobilmi
from config.kassa_agent import digest
from sotuv.models import KassaTerminal

TOKEN = "d" * 64
OCHIQ = {"statik", "xabar:royxat", "xabar:soni", "xabar:oqildi", "chiqish"}
NAMUNA = {"int": "1", "str": "x", "slug": "x", "path": "x", "uuid": "0" * 8 + "-0000-4000-8000-" + "0" * 12}


def _yol(pattern):
    """Manzil andozasidan sinov uchun yo'l; andoza regex bo'lsa ikkinchi qiymat False."""
    if isinstance(pattern, RegexPattern):
        qolip, nomlar = normalize(pattern.regex.pattern)[0]
        return qolip % {n: "x" for n in nomlar}, False
    yol = str(pattern)
    for nom, tur in pattern.converters.items():
        namuna = NAMUNA[next(k for k in NAMUNA if type(tur).__name__.lower().startswith(k))]
        yol = yol[:yol.index("<")] + namuna + yol[yol.index(">") + 1:]
    return yol, True


def hamma_manzil(resolver=None, bosh="/", nom="", aniq=True):
    """URLconf'dagi hamma manzil: (yo'l, to'liq nomi, yo'l aynan shu manzilga tushadimi)."""
    for u in (resolver or get_resolver()).url_patterns:
        yol, shu_aniq = _yol(u.pattern)
        if isinstance(u, URLResolver):
            yield from hamma_manzil(u, bosh + yol, nom + (f"{u.namespace}:" if u.namespace else ""), aniq and shu_aniq)
        else:
            yield bosh + yol, nom + (u.name or ""), aniq and shu_aniq


def mobil_yarat(login="mobil", parol="mobil"):
    user = get_user_model().objects.create_user(login, password=parol)
    user.groups.add(Group.objects.get_or_create(name=MOBIL_GURUH)[0])
    return user


class RuxsatRoyxatiTests(TestCase):
    def setUp(self):
        self.user = mobil_yarat()
        self.client.force_login(self.user)

    def assertYopiq(self, yol):
        javob = self.client.get(yol)
        self.assertEqual((javob.status_code, javob.headers.get("Location")), (302, MOBIL_BOSH), yol)
        for usul in ("post", "put", "patch", "delete", "options"):
            self.assertEqual(getattr(self.client, usul)(yol).status_code, 403, f"{usul} {yol}")

    def test_urlconfdagi_hamma_manzil(self):
        manzillar = list(hamma_manzil())
        self.assertGreater(len(manzillar), 80)
        self.assertTrue({"admin:index", "sotuv:hisobot", "ombor:eksport", "qarz:qarzdorlar",
                         "kassa_agent_yukla", "kassa_agent_zaxira"} <= {n for _, n, _ in manzillar})
        for yol, nom, aniq in manzillar:
            with self.subTest(nom=nom, yol=yol):
                if aniq and not nom.endswith(":"):    # sinov yo'li haqiqatan shu manzilni tekshiryapti
                    self.assertEqual(resolve(yol).view_name, nom)
                if nom.startswith("mobil:"):
                    self.assertNotIn(self.client.get(yol).status_code, (302, 403))
                    if nom != "mobil:parol":      # yagona yozuvchi sahifa: ParollarTests
                        self.assertEqual(self.client.post(yol).status_code, 403)
                elif nom not in OCHIQ:
                    self.assertYopiq(yol)

    def test_nomalum_manzil_ham_yopiq(self):
        self.assertYopiq("/bunday-sahifa-yoq/")

    def test_xabar_manzillari(self):
        self.assertEqual(self.client.get("/xabar/").status_code, 200)
        self.assertEqual(self.client.get("/xabar/soni/").json(), {"soni": 0, "yangi": []})
        self.assertEqual(self.client.post("/xabar/oqildi/", {"id": 1}).status_code, 200)
        self.assertEqual(self.client.post("/xabar/").status_code, 403)
        self.assertYopiq("/xabar/yuborish/")
        self.assertYopiq("/xabar/1/ochirish/")

    def test_json_sorov_403(self):
        yol = reverse("ombor:tovar_qidir")
        for sarlavha in ({"Accept": "application/json"}, {"X-Requested-With": "XMLHttpRequest"}):
            javob = self.client.get(yol, headers=sarlavha)
            self.assertEqual(javob.status_code, 403)
            self.assertIn("xato", javob.json())

    def test_statik_ochiq(self):
        self.assertEqual(self.client.get("/static/yoq.css").status_code, 404)

    def test_admin_huquqi_bolsa_ham_yopiq(self):
        self.user.is_staff = self.user.is_superuser = True
        self.user.save()
        self.assertYopiq("/admin/")

    def test_chiqish(self):
        self.assertRedirects(self.client.post("/chiqish/"), "/kirish/")
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_boshqa_hisoblar_cheklanmaydi(self):
        self.client.force_login(get_user_model().objects.create_user("xodim", password="x"))
        self.assertEqual(self.client.get(reverse("ombor:royxat")).status_code, 200)

    def test_dokon_hisoblariga_bilinmaydi(self):
        """Mobil kuzatuv borligi server va kassa hisoblarida hech qayerda ko'rinmaydi."""
        for user in (self.egasi_yarat(), get_user_model().objects.create_user("kassa")):
            self.client.force_login(user)
            for yol in ("/mobil/", "/mobil/ombor/", "/mobil/foyda/"):
                self.assertEqual(self.client.get(yol).status_code, 404, (user, yol))
            for yol in ("/", "/akkaunt/", "/xabar/", "/xabar/yuborish/", "/sotuv/hisobot/", "/ombor/"):
                self.assertNotIn("mobil", self.client.get(yol).content.decode().lower(), (user, yol))

    def egasi_yarat(self):
        egasi = get_user_model().objects.create_user("server", password="Egasi-Paroli-55")
        egasi.groups.add(Group.objects.get_or_create(name=SERVER_GURUH)[0])
        return egasi


class TerminalKalitiTests(TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        sozlama = override_settings(MALUMOT_DIR=Path(temp.name))
        sozlama.enable()
        self.addCleanup(sozlama.disable)
        self.addCleanup(cache.clear)
        cache.clear()
        self.user = mobil_yarat()

    def test_ulash_kalit_bermaydi(self):
        notogri = {"username": "mobil", "password": "boshqa"}
        togri = {"username": "mobil", "password": "mobil"}
        with patch("config.kassa_agent.time.sleep"):
            a = self.client.post(reverse("kassa_agent_ulash"), notogri)
            b = self.client.post(reverse("kassa_agent_ulash"), togri)
        self.assertEqual((b.status_code, b.content), (401, a.content))    # parol to'g'riligi bilinmaydi
        self.assertFalse(KassaTerminal.objects.exists())

    def test_eski_kalit_hech_qayerda_otmaydi(self):
        terminal = KassaTerminal.objects.create(kassir=self.user, kalit_hash=digest(TOKEN),
                                                oxirgi_aloqa=timezone.now())
        for nom in ("almashish", "yangila", "jurnal", "zaxira"):
            javob = self.client.post(reverse(f"kassa_agent_{nom}"), "{}", content_type="application/json",
                                     headers={"Authorization": f"Bearer {TOKEN}"})
            self.assertEqual(javob.status_code, 401, nom)
        # Tarozi: mobil hisobning yordamchisi ishchi hisoblanmaydi
        data, _ = rongta.folders()
        rongta.save(data / f"rongta_agent_{terminal.pk}.json", {"terminal": terminal.pk, "ok": True})
        self.assertEqual(rongta.agentlar(), [])
        self.user.groups.clear()
        self.assertEqual(len(rongta.agentlar()), 1)

    def test_kalitsiz_ochiq_manzillar_royxati(self):
        """Login so'ramaydigan yangi view qo'shilsa shu yerda ko'rinadi: mobil hisobga ochiq emasligini tekshiring."""
        ochiq = {nom for yol, nom, aniq in hamma_manzil() if aniq
                 and getattr(resolve(yol).func, "login_required", True) is False}
        self.assertEqual({n for n in ochiq if not n.startswith("admin:")}, {
            "kirish", "kassa_agent_yangila", "kassa_agent_almashish", "kassa_agent_ulash",
            "kassa_agent_jurnal", "kassa_agent_zaxira", "kassa_agent_zaxira_excel", "qarz:sms_ulash", "qarz:sms_navbat",
            "qarz:sms_natija", "qarz:sms_qoldiq_navbat", "qarz:sms_qoldiq_natija", "qarz:sms_ilova", "statik"})

    def test_chek_importida_kassir_emas(self):
        from sotuv.chek_import import _foydalanuvchilar
        xodim = get_user_model().objects.create_user("xodim", password="x")
        self.assertEqual(set(_foydalanuvchilar().values()), {xodim.pk})


class KirishTests(TestCase):
    def test_mobil_kirsa_mobilga_tushadi_va_30_kun(self):
        mobil_yarat()
        javob = self.client.post("/kirish/", {"username": "mobil", "password": "mobil", "next": "/sotuv/hisobot/"})
        self.assertRedirects(javob, MOBIL_BOSH, fetch_redirect_response=False)
        self.assertEqual(self.client.session.get_expiry_age(), MOBIL_SEANS)
        self.assertEqual(javob.cookies["sessionid"]["max-age"], MOBIL_SEANS)

    def test_boshqa_hisob_avvalgidek(self):
        get_user_model().objects.create_user("xodim", password="parol-1")
        javob = self.client.post("/kirish/", {"username": "xodim", "password": "parol-1", "next": "/ombor/"})
        self.assertRedirects(javob, "/ombor/", fetch_redirect_response=False)
        self.assertEqual(self.client.session.get_expiry_age(), 12 * 60 * 60)

    def test_admin_orqali_kirolmaydi(self):
        mobil_yarat()
        self.client.post("/admin/login/", {"username": "mobil", "password": "mobil"})
        self.assertNotIn("_auth_user_id", self.client.session)


class StandartMobilTests(TestCase):
    def test_bir_marta_yaratiladi(self):
        call_command("standart_akkauntlar", verbosity=0)
        user = get_user_model().objects.get(username="mobil")
        self.assertTrue(user.check_password("mobil") and mobilmi(user))
        self.assertFalse(user.is_staff or user.is_superuser)
        user.set_password("Boshqa-Parol-77")
        user.username = "kuzatuvchi"
        user.save()
        call_command("standart_akkauntlar", verbosity=0)
        self.assertFalse(get_user_model().objects.filter(username="mobil").exists())
        user.refresh_from_db()
        self.assertTrue(user.check_password("Boshqa-Parol-77"))

    def test_band_nomga_tegilmaydi(self):
        xodim = get_user_model().objects.create_user("Mobil", password="xodim-paroli")
        with patch("django.core.management.base.OutputWrapper.write") as yoz:
            call_command("standart_akkauntlar")
        self.assertIn("tegilmadi", " ".join(str(c.args[0]) for c in yoz.call_args_list))
        xodim.refresh_from_db()
        self.assertTrue(xodim.check_password("xodim-paroli"))
        self.assertFalse(mobilmi(xodim))
        self.assertFalse(get_user_model().objects.filter(username="mobil").exists())


class ParollarTests(TestCase):
    OZI, YANGI = "Kuzatuv-Paroli-88", "Dokon-Paroli-99"

    def setUp(self):
        call_command("standart_akkauntlar", verbosity=0)
        User = get_user_model()
        self.mobil, self.server, self.kassa = (User.objects.get(username=n) for n in ("mobil", "server", "kassa"))
        self.client.force_login(self.mobil)

    def yubor(self, hisob, tasdiq, **q):
        return self.client.post(reverse("mobil:parol", args=[hisob.pk]), {
            "username": hisob.username, "new_password1": self.YANGI, "new_password2": self.YANGI,
            "old_password": tasdiq, **q})

    def och(self):
        """Mobil hisob standart paroldan chiqadi — boshqa hisoblar ochiladi."""
        self.assertRedirects(self.yubor(self.mobil, "mobil", new_password1=self.OZI, new_password2=self.OZI),
                             reverse("mobil:parollar"))

    def parolmi(self, hisob, parol):
        return get_user_model().objects.get(pk=hisob.pk).check_password(parol)

    def test_standart_mobil_parolda_boshqalar_qulfda(self):
        self.assertContains(self.client.get(reverse("mobil:parollar")), "Avval o'zingizning")
        for hisob in (self.server, self.kassa):
            self.assertEqual(self.client.get(reverse("mobil:parol", args=[hisob.pk])).status_code, 404)
            self.assertEqual(self.yubor(hisob, "mobil").status_code, 404)
            self.assertTrue(self.parolmi(hisob, hisob.username))

    def test_ozi_almashsa_seansda_qoladi_va_hammasi_ochiladi(self):
        self.och()
        javob = self.client.get(reverse("mobil:parollar"))
        self.assertNotContains(javob, "Avval o'zingizning")
        for hisob in (self.server, self.kassa):
            dokon = self.client_class()
            dokon.force_login(hisob)
            self.assertEqual(self.client.get(reverse("mobil:parol", args=[hisob.pk])).status_code, 200)
            self.assertRedirects(self.yubor(hisob, self.OZI, username=hisob.username + "_yangi"),
                                 reverse("mobil:parollar"))
            self.assertTrue(self.parolmi(hisob, self.YANGI))
            self.assertIn("/kirish/", dokon.get("/ombor/").headers["Location"])      # eski seans tugadi
        self.assertEqual(set(get_user_model().objects.values_list("username", flat=True)),
                         {"mobil", "server_yangi", "kassa_yangi"})

    def test_xato_kiritilsa_ozgarmaydi(self):
        self.och()
        for q in ({"tasdiq": "server"}, {"tasdiq": self.OZI, "new_password2": "boshqa"},
                  {"tasdiq": self.OZI, "username": "KASSA"},
                  {"tasdiq": self.OZI, "new_password1": "server", "new_password2": "server"}):
            self.assertEqual(self.yubor(self.server, **q).status_code, 200, q)
        self.assertTrue(self.parolmi(self.server, "server"))

    def test_yordamchi_kaliti_bekor_boladi(self):
        self.och()
        KassaTerminal.objects.create(kassir=self.kassa, kalit_hash=digest(TOKEN))
        self.assertContains(self.client.get(reverse("mobil:parol", args=[self.kassa.pk])), "yordamchisi ham uziladi")
        with TemporaryDirectory() as papka, override_settings(MALUMOT_DIR=Path(papka)):
            self.yubor(self.kassa, self.OZI)
        self.assertEqual(KassaTerminal.objects.get(kassir=self.kassa).kalit_hash, "")
        self.assertContains(self.client.get(reverse("mobil:parollar")), "Kassa yordamchisi uzildi")

    def test_admin_va_boshqa_mobil_hisoblar_yoq(self):
        self.och()
        admin = get_user_model().objects.create_superuser("boshliq", password="Boshliq-Paroli-1")
        for hisob in (admin, mobil_yarat("ikkinchi", "Ikkinchi-Paroli-1")):
            self.assertEqual(self.yubor(hisob, self.OZI).status_code, 404)

    def test_dokon_hisobiga_sahifa_yoq(self):
        self.client.force_login(self.server)
        for yol in (reverse("mobil:parollar"), reverse("mobil:parol", args=[self.kassa.pk])):
            self.assertEqual(self.client.get(yol).status_code, 404)
            self.assertEqual(self.client.post(yol, {}).status_code, 404)


class MobilLoginBolimiTests(TestCase):
    YANGI = {"mobil-username": "telefon", "mobil-new_password1": "Kuzatuv-Paroli-88",
             "mobil-new_password2": "Kuzatuv-Paroli-88", "mobil-old_password": "Egasi-Paroli-55"}

    def setUp(self):
        self.url = reverse("akkaunt_mobil")
        self.egasi = get_user_model().objects.create_user("egasi", password="Egasi-Paroli-55")
        self.egasi.groups.add(Group.objects.create(name=SERVER_GURUH))
        self.client.force_login(self.egasi)

    def test_almashsa_eski_seans_tugaydi(self):
        mobil = mobil_yarat()
        telefon = self.client_class()
        telefon.force_login(mobil)
        self.assertEqual(telefon.get("/ombor/").headers["Location"], MOBIL_BOSH)
        self.assertContains(self.client.get(self.url), "Hozir standart parol turibdi")
        self.assertRedirects(self.client.post(self.url, self.YANGI), self.url, fetch_redirect_response=False)
        mobil.refresh_from_db()
        self.assertEqual(mobil.username, "telefon")
        self.assertTrue(mobil.check_password("Kuzatuv-Paroli-88") and mobilmi(mobil))
        self.assertIn("/kirish/", telefon.get("/ombor/").headers["Location"])
        javob = self.client.get(self.url)       # egasining o'z seansi va paroli joyida
        self.assertNotContains(javob, "Hozir standart parol turibdi")
        self.egasi.refresh_from_db()
        self.assertTrue(self.egasi.check_password("Egasi-Paroli-55"))

    def test_xato_kiritilsa_ozgarmaydi(self):
        mobil = mobil_yarat()
        for maydon, qiymat in (("mobil-old_password", "mobil"), ("mobil-new_password2", "boshqa"),
                               ("mobil-username", "EGASI")):
            javob = self.client.post(self.url, {**self.YANGI, maydon: qiymat})
            self.assertEqual(javob.status_code, 200)
            self.assertTrue(javob.context["mobil_form"].errors)
        mobil.refresh_from_db()
        self.assertTrue(mobil.username == "mobil" and mobil.check_password("mobil"))

    def test_hisob_yoq_bolsa_yaratiladi(self):
        self.assertContains(self.client.get(self.url), "shu yerda yaratiladi")
        self.client.post(self.url, self.YANGI)
        self.assertTrue(mobilmi(get_user_model().objects.get(username="telefon")))

    def test_kassa_va_mobil_almashtira_olmaydi(self):
        mobil = mobil_yarat()
        kassa = get_user_model().objects.create_user("kassa", password="Egasi-Paroli-55")
        self.client.force_login(kassa)
        self.assertEqual(self.client.get(self.url).status_code, 404)
        self.assertEqual(self.client.post(self.url, self.YANGI).status_code, 404)
        self.client.force_login(mobil)
        self.assertEqual(self.client.post(self.url, self.YANGI).status_code, 403)
        mobil.refresh_from_db()
        self.assertTrue(mobil.username == "mobil" and mobil.check_password("mobil"))

    def test_egasi_oz_parolini_avvalgidek_almashtiradi(self):
        mobil = mobil_yarat()
        self.client.post(reverse("akkaunt_sozlamalar"), {"username": "egasi", "old_password": "Egasi-Paroli-55",
                                    "new_password1": "Yangi-Parol-99", "new_password2": "Yangi-Parol-99"})
        self.egasi.refresh_from_db()
        mobil.refresh_from_db()
        self.assertTrue(self.egasi.check_password("Yangi-Parol-99") and mobil.check_password("mobil"))
