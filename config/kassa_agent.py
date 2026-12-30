"""Account-bound USB printer queue; no device API is exposed to the LAN."""
import hashlib
import hmac
import inspect
import io
import json
from pathlib import Path
import secrets
import time
import zipfile

from django.conf import settings
from django.contrib.auth import authenticate, get_user_model
from django.contrib.auth.decorators import login_not_required
from django.db import transaction
from django.db.models import Q
from django.http import HttpResponse, JsonResponse, HttpResponseForbidden
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST
from sotuv.models import KassaTerminal, ChekVazifa
from . import brend
from .akkaunt import (IP_CHEGARA, LOGIN_CHEGARA, MOBIL_GURUH, ORNATUVCHI_GURUH, SERVER_GURUH, Urinishlar,
                      kutish_matni, mobilmi)


ESKIRGAN = 'O‘z vaqtida chiqmadi: printer ulanmagan edi. Kerak bo‘lsa qayta chiqaring.'


YETIB_BORMADI = 'Yordamchiga yetib bormadi (aloqa uzilgan). Qog‘ozni tekshiring, chiqmagan bo‘lsa qayta chiqaring.'
YOQOLGAN = 75       # soniya: yordamchi bitta vazifani ko'pi bilan 40 s chizadi, javobni 20 s kutadi


def yangi_belgi():
    """Vazifa belgisi, ichida berilgan vaqti bilan: «ab12…-1767120000»."""
    return f'{secrets.token_hex(16)}-{int(time.time())}'


def yoqolganini_belgila(terminal):
    """Chek yordamchiga berilgan, lekin javob yo'lda yo'qolgan bo'lsa u abadiy «yuborildi» bo'lib qolardi
    va kassir bilmasdi. O'zi qayta chiqarilmaydi: chiqqan-chiqmagani noma'lum, ikki chek bo'lmasin."""
    hozir = time.time()
    for job in terminal.cheklar.filter(holat='yuborildi').only('pk', 'claim', 'yaratilgan'):
        vaqt = job.claim.partition('-')[2]
        berilgan = int(vaqt) if vaqt.isdigit() else job.yaratilgan.timestamp()
        if hozir - berilgan > YOQOLGAN:
            ChekVazifa.objects.filter(pk=job.pk, holat='yuborildi', claim=job.claim).update(
                holat='xato', xato=YETIB_BORMADI)


def digest(token):
    return hashlib.sha256(token.encode('ascii')).hexdigest()


def faol_terminallar():
    """Kaliti amal qiladigan terminallar. Kalit bazaning to'liq nusxasini ochadi, shuning uchun
    mobil (faqat kuzatuv) hisobniki hech qayerda qabul qilinmaydi."""
    return KassaTerminal.objects.filter(kassir__is_active=True).exclude(kassir__groups__name=MOBIL_GURUH)


def key_path(user_id):
    return Path(settings.MALUMOT_DIR)/'qurilmalar_data/kassa_keys'/f'{user_id}.json'


# Yordamchi bilan birga yuboriladigan (kassa_yordamchi/ dan tashqari) fayllar.
QOSHIMCHA_FAYLLAR = [('chek_print.ps1', 'sotuv/chek_print.ps1'), ('etiketka_print.ps1', 'config/etiketka_print.ps1'),
                     (brend.IKON, 'static/img/' + brend.IKON), ('versiya.txt', 'versiya.txt'),
                     # Eski yangilovchi ildizda faqat ma'lum fayllarni oladi — tarozi skripti tray_deps/ da
                     ('tray_deps/rongta_bridge.ps1', 'config/rongta_bridge.ps1')]
# v3.11 gacha bo'lgan yangilovchi faqat shu modullarni qabul qiladi; qolganlari
# unga tray_deps/ ichida yuboriladi (agent.py u yerni ham sys.path ga qo'shadi).
ESKI_MODULLAR = {'agent.py', 'tray.py', 'updater.py'}


def yordamchi_fayllari(root=None, eski=False):
    """Kassa yordamchisining kod fayllari {nom: bytes}: barcha kassa_yordamchi/*.py,
    chop skriptlari, ikonka, versiya, local_devices.py va tray_deps.

    ZIP paket, yangilanish (yangila) va o'rnatuvchi exe shu ro'yxatdan yig'iladi —
    yangi modul (masalan zaxira.py) qo'shilsa hamma joyga o'zi tushadi.
    """
    root = Path(root or settings.BASE_DIR)
    from . import qurilmalar
    files = {}
    for path in sorted((root / 'kassa_yordamchi').glob('*.py')):
        name = path.name if not eski or path.name in ESKI_MODULLAR else 'tray_deps/' + path.name
        files[name] = path.read_bytes()
    for name, source in QOSHIMCHA_FAYLLAR:
        files[name] = (root / source).read_bytes()
    code = 'import os, re, json, base64, subprocess\n_SCRIPT = ' + repr(qurilmalar._SCRIPT) + '\n'
    code += inspect.getsource(qurilmalar.sarala) + '\n' + inspect.getsource(qurilmalar.aniqlash)
    files['local_devices.py'] = code.encode('utf-8')
    deps = root / 'qurilma_drivers/kassa/tray_deps'
    for dep in deps.rglob('*'):
        if dep.is_file() and '__pycache__' not in dep.parts:
            files['tray_deps/' + dep.relative_to(deps).as_posix()] = dep.read_bytes()
    return files


def terminal_kaliti(cashier):
    """Kassirning terminal kaliti: saqlangani hali amalda bo'lsa o'sha, aks holda yangisi
    (yangisi eski kalitni bekor qiladi)."""
    token = secrets.token_hex(32)
    with transaction.atomic():
        terminal, _ = KassaTerminal.objects.get_or_create(kassir=cashier)
        keyfile = key_path(cashier.pk)
        try:
            existing = json.loads(keyfile.read_text(encoding='utf-8'))['token']
        except (OSError, ValueError, KeyError):
            existing = ''
        if existing and hmac.compare_digest(digest(existing), terminal.kalit_hash):
            return existing
        terminal.kalit_hash = digest(token)
        terminal.oxirgi_aloqa = None
        terminal.save(update_fields=['kalit_hash', 'oxirgi_aloqa'])
        keyfile.parent.mkdir(parents=True, exist_ok=True)
        temp = keyfile.with_suffix('.tmp')
        temp.write_text(json.dumps({'token': token}), encoding='utf-8')
        temp.replace(keyfile)
    return token


def kalitni_bekor_qil(cashier):
    """Parol o'zgarganda: eski kalit bazani ocholmasin. Kalit bo'lgan bo'lsa True.

    `oxirgi_aloqa` ham tozalanadi: keyingi chek navbatda qolib ketmay, darhol brauzerdan chiqadi.
    """
    bekor = KassaTerminal.objects.filter(kassir=cashier).exclude(kalit_hash='').update(
        kalit_hash='', oxirgi_aloqa=None)
    key_path(cashier.pk).unlink(missing_ok=True)
    return bool(bekor)


def sayt_manzili(request):
    # Kassa serverga sayt domeni orqali ulanadi (hostda https://domen; aks holda
    # brauzer saytni qaysi manzilda ochgan bo'lsa — o'sha)
    return f'https://{settings.HOST}' if settings.HOST else request.build_absolute_uri('/').rstrip('/')


@require_POST
def paket(request):
    """Logged-in cashier downloads only their own terminal credentials."""
    cashier=request.user
    root = Path(settings.BASE_DIR)
    runtime = root / 'qurilma_drivers/kassa/python.zip'
    if not runtime.exists():
        return HttpResponse('Kassa yordamchisi runtime fayli serverda topilmadi.', status=503)
    token = terminal_kaliti(cashier)
    data = {'url': sayt_manzili(request), 'token': token,
            'kassir': cashier.username, 'printer': ''}
    output = io.BytesIO()
    with zipfile.ZipFile(output, 'w', zipfile.ZIP_DEFLATED) as archive:
        archive.writestr('kassa.json', json.dumps(data, ensure_ascii=True))
        archive.write(runtime, 'python.zip')
        for file in ('ORNATISH.ps1', 'ORNATISH.bat', 'FOYDALANISH.txt'):
            archive.write(root / 'kassa_yordamchi' / file, file)
        for name, blob in yordamchi_fayllari(root).items():
            archive.writestr(name, blob)
    response = HttpResponse(output.getvalue(), content_type='application/zip')
    response['Content-Disposition'] = 'attachment; filename="BizaroPOS-kassa.zip"'
    response['Cache-Control'] = 'no-store'
    return response


# O'rnatuvchi exe login-parol bilan kalit oladi.
ULASH_KUTISH = 1.0          # noto'g'ri urinishdan keyin kechikish (soniya)
ULASH_LOGIN_CHEGARA = LOGIN_CHEGARA     # sayt kirishi bilan bitta hisoblagich (config/akkaunt.py)
ULASH_IP_CHEGARA = IP_CHEGARA


def ornatuvchimi(username, password):
    """O'rnatuvchi logini (bor bo'lsa) — nofaol hisob: authenticate() uni rad etadi, parol shu yerda tekshiriladi."""
    if not ORNATUVCHI_GURUH:
        return False
    user = get_user_model().objects.filter(groups__name=ORNATUVCHI_GURUH, username__iexact=username).first()
    return user is not None and user.check_password(password)


@csrf_exempt
@login_not_required
@require_POST
def ulash(request):
    """POST username+password (JSON yoki forma) → {url, token, kassir}.

    O'rnatuvchi logini bilan kalit saytning `server` akkauntiga beriladi: saytda shu
    akkaunt bilan ishlagan kassirning cheki shu kompyuter printeridan chiqadi.
    """
    if len(request.body) > 4096:
        return JsonResponse({'xato': 'So‘rov juda katta.'}, status=400)
    if request.content_type == 'application/json':
        try:
            body = json.loads(request.body)
            if not isinstance(body, dict):
                raise ValueError
        except (ValueError, UnicodeError):
            return JsonResponse({'xato': 'JSON kerak.'}, status=400)
    else:
        body = request.POST
    username, password = body.get('username'), body.get('password')
    if not isinstance(username, str) or not isinstance(password, str) or not username.strip() or not password:
        return JsonResponse({'xato': 'Login va parolni kiriting.'}, status=400)
    username = username.strip()[:150]
    urinishlar = Urinishlar(request, username, ULASH_LOGIN_CHEGARA, ULASH_IP_CHEGARA)
    kutish = urinishlar.kutish()
    if kutish:
        response = JsonResponse({'xato': kutish_matni(kutish)}, status=429)
        response['Retry-After'] = str(kutish)
        return response
    if ornatuvchimi(username, password):
        user = get_user_model().objects.filter(groups__name=SERVER_GURUH, is_active=True).order_by('pk').first()
        if user is None:
            return JsonResponse({'xato': 'Saytda faol «server» akkaunti topilmadi.'}, status=409)
    else:
        user = authenticate(request, username=username, password=password)
    if user is None or not user.is_active or mobilmi(user):     # mobil: javob noto'g'ri paroldagidek
        urinishlar.xato()
        time.sleep(ULASH_KUTISH)
        return JsonResponse({'xato': 'Login yoki parol noto‘g‘ri.'}, status=401)
    urinishlar.tozala()
    response = JsonResponse({'url': sayt_manzili(request), 'token': terminal_kaliti(user), 'kassir': user.username})
    response['Cache-Control'] = 'no-store'
    return response


def printer_yozuvi(p):
    """Yordamchi yuborgan printer yozuvi; 'holat' — printer kuzatuvi natijasi
    ({'kod': 'ok'|'oflayn'|'qogoz_yoq'|…, 'matn': '…'}), migratsiyasiz shu JSON ichida."""
    p = dict(p)
    holat = p.pop('holat', None)
    if isinstance(holat, dict) and isinstance(holat.get('kod'), str):
        p['holat'] = {'kod': holat['kod'][:20], 'matn': str(holat.get('matn', ''))[:100]}
    return p


ALOQA_YOZISH = 15   # s: ish yo'q paytda «oxirgi aloqa» shuncha vaqtda bir yoziladi (onlayn chegarasi — 60 s)


def terminal_maydonlari(data):
    """Yordamchi so'rovidagi kompyuter va printer holati — KassaTerminal maydonlari."""
    yangi = {'nom': str(data.get('nom', ''))[:100], 'printer': str(data.get('printer', ''))[:200]}
    if isinstance(data.get('qurilmalar'), list):
        yangi['qurilmalar'] = data['qurilmalar'][:100]
    if isinstance(data.get('printerlar'), list):
        yangi['printerlar'] = [printer_yozuvi(p) for p in data['printerlar'][:50]
                               if isinstance(p, dict) and isinstance(p.get('nom'), str)]
        yangi['etiketka_tayyor'] = data.get('etiketka') is True
    return yangi


def tinch_javob(terminal, data):
    """Hech narsa o'zgarmagan va navbat bo'sh bo'lsa javob, aks holda None.

    Yordamchi har soniyada so'raydi. Har safar bazaga yozilsa (SQLite'da yozuv bitta) kassaning
    o'z so'rovlari, masalan savatdagi − / +, shu yozuvni kutib qolardi.
    """
    if data.get('ack') or not terminal.oxirgi_aloqa:
        return None
    if not 0 <= (timezone.now() - terminal.oxirgi_aloqa).total_seconds() < ALOQA_YOZISH:
        return None
    if any(getattr(terminal, nom) != qiymat for nom, qiymat in terminal_maydonlari(data).items()):
        return None
    if terminal.cheklar.filter(holat='kutilmoqda').exists():
        return None
    result = {'ok': True, 'vazifa': None}
    if brend.TAROZI and isinstance(data.get('tarozi'), dict):
        from . import rongta
        tarozi = rongta.agent_tinch(data['tarozi'])
        if tarozi is None:
            return None
        result['tarozi'] = tarozi
    return result


@csrf_exempt
@login_not_required
@require_POST
def almashish(request):
    auth = request.headers.get('Authorization', '')
    if not auth.startswith('Bearer ') or len(auth) != 71:
        return JsonResponse({'xato': 'Kalit kerak.'}, status=401)
    try:
        value = digest(auth[7:])
    except UnicodeError:
        return JsonResponse({'xato': 'Kalit noto‘g‘ri.'}, status=401)
    terminal = faol_terminallar().filter(kalit_hash=value).first()
    if not terminal or not hmac.compare_digest(terminal.kalit_hash, value):
        return JsonResponse({'xato': 'Kalit bekor qilingan. Paketni qayta yuklang.'}, status=401)
    if len(request.body) > 262144:
        return JsonResponse({'xato': 'Javob juda katta.'}, status=400)
    try:
        data = json.loads(request.body)
        if not isinstance(data, dict):
            raise ValueError
    except (ValueError, UnicodeError):
        return JsonResponse({'xato': 'JSON kerak.'}, status=400)
    # Yordamchi har soniyada so'raydi: soat 9:00 da kursni shu uyg'otadi, o'zi kutmaydi
    from ombor.markaziy_bank import kunlik_yangila
    kunlik_yangila()
    tinch = tinch_javob(terminal, data)
    if tinch is not None:
        return JsonResponse(tinch)
    with transaction.atomic():
        terminal = KassaTerminal.objects.select_for_update().get(pk=terminal.pk)
        # A package download may revoke a token during an outstanding request.
        if not hmac.compare_digest(terminal.kalit_hash, value):
            return JsonResponse({'xato': 'Kalit bekor qilingan.'}, status=401)
        terminal.oxirgi_aloqa = timezone.now()
        for nom, qiymat in terminal_maydonlari(data).items():
            setattr(terminal, nom, qiymat)
        terminal.save()
        if data.get('ack'):
            ack = data['ack']
            if not isinstance(ack, dict):
                return JsonResponse({'xato': 'ACK noto‘g‘ri.'}, status=400)
            job = get_object_or_404(ChekVazifa, pk=ack.get('id'), terminal=terminal)
            # Kechikkan javob ham olinadi: «yetib bormadi» deb belgilangani aslida chiqqan bo'lishi mumkin
            kutilgan = job.holat == 'yuborildi' or (job.holat == 'xato' and job.xato == YETIB_BORMADI)
            if kutilgan and hmac.compare_digest(job.claim, str(ack.get('claim', ''))):
                job.holat = 'tayyor' if ack.get('ok') is True else 'xato'
                job.xato = str(ack.get('xato', ''))[:300]
                job.save(update_fields=['holat', 'xato'])
                # PDF kirimning yuzlab yorlig'i birma-bir chiqadi: navbat yurib turgan ekan, kutayotganlari
                # eskirmasin (muddat navbatga qo'yilgandan emas, oxirgi chiqqanidan sanaladi).
                terminal.cheklar.filter(holat='kutilmoqda', malumot__partiya__isnull=False).update(
                    yaratilgan=timezone.now())
        elif data.get('tayyor') is True:
            yoqolganini_belgila(terminal)       # yordamchining qo'lida vazifa yo'q
        # Printer yo'q paytda yig'ilib qolgan vazifalar printer ulanishi bilan
        # ketma-ket chiqib ketmasin: eskirgani o'zi chop etilmaydi.
        from datetime import timedelta
        chegara = timezone.now() - timedelta(seconds=settings.CHEK_NAVBAT_MUDDATI)
        terminal.cheklar.filter(holat='kutilmoqda', yaratilgan__lt=chegara).update(
            holat='xato', xato=ESKIRGAN)
        result = {'ok': True, 'vazifa': None}
        if brend.TAROZI and isinstance(data.get('tarozi'), dict):
            # Sayt hostda bo'lsa Rongta tarozisi bilan shu yordamchi ishlaydi (config/rongta.py)
            from . import rongta
            try:
                result['tarozi'] = rongta.agent_almashish(terminal, data['tarozi'])
            except (OSError, ValueError, TypeError, KeyError):
                import logging
                logging.getLogger(__name__).exception('Tarozi almashuvi')
        if data.get('tayyor') is True and (terminal.printer or terminal.etiketka_tayyor):
            jobs = terminal.cheklar.filter(holat='kutilmoqda')
            cheklar = jobs.filter(Q(malumot__kind__isnull=True) | ~Q(malumot__kind='etiketka'))
            if data.get('etiketka') is not True:
                jobs = cheklar
            if not terminal.printer:
                jobs = jobs.filter(malumot__kind='etiketka')
            # Chek birinchi: ko'p yorliq navbatda tursa ham xaridor kutib qolmasin
            job = (cheklar.order_by('pk').first() if terminal.printer else None) or jobs.order_by('pk').first()
            if job:
                job.holat = 'yuborildi'
                job.claim = yangi_belgi()
                job.save(update_fields=['holat', 'claim'])
                result['vazifa'] = {'id': job.pk, 'claim': job.claim, 'data': job.malumot}
        return JsonResponse(result)

@csrf_exempt
@login_not_required
@require_POST
def yangila(request):
    """Code-only update; existing terminal token and configuration are preserved."""
    auth=request.headers.get('Authorization','')
    try:
        terminal=faol_terminallar().filter(kalit_hash=digest(auth[7:])).first() if auth.startswith('Bearer ') and len(auth)==71 else None
    except UnicodeError:
        terminal=None
    if not terminal:return JsonResponse({'xato':'Yordamchi kaliti noto‘g‘ri.'},status=401)
    # Yangi yangilovchi «X-Yordamchi: 2» yuboradi; eskisiga mos tarkib beriladi.
    files=yordamchi_fayllari(eski=request.headers.get('X-Yordamchi')!='2')
    manifest={'files':{name:hashlib.sha256(data).hexdigest() for name,data in files.items()}}
    output=io.BytesIO()
    with zipfile.ZipFile(output,'w',zipfile.ZIP_DEFLATED) as archive:
        for name,data in files.items():archive.writestr(name,data)
        archive.writestr('manifest.json',json.dumps(manifest))
    response=HttpResponse(output.getvalue(),content_type='application/zip')
    response['Cache-Control']='no-store'
    return response
