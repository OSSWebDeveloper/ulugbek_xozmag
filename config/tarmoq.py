"""Ichki tarmoq (do'kondagi Wi-Fi) manzillari.

Do'kondagi boshqa kompyuterlar — masalan rang mashinasi yonidagisi — serverga
shu manzillar orqali ulanadi. Internet shart emas: router bo'lsa bas.

Django'ga bog'liq emas: ishga tushirgich (ishga_tushir.py) uni server
ko'tarilishidan oldin ham chaqiradi.
"""
import ipaddress
import socket


def _ichkimi(ip):
    """Ichki tarmoq manzilimi (192.168.x.x, 10.x.x.x, 172.16–31.x.x)."""
    try:
        manzil = ipaddress.ip_address(ip)
    except ValueError:
        return False
    return (manzil.version == 4 and manzil.is_private
            and not manzil.is_loopback and not manzil.is_link_local)


def ip_manzillar():
    """Shu kompyuterning ichki tarmoqdagi IPv4 manzillari — asosiysi birinchi."""
    ipler = []
    try:
        # Paket jo'natilmaydi: tizim faqat qaysi tarmoq kartasidan chiqishni tanlaydi.
        # Wi-Fi ham, kabel ham ulangan bo'lsa routerga boradigani birinchi turadi.
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("10.255.255.255", 1))
            ipler.append(s.getsockname()[0])
    except OSError:
        pass
    try:
        ipler += socket.gethostbyname_ex(socket.gethostname())[2]
    except OSError:
        pass

    natija = []
    for ip in ipler:
        if _ichkimi(ip) and ip not in natija:
            natija.append(ip)
    return natija


# Tarmoq kartalari (Ethernet / Wi-Fi) — Kassalar sahifasi va doimiy manzil uchun.
# Windows'ning o'z ro'yxati: nom, MAC, IP, router (shlyuz). Ruscha Windows'da ham
# maydonlar raqam/inglizcha keladi, shuning uchun tarjimaga bog'liq emas.
_KARTA_SKRIPT = r"""
$gw = @{}
Get-NetRoute -AddressFamily IPv4 -DestinationPrefix '0.0.0.0/0' -ErrorAction SilentlyContinue |
  Sort-Object RouteMetric | ForEach-Object { if (-not $gw.ContainsKey([int]$_.ifIndex)) { $gw[[int]$_.ifIndex] = $_.NextHop } }
$r = @(Get-NetAdapter -Physical -ErrorAction SilentlyContinue | ForEach-Object {
  $i = [int]$_.ifIndex
  $ip = @(Get-NetIPAddress -InterfaceIndex $i -AddressFamily IPv4 -ErrorAction SilentlyContinue | ForEach-Object {
    [pscustomobject]@{ ip = $_.IPAddress; prefiks = [int]$_.PrefixLength; manba = [string]$_.PrefixOrigin; skip = [bool]$_.SkipAsSource } })
  $d = Get-NetIPInterface -InterfaceIndex $i -AddressFamily IPv4 -ErrorAction SilentlyContinue
  [pscustomobject]@{ index = $i; nom = $_.Name; tavsif = $_.InterfaceDescription; holat = [string]$_.Status;
    muhit = [int]$_.NdisPhysicalMedium; mac = $_.MacAddress; tezlik = [string]$_.LinkSpeed;
    dhcp = ([string]$d.Dhcp -eq 'Enabled'); shlyuz = [string]$gw[$i]; ipler = $ip }
})
# Kirillcha nomlar kodlash sahifasida buzilmasin: JSON UTF-8 baytlari base64 bo'lib chiqadi
[Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes((ConvertTo-Json -InputObject $r -Depth 4 -Compress)))
"""
_karta_kesh = {'vaqt': 0.0, 'royxat': []}


def _kartalarni_oqi():
    import base64
    import json
    import os
    import subprocess
    if os.name != 'nt':
        return []
    kod = base64.b64encode(_KARTA_SKRIPT.encode('utf-16-le')).decode('ascii')
    exe = os.path.join(os.environ.get('SystemRoot', r'C:\Windows'),
                       'System32', 'WindowsPowerShell', 'v1.0', 'powershell.exe')
    proc = subprocess.run(
        [exe, '-NoLogo', '-NoProfile', '-NonInteractive', '-EncodedCommand', kod],
        capture_output=True, encoding='ascii', errors='replace', timeout=20,
        creationflags=subprocess.CREATE_NO_WINDOW, check=True)
    qatorlar = json.loads(base64.b64decode(proc.stdout.strip()).decode('utf-8') or '[]')
    if isinstance(qatorlar, dict):
        qatorlar = [qatorlar]
    natija = []
    for q in qatorlar:
        if not isinstance(q, dict):
            continue
        ipler = q.get('ipler') or []
        if isinstance(ipler, dict):
            ipler = [ipler]
        ipler = [i for i in ipler if isinstance(i, dict) and _ichkimi(str(i.get('ip', '')))]
        asosiy = next((i['ip'] for i in ipler if not i.get('skip')), '')
        muhit = q.get('muhit')
        natija.append({
            'index': q.get('index'),
            'nom': str(q.get('nom') or ''),
            'tavsif': str(q.get('tavsif') or ''),
            # NdisPhysicalMedium: 14 = 802.3 (kabel), 9 = Native 802.11 (Wi-Fi)
            'tur': 'Ethernet' if muhit == 14 else ('Wi-Fi' if muhit == 9 else 'Boshqa'),
            'ulangan': q.get('holat') == 'Up',
            'mac': str(q.get('mac') or ''),
            'tezlik': str(q.get('tezlik') or ''),
            'dhcp': bool(q.get('dhcp')),
            'shlyuz': str(q.get('shlyuz') or ''),
            'ip': asosiy,
            'qoshimcha': [i['ip'] for i in ipler if i['ip'] != asosiy],
        })
    # Kabel birinchi, keyin ulanganlari
    natija.sort(key=lambda k: (k['tur'] != 'Ethernet', not k['ulangan'], k['nom']))
    return natija


def tarmoq_kartalari(yangila=False):
    """Kompyuterning fizik tarmoq kartalari; 30 soniya keshlanadi, xatoda bo'sh ro'yxat."""
    import time
    hozir = time.monotonic()
    if yangila or hozir - _karta_kesh['vaqt'] > 30:
        try:
            _karta_kesh['royxat'] = _kartalarni_oqi()
        except Exception:  # PowerShell yo'q, vaqt tugadi, JSON buzuq — sahifa baribir ochilsin
            _karta_kesh['royxat'] = []
        _karta_kesh['vaqt'] = hozir
    return _karta_kesh['royxat']


def ethernet_karta(kartalar=None):
    """Kabel ulangan va IP olgan birinchi Ethernet karta (bo'lmasa None)."""
    for k in (tarmoq_kartalari() if kartalar is None else kartalar):
        if k['tur'] == 'Ethernet' and k['ulangan'] and (k['ip'] or k['qoshimcha']):
            return k
    return None


def kartadagi_ipler(kartalar=None):
    ipler = []
    for k in (tarmoq_kartalari() if kartalar is None else kartalar):
        if k['ulangan']:
            ipler += [k['ip'], *k['qoshimcha']]
    return [ip for ip in ipler if ip]


def doimiy_manzil(port=5555, scheme='http'):
    """Kassalar uchun server manzili: saqlangan IP → kabel (Ethernet) IP → birinchi IP.

    Saqlangan IP faqat haqiqatan tarmoq kartasida bo'lsa olinadi: mavjud bo'lmagan
    manzilni kassaga bermaymiz. Kabel ham, Wi-Fi ham ulangan bo'lsa kabel IP si
    olinadi — routerda zahiralangan (Address Reservation) manzil odatda shu.
    """
    import json
    from pathlib import Path
    file = Path(__file__).resolve().parent.parent / 'qurilmalar_data/kassalar.json'
    try:
        configured = json.loads(file.read_text(encoding='utf-8')).get('server_ip', '')
    except (OSError, ValueError, TypeError, AttributeError):
        configured = ''
    available = ip_manzillar()
    kartalar = tarmoq_kartalari()
    if configured and configured in available + kartadagi_ipler(kartalar):
        ip = configured
    else:
        eth = ethernet_karta(kartalar)
        ip = (eth['ip'] or eth['qoshimcha'][0]) if eth else (available[0] if available else '')
    return f'{scheme}://{ip}:{port}' if ip else ''


def manzillar(port):
    """Boshqa kompyuterning brauzeriga yoziladigan manzillar: IP bilan va nom bilan.

    IP o'zgarishi mumkin (router har safar boshqasini beradi), kompyuter nomi
    esa o'zgarmaydi — lekin nom bilan har doim ham topilavermaydi. Shuning uchun
    ikkalasi ham ko'rsatiladi. Tarmoqqa ulanmagan bo'lsa bo'sh ro'yxat.
    """
    ipler = ip_manzillar()
    if not ipler:
        return []
    natija = [f"http://{ip}:{port}/" for ip in ipler]
    nom = socket.gethostname()
    if nom and nom.isascii():
        natija.append(f"http://{nom}:{port}/")
    return natija
