# -*- coding: utf-8 -*-
"""Xozmag'ni PythonAnywhere'ga joylaydi (internetdagi host, IP'siz).

    python joylash_pythonanywhere.py                 # kod + WSGI + static + qayta yuklash
    python joylash_pythonanywhere.py --tekshir       # faqat akkaunt va web-ilova holati

Token (ombor ochiq — kodda turmaydi): `XOZMAG_PA_TOKEN` muhit o'zgaruvchisi yoki
`%USERPROFILE%\\.xozmag_pa_token` fayli. Akkaunt nomi: `--akkaunt` (standart: xozmag).

Serverda:
  ~/xozmag            — kod (har joylashda butunlay almashadi)
  ~/xozmag_malumot    — baza (db.sqlite3) va maxfiy kalit; joylash unga TEGMAYDI
  ~/xozmag_yuklama/   — yuklangan zip'lar; WSGI fayli ularni ochadi, paketlarni
                        o'rnatadi (bepul akkauntda API konsol yo'q), migrate qiladi.
Kassa yordamchisining Python runtime'i (qurilma_drivers/kassa, git'da yo'q) shu
kompyuterdagi `%LOCALAPPDATA%\\BizaroPOS-Server` dan olinadi.
"""
import argparse
import hashlib
import io
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
import zipfile
from pathlib import Path

ILDIZ = Path(__file__).resolve().parent
API = 'https://www.pythonanywhere.com/api/v0/user/%s/'
PYTHON = 'python313'
TALABLAR = 'Django==6.1.1\nopenpyxl==3.1.5\npdfminer.six==20260107\nanthropic==2.25.0\n'
# Hostda kerak bo'lmaydigan narsalar (o'rnatuvchi, server kompyuteri skriptlari)
KERAKSIZ = ('db.sqlite3', '.claude/', '.github/', 'ornatuvchi/', 'soruda_kompyuter/', 'sms_ilova/')


def token_ol():
    t = os.environ.get('XOZMAG_PA_TOKEN', '').strip()
    fayl = Path.home() / '.xozmag_pa_token'
    if not t and fayl.exists():
        t = fayl.read_text(encoding='utf-8-sig').strip()
    if not t:
        raise SystemExit('XATO: token yo\'q — %s fayliga yozing' % fayl)
    return t


def sorov(user, token, usul, yol, maydonlar=None, fayl=None):
    url = API % user + yol
    sarlavha = {'Authorization': 'Token %s' % token}
    tana = None
    if fayl is not None:
        chegara = uuid.uuid4().hex
        tana = (('--%s\r\nContent-Disposition: form-data; name="content"; filename="f"\r\n'
                 'Content-Type: application/octet-stream\r\n\r\n' % chegara).encode()
                + fayl + ('\r\n--%s--\r\n' % chegara).encode())
        sarlavha['Content-Type'] = 'multipart/form-data; boundary=%s' % chegara
    elif maydonlar is not None:
        tana = urllib.parse.urlencode(maydonlar).encode()
        sarlavha['Content-Type'] = 'application/x-www-form-urlencoded'
    kod, matn = 0, ''
    for urinish in range(6):
        req = urllib.request.Request(url, data=tana, headers=sarlavha, method=usul)
        try:
            with urllib.request.urlopen(req, timeout=300) as r:
                return r.status, r.read().decode('utf-8', 'replace')
        except urllib.error.HTTPError as e:
            kod, matn = e.code, e.read().decode('utf-8', 'replace')
            if e.code == 429:
                m = re.search(r'(\d+) second', matn)
                time.sleep(int(m.group(1)) + 1 if m else 15)
            elif e.code >= 500:
                time.sleep(5 * (urinish + 1))
            else:
                return kod, matn
        except (urllib.error.URLError, TimeoutError, ConnectionError, OSError) as e:
            kod, matn = 0, str(e)
            print(' [qayta: %s]' % type(e).__name__, end='', flush=True)
            time.sleep(5 * (urinish + 1))
    return kod, matn


def kod_zip():
    """Ishchi papkadagi git fayllari (commit qilinmagan o'zgarishlar ham) — zip baytlari."""
    chiqish = subprocess.run(['git', 'ls-files'], cwd=ILDIZ, capture_output=True,
                             text=True, check=True, encoding='utf-8')
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, 'w', zipfile.ZIP_DEFLATED) as z:
        for f in chiqish.stdout.splitlines():
            if f.startswith(KERAKSIZ) or not (ILDIZ / f).is_file():
                continue
            z.write(ILDIZ / f, f)
    return buf.getvalue()


def drayver_zip():
    manba = Path(os.environ.get('LOCALAPPDATA', '')) / 'BizaroPOS-Server' / 'qurilma_drivers' / 'kassa'
    if not (ILDIZ / 'qurilma_drivers' / 'kassa' / 'python.zip').exists() and (manba / 'python.zip').exists():
        papka = manba
    else:
        papka = ILDIZ / 'qurilma_drivers' / 'kassa'
    if not (papka / 'python.zip').exists():
        raise SystemExit('XATO: kassa yordamchisi runtime (qurilma_drivers/kassa/python.zip) topilmadi')
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, 'w', zipfile.ZIP_DEFLATED) as z:
        for f in sorted(papka.rglob('*')):
            if f.is_file() and '__pycache__' not in f.parts:
                z.write(f, f.relative_to(papka).as_posix())
    return buf.getvalue()


WSGI = r'''# Xozmag — joylash_pythonanywhere.py yozgan. Qo'lda tahrirlamang.
import fcntl
import hashlib
import os
import shutil
import subprocess
import sys
import zipfile

UY = '/home/%(user)s'
YOL = UY + '/xozmag'
YUKLAMA = UY + '/xozmag_yuklama'
MALUMOT = UY + '/xozmag_malumot'
LOG = UY + '/xozmag_joylash.log'


def _xesh(*yollar):
    h = hashlib.sha256()
    for y in yollar:
        with open(y, 'rb') as f:
            h.update(f.read())
    return h.hexdigest()[:20]


def _belgi(nom, qiymat=None):
    yol = UY + '/.xozmag_' + nom
    if qiymat is None:
        try:
            with open(yol) as f:
                return f.read().strip()
        except OSError:
            return ''
    with open(yol, 'w') as f:
        f.write(qiymat)


def _kod():
    kod, dr = YUKLAMA + '/kod.zip', YUKLAMA + '/drayver.zip'
    h = _xesh(kod, dr)
    # Belgi kod papkasining ichida: papka chala bo'lsa yoki almashsa qayta ochiladi
    try:
        with open(YOL + '/.kod_xesh') as f:
            if f.read() == h:
                return
    except OSError:
        pass
    yangi, eski = YOL + '.yangi', YOL + '.eski'
    shutil.rmtree(yangi, True)
    zipfile.ZipFile(kod).extractall(yangi)
    zipfile.ZipFile(dr).extractall(yangi + '/qurilma_drivers/kassa')
    with open(yangi + '/.kod_xesh', 'w') as f:
        f.write(h)
    shutil.rmtree(eski, True)
    if os.path.isdir(YOL):
        os.rename(YOL, eski)
    os.rename(yangi, YOL)
    shutil.rmtree(eski, True)


def _band_mb():
    jami = 0
    for papka, _, fayllar in os.walk(UY):
        for f in fayllar:
            try:
                jami += os.lstat(os.path.join(papka, f)).st_size
            except OSError:
                pass
    return jami // 2 ** 20


def _paketlar():
    talab = YUKLAMA + '/talablar.txt'
    h = _xesh(talab)
    if _belgi('pip') == h:
        return
    band = _band_mb()
    with open(LOG, 'a') as log:
        log.write('BAND_MB %%s\n' %% band)
        # Bepul akkauntda 512 MB: joy tugasa baza yozilmay qoladi, shuning uchun paketdan voz kechiladi
        if band > 380:
            log.write('JOY_YETMAYDI, paketlar yangilanmadi\n')
            return
        k = subprocess.call(['python3.13', '-m', 'pip', 'install', '--user', '--no-cache-dir', '--no-warn-script-location',
                             '-r', talab], stdout=log, stderr=subprocess.STDOUT, timeout=900)
        log.write('\nPIP_TUGADI %%s\n' %% k)
    if k == 0:
        _belgi('pip', h)


# Qayta yuklashda ikki jarayon birdan ishga tushadi: qulfsiz bir-birining kodini o'chirib yuborgan (2026-12-27)
_qulf = open('/tmp/xozmag_joylash.qulf', 'w')
fcntl.flock(_qulf, fcntl.LOCK_EX)
_kod()
_paketlar()
import site  # noqa: E402
_us = site.getusersitepackages()
if _us in sys.path:
    sys.path.remove(_us)
sys.path.insert(0, _us)  # --user paketlar tizimdagi eski Django'dan oldin
if YOL not in sys.path:
    sys.path.insert(0, YOL)
os.environ['DJANGO_SETTINGS_MODULE'] = 'config.settings'
os.environ['XOZMAG_HOST'] = '%(domen)s'
os.environ['XOZMAG_MALUMOT'] = MALUMOT
os.environ['XOZMAG_SERVER'] = '1'

from django.core.wsgi import get_wsgi_application  # noqa: E402
application = get_wsgi_application()

from django.core.management import call_command  # noqa: E402
call_command('migrate', interactive=False, verbosity=0)
call_command('standart_akkauntlar', verbosity=0)
_qulf.close()
'''


def sayt_kut(user, token, domen):
    url = 'https://%s/kirish/' % domen
    print('  Sayt kutilmoqda', end='', flush=True)
    for _ in range(60):
        try:
            with urllib.request.urlopen(url, timeout=120) as r:
                print('\n  Sayt ochildi: %s %s' % (r.status, url))
                return True
        except urllib.error.HTTPError as e:
            if e.code not in (502, 503, 504):
                print('\n  Javob: %s' % e.code)
                break
        except (urllib.error.URLError, OSError):
            pass
        print('.', end='', flush=True)
        time.sleep(10)
    for log in ('/home/%s/xozmag_joylash.log' % user, '/var/log/%s.error.log' % domen):
        kod, matn = sorov(user, token, 'GET', 'files/path' + log)
        if kod == 200:
            print('\n--- %s (oxiri):\n%s' % (log, matn[-2500:]))
    return False


def main():
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument('--akkaunt', default='xozmag')
    p.add_argument('--tekshir', action='store_true')
    a = p.parse_args()
    user, token = a.akkaunt, token_ol()
    domen = '%s.pythonanywhere.com' % user
    versiya = (ILDIZ / 'versiya.txt').read_text(encoding='utf-8').strip()
    print('Xozmag v%s -> https://%s' % (versiya, domen))
    kod, javob = sorov(user, token, 'GET', 'webapps/')
    if kod != 200:
        raise SystemExit('XATO: API %s %s' % (kod, javob[:200]))
    bor = domen in javob
    print('  Web-ilova: %s' % ('bor' if bor else "yo'q"))
    if a.tekshir:
        return 0

    yuk = '/home/%s/xozmag_yuklama/' % user
    for nom, baytlar in (('kod.zip', kod_zip()), ('drayver.zip', drayver_zip()),
                         ('talablar.txt', TALABLAR.encode())):
        kod, javob = sorov(user, token, 'POST', 'files/path' + yuk + nom, fayl=baytlar)
        if kod not in (200, 201):
            raise SystemExit('XATO %s yuklanmadi: %s %s' % (nom, kod, javob[:200]))
        print('  %s yuklandi (%d KB)' % (nom, len(baytlar) // 1024))

    if not bor:
        kod, javob = sorov(user, token, 'POST', 'webapps/',
                           {'domain_name': domen, 'python_version': PYTHON})
        print('  Web-ilova yaratildi: %s %s' % (kod, javob[:150]))
        if kod not in (200, 201):
            return 1
    wsgi_yol = '/var/www/%s_wsgi.py' % domen.replace('.', '_')
    kod, javob = sorov(user, token, 'POST', 'files/path' + wsgi_yol,
                       fayl=(WSGI % {'user': user, 'domen': domen}).encode())
    print('  WSGI yozildi: %s' % kod)
    kod, javob = sorov(user, token, 'GET', 'webapps/%s/static_files/' % domen)
    if '/static/' not in javob:
        sorov(user, token, 'POST', 'webapps/%s/static_files/' % domen,
              {'url': '/static/', 'path': '/home/%s/xozmag/static' % user})
        print('  /static/ ulandi')
    kirish = Path.home() / '.xozmag_pa_kirish'
    if kirish.exists():
        # Saytni har kuni 20:00 da 1 oyga uzaytirish uchun PA login/paroli (repo'da emas, faqat serverda).
        kod, javob = sorov(user, token, 'POST', 'files/path/home/%s/xozmag_malumot/.pa_kirish' % user,
                           fayl=kirish.read_bytes())
        print('  PA uzaytirish logini: %s' % ('yuklandi' if kod in (200, 201) else 'XATO %s' % kod))
    sorov(user, token, 'PATCH', 'webapps/%s/' % domen, {'force_https': 'true'})
    kod, javob = sorov(user, token, 'POST', 'webapps/%s/reload/' % domen)
    print('  Qayta yuklash: %s %s' % (kod, javob[:150]))
    return 0 if sayt_kut(user, token, domen) else 1


if __name__ == '__main__':
    sys.exit(main())
