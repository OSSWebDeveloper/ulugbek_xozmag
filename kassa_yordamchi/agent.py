"""BizaroPOS USB print companion: outbound polling only, one terminal account."""
import ctypes
import json
import logging
import os
from pathlib import Path
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
import webbrowser

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
# Eski yangilovchi faqat ma'lum fayllarni qabul qilardi: unga yangi modullar
# (printer_kuzatuv, zaxira) tray_deps/ ichida yuboriladi. Yuqoridagi ROOT ustun.
sys.path.append(str(ROOT / 'tray_deps'))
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


def printer_scan():
    """Bitta PowerShell chaqiruvi: (onlayn printerlar holati bilan, {nom: holat} — barchasi)."""
    import printer_kuzatuv
    return printer_kuzatuv.tahlil(json.loads(powershell(printer_kuzatuv.SKRIPT)))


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


def exchange(config, data):
    request = urllib.request.Request(config['url'] + '/qurilmalar/kassa-agent/almashish/',
        json.dumps(data, ensure_ascii=True).encode('ascii'),
        {'Content-Type': 'application/json', 'Authorization': 'Bearer ' + config['token']})
    # Do not let Windows proxy settings redirect local shop traffic.
    with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(request, timeout=20) as response:
        return json.load(response)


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


def run_loop(config, stop, state):
    devices = []
    printer = ''
    printers = []
    next_scan = 0
    pending = ROOT / 'joriy_vazifa.json'
    try:
        # Rongta tarozisi: sayt hostda bo'lsa katalog shu kompyuter orqali yuboriladi
        import tarozi as tarozi_moduli
        tarozi = tarozi_moduli.Tarozi(ROOT)
    except Exception:
        logging.exception('Tarozi bo‘limi ishga tushmadi')
        tarozi = None
    while not stop.is_set():
        try:
            if time.monotonic() >= next_scan or state.pop('refresh', False):
                next_scan = time.monotonic() + 30
                try:
                    from local_devices import aniqlash
                    devices = aniqlash()
                except Exception:
                    logging.exception('USB ro‘yxati yangilanmadi')
                printers, holatlar = printer_scan()
                printer = printer_name(config, printers)
                state['printers'] = printers
                try:
                    monitor(config, state, printer, holatlar)
                except Exception:
                    logging.exception('Printer holati tekshirilmadi')
            ack = None
            if pending.exists():
                stored = json.loads(pending.read_text(encoding='ascii'))
                # A crash after the spooler accepted a job is ambiguous. Never print
                # the same job automatically a second time.
                ack = {'id': stored['id'], 'claim': stored['claim'], 'ok': stored.get('ok', False),
                       'xato': stored.get('xato', 'Oldingi chop holati noma’lum; chekni tekshirib qo‘lda qayta chiqaring.')}
            state['printer'] = printer
            payload = {'nom': socket.gethostname(), 'printer': printer,
                'qurilmalar': devices, 'printerlar': printers, 'etiketka': True, 'tayyor': bool(printers) and not pending.exists(), 'ack': ack}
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
            state['soraldi'] = False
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
                atomic_json(pending, {'id': job['id'], 'claim': job['claim']})
                data = job['data']
                is_label = data.get('kind') == 'etiketka'
                if is_label:
                    if data.get('printer') not in {p['nom'] for p in printers}:
                        atomic_json(pending, {'id':job['id'],'claim':job['claim'],'ok':False,'xato':'Tanlangan mahalliy printer topilmadi.'})
                        continue
                else:
                    data['printer'] = printer  # Never use a server printer name.
                path = ROOT / 'chek.json'
                atomic_json(path, data)
                process = subprocess.run([PS, '-NoProfile', '-NonInteractive', '-ExecutionPolicy', 'Bypass',
                    '-File', str(ROOT / ('etiketka_print.ps1' if is_label else 'chek_print.ps1')), '-DataFile', str(path)], capture_output=True,
                    timeout=40, creationflags=NO_WINDOW)
                atomic_json(pending, {'id': job['id'], 'claim': job['claim'], 'ok': process.returncode == 0,
                    'xato': '' if process.returncode == 0 else 'USB printerga yuborilmadi.'})
        except Exception:
            logging.exception('Kassa qurilmalari bilan aloqa xatosi')
        stop.wait(2)


if __name__ == '__main__':
    try:
        main()
    except Exception:
        logging.exception('Kassa yordamchisi ishga tushmadi')
        ctypes.windll.user32.MessageBoxW(None, 'Kassa yordamchisi ochilmadi. kassa.log faylini tekshiring.', 'BizaroPOS Kassa', 16)
