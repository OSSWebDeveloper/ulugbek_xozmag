import json
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace as N
from unittest.mock import patch

from django.core.cache import cache
from django.test import override_settings
from django.urls import reverse

from config.sinov import KirganTest

from . import ai_qidiruv as ai
from .models import AiSorov, Mahsulot


class AiQidiruvTest(KirganTest):
    def setUp(self):
        super().setUp()
        cache.clear()
        self.addCleanup(cache.clear)
        papka = TemporaryDirectory()
        self.addCleanup(papka.cleanup)
        self.papka = Path(papka.name)
        o = override_settings(MALUMOT_DIR=self.papka)
        o.enable()
        self.addCleanup(o.disable)
        for nom in ("Germetik silikon oq", "Germetik silikon qora", "Kley moment", "Lampa oq"):
            Mahsulot.objects.create(nom=nom, qoldiq=1)
        self.url = reverse("ombor:tovar_qidir")

    def yoq(self, **kw):
        (self.papka / "ai_qidiruv.json").write_text(
            json.dumps({"yoqilgan": True, "provayder": "claude", "kalit": "sinov", **kw}), encoding="utf-8")

    def test_ochiq_emas_hech_qayerga_sorov_ketmaydi(self):
        with patch.object(ai, "_sora") as sora:
            for tayyorla in (lambda: None, lambda: self.yoq(yoqilgan=False), lambda: self.yoq(kalit=""),
                             lambda: (self.papka / "ai_qidiruv.json").write_text("buzuq")):
                tayyorla()
                j = self.client.get(self.url, {"q": "suv otkazmaydigan", "ai": "1"}).json()
                self.assertEqual(j, {"tovarlar": [], "yana": False})
        sora.assert_not_called()

    def test_yoqilsa_faqat_sorovda_va_topilmaganda(self):
        self.yoq()
        with patch.object(ai, "_sora", return_value=["germetik", "silikon"]) as sora:
            self.assertEqual(len(self.client.get(self.url, {"q": "kley", "ai": "1"}).json()["tovarlar"]), 1)
            self.assertTrue(self.client.get(self.url, {"q": "suv otkazmaydigan"}).json()["ai"])
            sora.assert_not_called()
            for _ in range(2):      # ikkinchisi xotiradan
                j = self.client.get(self.url, {"q": "suv otkazmaydigan", "ai": "1"}).json()
                self.assertEqual({t["nom"] for t in j["tovarlar"]}, {"Germetik silikon oq", "Germetik silikon qora"})
        sora.assert_called_once()
        lugat = sora.call_args.args[1]
        self.assertEqual(lugat, ["germetik", "silikon"])        # faqat nomlardagi so'zlar ketadi

    def test_xato_va_kunlik_chegara(self):
        self.yoq(kunlik_chegara=2)
        with patch.object(ai, "_sora", side_effect=TimeoutError) as sora, self.assertLogs(ai.log, "WARNING") as l:
            for q in ("birinchi sorov", "ikkinchi sorov", "uchinchi sorov"):
                self.assertEqual(ai.qidir(q), [])
        self.assertEqual(sora.call_count, 2)
        self.assertEqual(AiSorov.objects.filter(kirish=0, topdi=False).count(), 2)     # javobsizlari ham sanaladi
        self.assertNotIn("sinov", "".join(l.output))

    def test_ombor_royxati(self):
        url = reverse("ombor:royxat")
        with patch.object(ai, "_sora", return_value=["germetik"]) as sora:
            self.assertNotContains(self.client.get(url, {"q": "suv otkazmaydigan"}), "data-ai")     # o'chiq
            self.yoq()
            self.assertContains(self.client.get(url, {"q": "suv otkazmaydigan"}), "data-ai")
            for f in ({"q": "kley"}, {"q": "99999"}, {"q": "zz"}, {"q": "suv otkazmaydigan", "valyuta": "USD"}):
                self.assertNotContains(self.client.get(url, f), "data-ai")
            sora.assert_not_called()                # oddiy qidiruvning o'zi pul sarflamaydi
            j = self.client.get(url, {"q": "suv otkazmaydigan", "ai": "1"})
            self.assertContains(j, "AI taklifi: 2 ta tovar")
            self.assertNotContains(j, "data-ai")    # JS qayta-qayta so'ramasin
            sora.assert_called_once()

    def test_ombor_ai_ham_topmasa(self):
        self.yoq()
        with patch.object(ai, "_sora", return_value=[]):
            j = self.client.get(reverse("ombor:royxat"), {"q": "suv otkazmaydigan", "ai": "1"})
        self.assertNotContains(j, "AI taklifi")
        self.assertNotContains(j, "data-ai")

    def _javob(self, matn):
        return N(stop_reason="end_turn", content=[N(type="text", text=matn)],
                 usage=N(input_tokens=8000, output_tokens=20))

    def test_sarfi_yoziladi(self):
        self.yoq()
        with patch.object(ai, "javob_ol", return_value=self._javob("Germetik, yo'qsoz")):
            for _ in range(2):          # ikkinchisi xotiradan: pul ketmagan, yozilmaydi
                self.assertEqual(len(ai.qidir("suv otkazmaydigan")), 2)
        y = AiSorov.objects.get()
        self.assertEqual((y.matn, y.model, y.kirish, y.chiqish, y.topdi),
                         ("suv otkazmaydigan", "claude-haiku-5-5", 8000, 20, True))
        self.assertEqual(y.narx, Decimal("0.00081"))
        self.assertIsNotNone(y.muddat)

    def test_tarifi_nomalum_model(self):
        self.yoq(model="boshqa-model")
        with patch.object(ai, "javob_ol", return_value=self._javob("YOQ")):
            self.assertEqual(ai.qidir("suv otkazmaydigan"), [])
        y = AiSorov.objects.get()
        self.assertEqual((y.kirish, y.narx, y.topdi), (8000, None, False))

    def test_hisob_yozilmasa_sorov_ketmaydi(self):
        self.yoq()
        with patch.object(ai, "_sora") as sora, patch.object(AiSorov.objects, "create", side_effect=OSError), \
                self.assertLogs(ai.log, "WARNING"):
            self.assertEqual(ai.qidir("suv otkazmaydigan"), [])
        sora.assert_not_called()
