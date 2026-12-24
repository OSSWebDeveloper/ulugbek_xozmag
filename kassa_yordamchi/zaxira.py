"""Har kuni soat 20:00 da bazaning to'liq nusxasini «Documents\\backup» ga saqlash.

Faqat standart kutubxona (kassa yordamchisining ichki Python 3.13 i).
agent.main() dan chaqiriladi:

    zaxira.boshla(ROOT, config, stop, state)

* 20:00 dan keyin, kunda bir marta: saytdan nusxa yuklanadi
  (`/qurilmalar/kassa-agent/zaxira/`), sha256 va SQLite sarlavhasi
  tekshiriladi, `PRAGMA integrity_check` o'tkaziladi, so'ng
  `xozmag_YYYY-MM-DD.sqlite3` nomi bilan atomar saqlanadi.
* Kompyuter 20:00 da o'chiq/uxlab bo'lsa — o'sha kuni yoqilgan zahoti olinadi.
* Xato bo'lsa — yarim tungacha har 10 daqiqada qayta uriniladi.
* Eng yangi 60 kunlik nusxa qoladi; papkadagi boshqa fayllarga tegilmaydi.
* Trayga: state['zaxira'] = {'oxirgi', 'fayl', 'xato'} va bir martalik
  xabar state['zaxira_xabar'].
"""
import ctypes
from contextlib import contextmanager
from datetime import date, datetime, time as dtime, timedelta
import gzip
import hashlib
import json
import logging
import os
from pathlib import Path
import re
import threading
import urllib.error
import urllib.request

SOAT = dtime(20, 0)
SAQLASH = 60                 # nechta kunlik nusxa saqlanadi
QAYTA = 600                  # xatodan keyin qayta urinish (soniya)
TEKSHIRUV = 60               # devor soati bo'yicha tekshirish oralig'i (uyqudan keyin ham to'g'ri)
TIMEOUT = 60                 # tarmoq: bitta o'qish/ulanish kutishi
ENG_KATTA = 2 * 1024 ** 3    # yuklanadigan baza hajmining yuqori chegarasi
SQLITE_BOSHI = b'SQLite format 3\x00'
NOM = re.compile(r'^xozmag_(\d{4}-\d{2}-\d{2})\.sqlite3$')
HOLAT_FAYLI = 'zaxira_holat.json'
YOL = '/qurilmalar/kassa-agent/zaxira/'


class ZaxiraXato(Exception):
    """Foydalanuvchiga ko'rsatiladigan o'zbekcha xato matni bilan."""


# ---- Sof funksiyalar (sinovlar uchun) ----

def kerakmi(hozir, oxirgi_sana):
    """Hozir zaxira olish kerakmi: 20:00 dan keyin va bugun hali olinmagan."""
    return hozir.time() >= SOAT and oxirgi_sana != hozir.date()


def fayl_nomi(sana):
    return f'xozmag_{sana:%Y-%m-%d}.sqlite3'


def ochiriladiganlar(nomlar, saqlash=SAQLASH):
    """Fayl nomlaridan o'chirilishi kerak bo'lganlari (eng yangi `saqlash` tasidan eskilari).

    Faqat `xozmag_YYYY-MM-DD.sqlite3` ko'rinishidagi nomlar hisobga olinadi.
    """
    sanali = []
    for nom in nomlar:
        m = NOM.match(nom)
        if not m:
            continue
        try:
            sanali.append((date.fromisoformat(m.group(1)), nom))
        except ValueError:
            continue
    sanali.sort(reverse=True)
    return [nom for _, nom in sanali[saqlash:]]


# ---- Documents papkasi ----

class _GUID(ctypes.Structure):
    _fields_ = [('Data1', ctypes.c_uint32), ('Data2', ctypes.c_uint16),
                ('Data3', ctypes.c_uint16), ('Data4', ctypes.c_ubyte * 8)]


def documents_papka():
    """Foydalanuvchining «Документы» papkasi (OneDrive'ga ko'chirilgan bo'lsa ham)."""
    try:
        # FOLDERID_Documents {FDD39AD0-238F-46AF-ADB4-6C85480369C7}
        guid = _GUID(0xFDD39AD0, 0x238F, 0x46AF,
                     (ctypes.c_ubyte * 8)(0xAD, 0xB4, 0x6C, 0x85, 0x48, 0x03, 0x69, 0xC7))
        yol = ctypes.c_wchar_p()
        shell32 = ctypes.windll.shell32
        shell32.SHGetKnownFolderPath.argtypes = [ctypes.POINTER(_GUID), ctypes.c_uint32,
                                                 ctypes.c_void_p, ctypes.POINTER(ctypes.c_wchar_p)]
        shell32.SHGetKnownFolderPath.restype = ctypes.c_long
        if shell32.SHGetKnownFolderPath(ctypes.byref(guid), 0, None, ctypes.byref(yol)) == 0:
            try:
                if yol.value:
                    return Path(yol.value)
            finally:
                ctypes.windll.ole32.CoTaskMemFree(yol)
    except (AttributeError, OSError):
        pass
    return Path(os.environ.get('USERPROFILE') or Path.home()) / 'Documents'


def backup_papka():
    return documents_papka() / 'backup'


# ---- Holat fayli ----

def holat_oqi(root):
    try:
        data = json.loads((Path(root) / HOLAT_FAYLI).read_text(encoding='utf-8'))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def holat_yoz(root, data):
    yol = Path(root) / HOLAT_FAYLI
    tmp = yol.with_suffix('.tmp')
    tmp.write_text(json.dumps(data, ensure_ascii=True), encoding='ascii')
    os.replace(tmp, yol)


def oxirgi_sana(holat):
    try:
        return date.fromisoformat(holat.get('sana', ''))
    except (TypeError, ValueError):
        return None


# ---- Yuklash ----

def yukla(config, papka, sana):
    """Saytdan nusxani yuklab, tekshirib, `papka/xozmag_<sana>.sqlite3` ga saqlaydi."""
    papka = Path(papka)
    try:
        papka.mkdir(parents=True, exist_ok=True)
    except OSError as e:
        raise ZaxiraXato(f'«{papka}» papkasini ochib bo‘lmadi.') from e
    yakuniy = papka / fayl_nomi(sana)
    tmp = papka / (yakuniy.name + '.tmp')
    request = urllib.request.Request(config['url'].rstrip('/') + YOL, b'{}',
        {'Content-Type': 'application/json', 'Authorization': 'Bearer ' + config['token']})
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        try:
            response = opener.open(request, timeout=TIMEOUT)
        except urllib.error.HTTPError as e:
            try:
                matn = json.loads(e.read(4096)).get('xato', '')
            except Exception:
                matn = ''
            if e.code == 401:
                raise ZaxiraXato('Kalit bekor qilingan. Paketni qayta yuklang.') from e
            raise ZaxiraXato(matn or f'Sayt xato qaytardi ({e.code}).') from e
        except OSError as e:
            raise ZaxiraXato('Saytga ulanib bo‘lmadi.') from e
        with response:
            sha = (response.headers.get('X-Zaxira-Sha256') or '').strip().lower()
            if not re.fullmatch(r'[0-9a-f]{64}', sha):
                raise ZaxiraXato('Sayt zaxira o‘rniga boshqa javob qaytardi.')
            siqilgan = (response.headers.get('X-Zaxira-Siqish') or '').lower() == 'gzip'
            manba = gzip.GzipFile(fileobj=response) if siqilgan else response
            h = hashlib.sha256()
            hajm = 0
            try:
                with open(tmp, 'wb') as out:
                    while True:
                        bolak = manba.read(1 << 20)
                        if not bolak:
                            break
                        hajm += len(bolak)
                        if hajm > ENG_KATTA:
                            raise ZaxiraXato('Zaxira fayli haddan tashqari katta.')
                        h.update(bolak)
                        out.write(bolak)
            except (OSError, EOFError, gzip.BadGzipFile) as e:
                if isinstance(e, OSError) and getattr(e, 'winerror', None) in (39, 112):
                    raise ZaxiraXato('Diskda joy qolmadi.') from e
                raise ZaxiraXato('Zaxira yuklanayotganda aloqa uzildi.') from e
        if h.hexdigest() != sha:
            raise ZaxiraXato('Yuklangan nusxa buzilgan (sha256 mos emas).')
        tekshir(tmp)
        try:
            os.replace(tmp, yakuniy)
        except OSError as e:
            raise ZaxiraXato(f'«{yakuniy.name}» faylini saqlab bo‘lmadi (ochiq bo‘lishi mumkin).') from e
        return yakuniy
    finally:
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass


def tekshir(yol):
    """SQLite sarlavhasi va (sqlite3 bo'lsa) PRAGMA integrity_check."""
    with open(yol, 'rb') as f:
        if f.read(16) != SQLITE_BOSHI:
            raise ZaxiraXato('Yuklangan fayl SQLite bazasi emas.')
    try:
        import sqlite3
    except ImportError:
        logging.warning('sqlite3 yo‘q: integrity_check o‘tkazilmadi')
        return
    try:
        con = sqlite3.connect(str(yol))
        try:
            natija = con.execute('PRAGMA integrity_check').fetchone()
        finally:
            con.close()
    except sqlite3.Error as e:
        raise ZaxiraXato('Yuklangan bazani ochib bo‘lmadi.') from e
    if not natija or natija[0] != 'ok':
        raise ZaxiraXato('Yuklangan baza butun emas (integrity_check).')


def eskilarini_ochir(papka, saqlash=SAQLASH):
    papka = Path(papka)
    try:
        nomlar = [f.name for f in papka.iterdir() if f.is_file()]
    except OSError:
        return []
    ochirildi = []
    for nom in ochiriladiganlar(nomlar, saqlash):
        try:
            (papka / nom).unlink()
            ochirildi.append(nom)
        except OSError:
            logging.warning('Eski zaxira o‘chirilmadi: %s', nom)
    return ochirildi


# ---- Bir urinish va fon oqimi ----

def _holat_korinishi(holat):
    return {'oxirgi': holat.get('vaqt') or None, 'fayl': holat.get('fayl', ''), 'xato': ''}


@contextmanager
def kompyuter_qulfi(kutish_ms=15 * 60 * 1000, nom='Local\\XozmagZaxira'):
    """Shu kompyuterdagi boshqa Xozmag yordamchisi zaxira yuklayotgan bo'lsa, tugashini kutadi."""
    try:
        k = ctypes.windll.kernel32
    except AttributeError:  # Windows emas (testlar)
        yield
        return
    k.CreateMutexW.restype = ctypes.c_void_p
    k.WaitForSingleObject.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
    k.ReleaseMutex.argtypes = [ctypes.c_void_p]
    k.CloseHandle.argtypes = [ctypes.c_void_p]
    h = k.CreateMutexW(None, False, nom)
    natija = k.WaitForSingleObject(h, kutish_ms) if h else None
    try:
        yield
    finally:
        if natija in (0, 0x80):  # WAIT_OBJECT_0, WAIT_ABANDONED
            k.ReleaseMutex(h)
        if h:
            k.CloseHandle(h)


def urinish(root, config, state, hozir, papka=None):
    """Bitta zaxira urinishi. Muvaffaqiyatda yangi holat (dict); xatoda state ga yozib None."""
    try:
        papka = Path(papka) if papka else backup_papka()
        # Bir kompyuterda kassa va server yordamchisi birga bo'lsa, bugungi nusxani faqat bittasi yuklaydi.
        with kompyuter_qulfi():
            tayyor = papka / fayl_nomi(hozir.date())
            if tayyor.is_file() and tayyor.stat().st_size > 0:
                yol = tayyor
                logging.info('Bugungi zaxira shu kompyuterda allaqachon bor: %s', yol)
            else:
                yol = yukla(config, papka, hozir.date())
    except Exception as e:
        matn = str(e) if isinstance(e, ZaxiraXato) else 'Kutilmagan xato (kassa.log ga qarang).'
        logging.warning('Baza zaxirasi olinmadi: %s', matn, exc_info=not isinstance(e, ZaxiraXato))
        eski = state.get('zaxira') or {}
        state['zaxira'] = {'oxirgi': eski.get('oxirgi'), 'fayl': eski.get('fayl', ''), 'xato': matn}
        return None
    holat = {'sana': hozir.date().isoformat(), 'vaqt': hozir.strftime('%Y-%m-%d %H:%M'), 'fayl': str(yol)}
    try:
        holat_yoz(root, holat)
    except OSError:
        logging.exception('Zaxira holati saqlanmadi')
    ochirildi = eskilarini_ochir(yol.parent)
    logging.info('Baza zaxiralandi: %s (eski o‘chirildi: %d)', yol, len(ochirildi))
    state['zaxira'] = _holat_korinishi(holat)
    return holat


def ishla(root, config, stop, state, papka=None, soat=datetime.now):
    holat = holat_oqi(root)
    state['zaxira'] = _holat_korinishi(holat)
    keyingi = None       # xatodan keyingi urinish vaqti (devor soati)
    xabar_sana = None    # bugun xato xabari ko'rsatildimi
    while not stop.is_set():
        try:
            hozir = soat()
            # Soat orqaga surilsa ham keyingi urinish QAYTA dan uzoqqa ketmaydi
            if kerakmi(hozir, oxirgi_sana(holat)) and (keyingi is None or hozir >= keyingi
                                                        or keyingi - hozir > timedelta(seconds=QAYTA)):
                yangi = urinish(root, config, state, hozir, papka)
                if yangi:
                    holat = yangi  # holat fayli yozilmasa ham bugun qayta yuklanmaydi
                    keyingi = None
                    state['zaxira_xabar'] = f'Baza zaxiralandi: {state["zaxira"]["fayl"]}'
                else:
                    keyingi = hozir + timedelta(seconds=QAYTA)
                    if xabar_sana != hozir.date():
                        xabar_sana = hozir.date()
                        state['zaxira_xabar'] = (f'Baza zaxirasi olinmadi: {state["zaxira"]["xato"]} '
                                                 f'{QAYTA // 60} daqiqadan keyin qayta uriniladi.')
        except Exception:
            logging.exception('Zaxira oqimida xato')
        stop.wait(TEKSHIRUV)


def boshla(root, config, stop, state):
    """Fon oqimini ishga tushirib, darhol qaytadi."""
    thread = threading.Thread(target=ishla, args=(Path(root), config, stop, state),
                              name='zaxira', daemon=True)
    thread.start()
    return None
