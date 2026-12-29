"""Sonlarni odam o'qiydigan ko'rinishga keltiruvchi filtrlar."""
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

from django import template

from ombor.hisob import qator_puli

register = template.Library()


def _decimalga(qiymat):
    try:
        return Decimal(str(qiymat).replace(" ", "").replace(",", "."))
    except (InvalidOperation, TypeError, ValueError):
        return None


@register.filter
def pul(qiymat):
    """550000 -> '550 000'. Butun songa yaxlitlanadi."""
    son = _decimalga(qiymat)
    if son is None:
        return qiymat
    return f"{son.quantize(Decimal('1'), rounding=ROUND_HALF_UP):,f}".replace(",", " ")


@register.filter
def narxi(mahsulot):
    """Tovar narxini o'z valyutasida yozadi: «45 000 so'm» yoki «12,5 $».

    Narx yozilmagan bo'lsa bo'sh matn — ro'yxatda chiziqcha ko'rinadi.
    """
    if not getattr(mahsulot, "narx", None):
        return ""
    if mahsulot.dollarmi:
        return f"{tekis(mahsulot.narx)} $"
    return f"{pul(mahsulot.narx)} so'm"


def _qator_pul(summa, valyuta):
    if valyuta == "dollar":
        return f"{tekis(summa)} $"
    return f"{pul(summa)} so'm"


@register.filter
def qaytish(qator):
    """Qisman qaytgan qator holati: «10 qop qaytdi, mijozda 10 qop qoldi»."""
    if not qator.qaytarilgan:
        return ""
    b = qator.birlik
    if qator.qolgan_miqdor <= 0:
        return f"hammasi qaytdi ({tekis(qator.qaytarilgan)} {b})"
    return f"{tekis(qator.qaytarilgan)} {b} qaytdi, mijozda {tekis(qator.qolgan_miqdor)} {b} qoldi"


@register.filter
def qator_narxi(qator):
    """Savat qatoridagi bitta tovar narxi (qatorga yozilgan narx, o'z valyutasida)."""
    if qator.narx is None:
        return ""
    return _qator_pul(qator.narx, qator.valyuta)


@register.filter
def qator_summasi(qator):
    """Narx × miqdor, yaxlitlangan (ombor/hisob.py)."""
    if qator.narx is None:
        return ""
    return _qator_pul(qator_puli(qator), qator.valyuta)


@register.filter
def tekis(qiymat):
    """Miqdorni o'qishga qulay qiladi: 120.000 -> '120', 5000 -> '5 000', 2.500 -> '2,5'.

    Kasr vergul bilan — saytning qolgan joyi (JS hisoblari) ham shunday
    ko'rsatadi, ikki xil belgi chalkashtirmasin.
    """
    son = _decimalga(qiymat)
    if son is None:
        return qiymat
    if son == son.to_integral_value():
        return f"{son.to_integral_value():,f}".replace(",", " ")
    butun, _, kasr = f"{son.normalize():f}".partition(".")
    manfiy = butun.startswith("-")
    butun = f"{abs(int(butun)):,}".replace(",", " ")
    if manfiy:
        butun = "-" + butun
    return f"{butun},{kasr}" if kasr else butun
