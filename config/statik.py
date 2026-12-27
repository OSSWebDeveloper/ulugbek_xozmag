"""CSS, JS va rasmlar: brauzer bir marta oladi, o'zgarmaguncha qayta so'ramaydi.

PythonAnywhere'ning `/static/` xizmati kesh muddatini aytmaydi, shuning uchun kassa har sahifada 14 ta
faylni «o'zgardimi?» deb qayta so'rardi — uzoqdagi serverga bir necha borib-kelish. Manzildagi `?v=` —
fayl mazmunining xeshi (`statik` shablon tegi): mazmun o'zgarsa manzil ham o'zgaradi, muddat bir yil bo'la oladi.
"""
from django.conf import settings
from django.contrib.auth.decorators import login_not_required
from django.views.decorators.http import require_safe
from django.views.static import serve


@login_not_required
@require_safe
def fayl(request, yol):
    request.fon_sorovi = True       # seans yozilmaydi (xabar/middleware.py)
    javob = serve(request, yol, document_root=settings.STATICFILES_DIRS[0])
    # Versiyasiz so'raladiganlari ham bor: CSS ichidagi rasmlar
    javob["Cache-Control"] = "public, max-age=31536000, immutable" if request.GET.get("v") else "public, max-age=86400"
    return javob
