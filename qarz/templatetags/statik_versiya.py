# -*- coding: utf-8 -*-
"""CSS/JS fayllari o'zgarganda brauzer keshini avtomatik yangilash.

`{% statik 'css/uslub.css' %}` -> `/s/css/uslub.css?v=3f2a91c07b`
Oxiridagi belgi — fayl mazmunining xeshi (saytni qayta joylash uni o'zgartirmaydi). Fayl o'zgarmasa manzil ham
o'zgarmaydi, ya'ni kesh o'z ishini qilaveradi. Dastur yangilangandan keyin
mijoz brauzeri eski uslub yoki eski skriptni ushlab qolmaydi.
"""
import hashlib
import os
from functools import lru_cache

from django import template
from django.conf import settings
from django.templatetags.static import static
from django.urls import reverse

register = template.Library()


@lru_cache(maxsize=256)
def _xesh(toliq, ozgargan):
    with open(toliq, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()[:10]


@register.simple_tag
def statik(yol):
    toliq = os.path.join(str(settings.STATICFILES_DIRS[0]), *yol.split("/"))
    if os.path.exists(toliq):
        return f"{reverse('statik', args=[yol])}?v={_xesh(toliq, os.path.getmtime(toliq))}"
    return static(yol)
