"""Server va 2-kassa tarmoq sozlamasi (kabel / router).

Ikki usul:
  * router — ikkala kompyuter Ethernet kabeli bilan routerga (masalan TP-Link
    XX530v LAN portlariga) ulanadi. IP ni router beradi; server IP si routerda
    MAC bo'yicha zahiralanadi (DHCP Address Reservation), kassaga qo'shimcha IP
    qo'yilmaydi.
  * kabel — routerga kirmasdan: ikkala kartaga router ishlatmaydigan bir /24
    tarmoqdan qo'shimcha doimiy IP qo'yiladi (kassa_ip.ps1), router bergan IP
    ham qoladi. Kompyuterlar bir routerning LAN portlariga (router switch
    vazifasini bajaradi) yoki to'g'ridan-to'g'ri bir-biriga ulanishi mumkin.

Sayt faqat sozlamani yozadi: IP o'zgartirish saytning POST so'rovi orqali
bajarilmaydi (buning uchun administrator kerak).
"""
import ipaddress
import json
from pathlib import Path
from django import forms
from django.conf import settings
from django.contrib import messages
from django.http import HttpResponseForbidden
from django.shortcuts import render, redirect
from sotuv.chek import mahalliymi
from config.tarmoq import ip_manzillar, doimiy_manzil, tarmoq_kartalari, ethernet_karta, kartadagi_ipler

USULLAR = [
    ('router', 'Router orqali, IP zahiralash — router sahifasiga kirish kerak'),
    ('kabel', 'Qo‘shimcha doimiy IP — routerga kirmasdan (router orqali ham, to‘g‘ridan-to‘g‘ri kabel ham)'),
]


def path():
    return Path(settings.MALUMOT_DIR)/'qurilmalar_data/kassalar.json'


def config():
    """Saqlangan sozlama. Fayl yo'q bo'lsa — router usuli, IP lar bo'sh.

    Eski (usulsiz) fayllar to'g'ridan-to'g'ri kabel sozlamasi edi.
    """
    try:
        data = json.loads(path().read_text(encoding='utf-8'))
        if not isinstance(data, dict):
            raise ValueError
    except (OSError, ValueError):
        return {'usul': 'router', 'server_ip': '', 'client_ip': '', 'interface': None}
    data.setdefault('usul', 'kabel')
    data.setdefault('server_ip', '')
    data.setdefault('client_ip', '')
    data.setdefault('interface', None)
    if data['usul'] != 'kabel':
        data['client_ip'] = ''
    return data


def _ichki(ip):
    a = ipaddress.ip_address(ip)
    return a.is_private and not a.is_loopback and not a.is_link_local


class KassaForm(forms.Form):
    usul = forms.ChoiceField(label='Ulanish usuli', choices=USULLAR, initial='router', widget=forms.RadioSelect)
    server_ip = forms.GenericIPAddressField(label='Server IP', protocol='IPv4')
    client_ip = forms.GenericIPAddressField(label='2-kassa IP', protocol='IPv4', required=False)
    interface = forms.IntegerField(label='Tarmoq kartasi indeksi', min_value=1, required=False)

    def clean(self):
        data = super().clean()
        usul, a, b = data.get('usul'), data.get('server_ip'), data.get('client_ip')
        if a and not _ichki(a):
            raise forms.ValidationError('Mahalliy tarmoq IPv4 manzilini kiriting.')
        if usul == 'router':
            # Kassa IP sini router beradi — qo'shimcha IP qo'yilmaydi
            data['client_ip'] = ''
            return data
        if usul == 'kabel' and a:
            if not b:
                self.add_error('client_ip', 'To‘g‘ridan-to‘g‘ri kabelda 2-kassa IP si kerak.')
                return data
            network = ipaddress.ip_network(a+'/24', strict=False)
            if not _ichki(b):
                raise forms.ValidationError('Mahalliy tarmoq IPv4 manzilini kiriting.')
            if a == b or ipaddress.ip_address(b) not in network or any(
                    ipaddress.ip_address(v) in (network.network_address, network.broadcast_address) for v in (a, b)):
                raise forms.ValidationError('IP lar bir /24 tarmoqda, turlicha bo‘lsin; .0 va .255 ishlatilmaydi.')
        return data


def _holat(saved, kartalar):
    """Sahifadagi tekshiruv: saqlangan server IP si hozir qaysi kartada."""
    eth = ethernet_karta(kartalar)
    ip = saved.get('server_ip') or ''
    natija = {'eth': eth, 'ip_bor': bool(ip) and ip in kartadagi_ipler(kartalar) + ip_manzillar(),
              'mos': bool(eth) and ip in (eth['ip'], *eth['qoshimcha']), 'router': ''}
    # Router sahifasi — kabel kartasining shlyuzi, bo'lmasa istalgan ulangan kartaniki
    for k in ([eth] if eth else []) + list(kartalar):
        if k['ulangan'] and k['shlyuz']:
            natija['router'] = k['shlyuz']
            break
    return natija


def sahifa(request):
    if not mahalliymi(request):
        return HttpResponseForbidden('Kassalar sozlamasi faqat server kompyuterida ochiladi.')
    saved = config()
    kartalar = tarmoq_kartalari(yangila=request.method == 'GET')
    eth = ethernet_karta(kartalar)
    initial = dict(saved)
    if not initial.get('server_ip') and eth:
        # Birinchi ochilishda: kabel ulangan bo'lsa uning hozirgi IP si
        initial['server_ip'] = eth['ip'] or eth['qoshimcha'][0]
    if not initial.get('interface') and eth:
        initial['interface'] = eth['index']
    form = KassaForm(request.POST or None, initial=initial)
    if request.method == 'POST' and form.is_valid():
        try:
            # Faqat konfiguratsiyani yozamiz: IP o'zgartirish va server
            # ishga tushirish saytning POST so'rovi orqali bajarilmaydi.
            target = path()
            target.parent.mkdir(parents=True, exist_ok=True)
            temp = target.with_suffix('.tmp')
            temp.write_text(json.dumps(form.cleaned_data), encoding='utf-8')
            temp.replace(target)
            messages.success(request, 'Sozlamalar saqlandi. Server qayta ishga tushirilmadi.')
            return redirect('kassalar')
        except OSError as exc:
            form.add_error(None, 'Sozlamalarni saqlab bo‘lmadi: ' + str(exc))
    for name, field in form.fields.items():
        if name != 'usul':
            field.widget.attrs['class'] = 'kirish'
    form.fields['server_ip'].widget.attrs['placeholder'] = 'masalan 192.168.1.10'
    return render(request, 'kassalar.html', {
        'form': form, 'network': saved, 'live_ips': ip_manzillar(), 'server_url': doimiy_manzil(),
        'kartalar': kartalar, 'holat': _holat(saved, kartalar),
        'skript': Path(settings.BASE_DIR) / 'config' / 'kassa_ip.ps1',
    })
