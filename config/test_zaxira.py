"""Har kungi 20:00 zaxirasi: sayt manzili (config/zaxira.py) va kassa
yordamchisidagi mijoz (kassa_yordamchi/zaxira.py)."""
from datetime import date, datetime, timedelta
import email.message
import gzip
import hashlib
import importlib.util
import io
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from unittest.mock import patch

from django.conf import settings
from django.contrib.auth import get_user_model
from django.test import Client, LiveServerTestCase, SimpleTestCase, TransactionTestCase, override_settings
from django.urls import reverse

from config import zaxira as sz
from config.kassa_agent import digest
from ombor.models import Mahsulot
from sotuv.models import KassaTerminal

_spec = importlib.util.spec_from_file_location(
    'kassa_zaxira', Path(settings.BASE_DIR) / 'kassa_yordamchi' / 'zaxira.py')
kz = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(kz)

TOKEN_A = 'a' * 64
TOKEN_B = 'c' * 64


def terminal(username, token, active=True):
    user = get_user_model().objects.create_user(username=username, password='x-parol-123', is_active=active)
    return KassaTerminal.objects.create(kassir=user, kalit_hash=digest(token))


class _TempMalumot:
    def setUp(self):
        super().setUp()
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.malumot = Path(self.temp.name)
        override = override_settings(MALUMOT_DIR=self.malumot)
        override.enable()
        self.addCleanup(override.disable)


class ZaxiraManzilTests(_TempMalumot, TransactionTestCase):
    # Nusxa alohida ulanish bilan olinadi — ma'lumot commit qilingan bo'lishi kerak
    def setUp(self):
        super().setUp()
        Mahsulot.objects.create(nom='Bolg‘a zaxira', qoldiq=7, narx=45000)
        self.a = terminal('kassa1', TOKEN_A)
        self.b = terminal('kassa2', TOKEN_B)
        self.url = reverse('kassa_agent_zaxira')

    def post(self, token=None, **extra):
        if token:
            extra['HTTP_AUTHORIZATION'] = 'Bearer ' + token
        return Client().post(self.url, b'{}', content_type='application/json', **extra)

    def nusxa_fayllari(self):
        return [f for f in (self.malumot / 'zaxira_nusxa').iterdir() if sz.NOM.match(f.name)]

    def ochiq_baza(self, response):
        raw = gzip.decompress(b''.join(response.streaming_content))
        path = self.malumot / 'olingan.sqlite3'
        path.write_bytes(raw)
        return raw, path

    def test_token_required(self):
        self.assertEqual(self.post().status_code, 401)
        self.assertEqual(self.post('f' * 64).status_code, 401)
        self.assertEqual(self.post('short', ).status_code, 401)
        self.assertEqual(Client().get(self.url, HTTP_AUTHORIZATION='Bearer ' + TOKEN_A).status_code, 405)
        self.assertFalse((self.malumot / 'zaxira_nusxa').exists() and self.nusxa_fayllari())

    def test_backup_then_extends_pythonanywhere_on_close(self):
        from unittest.mock import patch
        with patch('config.pa_uzaytir.kunlik_uzaytir') as uzaytir:
            response = self.post(TOKEN_A)
            self.assertEqual(response.status_code, 200)
            uzaytir.assert_not_called()  # javob yuborilmaguncha PA ga kirilmaydi
            b''.join(response.streaming_content)
            response.close()
            uzaytir.assert_called_once_with(fon=False)
            uzaytir.reset_mock()
            self.post().close()  # kalitsiz so'rov PA ga tegmaydi
            uzaytir.assert_not_called()

    def test_inactive_cashier_rejected(self):
        terminal('eski', 'd' * 64, active=False)
        self.assertEqual(self.post('d' * 64).status_code, 401)

    def test_full_copy_with_sha256(self):
        response = self.post(TOKEN_A)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response['Content-Type'], 'application/gzip')
        self.assertIn('attachment', response['Content-Disposition'])
        self.assertEqual(response['X-Zaxira-Siqish'], 'gzip')
        self.assertIn('+05:00', response['X-Zaxira-Vaqt'])
        raw, path = self.ochiq_baza(response)
        self.assertEqual(hashlib.sha256(raw).hexdigest(), response['X-Zaxira-Sha256'])
        self.assertEqual(len(raw), int(response['X-Zaxira-Hajm']))
        self.assertTrue(raw.startswith(b'SQLite format 3\x00'))
        con = sqlite3.connect(path)
        try:
            self.assertEqual(con.execute('PRAGMA integrity_check').fetchone()[0], 'ok')
            rows = con.execute(f'SELECT nom, qoldiq FROM {Mahsulot._meta.db_table}').fetchall()
            users = con.execute('SELECT username FROM auth_user').fetchall()
        finally:
            con.close()
        self.assertIn(('Bolg‘a zaxira', 7), [(n, int(q)) for n, q in rows])
        self.assertIn(('kassa2',), users)

    def test_snapshot_shared_and_rate_limited(self):
        first = self.post(TOKEN_A)
        b''.join(first.streaming_content)
        second = self.post(TOKEN_B)
        b''.join(second.streaming_content)
        self.assertEqual(second.status_code, 200)
        # Ikkinchi qurilma o'sha nusxani oladi — ikkinchi marta nusxa olinmaydi
        self.assertEqual(first['X-Zaxira-Sha256'], second['X-Zaxira-Sha256'])
        self.assertEqual(first['X-Zaxira-Vaqt'], second['X-Zaxira-Vaqt'])
        self.assertEqual(len(self.nusxa_fayllari()), 1)
        again = self.post(TOKEN_A)
        self.assertEqual(again.status_code, 429)
        self.assertTrue(int(again['Retry-After']) > 0)
        self.assertIn('daqiqadan keyin', again.json()['xato'])

    def test_new_shared_snapshot_allowed_and_old_removed(self):
        b''.join(self.post(TOKEN_A).streaming_content)
        # A ning nusxasi eskirdi (ulashish muddati o'tdi)
        old = self.nusxa_fayllari()[0]
        m = sz.NOM.match(old.name)
        old.rename(old.with_name(f'nusxa_{int(m.group(1)) - sz.UMR - 5}_{m.group(2)}_{m.group(3)}.sqlite3.gz'))
        Mahsulot.objects.create(nom='Yangi tovar', qoldiq=1, narx=1)
        b_resp = self.post(TOKEN_B)
        self.assertEqual(b_resp.status_code, 200)
        b''.join(b_resp.streaming_content)
        files = self.nusxa_fayllari()
        self.assertEqual(len(files), 1)  # eskisi o'chirildi
        self.assertNotEqual(files[0].name, old.name)
        # A yaqinda yuklagan, lekin bu B uchun olingan yangi ulashilgan nusxa
        a_resp = self.post(TOKEN_A)
        self.assertEqual(a_resp.status_code, 200)
        _, path = self.ochiq_baza(a_resp)
        con = sqlite3.connect(path)
        try:
            self.assertEqual(con.execute(f"SELECT count(*) FROM {Mahsulot._meta.db_table} "
                                         "WHERE nom='Yangi tovar'").fetchone()[0], 1)
        finally:
            con.close()
        self.assertEqual(self.post(TOKEN_A).status_code, 429)

    def test_busy_lock_returns_503(self):
        p = sz.papka()
        (p / '.qulf').write_text('')
        with patch.object(sz, 'QULF_KUTISH', 0):
            response = self.post(TOKEN_A)
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response['Retry-After'], '60')


@override_settings(ROOT_URLCONF='config.urls')
class ZaxiraMijozJonliTests(_TempMalumot, LiveServerTestCase):
    """Haqiqiy HTTP orqali: urllib → Django → gzip oqim → Documents\\backup."""

    def setUp(self):
        super().setUp()
        Mahsulot.objects.create(nom='Jonli tovar', qoldiq=3, narx=1000)
        terminal('kassa1', TOKEN_A)
        self.root = self.malumot / 'agent'
        self.root.mkdir()
        self.backup = self.malumot / 'Documents' / 'backup'

    def test_download_verify_and_status(self):
        config = {'url': self.live_server_url, 'token': TOKEN_A}
        state = {}
        hozir = datetime(2026, 12, 5, 20, 0, 30)
        holat = kz.urinish(self.root, config, state, hozir, self.backup)
        self.assertEqual(holat['sana'], '2026-12-05')
        fayl = self.backup / 'xozmag_2026-12-05.sqlite3'
        self.assertTrue(fayl.exists())
        self.assertEqual([f.name for f in self.backup.iterdir()], [fayl.name])  # .tmp qolmadi
        con = sqlite3.connect(fayl)
        try:
            self.assertEqual(con.execute(f"SELECT qoldiq FROM {Mahsulot._meta.db_table} "
                                         "WHERE nom='Jonli tovar'").fetchone()[0], 3)
        finally:
            con.close()
        self.assertEqual(state['zaxira'], {'oxirgi': '2026-12-05 20:00', 'fayl': str(fayl), 'xato': ''})
        self.assertEqual(kz.oxirgi_sana(kz.holat_oqi(self.root)), date(2026, 12, 5))

    def test_bad_token_reports_error(self):
        state = {'zaxira': {'oxirgi': '2026-12-04 20:00', 'fayl': 'x', 'xato': ''}}
        holat = kz.urinish(self.root, {'url': self.live_server_url, 'token': 'e' * 64}, state,
                           datetime(2026, 12, 5, 20, 0), self.backup)
        self.assertIsNone(holat)
        self.assertEqual(state['zaxira']['oxirgi'], '2026-12-04 20:00')
        self.assertIn('Kalit bekor qilingan', state['zaxira']['xato'])
        self.assertEqual(kz.holat_oqi(self.root), {})


class _Javob(io.BytesIO):
    def __init__(self, data, headers):
        super().__init__(data)
        self.headers = email.message.Message()
        for k, v in headers.items():
            self.headers[k] = v


class _Ochuvchi:
    def __init__(self, javob):
        self.javob = javob

    def open(self, request, timeout=None):
        return self.javob


class ZaxiraMijozTests(SimpleTestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.dir = Path(self.temp.name)
        self.config = {'url': 'https://sinov.example', 'token': TOKEN_A}

    def test_kerakmi(self):
        bugun = date(2026, 12, 5)
        self.assertFalse(kz.kerakmi(datetime(2026, 12, 5, 19, 59, 59), None))
        self.assertTrue(kz.kerakmi(datetime(2026, 12, 5, 20, 0), None))
        self.assertTrue(kz.kerakmi(datetime(2026, 12, 5, 20, 0), bugun - timedelta(days=1)))
        self.assertFalse(kz.kerakmi(datetime(2026, 12, 5, 21, 0), bugun))
        self.assertTrue(kz.kerakmi(datetime(2026, 12, 5, 23, 59), date(2026, 11, 1)))
        self.assertFalse(kz.kerakmi(datetime(2026, 12, 6, 0, 1), bugun))
        self.assertEqual(kz.fayl_nomi(bugun), 'xozmag_2026-12-05.sqlite3')

    def test_retention_only_own_files(self):
        nomlar = [kz.fayl_nomi(date(2026, 1, 1) + timedelta(days=i)) for i in range(65)]
        begona = ['boshqa.txt', 'xozmag_2026-13-01.sqlite3', 'xozmag_2026-01-01.sqlite3.tmp',
                  'Xozmag_2025-01-01.sqlite3', 'xozmag_2025-01-01.sqlite3.bak']
        for nom in nomlar + begona:
            (self.dir / nom).write_bytes(b'x')
        ochirildi = kz.eskilarini_ochir(self.dir)
        self.assertEqual(sorted(ochirildi), nomlar[:5])
        qolgan = {f.name for f in self.dir.iterdir()}
        self.assertEqual(qolgan, set(nomlar[5:]) | set(begona))
        self.assertEqual(kz.ochiriladiganlar(nomlar[5:]), [])

    def yukla(self, raw, sha=None, gz=True):
        headers = {'X-Zaxira-Sha256': sha or hashlib.sha256(raw).hexdigest()}
        if gz:
            headers['X-Zaxira-Siqish'] = 'gzip'
            raw = gzip.compress(raw)
        with patch.object(kz.urllib.request, 'build_opener', return_value=_Ochuvchi(_Javob(raw, headers))):
            return kz.yukla(self.config, self.dir / 'backup', date(2026, 12, 5))

    def sqlite_bytes(self):
        path = self.dir / 'manba.sqlite3'
        con = sqlite3.connect(path)
        con.execute('CREATE TABLE t (x)')
        con.execute('INSERT INTO t VALUES (42)')
        con.commit()
        con.close()
        return path.read_bytes()

    def test_mocked_download_ok(self):
        raw = self.sqlite_bytes()
        yol = self.yukla(raw)
        self.assertEqual(yol.read_bytes(), raw)
        self.assertEqual(yol.name, 'xozmag_2026-12-05.sqlite3')

    def test_sha_mismatch_rejected_and_tmp_removed(self):
        with self.assertRaisesRegex(kz.ZaxiraXato, 'sha256'):
            self.yukla(self.sqlite_bytes(), sha='0' * 64)
        self.assertEqual(list((self.dir / 'backup').iterdir()), [])

    def test_not_sqlite_rejected(self):
        with self.assertRaisesRegex(kz.ZaxiraXato, 'SQLite'):
            self.yukla(b'<html>kirish</html>' * 10, gz=False)
        self.assertEqual(list((self.dir / 'backup').iterdir()), [])

    def test_missing_header_rejected(self):
        with patch.object(kz.urllib.request, 'build_opener',
                          return_value=_Ochuvchi(_Javob(b'<html></html>', {}))):
            with self.assertRaisesRegex(kz.ZaxiraXato, 'boshqa javob'):
                kz.yukla(self.config, self.dir / 'backup', date(2026, 12, 5))

    def test_truncated_gzip_rejected(self):
        raw = self.sqlite_bytes()
        data = gzip.compress(raw)[:-20]
        headers = {'X-Zaxira-Sha256': hashlib.sha256(raw).hexdigest(), 'X-Zaxira-Siqish': 'gzip'}
        with patch.object(kz.urllib.request, 'build_opener', return_value=_Ochuvchi(_Javob(data, headers))):
            with self.assertRaisesRegex(kz.ZaxiraXato, 'uzildi'):
                kz.yukla(self.config, self.dir / 'backup', date(2026, 12, 5))
        self.assertEqual(list((self.dir / 'backup').iterdir()), [])

    def test_documents_folder_resolves(self):
        papka = kz.documents_papka()
        self.assertTrue(papka.is_absolute())
        self.assertEqual(kz.backup_papka(), papka / 'backup')

    def run_loop(self, boshlanish, soatlar, natijalar, holat=None):
        """`ishla` ni soxta soat bilan aylantiradi; har `wait` 60 soniya suradi."""
        if holat:
            kz.holat_yoz(self.dir, holat)
        clock = {'t': boshlanish}
        oxir = boshlanish + timedelta(hours=soatlar)
        chaqiruvlar = []
        xabarlar = []

        class Stop:
            def is_set(self):
                return clock['t'] >= oxir

            def wait(self, s):
                clock['t'] += timedelta(seconds=s)

        def urinish(root, config, state, hozir, papka=None):
            chaqiruvlar.append(hozir)
            ok = natijalar(hozir)
            if ok:
                h = {'sana': hozir.date().isoformat(), 'vaqt': hozir.strftime('%Y-%m-%d %H:%M'), 'fayl': 'f'}
                kz.holat_yoz(root, h)
                state['zaxira'] = {'oxirgi': h['vaqt'], 'fayl': 'f', 'xato': ''}
                return h
            state['zaxira'] = {'oxirgi': None, 'fayl': '', 'xato': 'Saytga ulanib bo‘lmadi.'}
            return None

        state = {}

        class State(dict):
            def __setitem__(self, k, v):
                if k == 'zaxira_xabar':
                    xabarlar.append((clock['t'], v))
                super().__setitem__(k, v)

        state = State()
        with patch.object(kz, 'urinish', side_effect=urinish):
            kz.ishla(self.dir, self.config, Stop(), state, soat=lambda: clock['t'])
        return chaqiruvlar, xabarlar, state

    def test_loop_once_a_day(self):
        calls, msgs, state = self.run_loop(datetime(2026, 12, 5, 19, 0), 26, lambda h: True)
        self.assertEqual([c.strftime('%d %H:%M') for c in calls], ['05 20:00', '06 20:00'])
        self.assertEqual(len(msgs), 2)
        self.assertIn('zaxiralandi', msgs[0][1])

    def test_loop_catch_up_after_20(self):
        calls, _, _ = self.run_loop(datetime(2026, 12, 5, 22, 30), 1, lambda h: True,
                                    holat={'sana': '2026-12-04', 'vaqt': '2026-12-04 20:00', 'fayl': 'f'})
        self.assertEqual([c.strftime('%H:%M') for c in calls], ['22:30'])

    def test_loop_already_done_today(self):
        calls, _, state = self.run_loop(datetime(2026, 12, 5, 21, 0), 2, lambda h: True,
                                        holat={'sana': '2026-12-05', 'vaqt': '2026-12-05 20:01', 'fayl': 'f'})
        self.assertEqual(calls, [])
        self.assertEqual(state['zaxira']['oxirgi'], '2026-12-05 20:01')

    def test_loop_retries_every_10_minutes_until_midnight(self):
        calls, msgs, _ = self.run_loop(datetime(2026, 12, 5, 23, 0), 2, lambda h: False)
        self.assertEqual([c.strftime('%H:%M') for c in calls],
                         ['23:00', '23:10', '23:20', '23:30', '23:40', '23:50'])
        self.assertEqual(len(msgs), 1)  # xato xabari kunda bir marta
        self.assertIn('olinmadi', msgs[0][1])

    def test_loop_retry_then_success(self):
        calls, msgs, _ = self.run_loop(datetime(2026, 12, 5, 20, 0), 2,
                                       lambda h: h >= datetime(2026, 12, 5, 20, 15))
        self.assertEqual([c.strftime('%H:%M') for c in calls], ['20:00', '20:10', '20:20'])
        self.assertEqual([m[1].split(':')[0] for m in msgs], ['Baza zaxirasi olinmadi', 'Baza zaxiralandi'])

    def test_boshla_returns_immediately(self):
        import threading
        stop = threading.Event()
        stop.set()
        chaqirildi = threading.Event()
        with patch.object(kz, 'ishla', side_effect=lambda *a: chaqirildi.set()):
            self.assertIsNone(kz.boshla(self.dir, self.config, stop, {}))
            self.assertTrue(chaqirildi.wait(5))
