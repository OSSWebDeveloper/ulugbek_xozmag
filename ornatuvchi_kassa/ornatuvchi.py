"""Xozmag Kassa / Xozmag Server o'rnatuvchisi — bitta exe (qur.py yig'adi).

Kompyuterga Python kerak emas: ichida kassa yordamchisining o'zi (Python
runtime, tray kutubxonalari, kassa_yordamchi/*.py) bor. Administrator huquqi
kerak emas — hammasi joriy foydalanuvchiga o'rnatiladi:

  * login-parol bilan saytdan shu akkauntning yordamchi kaliti olinadi
    (POST /qurilmalar/kassa-agent/ulash/; parol hech qayerda saqlanmaydi);
  * yordamchi %LOCALAPPDATA%\\BizaroPOS-Kassa (kassa) yoki %LOCALAPPDATA%\\Xozmag-Server
    (server) ga yoziladi — bir kompyuterda ikkalasi ham alohida o'rnatilishi mumkin;
  * Desktopda «BizaroPOS Xozmag Kassa» / «… Server» yorlig'i — saytni ochadi va
    yordamchi ishlayotganini ta'minlaydi;
  * Windows'ga kirishda avtomatik ishga tushadi (HKCU\\...\\Run);
  * har 5 daqiqada nazorat (Task Scheduler) — yordamchi yopilib qolsa qayta ochadi.

Sinov uchun (oynasiz):
  Xozmag-Ornatuvchi.exe --rol kassa --jim --url http://127.0.0.1:8000 --target D:\\sinov
      --desktop D:\\sinov\\Desktop --sinov --log D:\\sinov\\log.txt   (parol: XOZMAG_PAROL)
  (--target — asosiy papka; ichida BizaroPOS-Kassa / Xozmag-Server ochiladi)
O'chirish:  Xozmag-Ornatuvchi.exe --ochirish [--rol kassa|server]   (--rol siz: ikkalasi)
"""
import argparse
import ctypes
import io
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile

SAYT = 'https://xozmag.pythonanywhere.com'
RUN_KALITI = r'Software\Microsoft\Windows\CurrentVersion\Run'
# Kassa va server bir kompyuterda birga tura oladi: har birining o'z papkasi, avtoyuklash nomi,
# nazorat vazifasi va yorliqlari bor. Kassa nomlari avvalgicha (eski o'rnatishlar ustiga yoziladi).
PAPKALAR = {'kassa': 'BizaroPOS-Kassa', 'server': 'Xozmag-Server'}
RUN_NOMLARI = {'kassa': 'XozmagKassa', 'server': 'XozmagServer'}
VAZIFALAR = {'kassa': 'XozmagKassaNazorat', 'server': 'XozmagServerNazorat'}
YORLIQLAR = {'kassa': ('BizaroPOS Xozmag Kassa.lnk', 'Xozmag Kassa (by network).lnk', 'Xozmag Kassa.lnk',
                       'BizaroPOS Kassa.lnk'),
             'server': ('BizaroPOS Xozmag Server.lnk', 'Xozmag Server (by network).lnk', 'Xozmag Server.lnk')}
NO_WINDOW = 0x08000000
PS = str(Path(os.environ.get('SystemRoot', r'C:\Windows')) / 'System32/WindowsPowerShell/v1.0/powershell.exe')


class Xato(Exception):
    """Foydalanuvchiga ko'rsatiladigan o'zbekcha xato."""


def manba():
    return Path(getattr(sys, '_MEIPASS', Path(__file__).resolve().parent))


VARIANTLAR = {
    'kassa': {'rol': 'kassa', 'nom': 'BizaroPOS Xozmag Kassa', 'login': 'kassa', 'tavsif': 'Kassa kompyuteri'},
    'server': {'rol': 'server', 'nom': 'BizaroPOS Xozmag Server', 'login': 'server', 'tavsif': 'Asosiy (server) kompyuter'},
}


def rol_malumoti(tanlov=''):
    """Variant: --rol berilsa o'sha; exe ichida rol.json bo'lsa o'sha (eski ikki exe);
    aks holda None — oynada Kassa / Server tanlanadi (bitta exe)."""
    if tanlov:
        return VARIANTLAR[tanlov]
    try:
        return json.loads((manba() / 'rol.json').read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return None


def versiya():
    try:
        with zipfile.ZipFile(manba() / 'paket.zip') as z:
            return z.read('versiya.txt').decode('utf-8').strip()
    except (OSError, KeyError, zipfile.BadZipFile):
        return ''


def toza_muhit():
    """PyInstaller (_MEI…) va Tcl/Tk o'zgaruvchilari yordamchiga o'tmasin."""
    env = {k: v for k, v in os.environ.items()
           if not k.upper().startswith(('_PYI', '_MEI', 'TCL_', 'TK_', 'PYTHON'))}
    return env


def powershell(code, **env):
    import base64
    muhit = toza_muhit()
    muhit.update(env)
    r = subprocess.run([PS, '-NoProfile', '-NonInteractive', '-ExecutionPolicy', 'Bypass', '-EncodedCommand',
                        base64.b64encode(("$ProgressPreference='SilentlyContinue';" + code).encode('utf-16-le')).decode('ascii')],
                       capture_output=True, encoding='utf-8', errors='replace', timeout=120,
                       creationflags=NO_WINDOW, env=muhit)
    if r.returncode:
        raise Xato('PowerShell xatosi: ' + (r.stderr or r.stdout).strip()[-300:])
    return r.stdout


# ------------------------------------------------------------------- papkalar
class _GUID(ctypes.Structure):
    _fields_ = [('a', ctypes.c_ulong), ('b', ctypes.c_ushort), ('c', ctypes.c_ushort), ('d', ctypes.c_ubyte * 8)]


def known_folder(guid):
    import uuid
    g = _GUID.from_buffer_copy(uuid.UUID(guid).bytes_le)
    ptr = ctypes.c_wchar_p()
    shell = ctypes.windll.shell32
    shell.SHGetKnownFolderPath.argtypes = [ctypes.POINTER(_GUID), ctypes.c_ulong, ctypes.c_void_p,
                                           ctypes.POINTER(ctypes.c_wchar_p)]
    if shell.SHGetKnownFolderPath(ctypes.byref(g), 0, None, ctypes.byref(ptr)) != 0:
        raise OSError('Papka topilmadi')
    try:
        return Path(ptr.value)
    finally:
        ctypes.windll.ole32.CoTaskMemFree(ptr)


def desktop_papka():
    """Haqiqiy Desktop (ruscha Windows «Рабочий стол», OneDrive'ga ko'chirilgan bo'lsa ham)."""
    try:
        return known_folder('{B4BFCC3A-DB2C-424C-B029-7FE99A87C641}')
    except OSError:
        return Path.home() / 'Desktop'


def asosiy_papka():
    return Path(os.environ.get('LOCALAPPDATA') or Path.home() / 'AppData/Local')


def rol_papkasi(asos, rol):
    return Path(asos) / PAPKALAR[rol]


def _sozlama(papka):
    try:
        data = json.loads((Path(papka) / 'kassa.json').read_text(encoding='utf-8-sig'))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


# ----------------------------------------------------------------- serverdan
def ulash(url, login, parol):
    """Sayt login-parolni tekshiradi va shu akkauntning yordamchi kalitini beradi."""
    manzil = url.rstrip('/') + '/qurilmalar/kassa-agent/ulash/'
    host = urllib.parse.urlsplit(url).netloc
    req = urllib.request.Request(manzil, json.dumps({'username': login, 'password': parol}).encode('utf-8'),
                                 {'Content-Type': 'application/json', 'User-Agent': 'Xozmag-ornatuvchi'})
    try:
        with urllib.request.urlopen(req, timeout=40) as r:
            data = json.load(r)
    except urllib.error.HTTPError as exc:
        try:
            xabar = json.load(exc)['xato']
        except Exception:
            xabar = {404: 'Saytda bu o‘rnatuvchi uchun manzil yo‘q — avval saytni yangilang.'}.get(
                exc.code, f'Sayt xato qaytardi ({exc.code}). Birozdan keyin qayta urinib ko‘ring.')
        raise Xato(xabar) from None
    except (urllib.error.URLError, OSError, ValueError):
        raise Xato(f'Saytga ulanib bo‘lmadi ({host}). Internet aloqasini tekshiring.') from None
    if not (isinstance(data, dict) and isinstance(data.get('url'), str) and isinstance(data.get('kassir'), str)
            and re.fullmatch(r'[0-9a-f]{64}', str(data.get('token', '')))):
        raise Xato('Sayt kutilmagan javob qaytardi.')
    return data


# ---------------------------------------------------------------- o'rnatish
def toxtat(target):
    """Shu papkadagi eski yordamchi (va yangilovchi) jarayonlarini to'xtatadi."""
    powershell(
        "$r=Join-Path $env:XZ_DIR 'runtime';"
        "$p=@(Get-CimInstance Win32_Process -Filter \"Name='pythonw.exe' OR Name='python.exe'\" | "
        "Where-Object { $_.ExecutablePath -and ((Split-Path $_.ExecutablePath -Parent) -eq $r) });"
        "$p | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue };"
        "if($p){ Wait-Process -Id ($p.ProcessId) -Timeout 15 -ErrorAction SilentlyContinue }",
        XZ_DIR=str(target))


def _xavfsiz(nom):
    p = Path(nom)
    return nom and not p.is_absolute() and '..' not in p.parts and ':' not in nom


def ornat_fayllar(paket, target, malumot, rol, log, printer=None):
    target.mkdir(parents=True, exist_ok=True)
    log('Eski yordamchi to‘xtatilmoqda…')
    toxtat(target)
    eski = {}
    try:
        eski = json.loads((target / 'kassa.json').read_text(encoding='utf-8-sig'))
    except (OSError, ValueError):
        pass
    log('Fayllar yozilmoqda…')
    with zipfile.ZipFile(paket) as z:
        for info in z.infolist():
            if info.is_dir() or not _xavfsiz(info.filename) or info.filename == 'kassa.json':
                continue
            if info.filename == 'python.zip':
                with zipfile.ZipFile(io.BytesIO(z.read(info))) as runtime:
                    runtime.extractall(target / 'runtime')
                continue
            joy = target / info.filename
            joy.parent.mkdir(parents=True, exist_ok=True)
            for urinish in range(5):
                try:
                    joy.write_bytes(z.read(info))
                    break
                except PermissionError:
                    if urinish == 4:
                        raise Xato(f'{joy.name} fayli band. Kompyuterni qayta yoqib, o‘rnatuvchini qayta ishga tushiring.')
                    time.sleep(1)
    # Avval tanlangan chek printeri (shu sayt bo'lsa) saqlanib qoladi.
    if printer is None:
        printer = eski.get('printer', '') if eski.get('url') == malumot['url'] else ''
    config = {'url': malumot['url'], 'token': malumot['token'], 'kassir': malumot['kassir'],
              'printer': printer if isinstance(printer, str) else '', 'rol': rol}
    temp = target / 'kassa.tmp'
    temp.write_text(json.dumps(config, ensure_ascii=True), encoding='ascii')
    temp.replace(target / 'kassa.json')
    (target / 'yopilgan').unlink(missing_ok=True)


def yorliq(desktop, nom, target, rol):
    desktop.mkdir(parents=True, exist_ok=True)
    for eski in YORLIQLAR[rol]:
        if eski != nom + '.lnk':
            (desktop / eski).unlink(missing_ok=True)
    powershell(
        "$s=New-Object -ComObject WScript.Shell; $l=$s.CreateShortcut($env:XZ_LNK);"
        "$l.TargetPath=$env:XZ_PY; $l.Arguments='\"'+$env:XZ_AGENT+'\"'; $l.WorkingDirectory=$env:XZ_DIR;"
        "$l.IconLocation=$env:XZ_ICO+',0'; $l.Description=''; $l.Save()",   # sichqoncha ustida izoh chiqmasin
        XZ_LNK=str(desktop / (nom + '.lnk')), XZ_PY=str(target / 'runtime/pythonw.exe'),
        XZ_AGENT=str(target / 'agent.py'), XZ_DIR=str(target), XZ_ICO=str(target / 'bizaropos.ico'))
    return desktop / (nom + '.lnk')


def buyruq_qatori(target, rejim):
    return f'"{target / "runtime/pythonw.exe"}" "{target / "agent.py"}" {rejim}'


def avtoyuklash(target, nom):
    import winreg
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, RUN_KALITI) as key:
        winreg.SetValueEx(key, nom, 0, winreg.REG_SZ, buyruq_qatori(target, '--avto'))


def _xml(s):
    return str(s).replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;').replace('"', '&quot;')


def vazifa_xml(target):
    boshlanish = time.strftime('%Y-%m-%dT%H:%M:00')
    return f'''<?xml version="1.0" encoding="UTF-16"?>
<Task version="1.2" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">
  <RegistrationInfo><Description>BizaroPOS Xozmag kassa yordamchisi ishlab turganini har 5 daqiqada tekshiradi.</Description></RegistrationInfo>
  <Triggers>
    <TimeTrigger>
      <Repetition><Interval>PT5M</Interval><StopAtDurationEnd>false</StopAtDurationEnd></Repetition>
      <StartBoundary>{boshlanish}</StartBoundary>
      <Enabled>true</Enabled>
    </TimeTrigger>
  </Triggers>
  <Principals><Principal id="Author"><LogonType>InteractiveToken</LogonType><RunLevel>LeastPrivilege</RunLevel></Principal></Principals>
  <Settings>
    <MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy>
    <DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries>
    <StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>
    <AllowHardTerminate>true</AllowHardTerminate>
    <StartWhenAvailable>false</StartWhenAvailable>
    <RunOnlyIfNetworkAvailable>false</RunOnlyIfNetworkAvailable>
    <IdleSettings><StopOnIdleEnd>false</StopOnIdleEnd><RestartOnIdle>false</RestartOnIdle></IdleSettings>
    <AllowStartOnDemand>true</AllowStartOnDemand>
    <Enabled>true</Enabled>
    <Hidden>true</Hidden>
    <RunOnlyIfIdle>false</RunOnlyIfIdle>
    <WakeToRun>false</WakeToRun>
    <ExecutionTimeLimit>PT0S</ExecutionTimeLimit>
    <Priority>6</Priority>
  </Settings>
  <Actions Context="Author">
    <Exec>
      <Command>{_xml(target / 'runtime/pythonw.exe')}</Command>
      <Arguments>"{_xml(target / 'agent.py')}" --fon</Arguments>
      <WorkingDirectory>{_xml(target)}</WorkingDirectory>
    </Exec>
  </Actions>
</Task>
'''


def nazorat(target, nom):
    """Har 5 daqiqalik nazorat: yordamchi ishlamayotgan bo'lsa ishga tushiradi
    (ishlayotgan bo'lsa mutex tufayli darrov chiqib ketadi)."""
    import tempfile
    fayl = Path(tempfile.gettempdir()) / f'xozmag-vazifa-{os.getpid()}.xml'
    fayl.write_text(vazifa_xml(target), encoding='utf-16')
    try:
        r = subprocess.run(['schtasks', '/Create', '/TN', nom, '/XML', str(fayl), '/F'], capture_output=True,
                           creationflags=NO_WINDOW, env=toza_muhit())
    finally:
        fayl.unlink(missing_ok=True)
    if r.returncode:
        raise Xato('Nazorat vazifasi yaratilmadi: ' + r.stderr.decode('cp866', 'replace').strip()[-200:])


def ishga_tushir(target, rejim=None):
    args = [str(target / 'runtime/pythonw.exe'), str(target / 'agent.py')] + ([rejim] if rejim else [])
    subprocess.Popen(args, cwd=str(target), env=toza_muhit(), close_fds=True,
                     creationflags=0x00000008 | 0x00000200)  # DETACHED_PROCESS | NEW_PROCESS_GROUP


def _ulanish(paket, target, desktop, malumot, rol, sinov, log, printer=None):
    """Fayllar, yorliq, avtoyuklash, nazorat va ishga tushirish — bitta rol uchun."""
    ornat_fayllar(paket, target, malumot, rol, log, printer)
    ogoh = []
    log('Desktopda yorliq yaratilmoqda…')
    lnk = yorliq(desktop, VARIANTLAR[rol]['nom'], target, rol)
    qoshimcha = 'sinov' if sinov else ''
    try:
        avtoyuklash(target, RUN_NOMLARI[rol] + qoshimcha)
    except OSError as exc:
        ogoh.append(f'Avtomatik ishga tushish yozilmadi: {exc}')
    try:
        nazorat(target, VAZIFALAR[rol] + qoshimcha)
    except (Xato, OSError) as exc:
        ogoh.append(str(exc))
    log('Yordamchi ishga tushirilmoqda…')
    ishga_tushir(target, '--avto' if sinov else None)
    return lnk, ogoh


def eski_serverni_kochir(asos, desktop, paket, sinov=False, log=lambda s: None):
    """v3.14 gacha server ham BizaroPOS-Kassa papkasiga o'rnatilardi. Shunday bo'lsa, u o'z kaliti va
    printeri bilan Xozmag-Server papkasiga ko'chiriladi — kassa papkasi kassa uchun bo'shaydi."""
    kassa_papka = rol_papkasi(asos, 'kassa')
    eski = _sozlama(kassa_papka)
    if eski.get('rol') != 'server':
        return False
    log('Eski server o‘rnatishi alohida papkaga ko‘chirilmoqda…')
    ochir(asos, desktop, 'kassa', sinov)
    (kassa_papka / 'kassa.json').unlink(missing_ok=True)
    server_papka = rol_papkasi(asos, 'server')
    if not (server_papka / 'kassa.json').exists() and all(
            isinstance(eski.get(k), str) for k in ('url', 'token', 'kassir')):
        _ulanish(paket, server_papka, desktop, eski, 'server', sinov, log,
                 eski.get('printer') if isinstance(eski.get('printer'), str) else '')
    return True


def ornat(url, login, parol, asos, desktop, rol, sinov=False, log=lambda s: None):
    """Bitta rolni to'liq o'rnatish (ikkinchi rolga tegmaydi); qaytaradi: (yorliq yo'li, ogohlantirishlar)."""
    log('Saytga ulanmoqda…')
    malumot = ulash(url, login, parol)
    paket = manba() / 'paket.zip'
    if not paket.exists():
        raise Xato('O‘rnatuvchi ichida paket topilmadi (paket.zip).')
    eski_serverni_kochir(asos, desktop, paket, sinov, log)
    return _ulanish(paket, rol_papkasi(asos, rol), desktop, malumot, rol, sinov, log)


def ochir(asos, desktop, rol=None, sinov=False):
    """Rolni (rol=None — ikkalasini) o'chiradi: yordamchini to'xtatadi, avtoyuklash, nazorat
    va yorliqlarni olib tashlaydi (fayllar qoladi)."""
    import winreg
    qoshimcha = 'sinov' if sinov else ''
    for r in ([rol] if rol else list(PAPKALAR)):
        target = rol_papkasi(asos, r)
        try:
            toxtat(target)
        except Xato:
            pass
        subprocess.run(['schtasks', '/Delete', '/TN', VAZIFALAR[r] + qoshimcha, '/F'], capture_output=True,
                       creationflags=NO_WINDOW)
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KALITI, 0, winreg.KEY_SET_VALUE) as key:
                winreg.DeleteValue(key, RUN_NOMLARI[r] + qoshimcha)
        except OSError:
            pass
        for nom in YORLIQLAR[r]:
            (desktop / nom).unlink(missing_ok=True)
        if target.exists():
            (target / 'yopilgan').write_text('1', encoding='ascii')


# ---------------------------------------------------------------------- oyna
def oyna(args, rol):
    import queue
    import tkinter as tk
    from tkinter import ttk
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        pass
    tanlash = rol is None          # bitta exe: Kassa yoki Server shu oynada tanlanadi
    rol = dict(rol or VARIANTLAR['kassa'])
    nom = rol['nom']
    root = tk.Tk()
    root.title('BizaroPOS Xozmag — o‘rnatuvchi' if tanlash else f'{nom} — o‘rnatuvchi')
    root.resizable(False, False)
    try:
        root.iconbitmap(str(manba() / 'bizaropos.ico'))
    except tk.TclError:
        pass
    f = ttk.Frame(root, padding=18)
    f.grid(sticky='nsew')
    f.columnconfigure(1, weight=1)
    sarlavha = ttk.Label(f, text='BizaroPOS Xozmag' if tanlash else nom, font=('Segoe UI', 14, 'bold'))
    sarlavha.grid(row=0, column=0, columnspan=2, sticky='w')
    v = versiya()
    ttk.Label(f, text=f'Sayt: {urllib.parse.urlsplit(args.url).netloc}' + (f'   ·   v{v}' if v else ''),
              foreground='#555').grid(row=1, column=0, columnspan=2, sticky='w', pady=(0, 12))
    login = tk.StringVar(value=args.login or rol['login'])
    tanlangan = tk.StringVar(value=rol['rol'])
    qator = 2
    if tanlash:
        ttk.Label(f, text='Bu kompyuter:').grid(row=qator, column=0, sticky='nw', pady=3)
        q = ttk.Frame(f)
        q.grid(row=qator, column=1, sticky='w', pady=3)

        def almashdi():
            eski = rol['login']
            rol.update(VARIANTLAR[tanlangan.get()])
            if not login.get().strip() or login.get().strip() == eski:
                login.set(rol['login'])
        for kalit in ('kassa', 'server'):
            ttk.Radiobutton(q, text=VARIANTLAR[kalit]['tavsif'], value=kalit, variable=tanlangan,
                            command=almashdi).pack(anchor='w')
        qator += 1
    ttk.Label(f, text='Login:').grid(row=qator, column=0, sticky='w', pady=3)
    e_login = ttk.Entry(f, textvariable=login, width=30)
    e_login.grid(row=qator, column=1, pady=3, sticky='ew')
    ttk.Label(f, text='Parol:').grid(row=qator + 1, column=0, sticky='w', pady=3)
    parol = tk.StringVar()
    e_parol = ttk.Entry(f, textvariable=parol, show='•', width=30)
    e_parol.grid(row=qator + 1, column=1, pady=3, sticky='ew')
    holat = ttk.Label(f, text='Saytdagi shu kompyuter akkaunti bilan kiring.', wraplength=330, justify='left')
    holat.grid(row=qator + 2, column=0, columnspan=2, sticky='w', pady=(10, 10))
    tugmalar = ttk.Frame(f)
    tugmalar.grid(row=qator + 3, column=0, columnspan=2, sticky='e')
    ochir_tugma = ttk.Button(tugmalar, text='O‘chirish')
    ochir_tugma.pack(side='left', padx=(0, 8))
    tugma = ttk.Button(tugmalar, text='O‘rnatish')
    tugma.pack(side='left')
    navbat = queue.Queue()

    def yoz(matn, rang=''):
        holat.configure(text=matn, foreground=rang)

    def tekshir():
        try:
            while True:
                tur, matn = navbat.get_nowait()
                if tur == 'log':
                    yoz(matn)
                elif tur == 'xato':
                    yoz(matn, '#b00020')
                    tugma.configure(state='normal')
                    ochir_tugma.configure(state='normal')
                    e_parol.focus_set()
                else:
                    yoz(matn, '#1b6e20')
                    ochir_tugma.pack_forget()
                    tugma.configure(text='Yopish', state='normal', command=root.destroy)
                    root.bind('<Return>', lambda e: root.destroy())
        except queue.Empty:
            pass
        root.after(150, tekshir)

    def ish(l, p):
        try:
            ornat(args.url, l, p, args.target, args.desktop, rol['rol'], args.sinov,
                  log=lambda s: navbat.put(('log', s)))
            navbat.put(('tayyor', 'Successfully'))
        except Xato as exc:
            navbat.put(('xato', str(exc)))
        except Exception as exc:
            navbat.put(('xato', f'O‘rnatib bo‘lmadi: {exc}'[:300]))

    def ochir_ish():
        try:
            ochir(args.target, args.desktop, rol['rol'], args.sinov)
            navbat.put(('tayyor', 'Successfully'))
        except Exception as exc:
            navbat.put(('xato', f'O‘chirib bo‘lmadi: {exc}'[:300]))

    def ochir_bosildi():
        if str(ochir_tugma['state']) == 'disabled' or str(tugma['state']) == 'disabled':
            return
        tugma.configure(state='disabled')
        ochir_tugma.configure(state='disabled')
        yoz('O‘chirilmoqda…')
        threading.Thread(target=ochir_ish, daemon=True).start()

    def bosildi(event=None):
        if str(tugma['state']) == 'disabled' or tugma['text'] == 'Yopish':
            return
        l, p = login.get().strip(), parol.get()
        if not l or not p:
            yoz('Login va parolni kiriting.', '#b00020')
            return
        tugma.configure(state='disabled')
        ochir_tugma.configure(state='disabled')
        yoz('Saytga ulanmoqda…')
        parol.set('')
        threading.Thread(target=ish, args=(l, p), daemon=True).start()

    tugma.configure(command=bosildi)
    ochir_tugma.configure(command=ochir_bosildi)
    root.bind('<Return>', bosildi)
    (e_parol if login.get() else e_login).focus_set()
    root.after(150, tekshir)
    root.mainloop()


def main(argv=None):
    ap = argparse.ArgumentParser(description='BizaroPOS Xozmag o‘rnatuvchisi (Kassa yoki Server)')
    ap.add_argument('--rol', choices=sorted(VARIANTLAR), default='',
                    help='kassa yoki server; berilmasa oynada tanlanadi (--jim da: kassa)')
    ap.add_argument('--url', default=SAYT)
    ap.add_argument('--target', type=Path, default=None)
    ap.add_argument('--desktop', type=Path, default=None)
    ap.add_argument('--login', default='')
    ap.add_argument('--jim', action='store_true', help='oynasiz; parol XOZMAG_PAROL muhit o‘zgaruvchisidan')
    ap.add_argument('--sinov', action='store_true', help='sinov nomlari, brauzer ochilmaydi')
    ap.add_argument('--ochirish', action='store_true')
    ap.add_argument('--log', type=Path, default=None)
    args = ap.parse_args(argv)
    rol = rol_malumoti(args.rol)
    args.target = args.target or asosiy_papka()
    args.desktop = args.desktop or desktop_papka()

    def log(matn):
        if args.log:
            with open(args.log, 'a', encoding='utf-8') as f:
                f.write(time.strftime('%H:%M:%S ') + matn + '\n')

    if args.ochirish:
        ochir(args.target, args.desktop, args.rol or None, args.sinov)
        log('O‘chirildi.')
        return 0
    if args.jim:
        rol = rol or VARIANTLAR['kassa']
        try:
            lnk, ogoh = ornat(args.url, args.login or rol['login'], os.environ.get('XOZMAG_PAROL', ''),
                              args.target, args.desktop, rol['rol'], args.sinov, log)
            log(f'TAYYOR {lnk}' + ('; ' + '; '.join(ogoh) if ogoh else ''))
            return 0
        except Exception as exc:
            log(f'XATO {exc}')
            return 1
    oyna(args, rol)
    return 0


if __name__ == '__main__':
    sys.exit(main())
