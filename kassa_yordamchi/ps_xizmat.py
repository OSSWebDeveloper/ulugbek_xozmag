"""Doim ochiq turadigan PowerShell jarayoni.

Sekin kompyuterda (Celeron) har chek uchun yangi powershell.exe ochish ~5 soniya,
chek skriptini birinchi marta bajarish yana ~6 soniya oladi. Ochiq jarayonda
skript bir marta kompilyatsiya bo'ladi va keyingi cheklar ~0.05 soniyada chiziladi.

Protokol: stdin ga bitta JSON qator — {"fayl": skript, "data": ..., "preview": ...}
(chek/etiketka skripti) yoki {"kod": "matn"} (printer/USB skaneri); stdout dan
bitta JSON qator — {"ok": true, "out": "..."} yoki {"ok": false, "xato": "..."}.
Skriptlar `$global:XozmagXizmat` ni ko'rib `exit` o'rniga xato tashlaydi.
"""
import base64
import json
import os
import queue
import subprocess
import threading
import time
from pathlib import Path

NO_WINDOW = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
PS = str(Path(os.environ.get('SystemRoot', r'C:\Windows')) / 'System32/WindowsPowerShell/v1.0/powershell.exe')
ISHGA_TUSHISH = 60   # s: yangi jarayon ochilishi + birinchi kompilyatsiya uchun qo'shimcha vaqt

TSIKL = r"""
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
$u = New-Object Text.UTF8Encoding($false)
[Console]::InputEncoding = $u
[Console]::OutputEncoding = $u
$global:XozmagXizmat = $true
$kesh = @{}
while ($true) {
 $line = [Console]::In.ReadLine()
 if ($null -eq $line) { break }
 $javob = @{ok=$true; out=''}
 try {
  $s = ConvertFrom-Json -InputObject $line
  if ($s.fayl) {
   $p = [string]$s.fayl
   $k = $p + '|' + [IO.File]::GetLastWriteTimeUtc($p).Ticks
   if (-not $kesh.ContainsKey($k)) { $kesh[$k] = [scriptblock]::Create([IO.File]::ReadAllText($p)) }
   $a = @{DataFile = [string]$s.data}
   if ($s.preview) { $a.PreviewFile = [string]$s.preview }
   $null = & $kesh[$k] @a
  } else {
   $k = [string]$s.kod
   if (-not $kesh.ContainsKey($k)) { $kesh[$k] = [scriptblock]::Create($k) }
   $javob.out = (& $kesh[$k] | Out-String)
  }
 } catch {
  $javob = @{ok=$false; xato=[string]$_.Exception.Message}
 }
 # Faqat ASCII: ruscha Windows'da konsol kodlashi qanday bo'lmasin matn buzilmaydi
 $json = ConvertTo-Json -InputObject $javob -Compress
 $json = [regex]::Replace($json, '[^\x00-\x7F]', { param($m) '\u{0:x4}' -f [int][char]$m.Value })
 [Console]::Out.WriteLine($json)
 [Console]::Out.Flush()
}
"""


class PsXizmat:
    """Bitta ochiq PowerShell; so'rovlar navbat bilan (lock) bajariladi."""

    def __init__(self):
        self.p = None
        self.q = None
        self.lock = threading.Lock()

    def _boshla(self):
        kod = base64.b64encode(TSIKL.encode('utf-16-le')).decode('ascii')
        self.p = subprocess.Popen([PS, '-NoProfile', '-NonInteractive', '-ExecutionPolicy', 'Bypass',
                                   '-EncodedCommand', kod], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                  stderr=subprocess.DEVNULL, creationflags=NO_WINDOW)
        self.q = queue.Queue()
        threading.Thread(target=self._oqi, args=(self.p, self.q), daemon=True).start()

    @staticmethod
    def _oqi(p, q):
        try:
            for raw in p.stdout:
                q.put(raw.decode('utf-8', 'replace'))
        except (OSError, ValueError):
            pass
        q.put(None)

    def toxtat(self):
        p, self.p = self.p, None
        if p and p.poll() is None:
            try:
                p.kill()
            except OSError:
                pass

    def bajar(self, sorov, timeout):
        with self.lock:
            yangi = self.p is None or self.p.poll() is not None
            if yangi:
                self._boshla()
            try:
                self.p.stdin.write((json.dumps(sorov, ensure_ascii=True) + '\n').encode('ascii'))
                self.p.stdin.flush()
            except (OSError, ValueError):
                self.toxtat()
                raise RuntimeError('PowerShell jarayoni to‘xtab qoldi.')
            muddat = time.monotonic() + timeout + (ISHGA_TUSHISH if yangi else 0)
            while True:
                try:
                    line = self.q.get(timeout=max(.1, muddat - time.monotonic()))
                except queue.Empty:
                    self.toxtat()  # Qotib qolgan jarayon keyingi so'rovda yangidan ochiladi
                    raise TimeoutError('PowerShell javob bermadi.')
                if line is None:
                    self.toxtat()
                    raise RuntimeError('PowerShell jarayoni to‘xtab qoldi.')
                line = line.strip().lstrip('\ufeff')
                if line.startswith('{'):
                    javob = json.loads(line)
                    break
        if not javob.get('ok'):
            raise RuntimeError(javob.get('xato') or 'PowerShell xatosi.')
        return javob.get('out') or ''

    def skript(self, fayl, data, timeout=40, preview=None):
        sorov = {'fayl': str(fayl), 'data': str(data)}
        if preview:
            sorov['preview'] = str(preview)
        return self.bajar(sorov, timeout)

    def kod(self, matn, timeout=30):
        return self.bajar({'kod': matn}, timeout)
