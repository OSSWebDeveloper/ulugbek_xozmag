"""Telefon ekraniga mos son ko'rinishlari."""
from decimal import ROUND_HALF_UP, Decimal

from django import template

from ombor.models import Valyuta
from qarz.templatetags.xozmag import pul, tekis

register = template.Library()

SENT = Decimal("0.01")


@register.filter
def dollar(summa):
    """1234.5 -> '1 234,5' (sentgacha)."""
    return tekis(Decimal(summa).quantize(SENT, rounding=ROUND_HALF_UP))


@register.filter
def qisqa(summa):
    """Grafik ustidagi tor joy uchun: 12 400 000 -> '12,4 mln'."""
    summa = Decimal(summa)
    for chegara, nom in ((10 ** 9, "mlrd"), (10 ** 6, "mln"), (10 ** 3, "ming")):
        if abs(summa) >= chegara:
            son = summa / chegara
            kasr = Decimal("1") if abs(son) >= 100 else Decimal("0.1")
            return f"{tekis(son.quantize(kasr, rounding=ROUND_HALF_UP))} {nom}"
    return pul(summa)


@register.filter
def mayda(son):
    """Juda kichik pul ham «0» bo'lib qolmasin: 0.00083 -> '0,0008', 10.44 -> '10,4', 1234.5 -> '1 235'."""
    son = Decimal(son)
    kasr = next((k for c, k in ((100, "1"), (10, "0.1"), (1, "0.01")) if abs(son) >= c), "0.0001")
    return tekis(son.quantize(Decimal(kasr), rounding=ROUND_HALF_UP))


@register.filter
def kelishi(m):
    """Kelish narxi o'z valyutasida; yozilmagan bo'lsa bo'sh matn."""
    if m.kelish_narxi is None:
        return ""
    if (m.kelish_valyutasi or m.valyuta) == Valyuta.DOLLAR:
        return f"{tekis(m.kelish_narxi)} $"
    return f"{pul(m.kelish_narxi)} so'm"


@register.filter
def ai_pul(narx, kurs):
    """AI xarajati dollarda yoziladi; kurs ma'lum bo'lsa so'mda ko'rsatiladi."""
    if narx is None:
        return "—"
    return f"{mayda(narx * kurs)} so'm" if kurs else f"{mayda(narx)} $"
