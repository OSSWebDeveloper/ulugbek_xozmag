# -*- coding: utf-8 -*-
"""Xozmag'ni PythonAnywhere'ga joylaydi (internetdagi host, IP'siz).

    python joylash_pythonanywhere.py                 # kod + WSGI + static + qayta yuklash
    python joylash_pythonanywhere.py --tekshir       # faqat akkaunt va web-ilova holati

Token (ombor ochiq — kodda turmaydi): `XOZMAG_PA_TOKEN` muhit o'zgaruvchisi yoki
`%USERPROFILE%\\.xozmag_pa_token` fayli. Akkaunt nomi: `--akkaunt` (standart: xozmag).

Serverda:
  ~/xozmag            — kod (har joylashda butunlay almashadi). Yangi versiya avval
                        bazaning nusxasida sinaladi; o'tmasa eski kod ishlayveradi
  ~/xozmag_malumot/joylash_nusxa/ — joylashdan oldingi baza nusxalari (TIKLASH.md)
  ~/xozmag_malumot    — baza (db.sqlite3) va maxfiy kalit; joylash unga TEGMAYDI
  ~/xozmag_yuklama/   — yuklangan zip'lar; WSGI fayli ularni ochadi, paketlarni
                        o'rnatadi (bepul akkauntda API konsol yo'q), nusxa olib migrate qiladi.
Kassa yordamchisining Python runtime'i (qurilma_drivers/kassa, git'da yo'q) shu
kompyuterdagi `%LOCALAPPDATA%\\BizaroPOS-Server` dan olinadi.
"""
import argparse
import hashlib
import io
import json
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
import gzip
import hashlib
import importlib
import json
import os
import shutil
import site
import sqlite3
import subprocess
import sys
import time
import traceback
import zipfile

UY = '/home/%(user)s'
YOL = UY + '/xozmag'
YANGI, ESKI = YOL + '.yangi', YOL + '.eski'
YUKLAMA = UY + '/xozmag_yuklama'
MALUMOT = UY + '/xozmag_malumot'
LOG = UY + '/xozmag_joylash.log'
BAZA = MALUMOT + '/db.sqlite3'
# Joylashdan oldingi nusxalar: config/zaxira.py papkasidan (zaxira_nusxa) alohida, HTTP'ga ulanmagan
NUSXA = MALUMOT + '/joylash_nusxa'
SAQLASH = 3
DISK_MB = 512
QULF = '/tmp/xozmag_joylash.qulf'
PYTHONBIN = 'python3.13'

# Yangi kod alohida jarayonda tekshiriladi: bu jarayonga yarim yuklangan Django tushmaydi.
# `yangila` — migrate bitta tranzaksiyada: yiqilsa yoki jarayon o'lsa SQLite hammasini o'zi qaytaradi.
BOLA = r"""
import os, site, sys
kod, amal = sys.argv[1], sys.argv[2]
us = site.getusersitepackages()
if us in sys.path:
    sys.path.remove(us)
sys.path[:0] = [kod, us]
os.environ['DJANGO_SETTINGS_MODULE'] = 'config.settings'
from django.core.wsgi import get_wsgi_application
get_wsgi_application()
from django.urls import get_resolver
get_resolver().url_patterns
if amal == 'yuk':
    sys.exit(0)
from django.core.management import call_command
from django.db import connection, transaction
from django.db.migrations.executor import MigrationExecutor
if amal == 'holat':
    e = MigrationExecutor(connection)
    sys.exit(10 if e.migration_plan(e.loader.graph.leaf_nodes()) else 0)
connection.disable_constraint_checking()  # SQLite sxemasi tranzaksiya ichida shusiz o'zgarmaydi
with transaction.atomic():
    call_command('migrate', interactive=False, verbosity=1)
    call_command('standart_akkauntlar', verbosity=0)
    from django.test import Client
    javob = Client().get('/kirish/', secure=True, HTTP_HOST=os.environ['XOZMAG_HOST'])
    if javob.status_code >= 500:
        raise SystemExit('kirish sahifasi: ' + str(javob.status_code))
"""


class Rad(Exception):
    """Yangi versiya qabul qilinmadi."""


def _jurnal(matn):
    try:
        with open(LOG, 'a', encoding='utf-8') as log:
            log.write(time.strftime('%%Y-%%m-%%d %%H:%%M:%%S ') + matn + '\n')
    except OSError:
        pass


def _xesh(*yollar):
    h = hashlib.sha256()
    for y in yollar:
        with open(y, 'rb') as f:
            h.update(f.read())
    return h.hexdigest()[:20]


def _oqi(yol):
    try:
        with open(yol, encoding='utf-8') as f:
            return f.read().strip()
    except OSError:
        return ''


def _belgi(nom, qiymat=None):
    yol = UY + '/.xozmag_' + nom
    if qiymat is None:
        return _oqi(yol)
    with open(yol, 'w', encoding='utf-8') as f:
        f.write(qiymat)


def _rad():
    """Rad etilgan versiya: {'xesh': …, 'sabab': …}. Joylash skripti uni o'chiradi (qayta urinish)."""
    try:
        return json.loads(_belgi('rad'))
    except ValueError:
        return {}


def _rad_et(h, xato):
    _jurnal(f'RAD {h}: {xato}\n{traceback.format_exc()}')
    try:
        _belgi('rad', json.dumps({'xesh': h, 'sabab': str(xato)[:300]}))
    except OSError:
        pass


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
        log.write(f'BAND_MB {band}\n')
        # Bepul akkauntda 512 MB: joy tugasa baza yozilmay qoladi, shuning uchun paketdan voz kechiladi
        if band > 380:
            log.write('JOY_YETMAYDI, paketlar yangilanmadi\n')
            return
        log.flush()
        k = subprocess.call([PYTHONBIN, '-m', 'pip', 'install', '--user', '--no-cache-dir', '--no-warn-script-location',
                             '-r', talab], stdout=log, stderr=subprocess.STDOUT, timeout=900)
        log.write(f'\nPIP_TUGADI {k}\n')
    if k == 0:
        _belgi('pip', h)


def _bola(kod, amal, malumot=MALUMOT):
    muhit = dict(os.environ, XOZMAG_MALUMOT=malumot, PYTHONIOENCODING='utf-8')
    # Qulf bolaga ham o'tadi: ota o'ldirilsa ham, migrate tugamaguncha boshqa jarayon boshlamaydi
    qulf = {'pass_fds': (_qulf.fileno(),)} if os.name == 'posix' else {}
    with open(LOG, 'a') as log:
        return subprocess.run([PYTHONBIN, '-c', BOLA, kod, amal], env=muhit, stdout=log,
                              stderr=subprocess.STDOUT, timeout=600, **qulf).returncode


def _kutilyapti(kod):
    """Bazaga qo'llanmagan migratsiya bormi."""
    k = _bola(kod, 'holat')
    if k not in (0, 10):
        raise Rad('ilova yuklanmadi')
    return k == 10


def _joy_bor():
    """Nusxa (vaqtinchalik + siqilgan) va sinov bazasi uchun: uch baza hajmi + 30 MB."""
    baza = os.path.getsize(BAZA) // 2 ** 20 + 1
    return DISK_MB - _band_mb() > 3 * baza + 30


def _hisob():
    """SQLite sarlavhasidagi yozuvlar sanog'i: har bir commit uni bittaga oshiradi. WAL da — None."""
    with open(BAZA, 'rb') as f:
        bosh = f.read(28)
    if len(bosh) < 28 or bosh[18] == 2:
        return None
    return int.from_bytes(bosh[24:28], 'big')


def _kochir(manba, manzil):
    """SQLite «online backup»: yarim yozilgan tranzaksiya nusxaga tushmaydi."""
    src = sqlite3.connect(manba, timeout=30, isolation_level=None)
    dst = sqlite3.connect(manzil, timeout=30)
    try:
        # Avval o'qiladi: baza band bo'lsa 30 s dan keyin xato beradi, backup() esa cheksiz kutardi
        src.execute('SELECT count(*) FROM sqlite_master').fetchone()
        src.backup(dst)
    finally:
        src.close()
        dst.close()


def _butun(yol):
    db = sqlite3.connect(yol)
    try:
        return db.execute('PRAGMA integrity_check').fetchone()[0] == 'ok'
    finally:
        db.close()


def _tozala_nusxalar(qoldir):
    for nom in sorted(f for f in os.listdir(NUSXA) if f.endswith('.sqlite3.gz'))[:-qoldir]:
        os.remove(NUSXA + '/' + nom)


def _siq(manba, manzil):
    with open(manba, 'rb') as src, gzip.open(manzil + '.tmp', 'wb') as dst:
        shutil.copyfileobj(src, dst)
    os.replace(manzil + '.tmp', manzil)


def _nusxa_ol():
    """Tekshirilgan siqilgan nusxa. Natija: (yo'l, nusxa paytidagi sanoq) yoki None."""
    os.makedirs(NUSXA, exist_ok=True)
    _tozala_nusxalar(SAQLASH - 1)
    if not _joy_bor():
        _jurnal('NUSXA olinmadi: diskda joy yetmaydi')
        return None
    versiya = _oqi(YOL + '/versiya.txt') or 'nomalum'
    yol = NUSXA + time.strftime('/%%Y%%m%%d-%%H%%M%%S') + f'_v{versiya}.sqlite3.gz'
    tmp = NUSXA + '/vaqtincha.sqlite3'
    try:
        oldin = _hisob()
        _kochir(BAZA, tmp)
        sanoq = oldin if _hisob() == oldin else None
        if not _butun(tmp):
            raise sqlite3.DatabaseError('integrity_check xato')
        _siq(tmp, yol)
        _jurnal('NUSXA ' + yol)
        return yol, sanoq
    except (OSError, sqlite3.Error) as e:
        _jurnal(f'NUSXA olinmadi: {e}')
        return None
    finally:
        for f in (tmp, yol + '.tmp'):
            if os.path.exists(f):
                os.remove(f)


def _sinov(kod):
    """Yangi kod bazaning NUSXASIDA to'liq sinaladi; jonli baza va eski kodga tegilmaydi."""
    papka = NUSXA + '/sinov'
    shutil.rmtree(papka, True)
    os.makedirs(papka)
    try:
        amal = 'yangila'
        if os.path.exists(BAZA):
            if _joy_bor():
                _kochir(BAZA, papka + '/db.sqlite3')
            else:
                amal = 'yuk'
                _jurnal('SINOV bazasiz: diskda joy yetmaydi')
        if _bola(kod, amal, papka):
            raise Rad('yangi versiya sinovdan o\'tmadi')
    finally:
        shutil.rmtree(papka, True)


def _bazani_yangila(kod):
    """Nusxa oladi, kerak bo'lsa migrate qiladi. Baza o'zgargan bo'lsa nusxani qaytaradi."""
    bor = os.path.exists(BAZA)
    kerak = not bor or _kutilyapti(kod)
    nusxa = _nusxa_ol() if bor else None
    if not kerak:
        return None
    if bor and not nusxa:
        raise Rad('bazaning nusxasi olinmadi (diskda joy?), shuning uchun migrate qilinmadi')
    if _bola(kod, 'yangila'):
        raise Rad('migrate yiqildi, baza o\'zgarmadi')
    return nusxa


def _bazani_qaytar(yol, sanoq):
    """Faqat nusxadan keyin migrate'dan boshqa hech narsa yozmagani aniq bo'lsa."""
    if sanoq is None or _hisob() != sanoq + 1:
        _jurnal('Baza o\'zi TIKLANMADI (yangi yozuvlar bo\'lishi mumkin). Nusxa: ' + yol)
        return
    tmp = NUSXA + '/vaqtincha.sqlite3'
    with gzip.open(yol, 'rb') as src, open(tmp, 'wb') as dst:
        shutil.copyfileobj(src, dst)
    _kochir(tmp, BAZA)
    os.remove(tmp)
    _jurnal('Baza nusxadan tiklandi: ' + yol)


def _och(h):
    shutil.rmtree(YANGI, True)
    zipfile.ZipFile(YUKLAMA + '/kod.zip').extractall(YANGI)
    zipfile.ZipFile(YUKLAMA + '/drayver.zip').extractall(YANGI + '/qurilma_drivers/kassa')
    # Belgi kod papkasining ichida: papka almashsa belgi ham birga almashadi
    with open(YANGI + '/.kod_xesh', 'w') as f:
        f.write(h)


def _chiqar(h):
    """Ochish → sinov → baza → papkalarni almashtirish. Eski kod ESKI da qoladi."""
    try:
        _och(h)
        _sinov(YANGI)
        nusxa = _bazani_yangila(YANGI)
        shutil.rmtree(ESKI, True)
        if os.path.isdir(YOL):
            os.rename(YOL, ESKI)
        os.rename(YANGI, YOL)
        return nusxa
    finally:
        shutil.rmtree(YANGI, True)


def _tayyorla():
    """Kod va bazani tayyorlaydi. Natija: (yuklamaning xeshi, qaytarish uchun nusxa)."""
    if not os.path.isdir(YOL) and os.path.isdir(ESKI):
        os.rename(ESKI, YOL)  # almashtirish o'rtasida uzilgan
    h = _xesh(YUKLAMA + '/kod.zip', YUKLAMA + '/drayver.zip')
    try:
        ornatilgan = _oqi(YOL + '/.kod_xesh') == h
        if not ornatilgan and (_rad().get('xesh') != h or not os.path.isdir(YOL)):
            return h, _chiqar(h)
        if ornatilgan and _rad().get('xesh') == h:
            os.remove(UY + '/.xozmag_rad')
        if _kutilyapti(YOL):  # masalan, baza nusxadan qaytarilgan
            _bazani_yangila(YOL)
    except Exception as e:
        if not os.path.isdir(YOL):
            raise  # birinchi o'rnatish: qaytadigan versiya yo'q
        _rad_et(h, e)
    return h, None


def _yukla():
    from django.core.wsgi import get_wsgi_application
    ilova = get_wsgi_application()
    from django.urls import get_resolver
    get_resolver().url_patterns
    return ilova


def _qaytar(h, nusxa, xato):
    """Yangi kod shu jarayonda yuklanmadi: oldingi kod (va iloji bo'lsa baza) qaytariladi."""
    _rad_et(h, xato)
    if 'django.db' in sys.modules:
        sys.modules['django.db'].connections.close_all()
    try:
        if nusxa:
            _bazani_qaytar(*nusxa)
    finally:
        shutil.rmtree(YANGI, True)
        os.rename(YOL, YANGI)
        os.rename(ESKI, YOL)
        shutil.rmtree(YANGI, True)


def _holat_yoz(h):
    """Joylash skripti shu fayldan yangi versiya ishga tushganini biladi."""
    rad = _rad()
    ok = _oqi(YOL + '/.kod_xesh') == h and rad.get('xesh') != h
    try:
        _belgi('holat', json.dumps({'xesh': h, 'natija': 'ok' if ok else 'rad',
                                    'sabab': '' if ok else rad.get('sabab', '')}))
    except OSError:
        pass


def _muhit():
    us = site.getusersitepackages()
    if us in sys.path:
        sys.path.remove(us)
    sys.path.insert(0, us)  # --user paketlar tizimdagi eski Django'dan oldin
    if YOL not in sys.path:
        sys.path.insert(0, YOL)
    os.environ['DJANGO_SETTINGS_MODULE'] = 'config.settings'
    os.environ['XOZMAG_HOST'] = '%(domen)s'
    os.environ['XOZMAG_MALUMOT'] = MALUMOT
    os.environ['XOZMAG_SERVER'] = '1'


def _ishga_tushir():
    try:
        _paketlar()
    except Exception as e:
        _jurnal(f'PIP xato: {e}')
    _muhit()
    h, nusxa = _tayyorla()
    oldin = set(sys.modules)
    try:
        ilova = _yukla()
    except Exception as e:
        if not os.path.isdir(ESKI):
            raise
        _qaytar(h, nusxa, e)
        for nom in set(sys.modules) - oldin:
            del sys.modules[nom]  # yarim yuklangan modullar eski kodga aralashmasin
        importlib.invalidate_caches()
        ilova = _yukla()
    shutil.rmtree(ESKI, True)
    _holat_yoz(h)
    try:
        from django.core.management import call_command
        call_command('standart_akkauntlar', verbosity=0)
    except Exception:
        _jurnal(traceback.format_exc())
    return ilova


# Qayta yuklashda ikki jarayon birdan ishga tushadi: qulfsiz bir-birining kodini o'chirib yuborgan (2026-12-27)
_qulf = open(QULF, 'w')
fcntl.flock(_qulf, fcntl.LOCK_EX)
try:
    application = _ishga_tushir()
except Exception:
    _jurnal(traceback.format_exc())
    raise
finally:
    _qulf.close()
'''


def xesh_hisobla(kod, drayver):
    """Server ham yuklangan versiyani shu xesh bilan taniydi (WSGI dagi `_xesh`)."""
    return hashlib.sha256(kod + drayver).hexdigest()[:20]


def loglarni_chiqar(user, token, domen):
    for log in ('/home/%s/xozmag_joylash.log' % user, '/var/log/%s.error.log' % domen):
        kod, matn = sorov(user, token, 'GET', 'files/path' + log)
        if kod == 200:
            print('\n--- %s (oxiri):\n%s' % (log, matn[-2500:]))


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
    loglarni_chiqar(user, token, domen)
    return False


def natija_tekshir(user, token, domen, xesh):
    """Sayt ochilgani yetmaydi: eski versiyaga qaytgan bo'lishi mumkin. Server holat faylini o'qiydi."""
    holat = {}
    for urinish in range(12):
        kod, matn = sorov(user, token, 'GET', 'files/path/home/%s/.xozmag_holat' % user)
        try:
            holat = json.loads(matn) if kod == 200 else {}
        except ValueError:
            holat = {}
        if holat.get('xesh') == xesh:
            break
        time.sleep(10)
    if holat.get('xesh') == xesh and holat.get('natija') == 'ok':
        print('  Yangi versiya ishga tushdi')
        return True
    if holat.get('xesh') == xesh:
        print('\nXATO: yangi versiya ishga TUSHMADI, sayt avvalgi holatida ishlayapti.\n  Sabab: %s'
              % holat.get('sabab'))
    else:
        print('\nXATO: server yangi versiya ishga tushganini tasdiqlamadi.')
    print('  Bazani tiklash kerak bo\'lsa: TIKLASH.md')
    loglarni_chiqar(user, token, domen)
    return False


def yukla(user, token, yol, baytlar):
    kod, javob = sorov(user, token, 'POST', 'files/path' + yol, fayl=baytlar)
    if kod not in (200, 201):
        raise SystemExit('XATO %s yuklanmadi: %s %s' % (yol, kod, javob[:200]))
    print('  %s yuklandi (%d KB)' % (yol.rsplit('/', 1)[-1], len(baytlar) // 1024))


def eski_belgilarni_ochir(user, token):
    """Rad belgisi (qayta urinish uchun) va oldingi holat fayli (eski «ok» aldamasin)."""
    for nom in ('.xozmag_rad', '.xozmag_holat'):
        kod, javob = sorov(user, token, 'DELETE', 'files/path/home/%s/%s' % (user, nom))
        if kod not in (200, 204, 404):
            raise SystemExit('XATO: %s o\'chirilmadi: %s %s' % (nom, kod, javob[:200]))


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

    if not bor:
        kod, javob = sorov(user, token, 'POST', 'webapps/',
                           {'domain_name': domen, 'python_version': PYTHON})
        print('  Web-ilova yaratildi: %s %s' % (kod, javob[:150]))
        if kod not in (200, 201):
            return 1
    # WSGI zip'lardan OLDIN: aks holda o'rtada qayta ishga tushgan eski WSGI yangi kodni himoyasiz qo'yadi
    wsgi_yol = '/var/www/%s_wsgi.py' % domen.replace('.', '_')
    yukla(user, token, wsgi_yol, (WSGI % {'user': user, 'domen': domen}).encode())
    kod_b, drayver_b = kod_zip(), drayver_zip()
    yuk = '/home/%s/xozmag_yuklama/' % user
    for nom, baytlar in (('kod.zip', kod_b), ('drayver.zip', drayver_b), ('talablar.txt', TALABLAR.encode())):
        yukla(user, token, yuk + nom, baytlar)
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
    eski_belgilarni_ochir(user, token)
    kod, javob = sorov(user, token, 'POST', 'webapps/%s/reload/' % domen)
    print('  Qayta yuklash: %s %s' % (kod, javob[:150]))
    if not sayt_kut(user, token, domen):
        return 1
    return 0 if natija_tekshir(user, token, domen, xesh_hisobla(kod_b, drayver_b)) else 1


if __name__ == '__main__':
    sys.exit(main())
