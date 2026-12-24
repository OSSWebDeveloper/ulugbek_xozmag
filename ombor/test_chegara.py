from decimal import Decimal as D

from django.test import TestCase

from . import chegara as ch
from .models import Mahsulot


class ChegaraTest(TestCase):
    def test_toifa_va_baza_sharti_bir_xil(self):
        kutilgan = {(D("0"), D("5")): ch.YOQ, (D("0"), None): ch.YOQ, (D("7"), None): ch.CHIZIQSIZ,
                    (D("4"), D("5")): ch.QIZIL, (D("5"), D("5")): ch.QIZIL, (D("5.5"), D("5")): ch.SARIQ,
                    (D("8"), D("5")): ch.SARIQ, (D("8.001"), D("5")): ch.YASHIL, (D("9"), D("5")): ch.YASHIL,
                    (D("1"), D("0")): ch.SARIQ}
        for i, ((qoldiq, chegara), nom) in enumerate(kutilgan.items()):
            m = Mahsulot.objects.create(nom=f"T{i}", qoldiq=qoldiq, chegara=chegara)
            self.assertEqual(m.toifa, nom, (qoldiq, chegara))
            topildi = [t for t, _ in ch.TOIFALAR if Mahsulot.objects.filter(ch.shart(t), pk=m.pk).exists()]
            self.assertEqual(topildi, [nom], (qoldiq, chegara))
