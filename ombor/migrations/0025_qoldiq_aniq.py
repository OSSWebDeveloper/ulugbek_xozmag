"""Qoldiqlardagi suzuvchi nuqta xatosi tozalanadi: 0,19999999999999998 -> 0,2.

Oldin sotuv `qoldiq - miqdor` ni SQLite'ning o'zida hisoblardi (ombor/xizmat.py, qoldiqni_ozgartir).
"""
from django.db import migrations


class Migration(migrations.Migration):

    dependencies = [
        ("ombor", "0024_omboryangilanish_eskirgan"),
    ]

    operations = [
        migrations.RunSQL("UPDATE ombor_mahsulot SET qoldiq = ROUND(qoldiq, 3) WHERE qoldiq <> ROUND(qoldiq, 3)",
                          migrations.RunSQL.noop),
    ]
