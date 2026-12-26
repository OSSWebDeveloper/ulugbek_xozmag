"""Jonli qidiruv (static/js/jonli_qidiruv.js) almashtiradigan bo'laklar sahifada bo'lishi shart."""
import re

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from .models import Mahsulot


class JonliQidiruvTest(TestCase):
    def setUp(self):
        self.client.force_login(get_user_model().objects.create_user("xodim", password="x"))

    def qismlar(self, **q):
        j = self.client.get(reverse("ombor:royxat"), q)
        self.assertContains(j, "data-jonli>", count=1)
        return j, sorted(re.findall(r'data-jonli-qism="(\w+)"', j.content.decode()))

    def test_bolaklar_natija_bolsa_ham_bolmasa_ham_bor(self):
        Mahsulot.objects.bulk_create([Mahsulot(nom=f"Lampochka {i}", kod=f"{i:04}") for i in range(1, 61)])
        kerak = ["eksport", "qatorlar", "sahifalar", "soni", "toifalar"]
        j, bor = self.qismlar()                 # ikki sahifa
        self.assertEqual(bor, kerak)
        self.assertContains(j, 'class="sahifalash"')
        j, bor = self.qismlar(q="lampochka 7")  # sahifalash yo'q
        self.assertEqual(bor, kerak)
        self.assertNotContains(j, 'class="sahifalash"')
        self.assertContains(j, "q=lampochka+7")     # Excel ham shu qidiruv bilan
        j, bor = self.qismlar(q="yo'q narsa")
        self.assertEqual(bor, kerak)
        self.assertContains(j, "Bunday tovar yo'q")
