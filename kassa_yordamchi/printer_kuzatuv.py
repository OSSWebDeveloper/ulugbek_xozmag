"""Printer holatini kuzatish: Windows (WMI) javobini o'zbekcha holatga aylantiradi.

Faqat sof funksiyalar — PowerShell chaqiruvi agent.py da (30 soniyalik bitta
skanerda). Shu sababli bu modul serverdagi testlarda ham sinaladi.
"""
import re

# Bitta PowerShell chaqiruvi: printerlar + navbatdagi vazifalar (yoshi soniyada).
SKRIPT = (
    "$ProgressPreference='SilentlyContinue';[Console]::OutputEncoding=[Text.Encoding]::UTF8;"
    "$p=@(Get-CimInstance Win32_Printer | Select-Object Name,Default,DriverName,PortName,WorkOffline,"
    "PrinterStatus,DetectedErrorState,ExtendedPrinterStatus,ExtendedDetectedErrorState);"
    "$n=Get-Date;"
    "$j=@(Get-CimInstance Win32_PrintJob | ForEach-Object { @{n=$_.Name;m=[int]$_.StatusMask;"
    "a=$(if($_.TimeSubmitted){[int]($n-$_.TimeSubmitted).TotalSeconds}else{0})} });"
    "ConvertTo-Json -InputObject @{p=$p;j=$j} -Compress -Depth 3"
)

VIRTUAL = ('pdf', 'xps', 'onenote', 'fax')
QOTGAN_SONIYA = 120  # Navbatda shundan ko'p turgan vazifa — «qotib qolgan».

MATN = {
    'ok': 'tayyor',
    'oflayn': 'o‘chiq yoki ulanmagan',
    'qopqoq': 'qopqog‘i ochiq',
    'tiqildi': 'qog‘oz tiqilib qolgan',
    'qogoz_yoq': 'qog‘oz tugagan',
    'xato': 'printer xatosi',
    'pauza': 'to‘xtatib qo‘yilgan (pauza)',
    'navbat': 'chop navbati qotib qoldi',
    'qogoz_kam': 'qog‘oz kam qoldi',
    'topilmadi': 'Windows’da topilmadi',
    'tanlanmagan': 'tanlanmagan',
}
# Bir vaqtda bir nechta muammo bo'lsa — eng muhimi ko'rsatiladi.
TARTIB = ('oflayn', 'topilmadi', 'qopqoq', 'tiqildi', 'qogoz_yoq', 'xato', 'pauza', 'navbat', 'qogoz_kam',
          'tanlanmagan', 'ok')

# Win32_Printer. «Noma'lum/boshqa» (0, 1, 2) qiymatlar xato hisoblanmaydi:
# ko'p termoprinter drayverlari holat bermaydi, yolg'on xabar chiqmasin.
_EXT_STATUS = {6: 'xato', 7: 'oflayn', 8: 'pauza', 9: 'xato', 11: 'oflayn'}
_PRINTER_STATUS = {7: 'oflayn'}
_ERROR_STATE = {3: 'qogoz_kam', 4: 'qogoz_yoq', 7: 'qopqoq', 8: 'tiqildi', 9: 'oflayn', 10: 'xato', 11: 'xato'}
_EXT_ERROR_STATE = {3: 'qogoz_kam', 4: 'qogoz_yoq', 7: 'qopqoq', 8: 'tiqildi', 9: 'xato', 10: 'xato',
                    11: 'xato', 12: 'xato', 13: 'xato', 14: 'xato'}
# Win32_PrintJob.StatusMask bitlari.
_JOB_MASK = ((32, 'oflayn'), (64, 'qogoz_yoq'), (2, 'xato'), (1024, 'xato'))


def _son(value):
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def virtualmi(nom):
    nom = (nom or '').lower()
    return any(s in nom for s in VIRTUAL)


def ishi_printeri(job_nomi):
    """Win32_PrintJob.Name: «Printer nomi, 12» → «Printer nomi»."""
    return re.sub(r',\s*\d+$', '', job_nomi or '')


def eng_muhimi(kodlar):
    kodlar = set(kodlar) or {'ok'}
    return min(kodlar, key=lambda k: TARTIB.index(k) if k in TARTIB else len(TARTIB))


def holat(kod, navbat=0):
    matn = MATN.get(kod, kod)
    if kod == 'navbat' and navbat:
        matn = f'{navbat} ta vazifa navbatda qotib qoldi'
    return {'kod': kod, 'matn': matn}


def printer_holati(row, jobs=()):
    """Bitta Win32_Printer qatori va uning navbatidagi vazifalar → {'kod', 'matn'}."""
    kodlar = set()
    if row.get('WorkOffline'):
        kodlar.add('oflayn')
    for maydon, jadval in (('ExtendedPrinterStatus', _EXT_STATUS), ('PrinterStatus', _PRINTER_STATUS),
                           ('DetectedErrorState', _ERROR_STATE), ('ExtendedDetectedErrorState', _EXT_ERROR_STATE)):
        kod = jadval.get(_son(row.get(maydon)))
        if kod:
            kodlar.add(kod)
    qotgan = 0
    for job in jobs:
        mask = _son(job.get('m')) or 0
        for bit, kod in _JOB_MASK:
            if mask & bit:
                kodlar.add(kod)
        if (_son(job.get('a')) or 0) >= QOTGAN_SONIYA:
            qotgan += 1
    if qotgan:
        kodlar.add('navbat')
    return holat(eng_muhimi(kodlar), qotgan)


def tahlil(data):
    """PowerShell JSON javobi (dict p/j) → (onlayn printerlar, {nom: holat} — barchasi)."""
    rows = data.get('p') if isinstance(data, dict) else data
    jobs = data.get('j') if isinstance(data, dict) else []
    if isinstance(rows, dict):  # PowerShell bitta elementli massivni ba'zan ochib yuboradi
        rows = [rows]
    if isinstance(jobs, dict):
        jobs = [jobs]
    rows = [r for r in rows or [] if isinstance(r, dict) and isinstance(r.get('Name'), str)]
    navbat = {}
    for job in jobs or []:
        if isinstance(job, dict):
            navbat.setdefault(ishi_printeri(str(job.get('n', ''))), []).append(job)
    holatlar = {}
    onlayn = []
    for r in rows:
        nom = r['Name']
        if virtualmi(nom):
            continue
        h = printer_holati(r, navbat.get(nom, ()))
        holatlar[nom] = h
        if not r.get('WorkOffline'):
            onlayn.append(dict(nom=nom, drayver=r.get('DriverName') or '', port=r.get('PortName') or '',
                               default=bool(r.get('Default')), holat=h))
    return onlayn, holatlar


def chek_holati(tanlangan, avtomatik, holatlar):
    """Chek printeri holati: tanlangan (kassa.json) yoki avtomatik topilgan printer."""
    nom = tanlangan or avtomatik
    if not nom:
        return dict(nom='', **holat('tanlanmagan'))
    if nom in holatlar:
        return dict(nom=nom, **holatlar[nom])
    return dict(nom=nom, **holat('topilmadi'))


def muammomi(kod):
    return kod not in ('ok', 'tanlanmagan')


def xabarlar(eski, yangi, chek_nomi):
    """Holati o'zgargan printerlar uchun bildirishnoma matni (o'zgarmasa — None).

    eski/yangi: {nom: kod}. Chek printeri har qanday muammoda; qolgan
    (etiketka, ofis) printerlar faqat xato va qotgan navbatda xabar beradi —
    ofis printeri o'chirilgani yoki qog'ozi kamligi kassirni bezovta qilmasin.
    """
    qatorlar = []
    for nom, kod in yangi.items():
        oldingi = eski.get(nom)
        if kod == oldingi:
            continue
        if nom == chek_nomi:
            if muammomi(kod):
                qatorlar.append(f'Chek printeri ({nom}): {MATN.get(kod, kod)}.')
            elif oldingi is not None and muammomi(oldingi):
                qatorlar.append(f'Chek printeri ({nom}) yana tayyor.')
        elif kod in ('qopqoq', 'tiqildi', 'qogoz_yoq', 'xato', 'navbat'):
            qatorlar.append(f'{nom}: {MATN.get(kod, kod)}.')
    return '\n'.join(qatorlar) or None
