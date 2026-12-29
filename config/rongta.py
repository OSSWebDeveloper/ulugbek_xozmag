"""Rongta RLS1100C: katalogni yuborish va qayta o'qib tekshirish.

SDK: Rongta RLS_setup_V2.0.19.37 ichidagi rtslabelscale.dll (x86).
Kalibrlash, firmware yangilash va barcha PLU'larni o'chirish chaqirilmaydi.
"""
import json
import os
import subprocess
import threading
import time
import unicodedata
import uuid
from collections import Counter
from datetime import timedelta
from decimal import Decimal
from pathlib import Path

from django.conf import settings
from django.db import transaction
from django.db.models.functions import Length
from django.contrib.auth.decorators import login_required
from django.http import JsonResponse
from django.utils import timezone
from django.views.decorators.http import require_GET, require_POST
from django.views.decorators.cache import never_cache

from ombor.kod import PREFIKS
from ombor.models import Mahsulot, KOD_MAX, KOD_UZUNLIK


def folders():
    data = Path(settings.MALUMOT_DIR) / 'qurilmalar_data'
    data.mkdir(exist_ok=True)
    driver = Path(settings.MALUMOT_DIR) / 'qurilma_drivers' / 'rongta'
    return data, driver


def tarozi_ip():
    """Qurilmalar sahifasida saqlangan IP; bo'lmasa XOZMAG_RONGTA_IP yoki standart."""
    data, _ = folders()
    try:
        ip = json.loads((data / 'rongta_ip.json').read_text(encoding='ascii'))['ip']
        return toza_ip(ip)
    except (OSError, ValueError, KeyError, TypeError):
        return settings.RONGTA_IP


def toza_ip(matn):
    """IPv4 ni tekshiradi va boshidagi nollarsiz qaytaradi: 192.168.001.050 -> 192.168.1.50.

    Tarozi ekrani IP ni 001.050 ko'rinishida ko'rsatadi; Windows esa 050 ni sakkizlik
    son deb o'qiydi, shuning uchun nollar olib tashlanadi.
    """
    qism = str(matn).strip().split('.')
    if len(qism) != 4 or not all(q.isdigit() and len(q) <= 3 and int(q) <= 255 for q in qism):
        raise ValueError('IP manzil noto‘g‘ri. To‘rtta son nuqta bilan: 192.168.1.50.')
    son = [int(q) for q in qism]
    if son[0] in (0, 127) or son[0] >= 224 or son[:2] == [169, 254] or son[3] in (0, 255):
        raise ValueError('Bu manzil tarozi bo‘la olmaydi. Tarozi ekranidagi IP manzilni yozing.')
    return '.'.join(map(str, son))


def save(path, data):
    temp = path.with_suffix('.tmp')
    temp.write_text(json.dumps(data, ensure_ascii=True, indent=2), encoding='ascii')
    for attempt in range(7):
        try:
            temp.replace(path)
            return
        except PermissionError:
            time.sleep(.05 * (attempt + 1))
    # Windows drayveri/antivirus vaqtincha rename'ni band qilsa progressni yozish.
    path.write_text(temp.read_text(encoding='ascii'), encoding='ascii')
    temp.unlink(missing_ok=True)


def short_name(name):
    # Mahalliy tarozidagi shriftni almashtirmaymiz: lotincha nomlar ASCII.
    text = unicodedata.normalize('NFKD', name.replace('‘', "'").replace('’', "'")).encode('ascii', 'replace').decode()
    return text if len(text) <= 32 else text[:24] + '~' + text[-7:]


def prepare():
    rows, skipped = [], []
    for m in Mahsulot.objects.filter(faol=True, birlik='kg').order_by(Length('kod'), 'kod'):
        reason = None
        if m.valyuta != 'som':
            reason = 'Narx so‘mda emas'
        elif m.narx <= 0:
            reason = 'Sotish narxi yo‘q'
        elif m.narx > Decimal('999999.99'):
            reason = 'Narx tarozi chegarasidan katta (999 999,99)'
        elif not m.kod.isdigit() or not 1 <= int(m.kod) <= KOD_MAX:
            reason = 'Kod noto‘g‘ri'
        elif '?' in short_name(m.nom):
            reason = 'Nomi tarozi lotin shriftiga mos emas'
        if reason:
            skipped.append({'kod': m.kod, 'nom': m.nom, 'sabab': reason})
            continue
        if not m.tarozi_kodi:
            with transaction.atomic():
                locked = Mahsulot.objects.select_for_update().get(pk=m.pk)
                if not locked.tarozi_kodi:
                    last = Mahsulot.objects.exclude(tarozi_kodi__isnull=True).order_by('-tarozi_kodi').values_list('tarozi_kodi', flat=True).first()
                    next_id = int(last or 0) + 1
                    if next_id > 999999:
                        raise RuntimeError('Tarozi shtrix identifikatorlari tugadi.')
                    locked.tarozi_kodi = f'{next_id:06d}'
                    locked.save(update_fields=['tarozi_kodi'])
                m.tarozi_kodi = locked.tarozi_kodi
        rows.append({
            'PluName': short_name(m.nom), 'LFCode': int(m.kod), 'Code': str(int(m.tarozi_kodi)),
            'UnitPrice': int((m.narx * 100).quantize(Decimal('1'))),
            'AftertaxUP': float(m.narx),
            'WeightUnit': 4,
            'BarCode': 27, 'Deptment': 2, 'HotKey': 0, 'LabelId': 0,
            'ShlefTime': 365, 'ShelfDays': 365, 'PackageType': 0,
            'isDelete': 0,
        })
    return rows, skipped


def mahalliy():
    """Drayver shu server kompyuterida bormi (sayt do'kondagi Windows'da ishlaganda).

    Yo'q bo'lsa (masalan sayt PythonAnywhere'da) tarozi bilan do'kondagi kassa
    yordamchisi ishlaydi: tekshiruv va yuborish unga vazifa bo'lib ketadi.
    """
    _, driver = folders()
    return os.name == 'nt' and (driver / 'rtslabelscale.dll').is_file()


def bridge(mode='probe', **paths):
    _, driver = folders()
    if os.name != 'nt' or not (driver / 'rtslabelscale.dll').is_file():
        raise RuntimeError(
            'Rongta drayveri topilmadi. RLS_setup_V2.0.19.37 o‘rnatilgan papkadan '
            f'rtslabelscale.dll va yonidagi .dll fayllarni shu papkaga ko‘chiring: {driver}')
    executable = Path(os.environ.get('SystemRoot', r'C:\Windows')) / 'SysWOW64/WindowsPowerShell/v1.0/powershell.exe'
    command = [str(executable), '-NoProfile', '-NonInteractive', '-ExecutionPolicy', 'Bypass',
               '-File', str(Path(__file__).with_name('rongta_bridge.ps1')),
               '-DriverDir', str(driver), '-Address', tarozi_ip(), '-Mode', mode]
    for key, value in paths.items():
        command.extend(['-' + key, str(value)])
    result = subprocess.run(command, capture_output=True, encoding='utf-8', errors='replace',
                            creationflags=subprocess.CREATE_NO_WINDOW, timeout=900 if mode == 'sync' else 15)
    if result.returncode:
        raise RuntimeError(result.stderr.strip()[-1000:] or 'Tarozi javob bermadi.')
    return json.loads(result.stdout.lstrip('\ufeff'))


def run_sync(token, rows, skipped):
    data, _ = folders()
    progress = data / (token + '.json')
    input_file = data / (token + '_input.json')
    after = data / (token + '_after.json')
    backup = data / (token + '_backup.json')
    try:
        save(input_file, rows)
        save(data / (token + '_otkazilgan.json'), skipped)
        result = bridge('sync', InputJson=input_file, OutputJson=after,
                        BackupFile=backup, ProgressJson=progress)
        actual = {int(r['LFCode']): r for r in json.loads(after.read_text(encoding='utf-8')) if not r.get('isDelete')}
        keys = ('Code', 'UnitPrice', 'WeightUnit', 'BarCode', 'Deptment', 'PluName')
        mismatch = [r['LFCode'] for r in rows if r['LFCode'] not in actual or
                    any(actual[r['LFCode']].get(k) != r[k] for k in keys)]
        if mismatch:
            raise RuntimeError(f'{len(mismatch)} mahsulot tarozidagi ma’lumotga mos kelmadi. Birinchi kodlar: {mismatch[:10]}')
        if set(actual) != {r['LFCode'] for r in rows}:
            raise RuntimeError('Tarozida yuborilgan kg katalogidan tashqari faol mahsulot qoldi.')
        status = {'holat': 'tayyor', 'yuborildi': len(rows), 'jami': len(rows),
                  'tekshirildi': len(rows), 'otkazildi': len(skipped), 'vaqt': timezone.now().isoformat(),
                  'backup': backup.name, 'protocol': result['protocol']}
        save(progress, status)
        save(data / 'rongta_last_sync.json', status)
    except Exception as exc:
        save(progress, {'holat': 'xato', 'xato': str(exc),
                        'izoh': 'Qisman yuborilgan bo‘lishi mumkin. Zaxira va hisobot saqlanadi.'})
    finally:
        (data / 'rongta_sync.lock').unlink(missing_ok=True)


def start_sync(background=True):
    data, _ = folders()
    rows, skipped = prepare()
    if not rows:
        raise RuntimeError('Taroziga yuboriladigan narxli mahsulot yo‘q.')
    if not mahalliy():
        return agent_vazifasi(rows, skipped)
    try:
        fd = os.open(data / 'rongta_sync.lock', os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError:
        raise RuntimeError('Yuklash davom etmoqda. Tugashini kuting.')
    token = str(uuid.uuid4())
    os.write(fd, token.encode('ascii'))
    os.close(fd)
    save(data / (token + '.json'), {'holat': 'boshlanmoqda', 'jami': len(rows), 'yuborildi': 0})
    if background:
        threading.Thread(target=run_sync, args=(token, rows, skipped), daemon=True).start()
    else:
        run_sync(token, rows, skipped)
    return token


# ---------- Do'kondagi kassa yordamchisi orqali (sayt hostda bo'lganda) ----------
#
# Yordamchi har ~2 soniyada /qurilmalar/kassa-agent/almashish/ ga keladi. U «tarozi»
# bo'limida drayveri bor-yo'qligini, tekshiruv natijasini, yuborish jarayonini va
# yakuniy natijani beradi; sayt javobida IP, «hozir tekshir» so'rovi va vazifa
# (taroziga ketadigan qatorlar) qaytadi. Hamma holat qurilmalar_data/ fayllarida.

AGENT_JONLI = 60        # s: yordamchi shuncha vaqt ichida bog'langan bo'lsa tirik
VAZIFA_KUTISH = 180     # s: hech bir yordamchi vazifani olmasa — xato
VAZIFA_JIM = 600        # s: vazifani olgan yordamchidan xabar kelmasa — xato
YOQOLDI = 30            # s: olgan yordamchi vazifani «band» demasa — yo'qotilgan
TEKSHIR_KUTISH = 8      # s: «Aloqani tekshirish» yangi natijani shuncha kutadi


def _oqi(path):
    try:
        return json.loads(path.read_text(encoding='ascii'))
    except (OSError, ValueError):
        return None


def agentlar():
    """Tirik yordamchilarning tarozi hisobotlari: eng yaxshisi birinchi."""
    from .kassa_agent import faol_terminallar
    data, _ = folders()
    hisobotlar = {}
    for path in data.glob('rongta_agent_*.json'):
        h = _oqi(path)
        if isinstance(h, dict) and isinstance(h.get('terminal'), int):
            hisobotlar[h['terminal']] = h
    chegara = timezone.now() - timedelta(seconds=AGENT_JONLI)
    tirik = set(faol_terminallar().filter(pk__in=hisobotlar, oxirgi_aloqa__gte=chegara).values_list('pk', flat=True))
    natija = [h for pk, h in hisobotlar.items() if pk in tirik]
    natija.sort(key=lambda h: (h.get('ok') is True, h.get('drayver') is True, h.get('t', 0)), reverse=True)
    return natija


def _yakunla(data, vazifa, holat):
    token = vazifa['id']
    save(data / (token + '.json'), holat)
    if holat.get('holat') == 'tayyor':
        save(data / 'rongta_last_sync.json', holat)
    lock = data / 'rongta_sync.lock'
    try:
        if lock.read_text(encoding='ascii') == token:
            lock.unlink()
    except OSError:
        pass
    (data / 'rongta_vazifa.json').unlink(missing_ok=True)
    (data / (token + '.claim')).unlink(missing_ok=True)


def eskirgan_vazifa():
    """Olinmay qolgan yoki javobsiz qolgan yordamchi vazifasini xato bilan yopadi."""
    data, _ = folders()
    vazifa = _oqi(data / 'rongta_vazifa.json')
    if not isinstance(vazifa, dict) or 'id' not in vazifa:
        return
    hozir = time.time()
    if vazifa.get('terminal') is None and hozir - vazifa.get('t', 0) > VAZIFA_KUTISH:
        _yakunla(data, vazifa, {'holat': 'xato', 'xato': 'Tarozi ulangan kassa kompyuteri vazifani olmadi.',
                                'izoh': 'Do‘kon kompyuterida BizaroPOS kassa yordamchisi ochiqligini tekshiring.'})
    elif vazifa.get('terminal') is not None and hozir - vazifa.get('oxirgi', 0) > VAZIFA_JIM:
        _yakunla(data, vazifa, {'holat': 'xato', 'xato': 'Kassa kompyuteridan javob kelmay qoldi.',
                                'izoh': 'Qisman yuborilgan bo‘lishi mumkin. Aloqani tekshirib, qayta yuboring.'})


def agent_vazifasi(rows, skipped):
    """Yuborishni do'kondagi yordamchiga navbatga qo'yadi; progress id sini qaytaradi."""
    data, _ = folders()
    eskirgan_vazifa()
    tayyor = [h for h in agentlar() if h.get('drayver') is True]
    if not tayyor:
        raise RuntimeError(agent_xatosi())
    try:
        fd = os.open(data / 'rongta_sync.lock', os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError:
        raise RuntimeError('Yuklash davom etmoqda. Tugashini kuting.')
    token = str(uuid.uuid4())
    os.write(fd, token.encode('ascii'))
    os.close(fd)
    save(data / (token + '_input.json'), rows)
    save(data / (token + '_otkazilgan.json'), skipped)
    save(data / (token + '.json'), {'holat': 'kutilmoqda', 'jami': len(rows), 'yuborildi': 0})
    save(data / 'rongta_vazifa.json', {'id': token, 't': time.time(), 'terminal': None})
    return token


def agent_xatosi():
    """Yordamchi orqali ishlab bo'lmasa — nima qilish kerakligini aytadigan matn."""
    a = agentlar()
    if not a:
        return ('Sayt internetda turibdi, tarozi esa do‘kon tarmog‘ida — u bilan do‘kondagi kompyuterdagi '
                'BizaroPOS kassa yordamchisi ishlaydi. Tarozi tarmog‘idagi kompyuterda yordamchi ochiq va yangilangan '
                'bo‘lsin (trayda «Dasturni yangilash»).')
    h = a[0]
    if h.get('drayver') is not True:
        return (f'{h.get("nom") or "Kassa kompyuteri"}: Rongta drayveri topilmadi. Shu kompyuterga '
                'RLS_setup_V2.0.19.37 ni o‘rnating yoki rtslabelscale.dll va yonidagi .dll fayllarni '
                f'{h.get("papka") or "yordamchi papkasidagi rongta"} papkasiga ko‘chiring.')
    return f'{h.get("nom") or "Kassa kompyuteri"} orqali: {h.get("xato") or "Tarozi javob bermadi."}'


def agent_tekshir(kutish=TEKSHIR_KUTISH):
    """Yordamchilardan darhol tekshiruv so'raydi va yangi natijani qisqa kutadi."""
    data, _ = folders()
    soraldi = time.time()
    save(data / 'rongta_tekshir.json', {'t': soraldi})
    ip = tarozi_ip()
    tugash = time.monotonic() + kutish
    while True:
        a = agentlar()
        yangi = [h for h in a if h.get('t', 0) >= soraldi and h.get('address') == ip]
        if yangi or not a or time.monotonic() >= tugash:
            break
        time.sleep(.5)
    a = [h for h in a if h.get('address') == ip] or a
    if not a or a[0].get('ok') is not True or a[0].get('address') != ip:
        if a and a[0].get('drayver') is True and a[0].get('address') != ip:
            raise RuntimeError(f'{a[0].get("nom")}: yangi manzil {ip} hali tekshirilmoqda. Birozdan keyin qayta bosing.')
        raise RuntimeError(agent_xatosi())
    h = a[0]
    return {'ok': True, 'protocol': h.get('protocol', ''), 'address': ip, 'orqali': h.get('nom', '')}


def agent_tinch(kelgan):
    """Tarozida ish yo'q (yangi holat, natija, vazifa) bo'lsa tayyor javob, bo'lsa None."""
    if kelgan.get('holat') or kelgan.get('natija') or kelgan.get('band'):
        return None
    data, _ = folders()
    if (data / 'rongta_vazifa.json').exists():
        return None
    return {'ip': tarozi_ip(), 'tekshir': (_oqi(data / 'rongta_tekshir.json') or {}).get('t', 0)}


def agent_almashish(terminal, kelgan):
    """Yordamchining tarozi bo'limini qabul qiladi va javobini qaytaradi."""
    data, _ = folders()
    javob = {'ip': tarozi_ip(), 'tekshir': (_oqi(data / 'rongta_tekshir.json') or {}).get('t', 0)}
    holat = kelgan.get('holat')
    if isinstance(holat, dict):
        save(data / f'rongta_agent_{terminal.pk}.json', {
            'terminal': terminal.pk, 'nom': terminal.nom[:100], 't': time.time(),
            'drayver': holat.get('drayver') is True, 'ok': holat.get('ok') is True,
            'xato': str(holat.get('xato', ''))[:500], 'protocol': str(holat.get('protocol', ''))[:50],
            'address': str(holat.get('address', ''))[:40], 'papka': str(holat.get('papka', ''))[:300]})
    eskirgan_vazifa()
    natija = kelgan.get('natija') if isinstance(kelgan.get('natija'), dict) else None
    vazifa = _oqi(data / 'rongta_vazifa.json')
    if isinstance(vazifa, dict) and 'id' in vazifa:
        token = vazifa['id']
        input_file = data / (token + '_input.json')
        if vazifa.get('terminal') == terminal.pk:
            if natija and natija.get('id') == token:
                if natija.get('ok') is True:
                    jami = len(json.loads(input_file.read_text(encoding='ascii')))
                    otkazilgan = _oqi(data / (token + '_otkazilgan.json')) or []
                    _yakunla(data, vazifa, {
                        'holat': 'tayyor', 'yuborildi': jami, 'jami': jami,
                        'tekshirildi': int(natija.get('tekshirildi') or 0), 'otkazildi': len(otkazilgan),
                        'vaqt': timezone.now().isoformat(), 'backup': str(natija.get('backup', ''))[:300],
                        'protocol': str(natija.get('protocol', ''))[:50], 'orqali': terminal.nom[:100]})
                else:
                    _yakunla(data, vazifa, {
                        'holat': 'xato', 'xato': f'{terminal.nom}: ' + str(natija.get('xato') or 'Yuborilmadi.')[:900],
                        'izoh': 'Qisman yuborilgan bo‘lishi mumkin. Tarozidagi eski ro‘yxat zaxirasi kassa '
                                'kompyuterida saqlanadi. Sababni tuzatib, qayta yuboring.'})
            elif kelgan.get('band') == token:
                vazifa['oxirgi'] = time.time()
                save(data / 'rongta_vazifa.json', vazifa)
                p = kelgan.get('progress')
                if isinstance(p, dict) and p.get('holat') in ('yuborilmoqda', 'tekshirilmoqda'):
                    save(data / (token + '.json'), {
                        'holat': p['holat'], 'yuborildi': int(p.get('yuborildi') or 0),
                        'jami': int(p.get('jami') or 0), 'orqali': terminal.nom[:100]})
            elif time.time() - vazifa.get('olingan', 0) > YOQOLDI:
                _yakunla(data, vazifa, {'holat': 'xato', 'xato': f'{terminal.nom}: yuborish to‘xtab qoldi '
                                        '(yordamchi qayta ishga tushgan bo‘lishi mumkin).',
                                        'izoh': 'Qisman yuborilgan bo‘lishi mumkin. Qayta yuboring.'})
        elif (vazifa.get('terminal') is None and kelgan.get('drayver') is True and not kelgan.get('band')
              and not natija):
            try:
                os.close(os.open(data / (token + '.claim'), os.O_CREAT | os.O_EXCL | os.O_WRONLY))
            except FileExistsError:
                pass
            else:
                rows = json.loads(input_file.read_text(encoding='ascii'))
                vazifa.update(terminal=terminal.pk, olingan=time.time(), oxirgi=time.time())
                save(data / 'rongta_vazifa.json', vazifa)
                save(data / (token + '.json'), {'holat': 'yuborilmoqda', 'yuborildi': 0, 'jami': len(rows),
                                                'orqali': terminal.nom[:100]})
                javob['vazifa'] = {'id': token, 'ip': tarozi_ip(), 'rows': rows}
    if natija and isinstance(natija.get('id'), str):
        javob['qabul'] = natija['id']  # yordamchi natijani o'chirsin (qayta yubormasin)
    return javob


def counts(rows, skipped):
    return {'tayyor': len(rows), 'otkazildi': len(skipped),
            'sabablar': dict(Counter(r['sabab'] for r in skipped))}


@login_required
@require_GET
@never_cache
def status(request):
    data, _ = folders()
    rows, skipped = prepare()
    if not mahalliy():
        eskirgan_vazifa()
    try:
        lock = data / 'rongta_sync.lock'
        if lock.exists():
            return JsonResponse({'ok': True, 'band': True, 'id': lock.read_text(encoding='ascii'),
                                 'address': tarozi_ip(), 'tayyor': len(rows),
                                 'otkazildi': len(skipped)})
        result = bridge() if mahalliy() else agent_tekshir()
        result.update({'model': 'RLS1100C', **counts(rows, skipped)})
        last = data / 'rongta_last_sync.json'
        if last.exists():
            result['oxirgi'] = json.loads(last.read_text(encoding='ascii'))
        return JsonResponse(result)
    except (RuntimeError, OSError, subprocess.SubprocessError, ValueError) as exc:
        # Tarozi yoki drayver bo'lmasa ham nechta tovar ketishi ko'rinib tursin.
        return JsonResponse({'ok': False, 'xato': str(exc), 'address': tarozi_ip(),
                             **counts(rows, skipped)}, status=503)


@login_required
@require_GET
@never_cache
def royxat(request):
    """Taroziga ketadigan va o'tkaziladigan tovarlar — tarozisiz ham ko'rinadi."""
    rows, skipped = prepare()
    tayyor = [{
        'kod': f"{r['LFCode']:0{KOD_UZUNLIK}d}", 'nom': r['PluName'],
        'narx': r['UnitPrice'] / 100,
        'shtrix': PREFIKS + f"{int(r['Code']):06d}",
    } for r in rows]
    return JsonResponse({'tayyor': tayyor, 'otkazildi': skipped})


@login_required
@require_POST
def sync(request):
    try:
        token = start_sync()
        return JsonResponse({'id': token}, status=202)
    except RuntimeError as exc:
        return JsonResponse({'xato': str(exc)}, status=409)


@login_required
@require_GET
@never_cache
def progress(request, token):
    data, _ = folders()
    if not mahalliy():
        eskirgan_vazifa()
    path = data / (str(token) + '.json')
    if not path.exists():
        return JsonResponse({'xato': 'Yuklash topilmadi'}, status=404)
    return JsonResponse(json.loads(path.read_text(encoding='ascii')))


@login_required
@require_POST
def ip_saqla(request):
    """Tarozi IP manzilini saytdan o'zgartirish: server qayta ishga tushirilmaydi."""
    data, _ = folders()
    if (data / 'rongta_sync.lock').exists():
        return JsonResponse({'xato': 'Yuklash davom etmoqda. Tugagach IP ni o‘zgartiring.'}, status=409)
    try:
        ip = toza_ip(request.POST.get('ip', ''))
    except ValueError as exc:
        return JsonResponse({'xato': str(exc)}, status=400)
    save(data / 'rongta_ip.json', {'ip': ip})
    return JsonResponse({'ip': ip})
