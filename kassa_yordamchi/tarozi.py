"""Rongta RLS1100C tarozisi: sayt hostda bo'lsa katalog shu kompyuter orqali yuboriladi.

Sayt (masalan PythonAnywhere) do'kon tarmog'idagi taroziga yeta olmaydi va
Windows drayveri (rtslabelscale.dll, x86) u yerda ishlamaydi. Yordamchi esa
do'kon kompyuterida: har almashishda «tarozi» bo'limini yuboradi, saytdan IP,
«hozir tekshir» so'rovi va yuborish vazifasini oladi (config/rongta.py).

Drayver qidiriladi: yordamchi papkasidagi rongta\\, so'ng o'rnatilgan RLS dasturi
(Program Files). Tarozi bilan ishlash 32 bit PowerShell'dagi rongta_bridge.ps1 da —
saytdagi mahalliy rejim bilan bir xil skript.
"""
import json
import logging
import os
import subprocess
import threading
import time
from pathlib import Path

NO_WINDOW = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
TEKSHIR_ORALIQ = 300            # s: so'ralmasa ham aloqa shuncha vaqtda bir tekshiriladi
DRAYVER_QIDIRUV = 60            # s: drayver topilmasa qayta qidirish oralig'i
KALITLAR = ('Code', 'UnitPrice', 'WeightUnit', 'BarCode', 'Deptment', 'PluName')
DLL = 'rtslabelscale.dll'


def atomic_json(path, data):
    temp = path.with_suffix('.tmp')
    temp.write_text(json.dumps(data, ensure_ascii=True), encoding='ascii')
    temp.replace(path)


def oqi(path):
    try:
        return json.loads(path.read_text(encoding='utf-8-sig'))
    except (OSError, ValueError):
        return None


def tekshir(rows, after):
    """Yuborilgan qatorlar tarozidan qayta o'qilgani bilan mosmi; mos bo'lmasa xato matni."""
    actual = {int(r['LFCode']): r for r in after if not r.get('isDelete')}
    mismatch = [r['LFCode'] for r in rows if r['LFCode'] not in actual or
                any(actual[r['LFCode']].get(k) != r[k] for k in KALITLAR)]
    if mismatch:
        return f'{len(mismatch)} mahsulot tarozidagi ma’lumotga mos kelmadi. Birinchi kodlar: {mismatch[:10]}'
    if set(actual) != {r['LFCode'] for r in rows}:
        return 'Tarozida yuborilgan kg katalogidan tashqari faol mahsulot qoldi.'
    return None


class Tarozi:
    def __init__(self, root):
        self.root = Path(root)
        self.papka = self.root / 'tarozi'
        self.papka.mkdir(exist_ok=True)
        self.natija_fayl = self.papka / 'natija.json'
        self.lock = threading.Lock()
        self.hisobot = None          # saytga hali yetkazilmagan tekshiruv natijasi
        self.ip = ''
        self.soralgan = 0            # saytning oxirgi «tekshir» belgisi (sayt vaqti)
        self.oxirgi_tekshiruv = 0    # monotonic
        self.tekshirilmoqda = False
        self.ish = None              # joriy yuborish vazifasi id si
        self._drayver = None
        self._drayver_vaqt = -DRAYVER_QIDIRUV

    # ---------- drayver ----------

    def drayver(self):
        """rtslabelscale.dll turgan papka yoki None."""
        hozir = time.monotonic()
        if self._drayver and (self._drayver / DLL).is_file():
            return self._drayver
        if hozir - self._drayver_vaqt < DRAYVER_QIDIRUV:
            return None
        self._drayver_vaqt = hozir
        nomzodlar = [self.root / 'rongta']
        for env in ('ProgramFiles(x86)', 'ProgramFiles'):
            baza = os.environ.get(env)
            if baza and Path(baza).is_dir():
                for naqsh in ('*/' + DLL, '*/*/' + DLL):
                    nomzodlar += [p.parent for p in Path(baza).glob(naqsh)]
        self._drayver = next((p for p in nomzodlar if (p / DLL).is_file()), None)
        return self._drayver

    def skript(self):
        for p in (self.root / 'rongta_bridge.ps1', self.root / 'tray_deps' / 'rongta_bridge.ps1'):
            if p.is_file():
                return p
        raise RuntimeError('rongta_bridge.ps1 topilmadi — yordamchini yangilang.')

    def bridge(self, driver, ip, mode, **paths):
        ps = Path(os.environ.get('SystemRoot', r'C:\Windows')) / 'SysWOW64/WindowsPowerShell/v1.0/powershell.exe'
        command = [str(ps), '-NoProfile', '-NonInteractive', '-ExecutionPolicy', 'Bypass',
                   '-File', str(self.skript()), '-DriverDir', str(driver), '-Address', ip, '-Mode', mode]
        for key, value in paths.items():
            command += ['-' + key, str(value)]
        result = subprocess.run(command, capture_output=True, encoding='utf-8', errors='replace',
                                creationflags=NO_WINDOW, timeout=900 if mode == 'sync' else 20)
        if result.returncode:
            raise RuntimeError(result.stderr.strip()[-800:] or 'Tarozi javob bermadi.')
        return json.loads(result.stdout.lstrip('\ufeff'))

    # ---------- saytga yuboriladigan qism ----------

    def yuborish(self):
        with self.lock:
            d = {'ver': 1, 'drayver': self.drayver() is not None, 'band': self.ish}
            if self.hisobot:
                d['holat'] = self.hisobot
            if self.ish:
                p = oqi(self.papka / (self.ish + '_progress.json'))
                d['progress'] = p if isinstance(p, dict) else {'holat': 'yuborilmoqda'}
            natija = oqi(self.natija_fayl)
            if isinstance(natija, dict):
                d['natija'] = natija
            return d

    def yetkazildi(self, yuborilgan):
        """Almashish muvaffaqiyatli: yuborilgan tekshiruv natijasi qayta jo'natilmaydi."""
        with self.lock:
            if yuborilgan.get('holat') is self.hisobot:
                self.hisobot = None

    # ---------- sayt javobi ----------

    def javob(self, t):
        if not isinstance(t, dict):
            return
        with self.lock:
            qabul = t.get('qabul')
            natija = oqi(self.natija_fayl)
            if qabul and isinstance(natija, dict) and natija.get('id') == qabul:
                self.natija_fayl.unlink(missing_ok=True)
            ip = str(t.get('ip') or '')
            soralgan = t.get('tekshir') or 0
            vazifa = t.get('vazifa')
            if isinstance(vazifa, dict) and not self.ish and isinstance(vazifa.get('rows'), list):
                self.ish = str(vazifa['id'])
                threading.Thread(target=self._sync, args=(self.ish, str(vazifa.get('ip') or ip), vazifa['rows']),
                                 daemon=True).start()
                return
            kerak = (soralgan != self.soralgan or ip != self.ip or
                     time.monotonic() - self.oxirgi_tekshiruv > TEKSHIR_ORALIQ or not self.oxirgi_tekshiruv)
            if ip and kerak and not self.ish and not self.tekshirilmoqda:
                self.soralgan, self.ip = soralgan, ip
                self.tekshirilmoqda = True
                self.oxirgi_tekshiruv = time.monotonic()
                threading.Thread(target=self._probe, args=(ip,), daemon=True).start()

    # ---------- ishlar (alohida oqimda) ----------

    def _probe(self, ip):
        try:
            driver = self.drayver()
            if driver is None:
                h = {'drayver': False, 'ok': False, 'address': ip, 'papka': str(self.root / 'rongta'),
                     'xato': 'Rongta drayveri topilmadi.'}
            else:
                try:
                    r = self.bridge(driver, ip, 'probe')
                    h = {'drayver': True, 'ok': True, 'address': ip, 'protocol': str(r.get('protocol', ''))}
                except (RuntimeError, OSError, ValueError, subprocess.SubprocessError) as exc:
                    h = {'drayver': True, 'ok': False, 'address': ip, 'xato': str(exc)}
        except Exception as exc:  # noqa: BLE001 — oqim jim o'lmasin
            logging.exception('Tarozi tekshiruvi')
            h = {'drayver': False, 'ok': False, 'address': ip, 'xato': str(exc)}
        with self.lock:
            self.hisobot = h
            self.tekshirilmoqda = False

    def _sync(self, token, ip, rows):
        inp = self.papka / (token + '_input.json')
        after = self.papka / (token + '_after.json')
        backup = self.papka / (token + '_backup.json')
        progress = self.papka / (token + '_progress.json')
        try:
            driver = self.drayver()
            if driver is None:
                raise RuntimeError('Rongta drayveri topilmadi.')
            atomic_json(progress, {'holat': 'yuborilmoqda', 'yuborildi': 0, 'jami': len(rows)})
            atomic_json(inp, rows)
            r = self.bridge(driver, ip, 'sync', InputJson=inp, OutputJson=after,
                            BackupFile=backup, ProgressJson=progress)
            xato = tekshir(rows, json.loads(after.read_text(encoding='utf-8-sig')))
            if xato:
                raise RuntimeError(xato)
            natija = {'id': token, 'ok': True, 'tekshirildi': len(rows), 'backup': str(backup),
                      'protocol': str(r.get('protocol', ''))}
            logging.info('Tarozi: %s ta mahsulot yuborildi va tekshirildi', len(rows))
        except Exception as exc:  # noqa: BLE001
            logging.exception('Taroziga yuborish')
            natija = {'id': token, 'ok': False, 'xato': str(exc)[:900]}
        with self.lock:
            atomic_json(self.natija_fayl, natija)
            self.ish = None
            self.oxirgi_tekshiruv = 0     # keyingi almashishda aloqa yangidan tekshirilsin
        for f in (inp, after, progress):
            f.unlink(missing_ok=True)
