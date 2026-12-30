"""BizaroPOS cashier tray menu; runs on the Windows main thread."""
import ctypes
import json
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

DASTUR = 'BizaroPOS Xozmag'      # config/brend.py: NOM (yordamchi saytsiz ishlaydi, shuning uchun takror)
NO_WINDOW = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
PS = str(Path(os.environ.get('SystemRoot', r'C:\Windows')) / 'System32/WindowsPowerShell/v1.0/powershell.exe')
def joriy_manzil(url):
    """Menyuda ko'rsatiladigan qism: xozmag.pythonanywhere.com."""
    return urllib.parse.urlsplit(url).netloc


def yangilash_xatosi(exc, url):
    """«Dasturni yangilash» xatosini o'zbekcha matnga aylantiradi.

    """
    manzil = joriy_manzil(url)
    if isinstance(exc, urllib.error.HTTPError):
        if exc.code == 401:
            return ('Server topildi, lekin bu kassaning kaliti u yerda yo‘q. Saytdagi Qurilmalar '
                    'bo‘limidan kassa yordamchisini qayta yuklab o‘rnating.')
        if exc.code == 404:
            return 'Serverda yangilanish topilmadi — avval server dasturini yangilang.'
        return f'Server xato qaytardi ({exc.code}). Birozdan keyin qayta urinib ko‘ring.'
    # urlopen ulanish bosqichidagi har qanday xatoni (WinError 10060 — TimeoutError ham)
    # URLError ga o'raydi; javobni o'qishdagi kechikish esa yalang'och TimeoutError bo'ladi.
    if isinstance(exc, urllib.error.URLError):
        return f'Serverga ulanib bo‘lmadi ({manzil}). Internet aloqasini tekshiring.'
    if isinstance(exc, (TimeoutError, ConnectionError)):
        return f'Server ({manzil}) javob bermadi. Birozdan keyin qayta urinib ko‘ring.'
    return str(exc)[:200] or exc.__class__.__name__


def printer_matni(state):
    """Trayning o'chiq qatori: «Chek printeri: XP-80 — tayyor»."""
    chek = state.get('chek_holat')
    if not chek:
        return 'Chek printeri: tekshirilmoqda…'
    if not chek.get('nom'):
        return 'Chek printeri: topilmadi (menyudan tanlang)'
    return f"Chek printeri: {chek['nom']} — {chek.get('matn', '')}"[:120]


def zaxira_matni(state):
    z = state.get('zaxira')
    if not isinstance(z, dict):
        return 'Zaxira: hali yo‘q'
    if z.get('xato'):
        return ('Zaxira xatosi: ' + str(z['xato']))[:120]
    if z.get('oxirgi'):
        return 'Zaxira: ' + str(z['oxirgi'])
    return 'Zaxira: hali yo‘q'


def saqla(root, config):
    path = root / 'kassa.json'
    temp = path.with_suffix('.tmp')
    temp.write_text(json.dumps(config, ensure_ascii=True), encoding='ascii')
    temp.replace(path)


def run_tray(root, config, stop, state):
    sys.path.insert(0,str(root/'tray_deps'))
    import pystray
    from pystray._util import win32
    from PIL import Image

    restart=[False]
    class LeftMenuIcon(pystray.Icon):
        def _on_notify(self,wparam,lparam):
            if lparam==win32.WM_LBUTTONUP:
                lparam=win32.WM_RBUTTONUP
            if lparam==win32.WM_RBUTTONUP:
                # Menyu bir marta yasaladi; server manzili va belgilar yangi ko'rinsin.
                self._update_menu()
            return super()._on_notify(wparam,lparam)

        def _assert_icon_handle(self):
            # Trayga ikonkaning o'z kichik o'lchami (16/20/24 px) olinadi: 256 px dan
            # kichraytirilgani xira chiqadi.
            if self._icon_handle:
                return
            user32=ctypes.windll.user32
            self._icon_handle=win32.LoadImage(None,str(root/'bizaropos.ico'),win32.IMAGE_ICON,
                user32.GetSystemMetrics(49),user32.GetSystemMetrics(50),win32.LR_LOADFROMFILE)  # SM_CXSMICON, SM_CYSMICON

    def close(icon,item):
        stop.set();icon.stop()

    def reboot(icon,item):
        restart[0]=True;close(icon,item)

    updating=[False]
    def update(icon,item):
        if updating[0]:return
        updating[0]=True
        def work():
            try:
                from updater import stage_update
                icon.notify('Serverdan yangilanish olinmoqda…',DASTUR)
                stage=stage_update(root,config)
                if stage is None:
                    icon.notify('Dastur yangilangan. Yangi o‘zgarish yo‘q.',DASTUR)
                else:
                    restart[0]=str(stage)
                    close(icon,item)
            except Exception as exc:
                icon.notify(yangilash_xatosi(exc,config['url']),'Yangilash bajarilmadi')
            finally:updating[0]=False
        threading.Thread(target=work,daemon=True).start()

    def select(name):
        def choose(icon,item):
            config['printer']=name
            saqla(root,config)
            state['refresh']=True
            icon.notify('Chek printeri: '+(name or 'Avtomatik'),DASTUR)
        return choose

    def printer_items():
        yield pystray.MenuItem('Avtomatik',select(''),checked=lambda item:not config.get('printer'))
        for printer in state['printers']:
            name=printer['nom']
            yield pystray.MenuItem(name.replace('&','&&'),select(name),checked=lambda item,n=name:config.get('printer')==n)

    def address_text(item):
        holat=('kalit bekor qilingan, qayta ulang' if state.get('kalit_bekor') else
               'aloqa yo‘q' if state.get('uzildi') else 'ulangan')
        return 'Server: '+joriy_manzil(config['url'])+' — '+holat

    version=(root/'versiya.txt').read_text(encoding='utf-8').strip()
    nom=DASTUR+(' Server' if config.get('rol')=='server' else ' Kassa')
    icon=LeftMenuIcon('XozmagServer' if config.get('rol')=='server' else 'BizaroPOSKassa',Image.open(root/'bizaropos.ico'),
        (nom+' — '+config.get('kassir',''))[:120],pystray.Menu(
        pystray.MenuItem('Kassani ochish',lambda icon,item:webbrowser.open(config['url'])),
        pystray.MenuItem('Chek printerini tanlash',pystray.Menu(printer_items)),
        pystray.MenuItem('Printerlarni yangilash',lambda icon,item:state.update(refresh=True)),
        pystray.MenuItem(lambda item:printer_matni(state),None,enabled=False),
        pystray.MenuItem(address_text,None,enabled=False),
        pystray.MenuItem(lambda item:zaxira_matni(state),None,enabled=False),
        pystray.MenuItem('Dasturni yangilash',update),
        pystray.MenuItem('Yordamchini qayta ishga tushirish',reboot),
        pystray.MenuItem('Yordamchini yopish',close),
        pystray.MenuItem('Dastur versiyasi: '+version,None,enabled=False)))
    def notifier():
        # Printer kuzatuvi va zaxira oqimi xabarni state ga qo'yadi; bu yerda bir
        # marta ko'rsatiladi va o'chiriladi (takror bezovta qilmaydi).
        while not stop.wait(3):
            for key,title in (('printer_xabar','Printer holati'),('zaxira_xabar','Zaxira')):
                text=state.pop(key,None)
                if isinstance(text,str) and text:
                    try:icon.notify(text[:250],title)
                    except Exception:pass

    def setup(icon):
        icon.visible=True
        threading.Thread(target=notifier,daemon=True).start()

    icon.run(setup)
    return restart[0]
