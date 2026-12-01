from unittest.mock import patch
from django.test import SimpleTestCase
from django.test import RequestFactory
from config.sinov import KirganTest
from config.kassalar import KassaForm
from django.urls import reverse

ETH = {'index': 7, 'nom': 'Ethernet', 'tavsif': 'Realtek', 'tur': 'Ethernet', 'ulangan': True,
       'mac': 'AA-BB-CC-DD-EE-01', 'tezlik': '1 Gbps', 'dhcp': True, 'shlyuz': '192.168.1.1',
       'ip': '192.168.1.10', 'qoshimcha': []}


class KassaSettingsTests(KirganTest):
    def setUp(self):
        super().setUp()
        # Testlarda haqiqiy PowerShell chaqirilmaydi
        from config import tarmoq
        p = patch.object(tarmoq, '_kartalarni_oqi', return_value=[])
        p.start()
        self.addCleanup(p.stop)
        tarmoq._karta_kesh['vaqt'] = 0.0

    def test_remote_cannot_change_network_or_download_other_cashier(self):
        self.assertEqual(self.client.get(reverse('kassalar'), REMOTE_ADDR='192.168.153.26').status_code,403)
        self.assertEqual(self.client.post(reverse('kassa_agent_yukla'), {'kassa2':'1'}, REMOTE_ADDR='192.168.153.26').status_code,403)
    def test_tunnel_request_is_not_local(self):
        # ngrok so'rovi 127.0.0.1 dan keladi, lekin server kompyuteri hisoblanmaydi
        for sarlavha in ({'HTTP_X_FORWARDED_FOR': '203.0.113.5'}, {'HTTP_HOST': 'misol.ngrok-free.app'}, {'HTTP_HOST': 'misol.ngrok-free.app:443'}):
            self.assertEqual(self.client.get(reverse('kassalar'), **sarlavha).status_code, 403)
            self.assertEqual(self.client.post(reverse('kassa_agent_yukla'), {'kassa2':'1'}, **sarlavha).status_code, 403)
    def test_local_page_and_validation(self):
        self.assertContains(self.client.get(reverse('kassalar')), '2-kassa dasturi')
        self.assertTrue(KassaForm({'usul':'kabel','server_ip':'192.168.153.25','client_ip':'192.168.153.26','interface':13}).is_valid())
        for ip in ['192.168.153.257','192.168.153.25','192.168.1.26','192.168.153.255','']:
            self.assertFalse(KassaForm({'usul':'kabel','server_ip':'192.168.153.25','client_ip':ip,'interface':13}).is_valid())

    def test_router_mode_needs_no_client_ip(self):
        form = KassaForm({'usul': 'router', 'server_ip': '192.168.1.10', 'client_ip': '192.168.153.26'})
        self.assertTrue(form.is_valid())
        self.assertEqual(form.cleaned_data['client_ip'], '')
        self.assertFalse(KassaForm({'usul': 'router', 'server_ip': '8.8.8.8'}).is_valid())

    def test_old_config_is_direct_cable_and_router_hides_client_ip(self):
        import json
        from tempfile import TemporaryDirectory
        from pathlib import Path
        from config import kassalar
        with TemporaryDirectory() as temp:
            f = Path(temp) / 'kassalar.json'
            with patch.object(kassalar, 'path', return_value=f):
                self.assertEqual(kassalar.config()['usul'], 'router')
                f.write_text(json.dumps({'server_ip': '192.168.153.25', 'client_ip': '192.168.153.26', 'interface': 13}))
                self.assertEqual(kassalar.config()['usul'], 'kabel')
                self.assertEqual(kassalar.config()['client_ip'], '192.168.153.26')
                f.write_text(json.dumps({'usul': 'router', 'server_ip': '192.168.1.10', 'client_ip': '192.168.153.26'}))
                self.assertEqual(kassalar.config()['client_ip'], '')

    def test_page_shows_ethernet_mac_and_router_link(self):
        from config import tarmoq
        with patch.object(tarmoq, '_kartalarni_oqi', return_value=[ETH]):
            tarmoq._karta_kesh['vaqt'] = 0.0
            sahifa = self.client.get(reverse('kassalar'))
        self.assertContains(sahifa, 'AA-BB-CC-DD-EE-01')
        self.assertContains(sahifa, 'http://192.168.1.1/')
        self.assertContains(sahifa, 'value="192.168.1.10"')

    def test_server_url_prefers_ethernet(self):
        from config import tarmoq
        wifi = dict(ETH, index=12, tur='Wi-Fi', mac='AA-BB-CC-DD-EE-02', ip='192.168.1.20')
        with patch.object(tarmoq, '_kartalarni_oqi', return_value=[ETH, wifi]),                 patch.object(tarmoq, 'ip_manzillar', return_value=['192.168.1.20', '192.168.1.10']),                 patch('pathlib.Path.read_text', side_effect=OSError):
            tarmoq._karta_kesh['vaqt'] = 0.0
            self.assertEqual(tarmoq.doimiy_manzil(5555), 'http://192.168.1.10:5555')

    def test_save_does_not_run_powershell_or_start_server(self):
        from tempfile import TemporaryDirectory
        from pathlib import Path
        from config import kassalar
        with TemporaryDirectory() as temp, patch.object(kassalar, 'path', return_value=Path(temp) / 'kassalar.json'), patch('subprocess.run', side_effect=AssertionError('PowerShell must not run')):
            response = self.client.post(reverse('kassalar'), {
                'usul': 'kabel',
                'server_ip': '192.168.153.25',
                'client_ip': '192.168.153.26',
                'interface': '13',
            })
            self.assertEqual(response.status_code, 302)
            self.assertTrue((Path(temp) / 'kassalar.json').exists())

    def test_display_actual_network_address(self):
        from config import kassalar
        with patch.object(kassalar, 'ip_manzillar', return_value=['192.168.1.21']), patch.object(kassalar, 'doimiy_manzil', return_value='http://192.168.1.21:5555'):
            self.assertContains(self.client.get(reverse('kassalar')), 'http://192.168.1.21:5555')


class KassaYangilashXatosiTests(SimpleTestCase):
    """2-kassa yordamchisida «Dasturni yangilash» xatolari o'zbekcha chiqadi."""
    URL = 'http://192.168.1.10:5555'

    def xato(self, exc):
        from kassa_yordamchi.tray import yangilash_xatosi
        return yangilash_xatosi(exc, self.URL)

    def test_ulanib_bolmasa_manzil_soraladi(self):
        import urllib.error
        # Rasmdagi aynan shu xato: [WinError 10060] (Windows'da TimeoutError)
        for sabab in (OSError(10060, 'A connection attempt failed'), ConnectionRefusedError(10061, 'refused')):
            matn, sorash = self.xato(urllib.error.URLError(sabab))
            self.assertTrue(sorash)
            self.assertIn('Serverga ulanib bo‘lmadi (192.168.1.10:5555)', matn)
            self.assertNotIn('urlopen', matn)

    def test_kalit_yoq(self):
        import urllib.error
        matn, sorash = self.xato(urllib.error.HTTPError(self.URL, 401, 'x', {}, None))
        self.assertFalse(sorash)
        self.assertIn('kaliti', matn)

    def test_javob_kechiksa_manzil_soralmaydi(self):
        import urllib.error
        matn, sorash = self.xato(TimeoutError('timed out'))
        self.assertFalse(sorash)
        self.assertIn('javob bermadi', matn)

    def test_boshqa_xato_ozgarmaydi(self):
        self.assertEqual(self.xato(ValueError('Fayl tekshiruvi o‘tmadi')), ('Fayl tekshiruvi o‘tmadi', False))
