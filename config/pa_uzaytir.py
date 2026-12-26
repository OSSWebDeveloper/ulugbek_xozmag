"""PythonAnywhere bepul web-ilovasini «Run until 1 month from today» bilan uzaytirish.

Bepul akkauntda sayt har oy qo'lda uzaytirilmasa o'chadi. Bu modul egasining PA login/paroli bilan
www.pythonanywhere.com ga kirib, Web sahifasidagi sariq tugma yuboradigan so'rovni yuboradi.

Login/parol repozitoriyda EMAS: serverda `…_MALUMOT/.pa_kirish` faylida (JSON: login, parol)
turadi — uni joylash skripti egasining kompyuteridagi `%USERPROFILE%\\.<nom>_pa_kirish` dan yuklaydi.
Kuniga bir marta, kassa yordamchisining 20:00 dagi zaxira so'roviga javobdan keyin ishga tushadi
(`config/zaxira.py` -> `kunlik_uzaytir`): do'kon kompyuteri bir oy yoqilmasa sayt uzaytirilmaydi.
"""
import html
import http.cookiejar
import json
import logging
import re
import threading
import time
import urllib.parse
import urllib.request
from datetime import date
from pathlib import Path

from django.conf import settings

PA = 'https://www.pythonanywhere.com'
QAYTA_URINISH = 3600  # muvaffaqiyatsiz urinishdan keyin shuncha soniya PA ga qayta kirilmaydi
log = logging.getLogger(__name__)
_qulf = threading.Lock()


class UzaytirishXatosi(Exception):
    pass


def _csrf(jar):
    for c in jar:
        if c.name == 'csrftoken':
            return c.value
    raise UzaytirishXatosi('csrftoken cookie topilmadi')


def _ochiq_sana(matn):
    """«This site will be disabled on Tuesday 05 January 2027» -> '05 January 2027'."""
    m = re.search(r'will be disabled on\s*(?:<[^>]+>\s*)*\w+day\s+(\d{1,2} \w+ \d{4})', matn)
    return m.group(1) if m else None


def uzaytir(login, parol, domen=None, timeout=60):
    """PA ga kirib web-ilovani 1 oyga uzaytiradi. Natija: (oldingi_sana, yangi_sana)."""
    domen = (domen or f'{login}.pythonanywhere.com').lower()
    jar = http.cookiejar.CookieJar()
    ochuvchi = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))
    ochuvchi.addheaders = [('User-Agent', 'bizaropos-uzaytiruvchi/1.0')]

    def sorov(yol, malumot=None):
        url = PA + yol
        so = urllib.request.Request(url, data=urllib.parse.urlencode(malumot).encode() if malumot else None,
                                    headers={'Referer': url})
        with ochuvchi.open(so, timeout=timeout) as javob:
            return javob.geturl(), javob.read().decode('utf-8', 'replace')

    sorov('/login/')
    manzil, matn = sorov('/login/', {
        'csrfmiddlewaretoken': _csrf(jar), 'login_view-current_step': 'auth',
        'auth-username': login, 'auth-password': parol,
    })
    if 'name="auth-password"' in matn or '/login/' in manzil:
        raise UzaytirishXatosi('PythonAnywhere ga kirib bo‘lmadi (login yoki parol noto‘g‘ri, yoki 2 bosqichli tasdiq yoqilgan)')

    # PA /user/<nom>/ da harflarni farqlaydi: aniq nom kirgandan keyingi manzildan olinadi.
    m = re.search(r'/user/([^/?#]+)/', manzil)
    veb = f'/user/{m.group(1) if m else login}/webapps/'
    _, sahifa = sorov(veb)
    oldin = _ochiq_sana(sahifa)
    amallar = [html.unescape(a) for a in re.findall(r'action="([^"]*/extend/?)"', sahifa)]
    amal = next((a for a in amallar if domen in a.lower()), amallar[0] if amallar else None)
    if not amal:
        raise UzaytirishXatosi('Web sahifasida uzaytirish tugmasi (extend) topilmadi')
    sorov(amal, {'csrfmiddlewaretoken': _csrf(jar)})
    _, sahifa = sorov(veb)
    keyin = _ochiq_sana(sahifa)
    if not keyin:
        raise UzaytirishXatosi('Uzaytirishdan keyin o‘chish sanasi o‘qilmadi')
    return oldin, keyin


def kirish_fayli():
    return Path(settings.MALUMOT_DIR) / '.pa_kirish'


def holat_fayli():
    return Path(settings.MALUMOT_DIR) / '.pa_uzaytirish.json'


def holat():
    try:
        return json.loads(holat_fayli().read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {}


def _ishla(bugun):
    natija = {'kun': bugun, 'vaqt': time.time()}
    try:
        kirish = json.loads(kirish_fayli().read_text(encoding='utf-8'))
        oldin, keyin = uzaytir(kirish['login'], kirish['parol'], getattr(settings, 'HOST', None) or None)
        natija.update(ok=True, oldin=oldin, keyin=keyin)
        log.info('PA uzaytirildi: %s -> %s', oldin, keyin)
    except Exception as exc:  # tarmoq, parol, sahifa o'zgargan — ertaga yana urinadi
        natija.update(ok=False, xato=str(exc)[:300])
        log.warning('PA uzaytirish xatosi: %s', exc)
    try:
        holat_fayli().write_text(json.dumps(natija, ensure_ascii=False), encoding='utf-8')
    except OSError:
        pass
    return natija


def kunlik_uzaytir(fon=True):
    """Hostda (`…_HOST`) va login fayli bo'lsa, kuniga bir marta muvaffaqiyatli uzaytiradi.

    Bugun allaqachon muvaffaqiyatli bo'lgan bo'lsa yoki boshqa oqim ishlayotgan bo'lsa hech narsa qilmaydi.
    """
    if not getattr(settings, 'HOST', None) or not kirish_fayli().exists():
        return None
    bugun = date.today().isoformat()
    oldingi = holat()
    if oldingi.get('ok') and oldingi.get('kun') == bugun:
        return None
    if not oldingi.get('ok') and 0 <= time.time() - oldingi.get('vaqt', 0) < QAYTA_URINISH:
        return None
    if not _qulf.acquire(blocking=False):
        return None

    def ish():
        try:
            return _ishla(bugun)
        finally:
            _qulf.release()

    if fon:
        threading.Thread(target=ish, daemon=True, name='pa-uzaytir').start()
        return 'boshlandi'
    return ish()
