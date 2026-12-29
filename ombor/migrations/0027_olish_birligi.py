"""Excel orqali ko'chirishda yo'qolgan «Olish birligi» (1 pachka = 27 kg) qaytariladi.

Ro'yxat — pachka_0027.json: [kod, nom va sotuv birligi izi, olish birligi, nechta]. Kodi, nomi va
birligi mos kelgan, olish birligi hali bo'sh tovargagina yoziladi: boshqa do'konda shu kodda boshqa
tovar turadi. Narx va qoldiqqa tegilmaydi.
"""
import hashlib
import json
from decimal import Decimal
from pathlib import Path

from django.db import migrations

ROYXAT = Path(__file__).with_name("pachka_0027.json")


def izi(nom, birlik):
    return hashlib.sha256(f"{' '.join(nom.lower().split())}|{birlik}".encode()).hexdigest()[:12]


def yoz(apps, schema_editor):
    Mahsulot = apps.get_model("ombor", "Mahsulot")
    royxat = {kod: q for kod, *q in json.loads(ROYXAT.read_text(encoding="utf-8"))}
    ozgargan = []
    for m in Mahsulot.objects.filter(olish_birligi=""):
        iz, birlik, soni = royxat.get(m.kod, (None, None, None))
        if iz == izi(m.nom, m.birlik) and birlik != m.birlik:
            m.olish_birligi, m.olish_miqdori = birlik, Decimal(soni)
            ozgargan.append(m)
    Mahsulot.objects.bulk_update(ozgargan, ["olish_birligi", "olish_miqdori"], batch_size=200)


class Migration(migrations.Migration):

    dependencies = [("ombor", "0026_harakat_kalit")]

    operations = [migrations.RunPython(yoz, migrations.RunPython.noop)]
