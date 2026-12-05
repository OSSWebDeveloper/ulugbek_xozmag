"""O'rnatuvchi (Xozmag Kassa/Server) uchun kalit olish va yordamchining printer kuzatuvi."""
import io
import json
import shutil
import tempfile
import zipfile
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import Client, SimpleTestCase, TestCase, override_settings
from django.urls import reverse

from config.kassa_agent import digest
from config.sinov import KirganTest
from sotuv.models import KassaTerminal

from kassa_yordamchi import printer_kuzatuv as pk


class _TempKeys:
    def setUp(self):
        super().setUp()
        cache.clear()
        self.addCleanup(cache.clear)
        papka = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, papka, True)
        settings = override_settings(MALUMOT_DIR=papka)
        settings.enable()
        self.addCleanup(settings.disable)
        kutish = patch('config.kassa_agent.ULASH_KUTISH', 0)
        kutish.start()
        self.addCleanup(kutish.stop)


@override_settings(HOST='')
class UlashTests(_TempKeys, TestCase):
    PAROL = 'Kassa-parol-2026'

    def setUp(self):
        super().setUp()
        self.user = get_user_model().objects.create_user(username='kassa1', password=self.PAROL)
        self.url = reverse('kassa_agent_ulash')

    def ulash(self, login='kassa1', parol=None, **extra):
        return Client().post(self.url, json.dumps({'username': login, 'password': parol or self.PAROL}),
                             content_type='application/json', **extra)

    def test_good_login_returns_working_token(self):
        response = self.ulash()
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(data['kassir'], 'kassa1')
        self.assertEqual(data['url'], 'http://testserver')
        self.assertRegex(data['token'], r'^[0-9a-f]{64}$')
        self.assertEqual(response['Cache-Control'], 'no-store')
        terminal = KassaTerminal.objects.get(kassir=self.user)
        self.assertEqual(terminal.kalit_hash, digest(data['token']))
        poll = Client().post(reverse('kassa_agent_almashish'), json.dumps({'printer': '', 'tayyor': False}),
                             content_type='application/json', HTTP_AUTHORIZATION='Bearer ' + data['token'])
        self.assertEqual(poll.status_code, 200)
        self.assertTrue(poll.json()['ok'])
        # Ikkinchi o'rnatish (yoki form-data) o'sha kalitni qaytaradi — birinchi kompyuter uzilmaydi.
        again = Client().post(self.url, {'username': 'kassa1', 'password': self.PAROL})
        self.assertEqual(again.json()['token'], data['token'])

    @override_settings(HOST='xozmag.pythonanywhere.com', ALLOWED_HOSTS=['xozmag.pythonanywhere.com'])
    def test_host_url_is_https_domain(self):
        response = self.ulash(HTTP_HOST='xozmag.pythonanywhere.com')
        self.assertEqual(response.json()['url'], 'https://xozmag.pythonanywhere.com')

    def test_bad_password_rejected_and_rate_limited(self):
        for _ in range(5):
            response = self.ulash(parol='notogri')
            self.assertEqual(response.status_code, 401)
            self.assertIn('xato', response.json())
        self.assertFalse(KassaTerminal.objects.filter(kassir=self.user).exists())
        # Cheklovdan keyin to'g'ri parol ham vaqtincha qabul qilinmaydi.
        self.assertEqual(self.ulash().status_code, 429)

    def test_ip_limit_across_usernames(self):
        with patch('config.kassa_agent.ULASH_IP_CHEGARA', 3):
            for i in range(3):
                self.assertEqual(self.ulash(login=f'yoq{i}', parol='x').status_code, 401)
            self.assertEqual(self.ulash().status_code, 429)

    def test_inactive_user_rejected(self):
        self.user.is_active = False
        self.user.save()
        self.assertEqual(self.ulash().status_code, 401)
        self.assertFalse(KassaTerminal.objects.filter(kassir=self.user).exists())

    def test_default_password_is_accepted(self):
        # Egasining qarori: standart parol (kassa/kassa) bilan ham o'rnatiladi
        get_user_model().objects.create_user(username='kassa', password='kassa')
        response = self.ulash(login='kassa', parol='kassa')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()['token']), 64)

    def test_missing_fields_and_get(self):
        self.assertEqual(Client().post(self.url, {'username': 'kassa1'}).status_code, 400)
        self.assertEqual(Client().post(self.url, 'x', content_type='application/json').status_code, 400)
        self.assertEqual(Client().get(self.url).status_code, 405)


class PaketVaYangilanishTests(_TempKeys, KirganTest):
    def setUp(self):
        super().setUp()
        self.user = get_user_model().objects.get(username=self.LOGIN)
        KassaTerminal.objects.create(kassir=self.user, kalit_hash=digest('c' * 64))

    def yangila(self, **extra):
        with patch('config.kassa_agent.Path.rglob', return_value=[]):
            response = Client().post(reverse('kassa_agent_yangila'), HTTP_AUTHORIZATION='Bearer ' + 'c' * 64, **extra)
        self.assertEqual(response.status_code, 200)
        with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
            return json.loads(archive.read('manifest.json'))['files']

    def test_new_updater_gets_every_module(self):
        from kassa_yordamchi.updater import permitted
        files = self.yangila(HTTP_X_YORDAMCHI='2')
        for name in ('agent.py', 'tray.py', 'updater.py', 'printer_kuzatuv.py', 'local_devices.py'):
            self.assertIn(name, files)
        self.assertTrue(all(permitted(n) for n in files))
        self.assertFalse(permitted('../agent.py') or permitted('kassa.json') or permitted('a\\b.py'))

    def test_old_updater_gets_new_modules_inside_tray_deps(self):
        old_allowed = {'agent.py', 'tray.py', 'updater.py', 'chek_print.ps1', 'etiketka_print.ps1',
                       'local_devices.py', 'versiya.txt', 'bizaropos.ico'}
        files = self.yangila()
        self.assertIn('tray_deps/printer_kuzatuv.py', files)
        self.assertIn('agent.py', files)
        self.assertTrue(all(n in old_allowed or n.startswith('tray_deps/') for n in files))

    def test_zip_package_ships_all_modules(self):
        with patch('config.kassa_agent.Path.rglob', return_value=[]):
            response = self.client.post(reverse('kassa_agent_yukla'))
        if response.status_code == 503:
            self.skipTest('python.zip runtime yo‘q')
        with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
            names = set(archive.namelist())
            self.assertTrue({'kassa.json', 'python.zip', 'agent.py', 'printer_kuzatuv.py', 'ORNATISH.bat'} <= names)

    def test_almashish_stores_printer_status(self):
        rows = [{'nom': 'XP-80', 'holat': {'kod': 'qogoz_yoq', 'matn': 'qog‘oz tugagan', 'x': 1}},
                {'nom': 'XP-365B', 'holat': 'yomon'}]
        Client().post(reverse('kassa_agent_almashish'), json.dumps({'printerlar': rows, 'etiketka': True}),
                      content_type='application/json', HTTP_AUTHORIZATION='Bearer ' + 'c' * 64)
        terminal = KassaTerminal.objects.get(kassir=self.user)
        self.assertEqual(terminal.printerlar, [{'nom': 'XP-80', 'holat': {'kod': 'qogoz_yoq', 'matn': 'qog‘oz tugagan'}},
                                               {'nom': 'XP-365B'}])


def printer(nom, **kw):
    row = {'Name': nom, 'Default': False, 'DriverName': 'drv', 'PortName': 'USB001', 'WorkOffline': False,
           'PrinterStatus': 3, 'DetectedErrorState': 0, 'ExtendedPrinterStatus': 2, 'ExtendedDetectedErrorState': 0}
    row.update(kw)
    return row


class PrinterKuzatuvTests(SimpleTestCase):
    def test_parsing_states(self):
        data = {'p': [printer('XP-80', DetectedErrorState=4), printer('XP-365B', WorkOffline=True),
                      printer('Microsoft Print to PDF'), printer('Canon', ExtendedPrinterStatus=8),
                      printer('Generic', PrinterStatus=1, DetectedErrorState=1, ExtendedPrinterStatus=1)],
                'j': [{'n': 'Canon, 12', 'm': 0, 'a': 600}]}
        onlayn, holatlar = pk.tahlil(data)
        self.assertEqual([p['nom'] for p in onlayn], ['XP-80', 'Canon', 'Generic'])
        self.assertEqual(holatlar['XP-80']['kod'], 'qogoz_yoq')
        self.assertEqual(holatlar['XP-365B']['kod'], 'oflayn')
        self.assertNotIn('Microsoft Print to PDF', holatlar)
        self.assertEqual(holatlar['Canon']['kod'], 'pauza')  # pauza qotgan navbatdan muhimroq
        self.assertEqual(holatlar['Generic']['kod'], 'ok')    # «boshqa/noma'lum» xato emas
        self.assertEqual(onlayn[0]['holat'], holatlar['XP-80'])

    def test_stuck_and_failed_jobs(self):
        _, h = pk.tahlil({'p': printer('XP-80'), 'j': [{'n': 'XP-80, 3', 'm': 8, 'a': 300},
                                                        {'n': 'XP-80, 4', 'm': 8, 'a': 10}]})
        self.assertEqual(h['XP-80'], {'kod': 'navbat', 'matn': '1 ta vazifa navbatda qotib qoldi'})
        _, h = pk.tahlil({'p': [printer('XP-80')], 'j': [{'n': 'XP-80, 3', 'm': 64, 'a': 5}]})
        self.assertEqual(h['XP-80']['kod'], 'qogoz_yoq')
        _, h = pk.tahlil({'p': [printer('XP-80', ExtendedDetectedErrorState=8)], 'j': []})
        self.assertEqual(h['XP-80']['kod'], 'tiqildi')
        _, h = pk.tahlil({'p': [printer('XP-80', DetectedErrorState=7)], 'j': None})
        self.assertEqual(h['XP-80']['kod'], 'qopqoq')

    def test_receipt_printer_state(self):
        holatlar = {'XP-80': pk.holat('ok')}
        self.assertEqual(pk.chek_holati('', 'XP-80', holatlar)['kod'], 'ok')
        self.assertEqual(pk.chek_holati('Yoq', '', holatlar)['kod'], 'topilmadi')
        self.assertEqual(pk.chek_holati('', '', holatlar), {'nom': '', 'kod': 'tanlanmagan', 'matn': 'tanlanmagan'})

    def test_notifications_only_on_change(self):
        self.assertIn('qog‘oz tugagan', pk.xabarlar({}, {'XP-80': 'qogoz_yoq'}, 'XP-80'))
        self.assertIsNone(pk.xabarlar({'XP-80': 'qogoz_yoq'}, {'XP-80': 'qogoz_yoq'}, 'XP-80'))
        self.assertIn('yana tayyor', pk.xabarlar({'XP-80': 'oflayn'}, {'XP-80': 'ok'}, 'XP-80'))
        self.assertIsNone(pk.xabarlar({}, {'XP-80': 'ok'}, 'XP-80'))
        # Ofis printeri o'chirilgani yoki qog'ozi kamligi bezovta qilmaydi; tiqilishi — xabar.
        self.assertIsNone(pk.xabarlar({}, {'HP': 'oflayn', 'HP2': 'qogoz_kam'}, 'XP-80'))
        self.assertIn('HP', pk.xabarlar({'HP': 'ok'}, {'HP': 'tiqildi'}, 'XP-80'))

    def test_agent_monitor_notifies_once(self):
        from kassa_yordamchi.agent import monitor
        state = {}
        monitor({'printer': ''}, state, 'XP-80', {'XP-80': pk.holat('oflayn')})
        self.assertIn('o‘chiq', state.pop('printer_xabar'))
        self.assertEqual(state['chek_holat']['kod'], 'oflayn')
        monitor({'printer': ''}, state, 'XP-80', {'XP-80': pk.holat('oflayn')})
        self.assertNotIn('printer_xabar', state)
        monitor({'printer': 'XP-80'}, state, '', {})
        self.assertEqual(state['chek_holat']['kod'], 'topilmadi')
        self.assertIn('topilmadi', state.pop('printer_xabar'))

    def test_tray_lines(self):
        from kassa_yordamchi.tray import printer_matni, zaxira_matni
        self.assertEqual(zaxira_matni({}), 'Zaxira: hali yo‘q')
        self.assertEqual(zaxira_matni({'zaxira': {'oxirgi': '2026-12-05 20:00', 'fayl': 'a', 'xato': ''}}),
                         'Zaxira: 2026-12-05 20:00')
        self.assertTrue(zaxira_matni({'zaxira': {'oxirgi': None, 'fayl': '', 'xato': 'disk to‘la'}})
                        .startswith('Zaxira xatosi: disk'))
        self.assertEqual(printer_matni({'chek_holat': {'nom': 'XP-80', 'kod': 'ok', 'matn': 'tayyor'}}),
                         'Chek printeri: XP-80 — tayyor')
