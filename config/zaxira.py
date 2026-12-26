"""Bazaning to'liq zaxira nusxasi — kassa yordamchilari uchun.

Har kuni soat 20:00 da kassa ham, server kompyuteri ham (kassa yordamchisi)
shu manzildan bazaning to'liq nusxasini olib, o'z «Documents\\backup»
papkasiga saqlaydi. `zaxira_excel` — o'sha paytdagi ombor, qarzdorlar va oxirgi
200 ta chek .xlsx faylida: uni boshqa BizaroPOS'ga (lokaldan saytga) qo'lda yuklasa bo'ladi.

* Nusxa SQLite'ning «online backup» API'si bilan olinadi — ishlab turgan
  bazaning baytlari to'g'ridan-to'g'ri ko'chirilmaydi, shuning uchun nusxa
  doim izchil (yarim yozilgan sotuv tushib qolmaydi).
* Bir nusxa bir necha daqiqa (UMR) hamma qurilmaga ulashiladi: 20:00 da ikki
  kompyuter so'rasa ikki marta nusxa olinmaydi. Papkada ko'pi bilan bitta
  nusxa turadi, u atomar yoziladi (avval vaqtinchalik fayl, keyin nomi
  almashtiriladi).
* Nusxa gzip bilan siqib beriladi (SQLite fayli 4–6 baravar kichrayadi) va
  oqim bilan (FileResponse) uzatiladi — bepul hostda xotira tejaladi.
* Sarlavhalar: X-Zaxira-Sha256 — siqilmagan baza faylining sha256 i,
  X-Zaxira-Hajm — siqilmagan hajmi (bayt), X-Zaxira-Vaqt — nusxa olingan
  vaqt (ISO, Toshkent vaqti), X-Zaxira-Siqish: gzip.
"""
import gzip
import hashlib
import hmac
import json
import logging
import os
from pathlib import Path
import re
import sqlite3
import time
from collections import namedtuple
from contextlib import contextmanager
from datetime import datetime, timezone as dt_timezone

from django.conf import settings
from django.contrib.auth.decorators import login_not_required
from django.db import connection
from django.http import FileResponse, HttpResponse, JsonResponse
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from . import brend
from .kassa_agent import digest, faol_terminallar

log = logging.getLogger(__name__)

UMR = 600            # bitta nusxa shuncha soniya hamma qurilmaga ulashiladi
ORALIQ = 300         # bitta qurilma shundan tez-tez yuklay olmaydi
QULF_ESKIRADI = 300  # qulf fayli shundan eski bo'lsa — jarayon o'lgan, olib tashlanadi
QULF_KUTISH = 120    # boshqa so'rov nusxa tayyorlayotgan bo'lsa shuncha kutiladi
BOLAK = 1 << 20
CHEKLAR = 200        # Excel nusxasidagi oxirgi cheklar soni

NOM = re.compile(r'^nusxa_(\d{9,})_([0-9a-f]{64})_(\d+)\.sqlite3\.gz$')
Nusxa = namedtuple('Nusxa', 'yol vaqt sha hajm')


def papka():
    p = Path(settings.MALUMOT_DIR) / 'zaxira_nusxa'
    p.mkdir(parents=True, exist_ok=True)
    return p


def terminal_ol(request):
    """`almashish` dagi kabi: Bearer kalit, faol kassir."""
    auth = request.headers.get('Authorization', '')
    if not auth.startswith('Bearer ') or len(auth) != 71:
        return None
    try:
        value = digest(auth[7:])
    except UnicodeError:
        return None
    terminal = faol_terminallar().filter(kalit_hash=value).first()
    if not terminal or not hmac.compare_digest(terminal.kalit_hash, value):
        return None
    return terminal


@contextmanager
def qulf(p):
    """Jarayonlar orasidagi qulf (O_EXCL fayl) — ikki so'rov birdan nusxa olmasin."""
    yol = p / '.qulf'
    muddat = time.monotonic() + QULF_KUTISH
    while True:
        try:
            os.close(os.open(yol, os.O_CREAT | os.O_EXCL | os.O_WRONLY))
            break
        except FileExistsError:
            try:
                if time.time() - yol.stat().st_mtime > QULF_ESKIRADI:
                    yol.unlink(missing_ok=True)
                    continue
            except OSError:
                continue
            if time.monotonic() > muddat:
                raise TimeoutError('zaxira qulfi bo‘shamadi')
            time.sleep(0.5)
    try:
        yield
    finally:
        try:
            yol.unlink(missing_ok=True)
        except OSError:
            pass


def nusxalar(p):
    """Papkadagi tayyor nusxalar, eng yangisi birinchi."""
    natija = []
    for f in p.iterdir():
        m = NOM.match(f.name)
        if m:
            natija.append(Nusxa(f, int(m.group(1)), m.group(2), int(m.group(3))))
    return sorted(natija, key=lambda n: n.vaqt, reverse=True)


def tozala(p, qoldir):
    """Eski nusxalar va qolib ketgan vaqtinchalik fayllarni o'chiradi."""
    for f in p.iterdir():
        try:
            if NOM.match(f.name) and f != qoldir:
                f.unlink()
            elif f.name.endswith('.tmp') and time.time() - f.stat().st_mtime > 3600:
                f.unlink()
        except OSError:
            pass  # Windows'da ochiq (hali yuklanayotgan) fayl — keyingi safar o'chadi


def yangi_nusxa(p):
    """Online backup → vaqtinchalik .sqlite3 → gzip → atomar nom almashtirish."""
    db_tmp = p / f'.{os.getpid()}.sqlite3.tmp'
    gz_tmp = p / f'.{os.getpid()}.gz.tmp'
    try:
        db_tmp.unlink(missing_ok=True)
        # Alohida ulanish: so'rovning o'z tranzaksiyasiga bog'liq bo'lmasin.
        # Sinovlarda baza xotirada («file:memorydb…?mode=memory&cache=shared»).
        nom = str(connection.settings_dict['NAME'])
        src = sqlite3.connect(nom, uri=nom.startswith('file:'), timeout=30, isolation_level=None)
        try:
            # Avval o'qish qulfi olinadi (band bo'lsa 30 s kutib xato beradi):
            # backup() ning o'zi band bazada cheksiz kutib qolishi mumkin.
            src.execute('BEGIN')
            src.execute('SELECT count(*) FROM sqlite_master').fetchone()
            dst = sqlite3.connect(db_tmp)
            try:
                # pages=-1: bitta qadamda — nusxa bir lahzadagi izchil holat
                src.backup(dst)
            finally:
                dst.close()
            src.execute('COMMIT')
        finally:
            src.close()
        h = hashlib.sha256()
        hajm = 0
        with open(db_tmp, 'rb') as src, gzip.open(gz_tmp, 'wb', compresslevel=6) as out:
            for bolak in iter(lambda: src.read(BOLAK), b''):
                h.update(bolak)
                hajm += len(bolak)
                out.write(bolak)
        vaqt = int(time.time())
        yol = p / f'nusxa_{vaqt}_{h.hexdigest()}_{hajm}.sqlite3.gz'
        os.replace(gz_tmp, yol)
    finally:
        for f in (db_tmp, gz_tmp):
            try:
                f.unlink(missing_ok=True)
            except OSError:
                pass
    tozala(p, yol)
    return Nusxa(yol, vaqt, h.hexdigest(), hajm)


def _berilgan_oqi(yol):
    try:
        data = json.loads(yol.read_text(encoding='utf-8'))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _berilgan_yoz(yol, data):
    tmp = yol.with_suffix('.tmp')
    tmp.write_text(json.dumps(data), encoding='utf-8')
    os.replace(tmp, yol)


def _xato(matn, status, kutish=None):
    resp = JsonResponse({'xato': matn}, status=status)
    if kutish:
        resp['Retry-After'] = str(int(kutish))
    return resp


@csrf_exempt
@login_not_required
@require_POST
def zaxira(request):
    terminal = terminal_ol(request)
    if not terminal:
        return _xato('Kalit noto‘g‘ri yoki bekor qilingan. Paketni qayta yuklang.', 401)
    resp = _zaxira(terminal, _joriymi(request))
    # 20:00 dagi zaxira bilan birga: bepul PA saytini 1 oyga uzaytirish (kuniga bir marta).
    # Javob qurilmaga to'liq yuborilgandan keyin (close) shu ishchida bajariladi — zaxirani sekinlatmaydi,
    # PA web-ilovalarida fon oqimiga tayanilmaydi.
    from config.pa_uzaytir import kunlik_uzaytir
    resp._resource_closers.append(lambda: kunlik_uzaytir(fon=False))
    return resp


def excel_nusxa():
    """Ombor (yashirilganlari ham) + qarzdorlar + oxirgi CHEKLAR ta chek — .xlsx baytlari."""
    from ombor.excel import excel_yoz, tovarlar
    from ombor.excel_qarzdor import eksport_royxati
    return excel_yoz(tovarlar(yashirilgan=True).iterator(chunk_size=2000), eksport_royxati(), cheklar=CHEKLAR)


def turi():
    """Zaxira fayllarining nomi shundan boshlanadi (config/brend.py)"""
    return brend.ZAXIRA_HOST if settings.HOST else brend.ZAXIRA_LOKAL


@csrf_exempt
@login_not_required
@require_POST
def zaxira_excel(request):
    if not terminal_ol(request):
        return _xato('Kalit noto‘g‘ri yoki bekor qilingan. Paketni qayta yuklang.', 401)
    try:
        with qulf(papka()):  # bir vaqtda bitta fayl yasaladi
            baytlar = excel_nusxa()
    except TimeoutError:
        return _xato('Zaxira hozir tayyorlanmoqda. Birozdan keyin qayta urining.', 503, 60)
    resp = HttpResponse(baytlar, content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
    resp['Content-Disposition'] = f'attachment; filename="{turi()}_{timezone.localdate():%Y-%m-%d}.xlsx"'
    resp['X-Zaxira-Sha256'] = hashlib.sha256(baytlar).hexdigest()
    resp['Cache-Control'] = 'no-store'
    return resp


def _joriymi(request):
    """{"joriy": true} — o'chirishdan oldingi nusxa: ulashilgan (10 daqiqagacha eski) nusxa yaramaydi."""
    try:
        return json.loads(request.body or b'{}').get('joriy') is True
    except (ValueError, AttributeError):
        return False


def _zaxira(terminal, joriy=False):
    p = papka()
    try:
        with qulf(p):
            hozir = time.time()
            berilgan_yol = p / 'berilgan.json'
            berilgan = {k: v for k, v in _berilgan_oqi(berilgan_yol).items()
                        if isinstance(v, dict) and 0 <= hozir - v.get('vaqt', 0) < 86400}
            oldingi = berilgan.get(str(terminal.pk), {})
            mavjud = nusxalar(p)
            eng_yangi = mavjud[0] if mavjud else None
            ulashiladi = not joriy and bool(eng_yangi) and -60 <= hozir - eng_yangi.vaqt < UMR
            yaqinda = 0 <= hozir - oldingi.get('vaqt', 0) < ORALIQ
            # Yaqinda yuklagan qurilma yana so'rasa — faqat boshqa qurilma uchun
            # tayyorlangan, o'zi hali olmagan ulashilgan nusxani olishi mumkin.
            if yaqinda and not joriy and not (ulashiladi and eng_yangi.yol.name != oldingi.get('nusxa')):
                kutish = ORALIQ - (hozir - oldingi['vaqt']) + 1
                return _xato(f'Zaxira yaqinda olingan. {int(kutish // 60) + 1} daqiqadan keyin qayta urining.',
                             429, kutish)
            nusxa = eng_yangi if ulashiladi else yangi_nusxa(p)
            berilgan[str(terminal.pk)] = {'vaqt': hozir, 'nusxa': nusxa.yol.name}
            _berilgan_yoz(berilgan_yol, berilgan)
            fayl = open(nusxa.yol, 'rb')  # qulf ichida ochiladi: boshqa so'rov o'chirib ulgurmaydi
    except TimeoutError:
        return _xato('Zaxira hozir tayyorlanmoqda. Birozdan keyin qayta urining.', 503, 60)
    except (sqlite3.Error, OSError):
        log.exception('Zaxira nusxasini tayyorlab bo‘lmadi')
        return _xato('Zaxira nusxasini tayyorlab bo‘lmadi.', 503, 600)
    vaqt = timezone.localtime(datetime.fromtimestamp(nusxa.vaqt, tz=dt_timezone.utc))
    resp = FileResponse(fayl, as_attachment=True, content_type='application/gzip',
                        filename=f'{turi()}_{vaqt:%Y-%m-%d}.sqlite3.gz')
    resp['X-Zaxira-Sha256'] = nusxa.sha
    resp['X-Zaxira-Hajm'] = str(nusxa.hajm)
    resp['X-Zaxira-Vaqt'] = vaqt.isoformat(timespec='seconds')
    resp['X-Zaxira-Siqish'] = 'gzip'
    resp['Cache-Control'] = 'no-store'
    return resp
