import tempfile
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch

from django.test import SimpleTestCase

from config.sinov import KirganTest, tarozili
from config import rongta
from ombor.models import Mahsulot


@tarozili
class RongtaTests(KirganTest):
    def test_only_kg_sale_unit_and_sale_price_are_sent(self):
        Mahsulot.objects.create(nom='Dona', birlik='dona', narx=100)
        Mahsulot.objects.create(nom='Metr', birlik='metr', olish_birligi='kg', narx=100)
        m = Mahsulot.objects.create(nom="Mix 20 kg", birlik='kg', olish_birligi='pachka',
                                    olish_miqdori=20, narx=Decimal('32000'), kelish_narxi=2,
                                    kelish_valyutasi='dollar')
        rows, skipped = rongta.prepare()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]['LFCode'], int(m.kod))
        self.assertEqual(rows[0]['UnitPrice'], 3200000)
        self.assertEqual(rows[0]['WeightUnit'], 4)
        self.assertEqual(rows[0]['BarCode'], 27)
        self.assertEqual(rows[0]['Deptment'], 2)
        self.assertEqual(skipped, [])

    def test_unpriced_expensive_and_inactive_are_not_sent(self):
        Mahsulot.objects.create(nom='Narxsiz', birlik='kg', narx=0)
        Mahsulot.objects.create(nom='Qimmat', birlik='kg', narx=1000000)
        Mahsulot.objects.create(nom='Yashirilgan', birlik='kg', narx=1, faol=False)
        rows, skipped = rongta.prepare()
        self.assertEqual(rows, [])
        self.assertEqual(len(skipped), 2)

    def test_sync_requires_post_and_authentication(self):
        self.assertEqual(self.client.get('/qurilmalar/tarozi/yukla/').status_code, 405)
        self.client.logout()
        self.assertEqual(self.client.post('/qurilmalar/tarozi/yukla/').status_code, 302)

    @patch.object(rongta, 'start_sync', return_value='job')
    def test_sync_starts_background_job(self, start):
        response = self.client.post('/qurilmalar/tarozi/yukla/')
        self.assertEqual(response.status_code, 202)
        self.assertEqual(response.json()['id'], 'job')
        start.assert_called_once()

    def test_list_shows_ready_and_skipped_without_scale(self):
        m = Mahsulot.objects.create(nom='Mix', birlik='kg', narx=Decimal('32000'))
        Mahsulot.objects.create(nom='Narxsiz', birlik='kg', narx=0)
        Mahsulot.objects.create(nom='Dona', birlik='dona', narx=100)
        data = self.client.get('/qurilmalar/tarozi/royxat/').json()
        m.refresh_from_db()
        self.assertEqual(data['tayyor'], [{'kod': m.kod, 'nom': 'Mix', 'narx': 32000.0,
                                           'shtrix': '2' + m.tarozi_kodi}])
        self.assertEqual([r['nom'] for r in data['otkazildi']], ['Narxsiz'])

    @patch.object(rongta, 'mahalliy', return_value=True)
    @patch.object(rongta, 'bridge', side_effect=RuntimeError('Rongta drayveri topilmadi.'))
    def test_status_keeps_counts_when_driver_missing(self, bridge, mahalliy):
        Mahsulot.objects.create(nom='Mix', birlik='kg', narx=Decimal('32000'))
        response = self.client.get('/qurilmalar/tarozi/')
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json()['tayyor'], 1)
        self.assertIn('drayveri', response.json()['xato'])

    def test_missing_driver_message_names_folder(self):
        with patch.object(rongta, 'folders', return_value=(None, rongta.Path('Z:/yoq/rongta'))):
            with self.assertRaisesRegex(RuntimeError, 'yoq'):
                rongta.bridge()

    def test_ip_leading_zeros_removed_and_bad_rejected(self):
        self.assertEqual(rongta.toza_ip(' 192.168.001.050 '), '192.168.1.50')
        for bad in ('192.168.1', '192.168.1.256', '127.0.0.1', '192.168.1.255', 'abc', '1.2.3.4.5', '192.168.1.0'):
            with self.assertRaises(ValueError, msg=bad):
                rongta.toza_ip(bad)

    def test_ip_saved_from_page_used_by_bridge_and_status(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        with self.settings(MALUMOT_DIR=tmp.name):
            self.assertEqual(rongta.tarozi_ip(), rongta.settings.RONGTA_IP)
            self.assertContains(self.client.get('/qurilmalar/'), 'id="rongta-ip"')
            bad = self.client.post('/qurilmalar/tarozi/ip/', {'ip': '192.168.1.300'})
            self.assertEqual(bad.status_code, 400)
            ok = self.client.post('/qurilmalar/tarozi/ip/', {'ip': '192.168.001.050'})
            self.assertEqual(ok.json(), {'ip': '192.168.1.50'})
            self.assertEqual(rongta.tarozi_ip(), '192.168.1.50')
            self.assertContains(self.client.get('/qurilmalar/'), 'value="192.168.1.50"')
            with patch.object(rongta, 'bridge', side_effect=RuntimeError('x')), \
                    patch.object(rongta, 'mahalliy', return_value=True):
                self.assertEqual(self.client.get('/qurilmalar/tarozi/').json()['address'], '192.168.1.50')
            (Path(tmp.name) / 'qurilmalar_data' / 'rongta_sync.lock').write_text('job')
            busy = self.client.post('/qurilmalar/tarozi/ip/', {'ip': '192.168.1.60'})
            self.assertEqual(busy.status_code, 409)
            self.assertEqual(rongta.tarozi_ip(), '192.168.1.50')

    def test_ip_change_requires_login(self):
        self.client.logout()
        self.assertEqual(self.client.post('/qurilmalar/tarozi/ip/', {'ip': '192.168.1.50'}).status_code, 302)

    def test_ombor_page_links_to_scale_panel(self):
        response = self.client.get('/ombor/')
        self.assertContains(response, 'data-tarozi-och')
        self.assertContains(response, 'id="tarozi-oyna"')
        self.assertContains(response, 'data-royxat="/qurilmalar/tarozi/royxat/"')
        self.assertContains(self.client.get('/qurilmalar/'), 'id="rongta-tayyor"')


@tarozili
class RongtaAgentTests(KirganTest):
    """Sayt hostda: tarozi bilan do'kondagi kassa yordamchisi ishlaydi."""
    KALIT = 'd' * 64

    def setUp(self):
        super().setUp()
        from django.contrib.auth import get_user_model
        from config.kassa_agent import digest
        from sotuv.models import KassaTerminal
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.papka = Path(tmp.name)
        for p in (self.settings(MALUMOT_DIR=tmp.name), patch.object(rongta, 'mahalliy', return_value=False),
                  patch.object(rongta, 'TEKSHIR_KUTISH', 0)):
            p.enable() if hasattr(p, 'enable') else p.start()
            self.addCleanup(p.disable if hasattr(p, 'disable') else p.stop)
        self.terminal = KassaTerminal.objects.create(
            kassir=get_user_model().objects.get(username=self.LOGIN), kalit_hash=digest(self.KALIT))
        self.mix = Mahsulot.objects.create(nom='Mix', birlik='kg', narx=Decimal('32000'))

    def almash(self, tarozi):
        import json
        from django.test import Client
        r = Client().post('/qurilmalar/kassa-agent/almashish/', json.dumps({'nom': 'DOKON-PC', 'tarozi': tarozi}),
                          content_type='application/json', HTTP_AUTHORIZATION='Bearer ' + self.KALIT)
        self.assertEqual(r.status_code, 200)
        return r.json()['tarozi']

    def hisobot(self, **kw):
        h = {'drayver': True, 'ok': True, 'address': rongta.tarozi_ip(), 'protocol': 'RLS'}
        h.update(kw)
        return self.almash({'ver': 1, 'drayver': h['drayver'], 'band': None, 'holat': h})

    def test_status_without_helper_explains_what_to_do(self):
        r = self.client.get('/qurilmalar/tarozi/')
        self.assertEqual(r.status_code, 503)
        self.assertIn('kassa yordamchisi', r.json()['xato'])
        self.assertEqual(r.json()['tayyor'], 1)
        self.assertEqual(self.client.post('/qurilmalar/tarozi/yukla/').status_code, 409)

    def test_helper_without_driver_names_its_folder(self):
        self.hisobot(drayver=False, ok=False, papka='C:\\Xozmag\\rongta', xato='Rongta drayveri topilmadi.')
        xato = self.client.get('/qurilmalar/tarozi/').json()['xato']
        self.assertIn('DOKON-PC', xato)
        self.assertIn('C:\\Xozmag\\rongta', xato)

    def test_status_ok_through_helper_and_probe_requested(self):
        javob = self.hisobot()
        self.assertEqual(javob['ip'], rongta.tarozi_ip())
        data = self.client.get('/qurilmalar/tarozi/').json()
        self.assertTrue(data['ok'])
        self.assertEqual(data['orqali'], 'DOKON-PC')
        self.assertGreater(self.almash({'ver': 1, 'drayver': True})['tekshir'], 0)

    def test_full_sync_through_helper(self):
        self.hisobot()
        token = self.client.post('/qurilmalar/tarozi/yukla/').json()['id']
        url = f'/qurilmalar/tarozi/holat/{token}/'
        self.assertEqual(self.client.get(url).json()['holat'], 'kutilmoqda')
        self.assertEqual(self.client.post('/qurilmalar/tarozi/yukla/').status_code, 409)
        vazifa = self.almash({'ver': 1, 'drayver': True, 'band': None})['vazifa']
        self.assertEqual(vazifa['id'], token)
        self.assertEqual([r['PluName'] for r in vazifa['rows']], ['Mix'])
        self.assertNotIn('vazifa', self.almash({'ver': 1, 'drayver': True, 'band': token,
                                                'progress': {'holat': 'yuborilmoqda', 'yuborildi': 1, 'jami': 2}}))
        p = self.client.get(url).json()
        self.assertEqual((p['holat'], p['yuborildi'], p['orqali']), ('yuborilmoqda', 1, 'DOKON-PC'))
        javob = self.almash({'ver': 1, 'drayver': True, 'band': None,
                             'natija': {'id': token, 'ok': True, 'tekshirildi': 1, 'backup': 'b.json'}})
        self.assertEqual(javob['qabul'], token)
        p = self.client.get(url).json()
        self.assertEqual((p['holat'], p['tekshirildi']), ('tayyor', 1))
        self.assertFalse((self.papka / 'qurilmalar_data' / 'rongta_sync.lock').exists())
        self.assertEqual(self.client.get('/qurilmalar/tarozi/').json()['oxirgi']['tekshirildi'], 1)

    def test_failed_and_lost_jobs_close_with_error(self):
        import json
        self.hisobot()
        token = self.client.post('/qurilmalar/tarozi/yukla/').json()['id']
        self.almash({'ver': 1, 'drayver': True, 'band': None})
        self.almash({'ver': 1, 'drayver': True, 'natija': {'id': token, 'ok': False, 'xato': 'PLU paketi yuborilmadi'}})
        p = self.client.get(f'/qurilmalar/tarozi/holat/{token}/').json()
        self.assertEqual(p['holat'], 'xato')
        self.assertIn('PLU paketi', p['xato'])
        # Hech kim olmagan vazifa muddatidan keyin xato bo'ladi va qulf ochiladi
        token = self.client.post('/qurilmalar/tarozi/yukla/').json()['id']
        f = self.papka / 'qurilmalar_data' / 'rongta_vazifa.json'
        v = json.loads(f.read_text()); v['t'] -= rongta.VAZIFA_KUTISH + 1; f.write_text(json.dumps(v))
        self.assertEqual(self.client.get(f'/qurilmalar/tarozi/holat/{token}/').json()['holat'], 'xato')
        self.assertFalse((self.papka / 'qurilmalar_data' / 'rongta_sync.lock').exists())



class YordamchiTaroziTests(SimpleTestCase):
    """kassa_yordamchi/tarozi.py: do'kon kompyuterida tekshiruv va yuborish."""

    def setUp(self):
        from kassa_yordamchi import tarozi
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        (self.root / 'rongta').mkdir()
        (self.root / 'rongta' / 'rtslabelscale.dll').write_bytes(b'x')
        self.t = tarozi.Tarozi(self.root)
        self.rows = [{'LFCode': 98, 'Code': '1', 'UnitPrice': 3200000, 'WeightUnit': 4, 'BarCode': 27,
                      'Deptment': 2, 'PluName': 'shefir shurub', 'isDelete': 0}]

    def test_driver_found_in_helper_folder(self):
        self.assertEqual(self.t.drayver(), self.root / 'rongta')
        self.assertTrue(self.t.yuborish()['drayver'])

    def test_sync_verifies_and_reports_once(self):
        import json

        def bridge(driver, ip, mode, **paths):
            Path(paths['OutputJson']).write_text(json.dumps(self.rows + [{'LFCode': 5, 'isDelete': 1}]))
            return {'ok': True, 'protocol': 'RLS'}
        with patch.object(self.t, 'bridge', side_effect=bridge):
            self.t.ish = 'job'
            self.t._sync('job', '192.168.1.50', self.rows)
        natija = self.t.yuborish()['natija']
        self.assertEqual((natija['id'], natija['ok'], natija['tekshirildi']), ('job', True, 1))
        self.assertIsNone(self.t.ish)
        self.t.javob({'ip': '192.168.1.50', 'qabul': 'job'})
        self.assertNotIn('natija', self.t.yuborish())

    def test_mismatch_is_reported_as_error(self):
        from kassa_yordamchi.tarozi import tekshir
        boshqa = [dict(self.rows[0], UnitPrice=1)]
        self.assertIn('mos kelmadi', tekshir(self.rows, boshqa))
        self.assertIn('tashqari', tekshir(self.rows, self.rows + [dict(self.rows[0], LFCode=7)]))
        self.assertIsNone(tekshir(self.rows, self.rows))
