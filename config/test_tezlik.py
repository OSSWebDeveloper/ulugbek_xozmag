"""Kassa tezligi: statik fayllar qayta so'ralmaydi, yordamchi bitta ulanishni ishlatadi."""
import json
import sys
import threading
import urllib.error
from http.server import BaseHTTPRequestHandler, HTTPServer

from django.conf import settings
from django.contrib.auth import get_user_model
from django.test import SimpleTestCase, TestCase


class StatikTest(TestCase):
    def test_sahifadagi_fayllar_bir_yil_keshlanadi(self):
        import re
        self.client.force_login(get_user_model().objects.create_user("k", password="x"))
        sahifa = self.client.get("/sotuv/yangi/", follow=True).content.decode()
        manzillar = re.findall(r'(?:src|href)="(/s/[^"]+)"', sahifa)
        self.assertGreater(len(manzillar), 10)
        self.assertNotIn('src="/static/', sahifa)
        self.client.logout()
        for m in manzillar:
            j = self.client.get(m.replace("&amp;", "&"))
            self.assertEqual(j.status_code, 200, m)
            self.assertIn("immutable", j["Cache-Control"])
            self.assertFalse(j.cookies)
            self.assertNotIn("Cookie", j.get("Vary", ""))

    def test_mobil_va_yangi_hisobda_ham_ochiladi(self):
        from .test_mobil_himoya import mobil_yarat
        mobil_yarat()
        self.client.force_login(get_user_model().objects.get(username="mobil"))
        for y in ("css/mobil.css", "js/mobil.js", "css/uslub.css"):
            self.assertEqual(self.client.get(f"/s/{y}?v=1").status_code, 200, y)

    def test_papkadan_tashqariga_chiqmaydi(self):
        for y in ("../config/settings.py", "..%2fdb.sqlite3", "css/", "yoq.css"):
            self.assertIn(self.client.get("/s/" + y).status_code, (400, 404), y)


class UlanishTest(SimpleTestCase):
    def setUp(self):
        sys.path.insert(0, str(settings.BASE_DIR / "kassa_yordamchi"))
        self.addCleanup(sys.path.remove, str(settings.BASE_DIR / "kassa_yordamchi"))
        import agent
        self.agent = agent
        agent._ulanish.clear()
        holat = self.holat = {"ulanish": 0, "sorov": 0, "kod": 200, "uz": False}

        class S(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def setup(self):
                holat["ulanish"] += 1
                super().setup()

            def do_POST(self):
                self.rfile.read(int(self.headers["Content-Length"]))
                holat["sorov"] += 1
                t = json.dumps({"ok": True, "n": holat["sorov"]}).encode()
                self.send_response(holat["kod"])
                self.send_header("Content-Length", str(len(t)))
                self.end_headers()
                self.wfile.write(t)
                self.close_connection = holat["uz"]

            def log_message(self, *a):
                pass
        from socketserver import ThreadingMixIn
        Server = type("Server", (ThreadingMixIn, HTTPServer), {"daemon_threads": True})
        self.server = Server(("127.0.0.1", 0), S)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.config = {"url": f"http://127.0.0.1:{self.server.server_port}", "token": "t"}

    def test_bitta_ulanish(self):
        for n in (1, 2, 3):
            self.assertEqual(self.agent.exchange(self.config, {})["n"], n)
        self.assertEqual(self.holat["ulanish"], 1)

    def test_uzilgan_ulanish_tiklanadi(self):
        self.holat["uz"] = True         # server javobdan keyin ulanishni jimgina yopadi
        for n in (1, 2, 3):
            self.assertEqual(self.agent.exchange(self.config, {})["n"], n)
        self.assertEqual(self.holat["sorov"], 3)

    def test_xatolar_avvalgidek(self):
        self.holat["kod"] = 401
        with self.assertRaises(urllib.error.HTTPError):
            self.agent.exchange(self.config, {})
        with self.assertRaises(OSError):
            self.agent.exchange({"url": "http://127.0.0.1:9", "token": "t"}, {})
