# -*- coding: utf-8 -*-
"""Har bir sahifaga qo'shiladigan umumiy qiymatlar.

Hozircha bittasi — dastur versiyasi. U yon menyu pastida ko'rinib turadi:
mijoz «qaysi versiya ishlayapti?» deganda aytishi oson bo'ladi.

Fayl har safar o'qiladi (o'zgargan bo'lsagina), chunki `versiya.py` bilan
yangilangandan keyin sayt qayta ishga tushirilmasa ham to'g'ri raqam
ko'rinishi kerak.
"""
from django.conf import settings

from . import brend

_xotira = {"vaqt": None, "qiymat": None}


def _oqi():
    yol = getattr(settings, "VERSIYA_FAYL", None)
    if yol is None or not yol.exists():
        return getattr(settings, "VERSIYA", "")
    vaqt = yol.stat().st_mtime
    if _xotira["vaqt"] != vaqt:
        _xotira["vaqt"] = vaqt
        _xotira["qiymat"] = yol.read_text(encoding="utf-8").strip()
    return _xotira["qiymat"]


def _ombor_ogohlar(request):
    """PDF kirimda tashlab ketilgan tovarlar: shu xodim hali ko'rmagan, oxirgi 3 kunlik."""
    from datetime import timedelta
    from django.utils import timezone
    from ombor.models import OmborJurnal
    user = getattr(request, "user", None)
    if user is None or not user.is_authenticated:
        return []
    guruh = {}
    for j in (OmborJurnal.objects.filter(daraja=OmborJurnal.OGOH, nakladnoy__isnull=False,
                                         vaqt__gte=timezone.now() - timedelta(days=3))
              .exclude(korganlar=user).order_by("-nakladnoy", "id")[:100]):
        o = guruh.setdefault(j.nakladnoy_id, {"pk": j.nakladnoy_id, "hujjat": j.hujjat, "matnlar": []})
        o["matnlar"].append(j.matn)
    return list(guruh.values())[:3]


def versiya(request):
    from django.utils.functional import SimpleLazyObject
    from sotuv.chek import mahalliymi
    # Brauzerdan chiqariladigan chek: faqat base.html so'raganda va bir marta
    # olinadi — sahifa yangilansa chek ikkinchi marta chiqmaydi.
    chek = SimpleLazyObject(lambda: request.session.pop("brauzer_chek", None)
                            if hasattr(request, "session") else None)
    return {"versiya": _oqi(), "brend": brend, "lokal": settings.LOKAL, "server_kompyuteri": mahalliymi(request), "brauzer_chek": chek,
            "ombor_ogohlar": SimpleLazyObject(lambda: _ombor_ogohlar(request))}
