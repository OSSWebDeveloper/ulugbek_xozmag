"""Kassa yordamchisining ochiq PowerShell jarayoni va chop qismi (kassa_yordamchi/)."""
import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from django.test import SimpleTestCase

from kassa_yordamchi import agent
from kassa_yordamchi.ps_xizmat import PsXizmat


class ChopEtTests(SimpleTestCase):
    def test_warm_worker_used_and_errors_reported(self):
        chop = MagicMock()
        self.assertIsNone(agent.chop_et(chop, 'chek_print.ps1', 'chek.json'))
        chop.skript.assert_called_once_with('chek_print.ps1', 'chek.json', timeout=40)
        chop.skript.side_effect = RuntimeError('Printer topilmadi')
        self.assertIn('Printer topilmadi', agent.chop_et(chop, 'chek_print.ps1', 'chek.json'))

    @patch.object(agent.subprocess, 'run')
    def test_timeout_is_not_printed_again(self, run):
        chop = MagicMock()
        chop.skript.side_effect = TimeoutError()
        self.assertIn('qayta chiqaring', agent.chop_et(chop, 'chek_print.ps1', 'chek.json'))
        run.assert_not_called()

    @patch.object(agent.subprocess, 'run')
    def test_falls_back_when_worker_cannot_start(self, run):
        run.return_value.returncode = 0
        chop = MagicMock()
        chop.skript.side_effect = FileNotFoundError()
        self.assertIsNone(agent.chop_et(chop, 'chek_print.ps1', 'chek.json'))
        run.assert_called_once()


@unittest.skipUnless(os.name == 'nt', 'PowerShell faqat Windows kompyuterida')
class PsXizmatTests(SimpleTestCase):
    """Haqiqiy powershell.exe bilan: bitta jarayon xatodan keyin ham ishlayveradi."""

    def test_worker_survives_errors_and_keeps_text(self):
        papka = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, papka, True)
        skript = Path(__file__).resolve().parents[1] / 'sotuv' / 'chek_print.ps1'
        data = papka / 'chek.json'
        data.write_text(json.dumps({'blocks': [{'kind': 'title', 'text': 'XOZMAG'},
                                               {'kind': 'item', 'text': 'Lampochka', 'right': '10 000'}]}))
        (papka / 'yomon.json').write_text('{buzuq')
        w = PsXizmat()
        self.addCleanup(w.toxtat)
        w.skript(skript, data, preview=papka / 'a.png')
        self.assertTrue((papka / 'a.png').exists())
        jarayon = w.p.pid
        with self.assertRaises(RuntimeError):
            w.skript(skript, papka / 'yomon.json', preview=papka / 'b.png')
        w.skript(skript, data, preview=papka / 'c.png')
        self.assertEqual(w.p.pid, jarayon)  # exit emas, xato: jarayon yopilmadi
        self.assertEqual(w.kod("'Привет, oʻzbek'").strip(), 'Привет, oʻzbek')
