"""Xabarni kim yubora oladi, kimga ko'rinadi va qaysilari hali o'qilmagan."""
from django.db.models import Count, Exists, OuterRef, Window
from django.db.models.functions import Substr
from django.utils import timezone

from qarz.management.commands.standart_akkauntlar import SERVER_GURUH

from .models import Oqilgan, Xabar

MOBIL_GURUH = "Xozmag-mobil"

OYNACHA = 5             # qo'ng'iroq javobida ko'pi bilan shuncha xabar matni bo'ladi
MATN_BOSHI = 300        # oynachada matnning boshi; to'lig'i ro'yxatda
SEANS_KALITI = "yuborgan_xabarlari"


def mobilmi(user):
    return user.groups.filter(name=MOBIL_GURUH).exists()


def xabar_yubora_oladi(user):
    """Faqat sayt egasi: asosiy (server) hisob yoki superuser."""
    if not user.is_authenticated or mobilmi(user):
        return False
    return user.is_superuser or user.groups.filter(name=SERVER_GURUH).exists()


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
        "soni": qatorlar[0]["soni"] if qatorlar else 0,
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
