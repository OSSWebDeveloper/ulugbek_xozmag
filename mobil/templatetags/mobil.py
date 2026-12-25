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
def kelishi(m):
    """Kelish narxi o'z valyutasida; yozilmagan bo'lsa bo'sh matn."""
    if m.kelish_narxi is None:
        return ""
    if (m.kelish_valyutasi or m.valyuta) == Valyuta.DOLLAR:
        return f"{tekis(m.kelish_narxi)} $"
    return f"{pul(m.kelish_narxi)} so'm"
