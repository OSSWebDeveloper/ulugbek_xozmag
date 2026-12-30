"""joylash_pythonanywhere.py: server WSGI'si va lokal tomon.

WSGI shabloni vaqtinchalik papkaga yoziladi va kichik soxta Django loyihasi bilan alohida
jarayonda ishga tushiriladi: hostga ulanilmaydi, haqiqiy bazaga tegilmaydi.
"""
import gzip
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unittest
import zipfile
from contextlib import closing, redirect_stdout
from io import StringIO
from pathlib import Path
from unittest import mock

import joylash_pythonanywhere as joylash

DOMEN = 'sinov.pythonanywhere.com'
SOZLAMA = '''
import os
from pathlib import Path
BASE_DIR = Path(__file__).resolve().parent.parent
SECRET_KEY = 'sinov'
ALLOWED_HOSTS = [os.environ['XOZMAG_HOST']]
INSTALLED_APPS = ['django.contrib.contenttypes', 'django.contrib.auth', 'dukon']
ROOT_URLCONF = 'config.urls'
DATABASES = {'default': {'ENGINE': 'django.db.backends.sqlite3',
                         'NAME': Path(os.environ['XOZMAG_MALUMOT']) / 'db.sqlite3',
                         'OPTIONS': {'transaction_mode': 'IMMEDIATE'}}}
'''
URLLAR = '''
import sys
from django.http import HttpResponse
from django.urls import path
urlpatterns = [path('kirish/', lambda r: HttpResponse('%s'))]
'''
JADVAL = '''
from django.db import migrations
class Migration(migrations.Migration):
    dependencies = %s
    operations = [migrations.RunSQL('CREATE TABLE %s (x integer)')]
'''
YIQILADI = '''
from django.db import migrations
def yiqil(apps, schema_editor):
    raise RuntimeError('migratsiya yiqildi')
class Migration(migrations.Migration):
    dependencies = [('dukon', '0002_ikki')]
    operations = [migrations.RunPython(yiqil)]
'''
BUYRUQ = '''
from django.core.management.base import BaseCommand
class Command(BaseCommand):
    def handle(self, *args, **options):
        %s
'''
ISHGA = '''
import io, runpy, sys, types
sys.modules['fcntl'] = types.SimpleNamespace(LOCK_EX=2, flock=lambda *a: None)
ilova = runpy.run_path(sys.argv[1])['application']
muhit = {'REQUEST_METHOD': 'GET', 'PATH_INFO': '/kirish/', 'HTTP_HOST': '%s', 'SERVER_NAME': 'x',
         'SERVER_PORT': '443', 'wsgi.input': io.BytesIO(), 'wsgi.url_scheme': 'https'}
print('JAVOB=' + b''.join(ilova(muhit, lambda *a: None)).decode())
''' % DOMEN


def loyiha(versiya, ikkinchi=False, uchinchi=None, urls_qoshimcha='', buyruq='pass'):
    """Soxta relizning fayllari."""
    f = {
        'versiya.txt': versiya,
        'config/__init__.py': '', 'config/settings.py': SOZLAMA,
        'config/urls.py': URLLAR % versiya + urls_qoshimcha,
        'dukon/__init__.py': '', 'dukon/migrations/__init__.py': '',
        'dukon/migrations/0001_bir.py': JADVAL % ('[]', 'bir'),
        'dukon/management/__init__.py': '', 'dukon/management/commands/__init__.py': '',
        'dukon/management/commands/standart_akkauntlar.py': BUYRUQ % buyruq,
    }
    if ikkinchi or uchinchi:
        f['dukon/migrations/0002_ikki.py'] = JADVAL % ("[('dukon', '0001_bir')]", 'ikki')
    if uchinchi:
        f['dukon/migrations/0003_uch.py'] = uchinchi
    return f


class Server:
    """Vaqtinchalik «host»: uy papkasi, yuklama va render qilingan WSGI."""

    def __init__(self):
        self.uy = Path(tempfile.mkdtemp(prefix='joylash_sinov_'))
        self.yol, self.malumot = self.uy / 'xozmag', self.uy / 'xozmag_malumot'
        self.yuklama = self.uy / 'xozmag_yuklama'
        self.yuklama.mkdir()
        self.malumot.mkdir()
        (self.yuklama / 'talablar.txt').write_text('x')
        (self.uy / '.xozmag_pip').write_text(joylash.hashlib.sha256(b'x').hexdigest()[:20])
        self.sozla()

    def sozla(self, disk_mb=512):
        matn = joylash.WSGI % {'user': 'sinov', 'domen': DOMEN}
        for eski, yangi in (("'/home/sinov'", repr(self.uy.as_posix())),
                            ("'/tmp/xozmag_joylash.qulf'", repr((self.uy / 'qulf').as_posix())),
                            ("'python3.13'", repr(sys.executable)),
                            ('DISK_MB = 512', 'DISK_MB = %d' % disk_mb)):
            assert matn.count(eski) == 1, eski
            matn = matn.replace(eski, yangi)
        (self.uy / 'wsgi.py').write_text(matn, encoding='utf-8')

    def yukla(self, fayllar):
        with zipfile.ZipFile(self.yuklama / 'kod.zip', 'w') as z:
            for nom, matn in fayllar.items():
                z.writestr(nom, matn)
        with zipfile.ZipFile(self.yuklama / 'drayver.zip', 'w') as z:
            z.writestr('d.txt', 'd')

    def ishga(self):
        muhit = {k: v for k, v in os.environ.items()
                 if not k.startswith(('XOZMAG_', 'DJANGO_'))}
        return subprocess.run([sys.executable, '-c', ISHGA, str(self.uy / 'wsgi.py')], env=muhit,
                              cwd=self.uy, capture_output=True, text=True, timeout=180)

    def jadvallar(self):
        with closing(sqlite3.connect(self.malumot / 'db.sqlite3')) as db:
            return {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}

    def sql(self, buyruq):
        with closing(sqlite3.connect(self.malumot / 'db.sqlite3')) as db, db:
            return db.execute(buyruq).fetchall()

    def nusxalar(self):
        return sorted((self.malumot / 'joylash_nusxa').glob('*.sqlite3.gz'))

    def holat(self):
        return json.loads((self.uy / '.xozmag_holat').read_text(encoding='utf-8'))

    def log(self):
        return (self.uy / 'xozmag_joylash.log').read_text(encoding='utf-8', errors='replace')

    def qoldiqlar(self):
        return [p.name for p in self.uy.glob('xozmag.*')]


class WsgiSinovi(unittest.TestCase):
    def setUp(self):
        self.s = Server()
        self.addCleanup(shutil.rmtree, self.s.uy, True)

    def ochiladi(self, versiya):
        r = self.s.ishga()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn('JAVOB=' + versiya, r.stdout)

    def ornat(self, versiya='1.0', **kw):
        self.s.yukla(loyiha(versiya, **kw))
        self.ochiladi(versiya)

    def bazaga_yoz(self):
        self.s.sql('INSERT INTO bir VALUES (7)')

    def test_birinchi_ornatish(self):
        self.ornat()
        self.assertIn('bir', self.s.jadvallar())
        self.assertEqual(self.s.holat()['natija'], 'ok')
        self.assertEqual(self.s.nusxalar(), [])

    def test_oddiy_yangilanish_nusxa_oladi(self):
        self.ornat()
        self.bazaga_yoz()
        self.ornat('2.0', ikkinchi=True)
        self.assertIn('ikki', self.s.jadvallar())
        self.assertEqual(self.s.holat()['natija'], 'ok')
        self.assertEqual(self.s.qoldiqlar(), [])
        [nusxa] = self.s.nusxalar()
        self.assertIn('_v1.0', nusxa.name)
        ochilgan = self.s.uy / 'ochilgan.sqlite3'
        ochilgan.write_bytes(gzip.decompress(nusxa.read_bytes()))
        with closing(sqlite3.connect(ochilgan)) as db:
            self.assertEqual(db.execute('SELECT x FROM bir').fetchall(), [(7,)])

    def test_ozgarishsiz_qayta_ishga_tushish(self):
        self.ornat()
        self.ornat('2.0')
        oldin = self.s.nusxalar()
        self.ochiladi('2.0')
        self.assertEqual(self.s.nusxalar(), oldin)
        self.assertEqual(self.s.holat()['natija'], 'ok')

    def test_migratsiya_yiqilsa_eski_kod_va_baza_qoladi(self):
        self.ornat()
        self.bazaga_yoz()
        oldin = self.s.jadvallar()
        self.s.yukla(loyiha('2.0', uchinchi=YIQILADI))
        self.ochiladi('1.0')
        self.assertEqual(self.s.jadvallar(), oldin)  # 0002 ham qaytgan
        self.assertEqual(self.s.sql('SELECT x FROM bir'), [(7,)])
        self.assertEqual(self.s.holat()['natija'], 'rad')
        self.assertEqual(self.s.qoldiqlar(), [])
        self.assertIn('migratsiya yiqildi', self.s.log())

    def test_rad_etilgan_versiya_qayta_sinalmaydi(self):
        self.ornat()
        self.s.yukla(loyiha('2.0', uchinchi=YIQILADI))
        self.ochiladi('1.0')
        self.ochiladi('1.0')
        self.assertEqual(self.s.log().count('RAD '), 1)
        self.assertEqual(self.s.holat()['natija'], 'rad')
        (self.s.uy / '.xozmag_rad').unlink()  # joylash skripti shunday qiladi
        self.ochiladi('1.0')
        self.assertEqual(self.s.log().count('RAD '), 2)

    def test_jonli_bazada_migratsiya_yiqilsa_tranzaksiya_qaytadi(self):
        """Sinovda o'tib, jonli bazada yiqiladigan migratsiya."""
        jonli = JADVAL % ("[('dukon', '0002_ikki')]", 'uch') + '''
import os
def jonlida_yiqil(apps, schema_editor):
    if not os.environ['XOZMAG_MALUMOT'].endswith('sinov'):
        raise RuntimeError('faqat jonlida')
Migration.operations.append(migrations.RunPython(jonlida_yiqil))
'''
        self.ornat()
        oldin = self.s.jadvallar()
        self.s.yukla(loyiha('2.0', uchinchi=jonli))
        self.ochiladi('1.0')
        self.assertEqual(self.s.jadvallar(), oldin)
        self.assertIn('faqat jonlida', self.s.log())

    def test_import_yiqilsa_eski_kod(self):
        self.ornat()
        self.s.yukla(loyiha('2.0', ikkinchi=True, urls_qoshimcha='import yoq_modul\n'))
        self.ochiladi('1.0')
        self.assertNotIn('ikki', self.s.jadvallar())
        self.assertEqual(self.s.holat()['natija'], 'rad')

    def test_standart_akkauntlar_yiqilsa_eski_kod(self):
        self.ornat()
        self.s.yukla(loyiha('2.0', ikkinchi=True, buyruq="raise RuntimeError('akkaunt')"))
        self.ochiladi('1.0')
        self.assertNotIn('ikki', self.s.jadvallar())

    def test_asosiy_jarayonda_yiqilsa_kod_va_baza_qaytadi(self):
        self.ornat()
        self.s.yukla(loyiha('2.0', ikkinchi=True, urls_qoshimcha=(
            "if sys.argv[0] != '-c' or len(sys.argv) == 2:\n    raise RuntimeError('asosiy')\n")))
        self.ochiladi('1.0')
        self.assertNotIn('ikki', self.s.jadvallar())
        self.assertIn('nusxadan tiklandi', self.s.log())
        self.assertEqual(self.s.holat()['natija'], 'rad')
        self.assertEqual(self.s.qoldiqlar(), [])

    def test_boshqa_yozuv_tushgan_bolsa_baza_tiklanmaydi(self):
        self.ornat()
        self.s.yukla(loyiha('2.0', ikkinchi=True, urls_qoshimcha=(
            "if len(sys.argv) == 2:\n"
            "    from django.db import connection\n"
            "    connection.cursor().execute('INSERT INTO bir VALUES (9)')\n"
            "    raise RuntimeError('asosiy')\n")))
        self.ochiladi('1.0')
        self.assertEqual(self.s.sql('SELECT x FROM bir'), [(9,)])
        self.assertIn('TIKLANMADI', self.s.log())

    def test_joy_yoq_bolsa_migrate_qilinmaydi(self):
        self.ornat()
        oldin = self.s.jadvallar()
        self.s.sozla(disk_mb=0)
        self.s.yukla(loyiha('2.0', ikkinchi=True))
        self.ochiladi('1.0')
        self.assertEqual(self.s.jadvallar(), oldin)
        self.assertEqual(self.s.nusxalar(), [])
        self.assertEqual(self.s.holat()['natija'], 'rad')

    def test_joy_yoq_migratsiyasiz_yangilanish_otadi(self):
        self.ornat()
        self.s.sozla(disk_mb=0)
        self.ornat('2.0')
        self.assertEqual(self.s.nusxalar(), [])

    def test_uchtadan_ortiq_nusxa_qolmaydi(self):
        self.ornat()
        papka = self.s.malumot / 'joylash_nusxa'
        papka.mkdir(exist_ok=True)
        for i in range(5):
            (papka / ('20200101-00000%d_v0.sqlite3.gz' % i)).write_bytes(b'')
        self.ornat('2.0')
        self.assertEqual(len(self.s.nusxalar()), 3)

    def test_eski_joylashuvdan_otish_va_uzilgan_almashtirish(self):
        """Eski WSGI qoldirgani: kod papkasi + .kod_xesh. Keyin almashtirish o'rtasida uzilish."""
        self.ornat()
        (self.s.uy / '.xozmag_holat').unlink()
        os.rename(self.s.yol, str(self.s.yol) + '.eski')
        self.s.yukla(loyiha('2.0', urls_qoshimcha='import yoq_modul\n'))
        self.ochiladi('1.0')

    def test_ozgarmagan_kod_qolgan_migratsiyani_qollaydi(self):
        self.ornat('1.0', ikkinchi=True)
        self.s.sql('DROP TABLE ikki')
        self.s.sql("DELETE FROM django_migrations WHERE name='0002_ikki'")
        self.ochiladi('1.0')
        self.assertIn('ikki', self.s.jadvallar())
        self.assertEqual(len(self.s.nusxalar()), 1)


class HaqiqiyLoyiha(unittest.TestCase):
    def test_barcha_migratsiyalar_bitta_tranzaksiyada_otadi(self):
        """Haqiqiy kod va migratsiyalar, bo'sh vaqtinchalik baza."""
        ns = {}
        matn = joylash.WSGI % {'user': 'x', 'domen': DOMEN}
        boshi = matn.index('BOLA = r"""') + len('BOLA = r"""')
        ns['bola'] = matn[boshi:matn.index('"""', boshi)]
        with tempfile.TemporaryDirectory() as malumot:
            muhit = dict(os.environ, XOZMAG_MALUMOT=malumot, XOZMAG_HOST=DOMEN, XOZMAG_SERVER='1',
                         PYTHONIOENCODING='utf-8')

            def bola(amal):
                return subprocess.run([sys.executable, '-c', ns['bola'], str(joylash.ILDIZ), amal],
                                      env=muhit, capture_output=True, text=True, timeout=300)

            r = bola('yangila')
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertEqual(bola('holat').returncode, 0)


class LokalTomon(unittest.TestCase):
    def tekshir(self, javob):
        with mock.patch.object(joylash, 'sorov', return_value=javob), \
                mock.patch.object(joylash, 'loglarni_chiqar') as log, \
                mock.patch.object(joylash.time, 'sleep'), redirect_stdout(StringIO()) as chiqish:
            natija = joylash.natija_tekshir('u', 't', DOMEN, 'abc')
        return natija, log.called, chiqish.getvalue()

    def test_yangi_versiya_tasdiqlandi(self):
        self.assertTrue(self.tekshir((200, '{"xesh": "abc", "natija": "ok"}'))[0])

    def test_qaytgan_versiya_xato(self):
        natija, log, matn = self.tekshir((200, '{"xesh": "abc", "natija": "rad", "sabab": "migrate"}'))
        self.assertFalse(natija)
        self.assertTrue(log)
        self.assertIn('TUSHMADI', matn)
        self.assertIn('migrate', matn)

    def test_holat_fayli_yoq_yoki_eski(self):
        self.assertFalse(self.tekshir((404, ''))[0])
        self.assertFalse(self.tekshir((200, '{"xesh": "boshqa", "natija": "ok"}'))[0])

    def joylash_chaqir(self, natija):
        sorovlar = []

        def soxta(user, token, usul, yol, maydonlar=None, fayl=None):
            sorovlar.append((usul, yol))
            return 200, DOMEN + ' /static/'

        with mock.patch.multiple(joylash, sorov=soxta, token_ol=lambda: 't', kod_zip=lambda: b'k',
                                 drayver_zip=lambda: b'd', sayt_kut=lambda *a: True,
                                 natija_tekshir=mock.Mock(return_value=natija)), \
                mock.patch.object(sys, 'argv', ['x', '--akkaunt', 'sinov']), \
                mock.patch.object(joylash.Path, 'home', return_value=Path('yoq_papka')), \
                redirect_stdout(StringIO()):
            kod = joylash.main()
        return kod, sorovlar

    def test_qaytgan_bolsa_chiqish_kodi_nol_emas(self):
        self.assertEqual(self.joylash_chaqir(False)[0], 1)
        self.assertEqual(self.joylash_chaqir(True)[0], 0)

    def test_tartib_wsgi_keyin_zip_va_belgilar_qayta_yuklashdan_oldin(self):
        yollar = [y for _, y in self.joylash_chaqir(True)[1]]
        joy = lambda qism: next(i for i, y in enumerate(yollar) if qism in y)
        self.assertLess(joy('_wsgi.py'), joy('kod.zip'))
        self.assertLess(joy('.xozmag_rad'), joy('/reload/'))
        self.assertLess(joy('.xozmag_holat'), joy('/reload/'))
