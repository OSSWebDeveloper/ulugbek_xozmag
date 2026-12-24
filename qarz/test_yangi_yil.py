"""Bosh sahifadagi yangi yil bezagi: qachon yoqiladi, nimani sanaydi."""
from datetime import datetime, timezone as dt_timezone
from unittest.mock import patch

from django.urls import reverse
from django.utils import timezone

from config.sinov import KirganTest

from .yangi_yil import bezak


def vaqt(*a):
    return timezone.make_aware(datetime(*a))


class YangiYilTest(KirganTest):
    def sahifa(self, *a):
        with patch("qarz.views.yangi_yil.bezak", return_value=bezak(vaqt(*a))):
            return self.client.get(reverse("qarz:boshlash"))

    def test_mavsum_chegaralari(self):
        self.assertIsNone(bezak(vaqt(2026, 12, 19, 23, 59, 59)))
        self.assertFalse(bezak(vaqt(2026, 12, 20))["bayram"])
        self.assertFalse(bezak(vaqt(2026, 12, 31, 23, 59, 59))["bayram"])
        self.assertTrue(bezak(vaqt(2027, 1, 1))["bayram"])
        self.assertTrue(bezak(vaqt(2027, 1, 7, 23, 59, 59))["bayram"])
        self.assertIsNone(bezak(vaqt(2027, 1, 8)))
        self.assertIsNone(bezak(vaqt(2027, 7, 1)))

    def test_kelayotgan_yil_va_qolgan_vaqt(self):
        b = bezak(vaqt(2026, 12, 24, 22, 34, 13))
        self.assertEqual([b[k] for k in ("yil", "kun", "soat", "minut", "sekund")],
                         [2027, 7, 1, 25, 47])
        self.assertEqual(bezak(vaqt(2026, 12, 31, 23, 59, 59))["qoldi"], 1)
        self.assertEqual([bezak(vaqt(2027, 1, 1))[k] for k in ("yil", "qoldi")], [2027, 0])

    def test_yil_toshkent_vaqtida_almashadi(self):
        utc = datetime(2026, 12, 31, 19, 0, tzinfo=dt_timezone.utc)      # Toshkentda 1-yanvar 00:00
        self.assertTrue(bezak(utc)["bayram"])

    def test_dekabrda_taymer_chiqadi_tugmalar_joyida(self):
        j = self.sahifa(2026, 12, 25, 12)
        self.assertContains(j, 'data-qoldi="561600"')
        self.assertContains(j, '<div class="yy-yil">2027</div>', html=True)
        self.assertContains(j, "css/yangi_yil.css")
        self.assertIn("no-store", j["Cache-Control"])
        self.tugmalar(j)

    def test_yanvarda_tabrik(self):
        j = self.sahifa(2027, 1, 3)
        self.assertContains(j, "yy-taxta yy-bayram")
        self.assertContains(j, 'data-qoldi="0"')

    def test_boshqa_kunlarda_oddiy_sahifa(self):
        j = self.sahifa(2027, 1, 8)
        self.assertNotContains(j, "yangi_yil")
        self.assertNotContains(j, "yy-")
        self.assertNotIn("Cache-Control", j)
        self.tugmalar(j)

    def tugmalar(self, j):
        for nom in ("sotuv:boshlash", "qarz:qidirish", "qarz:yangi_qarzdor", "sotuv:royxat",
                    "qarz:qarzdorlar", "ombor:royxat", "ombor:mahsulot_yangi"):
            self.assertRegex(j.content.decode(), f'<a class="tanlov[^"]*" href="{reverse(nom)}"')
