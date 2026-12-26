import json
import tempfile
import time
from datetime import date
from pathlib import Path
from unittest.mock import patch

from django.test import SimpleTestCase, override_settings

from config import pa_uzaytir

SAHIFA = '''<p>This site will be disabled on
  <strong>%s</strong></p>
<form action="/user/MRClaydsmasterpiece/webapps/boshqa.pythonanywhere.com/extend" method="POST"></form>
<form action="/user/MRClaydsmasterpiece/webapps/MRClaydsmasterpiece.pythonanywhere.com/extend" method="POST">
<input type="submit" class="btn btn-warning webapp_extend" value="Run until 1 month from today" /></form>'''


class SanaTests(SimpleTestCase):
    def test_reads_disable_date(self):
        self.assertEqual(pa_uzaytir._ochiq_sana(SAHIFA % 'Tuesday 05 January 2027'), '05 January 2027')
        self.assertIsNone(pa_uzaytir._ochiq_sana('<p>hech narsa</p>'))


class KunlikTests(SimpleTestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.papka = Path(self.tmp.name)
        o = override_settings(MALUMOT_DIR=self.papka, HOST='mrclaydsmasterpiece.pythonanywhere.com')
        o.enable()
        self.addCleanup(o.disable)

    def kirish(self):
        (self.papka / '.pa_kirish').write_text(json.dumps({'login': 'MRClaydsmasterpiece', 'parol': 'p'}), encoding='utf-8')

    def test_nothing_without_credentials_or_host(self):
        with patch.object(pa_uzaytir, 'uzaytir') as u:
            self.assertIsNone(pa_uzaytir.kunlik_uzaytir(fon=False))
            self.kirish()
            with override_settings(HOST=''):
                self.assertIsNone(pa_uzaytir.kunlik_uzaytir(fon=False))
        u.assert_not_called()

    def test_once_per_day_after_success(self):
        self.kirish()
        with patch.object(pa_uzaytir, 'uzaytir', return_value=('05 January 2027', '05 February 2027')) as u:
            n = pa_uzaytir.kunlik_uzaytir(fon=False)
            self.assertTrue(n['ok'])
            self.assertEqual(n['keyin'], '05 February 2027')
            self.assertIsNone(pa_uzaytir.kunlik_uzaytir(fon=False))
        u.assert_called_once_with('MRClaydsmasterpiece', 'p', 'mrclaydsmasterpiece.pythonanywhere.com')
        self.assertEqual(pa_uzaytir.holat()['kun'], date.today().isoformat())

    def test_failure_retries_after_an_hour(self):
        self.kirish()
        with patch.object(pa_uzaytir, 'uzaytir', side_effect=pa_uzaytir.UzaytirishXatosi('parol')) as u:
            self.assertFalse(pa_uzaytir.kunlik_uzaytir(fon=False)['ok'])
            self.assertIsNone(pa_uzaytir.kunlik_uzaytir(fon=False))
            h = pa_uzaytir.holat()
            h['vaqt'] = time.time() - pa_uzaytir.QAYTA_URINISH - 1
            pa_uzaytir.holat_fayli().write_text(json.dumps(h), encoding='utf-8')
            self.assertFalse(pa_uzaytir.kunlik_uzaytir(fon=False)['ok'])
        self.assertEqual(u.call_count, 2)


class UzaytirTests(SimpleTestCase):
    """PA sahifalari soxta ochuvchi bilan: login -> webapps -> extend POST -> webapps."""

    def test_flow_posts_extend(self):
        yuborilgan = []

        class Javob:
            def __init__(self, url, matn):
                self.url, self.matn = url, matn

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def geturl(self):
                return self.url

            def read(self):
                return self.matn.encode()

        sahifalar = iter([SAHIFA % 'Tuesday 05 January 2027', SAHIFA % 'Friday 05 February 2027'])

        class Ochuvchi:
            addheaders = []

            def open(self, so, timeout=None):
                url = so.full_url
                yuborilgan.append((url, so.data))
                if url.endswith('/login/') and so.data:
                    return Javob(pa_uzaytir.PA + '/user/MRClaydsmasterpiece/', 'ok')
                if url.endswith('/webapps/'):
                    return Javob(url, next(sahifalar))
                return Javob(url, '')

        with patch.object(pa_uzaytir.urllib.request, 'build_opener', return_value=Ochuvchi()), \
                patch.object(pa_uzaytir, '_csrf', return_value='t'):
            # Login kichik harfda yozilgan: sahifa manzili PA qaytargan aniq nom bilan ochiladi.
            oldin, keyin = pa_uzaytir.uzaytir('mrclaydsmasterpiece', 'p', 'mrclaydsmasterpiece.pythonanywhere.com')
        self.assertEqual((oldin, keyin), ('05 January 2027', '05 February 2027'))
        self.assertEqual([u for u, _ in yuborilgan if u.endswith('/webapps/')],
                         [pa_uzaytir.PA + '/user/MRClaydsmasterpiece/webapps/'] * 2)
        self.assertIn((pa_uzaytir.PA + '/user/MRClaydsmasterpiece/webapps/MRClaydsmasterpiece.pythonanywhere.com/extend',
                       b'csrfmiddlewaretoken=t'), yuborilgan)

    def test_bad_password_raises(self):
        class Ochuvchi:
            addheaders = []

            def open(self, so, timeout=None):
                class J:
                    def __enter__(s): return s
                    def __exit__(s, *a): return False
                    def geturl(s): return pa_uzaytir.PA + '/login/'
                    def read(s): return b'<input name="auth-password">'
                return J()

        with patch.object(pa_uzaytir.urllib.request, 'build_opener', return_value=Ochuvchi()), \
                patch.object(pa_uzaytir, '_csrf', return_value='t'):
            with self.assertRaises(pa_uzaytir.UzaytirishXatosi):
                pa_uzaytir.uzaytir('MRClaydsmasterpiece', 'xato')
