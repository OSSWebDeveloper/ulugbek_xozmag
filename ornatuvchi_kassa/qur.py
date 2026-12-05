"""Xozmag Kassa va Xozmag Server o'rnatuvchilarini yig'adi (bitta exe har biri).

Ishlatish (loyiha papkasidan):

    python ornatuvchi_kassa/qur.py

Natija:  dist/Xozmag-Kassa-Ornatuvchi.exe va dist/Xozmag-Server-Ornatuvchi.exe
Kerak:   pyinstaller (python -m pip install pyinstaller) va
         qurilma_drivers/kassa/python.zip + tray_deps (kassa yordamchisi runtime'i).

Paket tarkibi saytdagi ZIP paket va yangilanish bilan bir xil ro'yxatdan
(config.kassa_agent.yordamchi_fayllari) olinadi: barcha kassa_yordamchi/*.py.
"""
import json
import os
from pathlib import Path
import subprocess
import sys
import zipfile

ILDIZ = Path(__file__).resolve().parent.parent
MANBA = Path(__file__).resolve().parent
ISH = ILDIZ / 'build' / 'ornatuvchi_kassa'
DIST = ILDIZ / 'dist'
IKON = ILDIZ / 'static/img/bizaropos.ico'

VARIANTLAR = [
    {'rol': 'kassa', 'nom': 'Xozmag Kassa', 'login': 'kassa', 'exe': 'Xozmag-Kassa-Ornatuvchi'},
    {'rol': 'server', 'nom': 'Xozmag Server', 'login': 'server', 'exe': 'Xozmag-Server-Ornatuvchi'},
]


def paket_yig(joy):
    sys.path.insert(0, str(ILDIZ))
    os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings')
    import django
    django.setup()
    from config.kassa_agent import yordamchi_fayllari
    runtime = ILDIZ / 'qurilma_drivers/kassa/python.zip'
    if not runtime.exists():
        raise SystemExit(f'Runtime topilmadi: {runtime}')
    with zipfile.ZipFile(joy, 'w', zipfile.ZIP_DEFLATED) as z:
        for nom, blob in yordamchi_fayllari(ILDIZ).items():
            z.writestr(nom, blob)
        z.write(ILDIZ / 'kassa_yordamchi/FOYDALANISH.txt', 'FOYDALANISH.txt')
        z.write(runtime, 'python.zip', compress_type=zipfile.ZIP_STORED)  # o'zi siqilgan
    print('paket:', joy, round(joy.stat().st_size / 1e6, 1), 'MB')


def exe_yig(v, paket):
    papka = ISH / v['rol']
    papka.mkdir(parents=True, exist_ok=True)
    rol = papka / 'rol.json'
    rol.write_text(json.dumps({k: v[k] for k in ('rol', 'nom', 'login')}, ensure_ascii=False), encoding='utf-8')
    sep = os.pathsep
    buyruq = [sys.executable, '-m', 'PyInstaller', '--noconfirm', '--clean', '--onefile', '--windowed',
              '--name', v['exe'], '--icon', str(IKON),
              '--distpath', str(DIST), '--workpath', str(papka / 'build'), '--specpath', str(papka),
              '--add-data', f'{paket}{sep}.', '--add-data', f'{rol}{sep}.', '--add-data', f'{IKON}{sep}.',
              # Kerak bo'lmagan og'ir modullar exe'ga tushmasin (zaif kompyuterda tezroq ochiladi).
              '--exclude-module', 'django', '--exclude-module', 'PIL', '--exclude-module', 'numpy',
              '--exclude-module', 'openpyxl', '--exclude-module', 'pydoc', '--exclude-module', 'unittest',
              str(MANBA / 'ornatuvchi.py')]
    print('>', ' '.join(buyruq))
    if subprocess.run(buyruq, cwd=str(ILDIZ)).returncode:
        raise SystemExit('PyInstaller xato bilan tugadi')
    exe = DIST / (v['exe'] + '.exe')
    print('exe:', exe, round(exe.stat().st_size / 1e6, 1), 'MB')


def main():
    ISH.mkdir(parents=True, exist_ok=True)
    paket = ISH / 'paket.zip'
    paket_yig(paket)
    for v in VARIANTLAR:
        exe_yig(v, paket)


if __name__ == '__main__':
    main()
