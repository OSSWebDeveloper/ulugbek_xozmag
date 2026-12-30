"""BizaroPOS USB print companion: outbound polling only, one terminal account."""
import ctypes
import http.client
import json
import logging
import os
from pathlib import Path
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import webbrowser

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
# Eski yangilovchi faqat ma'lum fayllarni qabul qilardi: unga yangi modullar
# (printer_kuzatuv, zaxira) tray_deps/ ichida yuboriladi. Yuqoridagi ROOT ustun.
sys.path.append(str(ROOT / 'tray_deps'))
TAROZI = True       # config/brend.py: TAROZI bilan bir xil (yordamchi saytsiz ishlaydi, shuning uchun takror)
NO_WINDOW = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
PS = str(Path(os.environ.get('SystemRoot', r'C:\Windows')) / 'System32/WindowsPowerShell/v1.0/powershell.exe')


def powershell(code):
    import base64
    result = subprocess.run([PS, '-NoProfile', '-NonInteractive', '-EncodedCommand',
        base64.b64encode(code.encode('utf-16-le')).decode('ascii')], capture_output=True,
        encoding='utf-8', errors='replace', timeout=20, creationflags=NO_WINDOW)
    if result.returncode:
        raise RuntimeError('Windows printer ro‘yxatini olib bo‘lmadi.')
    return result.stdout.strip().lstrip('\ufeff')


def printer_scan(skan=None):
    """Bitta PowerShell chaqiruvi: (onlayn printerlar holati bilan, {nom: holat} — barchasi).

    `skan` — ochiq PowerShell jarayoni (ps_xizmat.PsXizmat): har 30 soniyada yangi
    powershell.exe ochilmaydi (sekin kompyuterda bu ~5 soniya protsessor vaqti).
    """
    import printer_kuzatuv
    matn = skan.kod(printer_kuzatuv.SKRIPT, timeout=60) if skan else powershell(printer_kuzatuv.SKRIPT)
    return printer_kuzatuv.tahlil(json.loads(matn.strip().lstrip('\ufeff')))


def usb_scan(skan=None):
    import local_devices
    if skan is None or not hasattr(local_devices, '_SCRIPT'):
        return local_devices.aniqlash()
    rows = json.loads(skan.kod(local_devices._SCRIPT, timeout=60).strip().lstrip('\ufeff') or '[]')
    if isinstance(rows, dict):
        rows = [rows]
    return local_devices.sarala(rows)


def printer_list():
    return printer_scan()[0]


def printer_name(config, rows=None):
    rows = printer_list() if rows is None else rows
    available = [p['nom'] for p in rows]
    preferred = config.get('printer', '')
    if preferred:
        return preferred if preferred in available else ''
    # «Avtomatik» faqat nomidan chek printeri ekani ko'rinib turgan qurilmani
    # oladi. Windows'ning standart yoki yagona printeriga o'tilmaydi: aks holda
    # etiketka yoki ofis printeri ulansa, navbatdagi chek o'shanga chiqib ketadi.
    import re
    for p in rows:
        nom = p['nom'].lower().strip()
        if nom == 'xprinter' or re.search(r'xp-?80|80\s*mm|pos-?80|receipt', nom):
            return p['nom']
    return ''


_ulanish = {}


def exchange(config, data):
    """Saytga bitta so'rov. Ulanish ochiq qoladi: har safar qayta ulanish uzoqdagi hostda ~0,8 soniya oladi
    va chek shuncha kech chiqardi. http.client Windows proksisiga qaramaydi — do'kon tarmog'i uchun kerak."""
    u = urllib.parse.urlsplit(config['url'])
    tana = json.dumps(data, ensure_ascii=True).encode('ascii')
    sarlavha = {'Content-Type': 'application/json', 'Authorization': 'Bearer ' + config['token']}
    manzil = u.path.rstrip('/') + '/qurilmalar/kassa-agent/almashish/'
    kalit = (u.scheme, u.netloc)
    while True:
        c = _ulanish.pop(kalit, None)
        eski = c is not None
        if not eski:
            tur = http.client.HTTPSConnection if u.scheme == 'https' else http.client.HTTPConnection
            c = tur(u.netloc, timeout=20)
        try:
            c.request('POST', manzil, tana, sarlavha)
            r = c.getresponse()
            matn = r.read()
        except (http.client.RemoteDisconnected, ConnectionError):
            c.close()
            if eski:
                continue        # server bo'sh turgan ulanishni yopgan: yangisi bilan bir marta
            raise
        except http.client.HTTPException as exc:
            c.close()
            raise OSError(str(exc) or type(exc).__name__) from exc
        except BaseException:
            c.close()
            raise
        if r.will_close:
            c.close()
        else:
            _ulanish[kalit] = c
        if r.status >= 300:
            raise urllib.error.HTTPError(config['url'] + manzil, r.status, r.reason, r.headers, None)
        return json.loads(matn)


def monitor(config, state, printer, holatlar):
    """Printer holatini trayga yozadi; o'zgarish bo'lsa bitta bildirishnoma tayyorlaydi."""
    import printer_kuzatuv
    chek = printer_kuzatuv.chek_holati(config.get('printer', ''), printer, holatlar)
    state['chek_holat'] = chek
    yangi = {nom: h['kod'] for nom, h in holatlar.items()}
    if chek['nom'] and chek['nom'] not in yangi:
        yangi[chek['nom']] = chek['kod']
    eski = state.get('kodlar')
    state['kodlar'] = yangi
    xabar = printer_kuzatuv.xabarlar(eski or {}, yangi, chek['nom'])
    if xabar:
        logging.info('Printer holati: %s', xabar.replace('\n', ' '))
        state['printer_xabar'] = xabar


def atomic_json(path, data):
    temp = path.with_suffix('.tmp')
    temp.write_text(json.dumps(data, ensure_ascii=True), encoding='ascii')
    temp.replace(path)


def vazifa_oqi(pending):
    """Oxirgi chop vazifasi yoki None. Tok o'chib fayl buzilgan bo'lsa o'chiriladi: aks holda
    yordamchi har siklda xato berib, saytga umuman ulanmay qoladi."""
    try:
        v = json.loads(pending.read_text(encoding='ascii'))
        return {'id': v['id'], 'claim': v['claim'], **v}
    except FileNotFoundError:
        return None
    except (ValueError, KeyError, TypeError):
        logging.exception('joriy_vazifa.json buzuq, o\'chirildi')
        pending.unlink(missing_ok=True)
        return None


def main():
    # Rejimlar: argumentsiz — yorliq (saytni ochadi); --avto — Windows'ga kirishda
    # yoki qayta ishga tushirishda; --fon — har 5 daqiqalik nazorat (watchdog).
    mode = sys.argv[1] if len(sys.argv) > 1 else ''
    flag = ROOT / 'yopilgan'
    if mode == '--fon' and flag.exists():
        return  # Kassir yordamchini o'zi yopgan: nazorat uni qayta ochmaydi.
    if mode != '--fon':
        flag.unlink(missing_ok=True)
    logging.basicConfig(filename=ROOT / 'kassa.log', level=logging.INFO,
                        format='%(asctime)s %(message)s', encoding='utf-8')
    config = json.loads((ROOT / 'kassa.json').read_text(encoding='utf-8-sig'))
    kernel = ctypes.windll.kernel32
    kernel.CreateMutexW.restype = ctypes.c_void_p
    # Kassa va server yordamchisi bir kompyuterda birga ishlay oladi — har rolning o'z mutexi.
    mutex = kernel.CreateMutexW(None, False, 'Local\\BizaroPOSUsbAgent' + ('-server' if config.get('rol') == 'server' else ''))
    if kernel.GetLastError() == 183:
        if not mode:
            webbrowser.open(config['url'])
        return
    if not mode:
        webbrowser.open(config['url'])
    import threading
    from tray import run_tray
    stop=threading.Event()
    state={'printers':[]}
    thread=threading.Thread(target=run_loop,args=(config,stop,state),daemon=True)
    thread.start()
    try:
        import zaxira
        zaxira.boshla(ROOT, config, stop, state)
    except Exception:
        logging.exception('Zaxira ishga tushmadi')
    try:
        import jurnal
        jurnal.boshla(config, stop)
    except Exception:
        logging.exception('Ombor jurnali ishga tushmadi')
    restart=False
    try:
        restart=run_tray(ROOT,config,stop,state)
    finally:
        stop.set()
        thread.join(timeout=65)
        kernel.CloseHandle.argtypes=[ctypes.c_void_p]
        kernel.CloseHandle(mutex)
    if isinstance(restart,str):
        subprocess.Popen([sys.executable,str(ROOT/'updater.py'),restart,str(os.getpid())],cwd=ROOT,creationflags=NO_WINDOW)
    elif restart:
        subprocess.Popen([sys.executable,str(ROOT/'agent.py'),'--avto'],cwd=ROOT,creationflags=NO_WINDOW)
    elif flag.parent.exists():
        # «Yordamchini yopish»: 5 daqiqalik nazorat uni qayta ochmasin (yorliq yoki
        # Windows'ga qayta kirish bayroqni o'chiradi).
        flag.write_text('1', encoding='ascii')


def scan_loop(config, stop, state, shared, skan):
    """Printer va USB skaneri alohida oqimda: sekin WMI/PnP so'rovi chek navbatini to'xtatmaydi."""
    next_scan, uzilgan = 0, None
    while not stop.is_set():
        if time.monotonic() >= next_scan or state.pop('refresh', False):
            next_scan = time.monotonic() + 30
            try:
                shared['devices'] = usb_scan(skan)
            except Exception:
                logging.exception('USB ro‘yxati yangilanmadi')
            try:
                printers, holatlar = printer_scan(skan)
                printer = printer_name(config, printers)
                shared.update(printers=printers, holatlar=holatlar, printer=printer)
                state['printers'] = printers
                state['printer'] = printer
                try:
                    monitor(config, state, printer, holatlar)
                except Exception:
                    logging.exception('Printer holati tekshirilmadi')
                # Chek printeri uzilgan: kassir uni hozir ulayotgan bo'lishi mumkin, birinchi 5 daqiqa tez-tez qaraladi
                chek = state.get('chek_holat') or {}
                if chek.get('nom') and chek.get('kod') in ('oflayn', 'topilmadi'):
                    uzilgan = uzilgan or time.monotonic()
                    if time.monotonic() - uzilgan < 300:
                        next_scan = time.monotonic() + 8
                else:
                    uzilgan = None
            except Exception:
                logging.exception('Printerlar ro‘yxati yangilanmadi')
        stop.wait(1)


def isit(chop):
    """Chop jarayonini oldindan ochib, chek skriptini bir marta chizdirib qo'yadi:
    birinchi haqiqiy chek ham kutmasin (sovuq ishga tushish ~10 soniya)."""
    try:
        data = ROOT / 'isitish.json'
        atomic_json(data, {'blocks': [{'kind': 'title', 'text': 'BIZAROPOS'}, {'kind': 'item', 'text': 'tayyor', 'right': '0'}],
                           'printer': '', 'barcode': '', 'width': 0, 'bars': []})
        chop.skript(ROOT / 'chek_print.ps1', data, preview=ROOT / 'isitish.png')
    except Exception:
        logging.exception('Chop jarayoni oldindan ochilmadi')


def chop_et(chop, script, path):
    """Chek/etiketkani ochiq jarayonda chizadi; u ishlamasa eski usulda (yangi powershell.exe)."""
    if chop is not None:
        try:
            chop.skript(script, path, timeout=40)
            return None
        except (RuntimeError, ValueError) as exc:
            logging.warning('Chop xatosi: %s', exc)
            return 'USB printerga yuborilmadi: ' + str(exc)[:150]
        except TimeoutError:
            # Chiqqan-chiqmagani noma'lum: qayta chiqarilmaydi (ikki chek bo'lmasin)
            logging.exception('Chop javobi kelmadi')
            return 'Printer javob bermadi; qog‘ozni tekshirib, kerak bo‘lsa qayta chiqaring.'
        except OSError:
            logging.exception('Ochiq chop jarayoni ishlamadi, eski usulda chiqariladi')
    process = subprocess.run([PS, '-NoProfile', '-NonInteractive', '-ExecutionPolicy', 'Bypass',
        '-File', str(script), '-DataFile', str(path)], capture_output=True, timeout=40, creationflags=NO_WINDOW)
    return None if process.returncode == 0 else 'USB printerga yuborilmadi.'


TEZ, SEKIN = 0.4, 1          # soniya: savdo qizg'in paytda chek navbati tezroq so'raladi
QIZGIN = 600                  # oxirgi chekdan keyin shuncha soniya «qizg'in» hisoblanadi
KALIT_KUTISH = 15             # kalit bekor qilingan: bekorga har soniyada so'ralmaydi
XATO_YOZISH = 600             # bir xil xato jurnalga shuncha soniyada bir marta yoziladi


def aloqa_xatosi(exc, state, hozir):
    """Xatoni jurnalga yozadi va keyingi so'rovgacha kutishni qaytaradi. Internet yo'q kechada
    har soniyada bir xil yozuv kassa.log ni soatiga megabaytlab o'stirardi."""
    kalit = f'{type(exc).__name__}: {exc}'
    oldingi, vaqt = state.get('oxirgi_xato', ('', 0))
    if kalit != oldingi or hozir - vaqt >= XATO_YOZISH:
        state['oxirgi_xato'] = (kalit, hozir)
        logging.error('Kassa qurilmalari bilan aloqa xatosi', exc_info=exc)
    if isinstance(exc, urllib.error.HTTPError) and exc.code == 401:
        if not state.get('kalit_bekor'):
            state['kalit_bekor'] = True
            state['printer_xabar'] = ('Kassa kaliti bekor qilingan (saytda parol almashgan). Cheklar bu yordamchidan '
                                      'chiqmaydi: o‘rnatuvchini yangi login va parol bilan qayta ishga tushiring.')
        return KALIT_KUTISH
    return SEKIN


def run_loop(config, stop, state):
    pending = ROOT / 'joriy_vazifa.json'
    shared = {'devices': [], 'printers': [], 'holatlar': {}, 'printer': ''}
    try:
        from ps_xizmat import PsXizmat
        chop, skan = PsXizmat(), PsXizmat()
        threading.Thread(target=isit, args=(chop,), daemon=True).start()
    except Exception:
        logging.exception('Ochiq PowerShell jarayoni tayyorlanmadi')
        chop = skan = None
    threading.Thread(target=scan_loop, args=(config, stop, state, shared, skan), daemon=True).start()
    try:
        # Rongta tarozisi: sayt hostda bo'lsa katalog shu kompyuter orqali yuboriladi
        tarozi = None
        if TAROZI:
            import tarozi as tarozi_moduli
            tarozi = tarozi_moduli.Tarozi(ROOT)
    except Exception:
        logging.exception('Tarozi bo‘limi ishga tushmadi')
        tarozi = None
    try:
        oxirgi_chek = -QIZGIN
        while not stop.is_set():
            darhol = False
            kutish = TEZ if time.monotonic() - oxirgi_chek < QIZGIN else SEKIN
            try:
                printers, printer, holatlar = shared['printers'], shared['printer'], shared['holatlar']
                ack = None
                stored = vazifa_oqi(pending)
                if stored:
                    # A crash after the spooler accepted a job is ambiguous. Never print
                    # the same job automatically a second time.
                    ack = {'id': stored['id'], 'claim': stored['claim'], 'ok': stored.get('ok', False),
                           'xato': stored.get('xato', 'Oldingi chop holati noma’lum; chekni tekshirib qo‘lda qayta chiqaring.')}
                payload = {'nom': socket.gethostname(), 'printer': printer,
                    'qurilmalar': shared['devices'], 'printerlar': printers, 'etiketka': True,
                    'tayyor': bool(printers) and not pending.exists(), 'ack': ack}
                tarozi_qism = None
                if tarozi:
                    try:
                        tarozi_qism = payload['tarozi'] = tarozi.yuborish()
                    except Exception:
                        logging.exception('Tarozi holati olinmadi')
                try:
                    result = exchange(config, payload)
                except urllib.error.HTTPError:
                    state['uzildi'] = None  # Server javob berdi: manzil to'g'ri, xato boshqa.
                    raise
                except OSError:
                    # Server javob bermayapti: trayda «aloqa yo'q» ko'rinadi.
                    if not state.get('uzildi'):
                        state['uzildi'] = time.monotonic()
                    raise
                state['uzildi'] = None
                state['soraldi'] = state['kalit_bekor'] = False
                state.pop('oxirgi_xato', None)
                if tarozi:
                    try:
                        if tarozi_qism:
                            tarozi.yetkazildi(tarozi_qism)
                        tarozi.javob(result.get('tarozi'))
                    except Exception:
                        logging.exception('Tarozi vazifasi')
                if ack:
                    pending.unlink(missing_ok=True)
                job = result.get('vazifa')
                if job:
                    darhol = True  # natija (ack) va navbatdagi chek kutmasdan
                    oxirgi_chek = time.monotonic()
                    atomic_json(pending, {'id': job['id'], 'claim': job['claim']})
                    data = job['data']
                    is_label = data.get('kind') == 'etiketka'
                    if is_label:
                        if data.get('printer') not in {p['nom'] for p in printers}:
                            atomic_json(pending, {'id':job['id'],'claim':job['claim'],'ok':False,'xato':'Tanlangan mahalliy printer topilmadi.'})
                            continue
                    else:
                        data['printer'] = printer  # Never use a server printer name.
                    # WMI tekshiruvi skriptdan olib tashlangan (sekin): oxirgi skaner aytgan holat
                    if (holatlar.get(data['printer']) or {}).get('kod') == 'oflayn':
                        atomic_json(pending, {'id': job['id'], 'claim': job['claim'], 'ok': False,
                                              'xato': 'Printer ulanmagan.'})
                        continue
                    path = ROOT / 'chek.json'
                    atomic_json(path, data)
                    xato = chop_et(chop, ROOT / ('etiketka_print.ps1' if is_label else 'chek_print.ps1'), path)
                    atomic_json(pending, {'id': job['id'], 'claim': job['claim'], 'ok': xato is None, 'xato': xato or ''})
            except Exception as exc:
                kutish = aloqa_xatosi(exc, state, time.monotonic())
            if not darhol:
                stop.wait(kutish)
    finally:
        for w in (chop, skan):
            if w:
                w.toxtat()

if __name__ == '__main__':
    try:
        main()
    except Exception:
        logging.exception('Kassa yordamchisi ishga tushmadi')
        ctypes.windll.user32.MessageBoxW(None, 'Kassa yordamchisi ochilmadi. kassa.log faylini tekshiring.', 'BizaroPOS Xozmag', 16)
