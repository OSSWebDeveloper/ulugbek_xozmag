"""Kassa summalari: qatorga yozilgan sotish narxi × miqdor, valyutalar alohida.

Qoida hamma joyda bitta (savat, bosma chek, static/js/kassa_qadam.js): avval qator yaxlitlanadi —
so'm butunga, dollar sentgacha — keyin qo'shiladi. Shunda «Jami» ko'rinib turgan qatorlar
yig'indisiga har doim teng chiqadi.
"""
from decimal import Decimal, ROUND_HALF_UP

XONA = {'som': Decimal('1'), 'dollar': Decimal('.01')}


def qator_puli(row):
    """Bitta qatorning yaxlitlangan summasi (narxi yozilgan bo'lsin)."""
    return (row.narx * row.miqdor).quantize(XONA[row.valyuta], rounding=ROUND_HALF_UP)


def hisobla(qatorlar):
    totals = {'som': Decimal(0), 'dollar': Decimal(0)}
    missing = 0
    count = 0
    for row in qatorlar:
        count += 1
        if row.narx is None or row.valyuta not in totals:
            missing += 1
        else:
            totals[row.valyuta] += qator_puli(row)
    # Narxsiz tovar bor bo'lsa qisman summani to'liq jami sifatida ko'rsatmaymiz.
    return {**totals, 'toliq': bool(count) and not missing, 'narxsiz': missing}
