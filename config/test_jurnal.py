"""Ombor jurnali kassa kompyuteriga: sayt manzili va yordamchidagi mijoz."""
import importlib.util
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch

from django.conf import settings
from django.test import TestCase
from django.urls import reverse

from config import jurnal as sayt
from ombor.models import OmborJurnal
from .test_zaxira import TOKEN_A, terminal

_papka = str(Path(settings.BASE_DIR) / 'kassa_yordamchi')
sys.path.insert(0, _papka)          # jurnal.py o'zining `zaxira` moduliga tayanadi
try:
    _spec = importlib.util.spec_from_file_location('kassa_jurnal', Path(_papka) / 'jurnal.py')
    kj = importlib.util.module_from_spec(_spec)
    _spec.loader.exec_module(kj)
finally:
    sys.path.remove(_papka)


class JurnalTest(TestCase):
    def setUp(self):
        terminal('kassa1', TOKEN_A)
        self.config = {'url': 'https://sayt.test/', 'token': TOKEN_A}

    def sorov(self, config, keyin):
        r = self.client.post(reverse('kassa_agent_jurnal'), json.dumps({'keyin': keyin}),
                             content_type='application/json', headers={'Authorization': 'Bearer ' + config['token']})
        self.assertEqual(r.status_code, 200)
        return r.json()

    def yoz(self, n):
        for i in range(n):
            OmborJurnal.objects.create(kim='kassa1', hujjat='Megamir №1', matn=f'yozuv\n{i}')

    def test_kalitsiz_berilmaydi(self):
        self.assertEqual(self.client.post(reverse('kassa_agent_jurnal')).status_code, 401)

    def test_yangilari_bir_martadan_yoziladi(self):
        self.yoz(5)
        with (TemporaryDirectory() as papka, patch.object(kj, '_sorov', self.sorov),
              patch.object(sayt, 'BIR_MARTADA', 2)):
            self.assertEqual(kj.ol(self.config, papka), 5)
            self.assertEqual(kj.ol(self.config, papka), 0)
            self.yoz(1)
            self.assertEqual(kj.ol(self.config, papka), 1)
            fayl, = Path(papka).glob('ombor_*.log')
            satrlar = fayl.read_text(encoding='utf-8').splitlines()
        self.assertEqual(len(satrlar), 6)
        self.assertTrue(satrlar[0].endswith('| INFO | kassa1 | Megamir №1 | yozuv 0'))

    def test_baza_eskisidan_tiklansa_toxtab_qolmaydi(self):
        self.yoz(2)
        self.assertEqual(self.sorov(self.config, 999)['oxirgi'], OmborJurnal.objects.last().pk)
