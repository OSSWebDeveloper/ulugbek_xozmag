"""Ombor jurnalini (PDF kirim: nima kirdi, nima tashlab ketildi) shu kompyuterga yozib boradi.

Fayllar: «Documents\\Xozmag_loglar\\ombor_YYYY-MM.log» — har oyga bitta, o'chirilmaydi.
Sayt bilan har 5 daqiqada solishtiriladi; kompyuter o'chiq turgan bo'lsa, yoqilganda
o'tkazib yuborilgan yozuvlarning hammasi olinadi. agent.main() dan chaqiriladi.
"""
import json
import logging
import os
from pathlib import Path
import re
import threading
import urllib.request

import zaxira

ORALIQ = 300
YOL = '/qurilmalar/kassa-agent/jurnal/'
HOLAT = '.holat.json'


def log_papka():
    return zaxira.documents_papka() / 'Xozmag_loglar'


def _holat(papka):
    try:
        data = json.loads((papka / HOLAT).read_text(encoding='utf-8'))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _sorov(config, keyin):
    request = urllib.request.Request(config['url'].rstrip('/') + YOL,
        json.dumps({'keyin': keyin}).encode('ascii'),
        {'Content-Type': 'application/json', 'Authorization': 'Bearer ' + config['token']})
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with opener.open(request, timeout=30) as response:
        return json.loads(response.read(4_000_000))


def ol(config, papka=None):
    """Yangi yozuvlarni faylga qo'shadi, sonini qaytaradi."""
    papka = Path(papka) if papka else log_papka()
    papka.mkdir(parents=True, exist_ok=True)
    sayt, jami = config['url'].rstrip('/'), 0
    # Bir kompyuterda kassa va server yordamchisi birga bo'lsa, yozuv ikki marta tushmasin
    with zaxira.kompyuter_qulfi(60_000, 'Local\\XozmagJurnal'):
        holat = _holat(papka)
        while True:
            javob = _sorov(config, int(holat.get(sayt, 0)))
            oylar = {}
            for y in javob['yozuvlar']:
                if not re.fullmatch(r'\d{4}-\d{2}', y['oy']):
                    raise ValueError('Jurnal javobi noto‘g‘ri')
                oylar.setdefault(y['oy'], []).append(' '.join(str(y['satr']).splitlines()))
            for oy, satrlar in oylar.items():
                with open(papka / f'ombor_{oy}.log', 'a', encoding='utf-8') as f:
                    f.write('\n'.join(satrlar) + '\n')
            if holat.get(sayt) != javob['oxirgi']:
                holat[sayt] = javob['oxirgi']
                tmp = papka / (HOLAT + '.tmp')
                tmp.write_text(json.dumps(holat), encoding='utf-8')
                os.replace(tmp, papka / HOLAT)
            jami += len(javob['yozuvlar'])
            if not javob['yana']:
                return jami


def ishla(config, stop, papka=None):
    xato = ''
    while not stop.is_set():
        try:
            soni = ol(config, papka)
            if soni:
                logging.info('Ombor jurnali: %d ta yangi yozuv', soni)
            xato = ''
        except Exception as e:      # internet yo'q bo'lsa kassa.log har 5 daqiqada to'lmasin
            if str(e) != xato:
                xato = str(e)
                logging.warning('Ombor jurnali olinmadi: %s', e)
        stop.wait(ORALIQ)


def boshla(config, stop):
    threading.Thread(target=ishla, args=(config, stop), name='jurnal', daemon=True).start()
