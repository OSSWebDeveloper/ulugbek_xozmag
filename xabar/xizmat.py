"""Xabarni kim yubora oladi, kimga ko'rinadi va qaysilari hali o'qilmagan."""
from django.db.models import Count, Exists, OuterRef, Window
from django.db.models.functions import Substr
from django.utils import timezone

from config.akkaunt import (MOBIL_GURUH, SERVER_GURUH, mobil_boshqara_oladi, mobilmi,  # noqa: F401
                            standart_parolmi)

from .models import Oqilgan, Xabar

OYNACHA = 5             # qo'ng'iroq javobida ko'pi bilan shuncha xabar matni bo'ladi
MATN_BOSHI = 300        # oynachada matnning boshi; to'lig'i ro'yxatda
SEANS_KALITI = "yuborgan_xabarlari"


def xabar_yubora_oladi(user):
    """Faqat sayt egasi: asosiy (server) hisob yoki superuser."""
    return user.is_authenticated and mobil_boshqara_oladi(user)


def korinadigan(user, mobil):
    return Xabar.objects.filter(faol=True, kimga__in=(Xabar.HAMMA, Xabar.MOBIL if mobil else Xabar.DOKON))


def oqilmagan(request, mobil):
    """Shu foydalanuvchi hali ko'rmagan xabarlar.

    * hisob ochilishidan oldingi xabarlar yangi hisoblanmaydi;
    * xabarni yozgan brauzerning o'ziga u qaytib kelmaydi. Seans bo'yicha, hisob bo'yicha emas:
      do'kon kompyuteri ham o'sha `server` logini bilan ishlashi mumkin, unga xabar yetishi kerak.
    """
    user = request.user
    return (korinadigan(user, mobil)
            .filter(~Exists(Oqilgan.objects.filter(xabar=OuterRef("pk"), user=user)), vaqt__gte=user.date_joined)
            .exclude(pk__in=request.session.get(SEANS_KALITI, [])))


def holat(request):
    """Qo'ng'iroq uchun: nechta o'qilmagan va eng muhimlari. Bittagina so'rov (va guruhni bilish uchun yana bitta)."""
    qatorlar = list(oqilmagan(request, mobilmi(request.user))
                    .annotate(boshi=Substr("matn", 1, MATN_BOSHI + 1), soni=Window(Count("pk")))
                    .order_by("daraja", "-pk").values("pk", "sarlavha", "boshi", "daraja", "vaqt", "soni")[:OYNACHA])
    return {
        # Standart parol ogohi faqat raqamda va ro'yxatda: oynacha bo'lib kassaga xalaqit bermaydi
        "soni": (qatorlar[0]["soni"] if qatorlar else 0) + standart_parolmi(request),
        "yangi": [{
            "id": x["pk"],
            # Baza zaxiradan tiklansa raqamlar qaytadan boshlanadi — brauzer vaqti bilan birga eslab qoladi
            "belgi": f"{x['pk']}-{int(x['vaqt'].timestamp())}",
            "sarlavha": x["sarlavha"],
            "matn": x["boshi"] if len(x["boshi"]) <= MATN_BOSHI else x["boshi"][:MATN_BOSHI].rstrip() + "…",
            "muhim": x["daraja"] == Xabar.MUHIM,
            "vaqt": timezone.localtime(x["vaqt"]).strftime("%d.%m %H:%M"),
        } for x in qatorlar],
    }
