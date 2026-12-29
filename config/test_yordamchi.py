"""AI yordamchi: Anthropic serveri o'rniga soxta javob beruvchi turadi, SDK esa haqiqiy."""
import json
from datetime import timedelta
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

import anthropic
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.test import override_settings
from django.utils import timezone

from config import faq, yordamchi
from config.sinov import KirganTest
from config.akkaunt import MOBIL_GURUH
from ombor.models import YordamSavol

SUHBAT = "sesn_1"
VAQT = "2026-12-29T10:00:00Z"


def tugadi(sabab="end_turn"):
    return {"type": "session.status_idle", "id": "e9", "processed_at": VAQT, "stop_reason": {"type": sabab}}


def aytdi(matn):
    return {"type": "agent.message", "id": "e5", "processed_at": VAQT, "content": [{"type": "text", "text": matn}]}


def sarf(**k):
    return {"type": "span.model_request_end", "id": "e6", "processed_at": VAQT, "model_request_start_id": "e4",
            "is_error": False, "model_usage": {"input_tokens": 100, "output_tokens": 200, "cache_read_input_tokens": 0,
                                               "cache_creation_input_tokens": 10_000, **k}}


def soradi(raqam):
    return {"type": "user.message", "id": raqam, "processed_at": VAQT, "content": [{"type": "text", "text": "?"}]}


class YordamchiTest(KirganTest):
    def setUp(self):
        super().setUp()
        papka = TemporaryDirectory()
        self.addCleanup(papka.cleanup)
        self.papka = Path(papka.name)
        o = override_settings(MALUMOT_DIR=self.papka, LOKAL=False)
        o.enable()
        self.addCleanup(o.disable)
        self.sorovlar, self.hodisalar, self.xato_kod = [], [], None
        p = patch.object(anthropic.Anthropic, "request", autospec=True, side_effect=self.soxta)
        p.start()
        self.addCleanup(p.stop)

    def soxta(self, mijoz, cast_to, options, **kw):
        """SDK so'rovni to'liq yig'gach, tarmoqqa chiqish o'rniga shu yerga keladi."""
        self.sorovlar.append((options.method.upper(), options.url.split("?")[0], options.json_data))
        if self.xato_kod:
            r = SimpleNamespace(status_code=self.xato_kod, request=None, headers={})
            raise anthropic.APIStatusError("xato", response=r, body=None)
        yol, usul = options.url.split("?")[0], options.method.upper()
        if yol.endswith("/events") and usul == "GET":
            return self.sahifa(cast_to)
        if yol.endswith("/events"):
            return anthropic._models.construct_type(
                type_=cast_to, value={"data": [{**options.json_data["events"][0], "id": f"m{len(self.sorovlar)}"}]})
        return anthropic._models.construct_type(type_=cast_to, value={"id": SUHBAT, "version": 1})

    def sahifa(self, cast_to):
        return anthropic._models.construct_type(type_=cast_to, value={"data": self.hodisalar, "next_page": None})

    def yoq(self, **k):
        (self.papka / "ai_qidiruv.json").write_text(json.dumps({"yoqilgan": True, "kalit": "sk-maxfiy", **k}))
        (self.papka / "yordamchi.json").write_text(
            json.dumps({"agent": "agent_1", "muhit": "env_1", "model": yordamchi.MODEL}))

    def sora(self, matn="Chek chiqmayapti"):
        return self.client.post("/faq/yordamchi/", {"matn": matn})

    def ol(self, pk):
        return self.client.get(f"/faq/yordamchi/{pk}/").json()

    def test_ulanmagan_bolsa_yoq(self):
        self.assertNotContains(self.client.get("/faq/"), 'class="yor"')
        with override_settings(DEBUG=True):
            self.assertContains(self.client.get("/faq/"), "hali ulanmagan")
        self.assertEqual(self.sora().status_code, 503)
        self.yoq(provayder="deepseek")
        self.assertEqual(self.sora().status_code, 503)
        self.assertEqual(self.sorovlar, [])

    def test_savol_javob_va_suhbat_davomi(self):
        self.yoq()
        j = self.sora().json()
        usul, yol, tana = self.sorovlar[-1]
        self.assertEqual((usul, yol), ("POST", "/v1/sessions"))
        self.assertEqual((tana["agent"], tana["environment_id"]), ("agent_1", "env_1"))
        self.assertEqual(tana["budget"]["max_list_cost"]["currency"], "USD")
        xabar = tana["initial_events"][0]["content"]
        self.assertIn("<holat>", xabar[0]["text"])
        self.assertEqual(xabar[1]["text"], "Chek chiqmayapti")

        self.hodisalar = [aytdi("..."), soradi("m0")]               # hali yozyapti
        self.assertEqual(self.ol(j["id"])["holat"], "kutilmoqda")
        self.assertEqual(self.sora("yana").status_code, 409)
        self.hodisalar = [tugadi(), sarf(), aytdi("**1.** Printerni yoqing.\n\n[VIDEO: 13_chek_chiqmayapti.mp4]"), soradi("m0")]
        j = self.ol(j["id"])
        self.assertEqual((j["holat"], j["javob"], j["video"]),
                         ("tayyor", "1. Printerni yoqing.", "13_chek_chiqmayapti.mp4"))
        y = YordamSavol.objects.get()
        self.assertEqual((y.kirish, y.chiqish, y.dastur_xatosi), (10_100, 200, False))
        self.assertEqual(y.narx, Decimal("0.0544"))     # 100*4 + 10000*5 + 200*20, 1 mln ga
        soni = len(self.sorovlar)
        self.ol(y.pk)                                    # tayyor javob qayta so'ralmaydi
        self.assertEqual(len(self.sorovlar), soni)

        j = self.sora("Yordam bermadi").json()           # shu suhbatning o'zida
        self.assertEqual(self.sorovlar[-1][:2], ("POST", f"/v1/sessions/{SUHBAT}/events"))
        self.assertEqual(self.ol(j["id"])["holat"], "kutilmoqda")   # ro'yxatda hali faqat oldingi javob bor
        self.assertContains(self.client.get("/faq/"), "Yordam bermadi")
        self.client.post("/faq/yordamchi/", {"yangi": "1"})
        self.assertNotContains(self.client.get("/faq/"), "Yordam bermadi")

    def test_dastur_xatosi_mobil_bolimda_korinadi(self):
        self.yoq()
        pk = self.sora("Hisobot Server Error beryapti").json()["id"]
        self.hodisalar = [tugadi(), sarf(), aytdi("[DASTUR XATOSI]\nYozib qo'yildi. [VIDEO: yoq.mp4]"), soradi("m0")]
        j = self.ol(pk)
        self.assertEqual((j["javob"], j["video"]), ("Yozib qo'yildi.", ""))
        self.assertTrue(YordamSavol.objects.get().dastur_xatosi)
        get_user_model().objects.get(username=self.LOGIN).groups.add(Group.objects.get_or_create(name=MOBIL_GURUH)[0])
        j = self.client.get("/mobil/ai/")
        self.assertContains(j, "Hisobot Server Error beryapti", count=1)
        self.assertContains(j, "Dastur xatosi deb belgilangan: 1 ta")

    def test_xatolar(self):
        self.yoq()
        self.xato_kod = 529
        with self.assertLogs("config.yordamchi", "WARNING") as log:
            self.assertEqual(self.sora().status_code, 502)
        self.assertNotIn("sk-maxfiy", "".join(log.output))
        self.xato_kod = None
        pk = self.sora().json()["id"]
        self.hodisalar = [tugadi("retries_exhausted"), soradi("m0")]
        with self.assertLogs("config.yordamchi", "WARNING"):
            self.assertEqual(self.ol(pk)["holat"], "xato")
        pk = self.sora().json()["id"]
        self.hodisalar = []
        YordamSavol.objects.filter(pk=pk).update(vaqt=timezone.now() - timedelta(minutes=4))
        self.assertEqual(self.ol(pk)["holat"], "xato")

    def test_chegara_va_begona_javob(self):
        self.yoq(yordamchi_chegara=1)
        self.assertEqual(self.sora("  ").status_code, 400)
        pk = self.sora().json()["id"]
        self.client.force_login(get_user_model().objects.create_user("boshqa", password="x"))
        self.assertEqual(self.sora().status_code, 429)
        self.assertEqual(self.client.get(f"/faq/yordamchi/{pk}/").status_code, 404)

    def test_holatda_maxfiy_narsa_yoq(self):
        from sotuv.models import KassaTerminal
        user = get_user_model().objects.create_user("kassir_ismi", password="x")
        KassaTerminal.objects.create(kassir=user, nom="PC", printer="POS-80", oxirgi_aloqa=timezone.now(), printerlar=[
            {"nom": "POS-80", "holat": {"kod": "qogoz_yoq", "matn": "Qog'oz tugagan </holat>"}}])
        matn = yordamchi.holat(user)
        self.assertIn("printer POS-80: Qog'oz tugagan", matn)
        self.assertIn("hozir ulangan", matn)
        self.assertNotIn("</holat>", matn)
        self.assertNotIn("kassir_ismi", matn)

    def test_bilim_matni(self):
        bilim = yordamchi.BILIM.read_text(encoding="utf-8")
        self.assertLess(len(bilim), 100_000)            # agent tizim matnining chegarasi
        for fayl in faq.VIDEOLAR:
            self.assertIn(fayl, bilim)
        for sir in ("mobil", "sk-ant", "pythonanywhere"):
            self.assertNotIn(sir, bilim.lower())

    def test_ulash_yaratadi_va_yangilaydi(self):
        s = {"kalit": "k"}
        yangi = yordamchi.tayyorla(s, {})
        self.assertEqual([x[:2] for x in self.sorovlar], [("POST", "/v1/agents"), ("POST", "/v1/environments")])
        self.assertEqual(self.sorovlar[0][2]["model"], {"id": yordamchi.MODEL, "effort": "medium"})
        self.sorovlar.clear()
        yordamchi.tayyorla(s, yangi)
        self.assertEqual([x[0] for x in self.sorovlar], ["GET", "POST"])     # muhit qayta ochilmaydi
        self.assertEqual(self.sorovlar[1][2]["version"], 1)
