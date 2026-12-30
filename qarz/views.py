"""Qarz daftari ko'rinishlari."""
from decimal import Decimal

from django.contrib import messages
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.cache import add_never_cache_headers

from ombor import chegirma
from ombor.models import Mahsulot
from ombor.models import HarakatTuri, Valyuta
from ombor.xizmat import (DOLLAR_CHEGARA, OmborXatosi, hujjatga_qosh, oxirgi_kurs, oyna_tovarlari,
                          pulga, qaytar, qaytarish_ogohi, qaytarish_takrormi, qaytarishni_oqi, songa,
                          summalarni_oqi)

from . import yangi_yil
from .forms import QarzdorForm, TolovForm
from .models import Hudud, Qarz, QarzQator, Qarzdor, Tolov, balansli
from .templatetags.xozmag import qaytish, tekis
from config.kassa import hujjat
from ombor.xizmat import hujjatni_ayir
from django.db import transaction
from django.db.models import Max



SOM = "so'm"


def pul_matn(son):
    """550000 -> '550 000'. Xabarlarda o'qishga qulay bo'lsin."""
    return f"{son:,.0f}".replace(",", " ")


def valyuta_matni(son, dollarmi):
    """Dollar sentigacha yoziladi: 5,5 $ qarz «6» bo'lib ko'rinmasin."""
    return tekis(son) if dollarmi else pul_matn(son)


def yopiq_hujjat(request, qarz):
    """Yakunlangan qarz hujjatiga tovar qo'shilmaydi va u qayta yakunlanmaydi.

    «Orqaga» tugmasi yopilgan hujjatning kassa ekranini qaytarib beradi,
    «Yakunlash» ikki marta bosilishi ham mumkin — shunda oldindan to'lov
    ikki marta yozilib, ombordan ortiqcha tovar ayrilardi. Hujjat ochiq
    bo'lsa None, yopiq bo'lsa qarzdor kartasiga yo'naltirish qaytaradi.
    """
    if not qarz.yakunlangan:
        return None
    messages.info(request, f"Hujjat #{qarz.pk} yakunlangan — uni endi o'zgartirib bo'lmaydi.")
    return redirect("qarz:qarzdor_karta", pk=qarz.qarzdor_id)


def boshlash(request):
    """Bosh sahifa: eski qarzdormi yoki yangi qarzdormi?"""
    bezak = yangi_yil.bezak()
    javob = render(request, "qarz/boshlash.html", {"yangi_yil": bezak})
    if bezak:       # «Orqaga» bosilganda taymer keshdagi eski vaqtdan boshlanmasin
        add_never_cache_headers(javob)
    return javob


def hudud_kartalari():
    """Har bir hudud uchun qarzdorlar soni va umumiy qarz.

    Qarzdorlar sahifasida ham, «Oldin qarz olgan» qidiruvida ham
    bir xil tugmalar chiqadi.
    """
    bosh = (0, Decimal("0"), Decimal("0"))
    yigindi = {}
    for q in balansli(Qarzdor.objects.all()):
        son, balans, dollar = yigindi.get(q.hudud_id, bosh)
        yigindi[q.hudud_id] = (son + 1, balans + q.balans, dollar + q.balans_dollar)
    return [
        {"hudud": h, "soni": yigindi.get(h.pk, bosh)[0],
         "balans": yigindi.get(h.pk, bosh)[1], "balans_dollar": yigindi.get(h.pk, bosh)[2]}
        for h in Hudud.objects.all()
    ]

def qidirish(request):
    """Eski qarzdorni topish.

    Ikki yo'l: butun ro'yxatni ochish yoki hududni tanlab o'sha hududning
    qarzdorlarini ko'rish — qarzdorlar bo'limidagi ketma-ketlikning o'zi.
    """
    hudud_id = request.GET.get("hudud", "")
    korinish = request.GET.get("korinish", "")

    if hudud_id:
        korinish = "royxat"
    elif korinish not in ("royxat", "hududlar"):
        korinish = "tanlov"

    hudud = None
    qarzdorlar = []
    kartalar = []

    if korinish == "royxat":
        tanlangan = Qarzdor.objects.select_related("hudud")
        if hudud_id:
            hudud = get_object_or_404(Hudud, pk=hudud_id)
            tanlangan = tanlangan.filter(hudud=hudud)
        qarzdorlar = sorted(balansli(tanlangan), key=lambda q: (q.balans, q.balans_dollar), reverse=True)
    elif korinish == "hududlar":
        kartalar = hudud_kartalari()

    return render(request, "qarz/qidirish.html", {
        "korinish": korinish,
        "qarzdorlar": qarzdorlar,
        "hudud": hudud,
        "hudud_kartalari": kartalar,
    })


def yangi_qarzdor(request):
    """Yangi qarzdor qo'shish formasi."""
    if request.method == "POST":
        form = QarzdorForm(request.POST)
        if form.is_valid():
            qarzdor = form.save()
            messages.success(request, f"{qarzdor.toliq_ism} qo'shildi.")
            # Yaratilgandan keyin darrov qarz qo'shish sahifasiga o'tadi
            return redirect("qarz:qarz_boshlash", qarzdor_pk=qarzdor.pk)
    else:
        form = QarzdorForm()
    return render(request, "qarz/yangi_qarzdor.html", {"form": form})


def qarzdor_json(request):
    """Yangi qarzdorni oynachadan qo'shadi — sahifa almashmaydi.

    Naqd sotuvda pul yetmay qolganda kassir chekni tashlab boshqa sahifaga
    o'tolmaydi: mijoz qarshisida turibdi. Shuning uchun qarzdor o'sha
    oynachaning o'zida yaratiladi va darrov tanlanadi.
    """
    if request.method != "POST":
        return JsonResponse({"ok": False, "xato": "Faqat POST."}, status=405)

    form = QarzdorForm(request.POST)
    if not form.is_valid():
        # Maydon nomi bilan birinchi xatosi — oynachada o'sha maydon tagida chiqadi
        xatolar = {maydon: xato[0] for maydon, xato in form.errors.items()}
        return JsonResponse({"ok": False, "xatolar": xatolar})

    qarzdor = form.save()
    return JsonResponse({
        "ok": True,
        "id": qarzdor.pk,
        "nom": qarzdor.toliq_ism,
        "hudud": qarzdor.hudud.nom,
        "telefon": qarzdor.telefon,
    })


def qarzdor_karta(request, pk):
    """Qarzdorning kartochkasi: qarzlari, to'lovlari, balansi."""
    qarzdor = get_object_or_404(Qarzdor.objects.select_related("hudud"), pk=pk)
    return render(request, "qarz/qarzdor_karta.html", {
        "qarzdor": qarzdor,
        # Chekdan qolgan qarzning tovarlari chekda turadi — ular ham kerak
        "qarzlar": qarzdor.qarzlar.select_related("sotuv").prefetch_related(
            "qatorlar__mahsulot", "sotuv__qatorlar__mahsulot"),
        "tolovlar": qarzdor.tolovlar.all()[:20],
        "tolov_form": TolovForm(),
    })


def qarzdor_tahrir(request, pk):
    """Qarzdor ma'lumotlarini tahrirlash."""
    qarzdor = get_object_or_404(Qarzdor, pk=pk)
    if request.method == "POST":
        form = QarzdorForm(request.POST, instance=qarzdor)
        if form.is_valid():
            form.save()
            messages.success(request, "Ma'lumot saqlandi.")
            return redirect("qarz:qarzdor_karta", pk=qarzdor.pk)
    else:
        form = QarzdorForm(instance=qarzdor)
    return render(request, "qarz/yangi_qarzdor.html",
                  {"form": form, "tahrir": True, "qarzdor": qarzdor})


@transaction.atomic
def qarz_boshlash(request, qarzdor_pk):
    """Qarzdor uchun yangi (yoki tugallanmagan) qarz hujjatini ochadi."""
    qarzdor = get_object_or_404(Qarzdor, pk=qarzdor_pk)
    qarz = qarzdor.qarzlar.filter(kassir=request.user, yakunlangan=False).first()
    if qarz is None:
        qarz = Qarz.objects.create(qarzdor=qarzdor, kassir=request.user)
    return redirect("qarz:qarz_tahrir", pk=qarz.pk)


def qarz_tahrir(request, pk):
    """Qarz qo'shish sahifasi (kassa ko'rinishi)."""
    qarz = hujjat(request, Qarz, pk)
    yopiq = yopiq_hujjat(request, qarz)
    if yopiq:
        return yopiq
    mahsulotlar = oyna_tovarlari()
    from ombor.hisob import hisobla
    qatorlar = list(qarz.qatorlar.select_related('mahsulot'))
    return render(request, "qarz/qarz_tahrir.html", {
        "qarz": qarz,
        "qarzdor": qarz.qarzdor,
        "qatorlar": qatorlar,
        "auto_hisob": hisobla(qatorlar),
        "mahsulotlar": mahsulotlar,
        "qator_manzili": reverse("qarz:qator_qoshish", args=[qarz.pk]),
        "yakun_manzili": reverse("qarz:qarz_yakunlash", args=[qarz.pk]),
        "oxirgi_kurs": oxirgi_kurs(),
        # Shu hujjatdan oldingi qarzi (hozir yozilayotgani hisobga olinmaydi)
        "oldingi_qarz": qarz.qarzdor.balans - qarz.jami,
        "oldingi_qarz_dollar": qarz.qarzdor.balans_dollar - qarz.jami_dollar,
        "yangi_qator": request.session.pop("qarz_yangi_qator", None),
    })


@transaction.atomic
def qator_qoshish(request, pk):
    """Qarz savatiga tovar qo'shadi; ombor yakunlashda ayiriladi."""
    qarz = hujjat(request, Qarz, pk)
    if request.method != "POST":
        return redirect("qarz:qarz_tahrir", pk=qarz.pk)
    yopiq = yopiq_hujjat(request, qarz)
    if yopiq:
        return yopiq

    mahsulot = get_object_or_404(Mahsulot, pk=request.POST.get("mahsulot"))
    miqdor, xato = songa(request.POST.get("miqdor"), "Miqdor")
    if xato:
        messages.error(request, xato)
        return redirect("qarz:qarz_tahrir", pk=qarz.pk)
    try:
        qator = hujjatga_qosh(qarz.qatorlar, mahsulot, miqdor,
                              f"Qarz #{qarz.pk} - {qarz.qarzdor.toliq_ism}")
    except OmborXatosi as xato:
        messages.error(request, str(xato))
        return redirect("qarz:qarz_tahrir", pk=qarz.pk)

    # Qo'shilgan qator ko'rinib tursin — sotuvdagidek (sotuv/views.py)
    request.session["qarz_yangi_qator"] = qator.pk
    return redirect("qarz:qarz_tahrir", pk=qarz.pk)


def qator_miqdor(request, pk):
    from ombor.qator_miqdor import yangila
    return yangila(request, pk, QarzQator, 'qarz', 'qarz:qarz_tahrir', yopiq_hujjat)


@transaction.atomic
def qator_ochirish(request, pk):
    """Ochiq savatdan qatorni omborga tegmasdan o'chiradi."""
    qator = get_object_or_404(QarzQator.objects.select_related("qarz"), pk=pk)
    qarz_pk = qator.qarz.pk
    hujjat(request, Qarz, qarz_pk)
    if request.method == "POST":
        yopiq = yopiq_hujjat(request, qator.qarz)
        if yopiq:
            return yopiq
        qator.delete()
        messages.success(request, "Qator savatdan o'chirildi.")
    return redirect("qarz:qarz_tahrir", pk=qarz_pk)


@transaction.atomic
def qator_qaytarish(request, pk):
    """Qarzga olingan tovarni qaytarib berish — qisman ham bo'ladi.

    Qaytarilgan pul qarz summasidan ayriladi: mijoz olmagan mol uchun
    qarzdor bo'lib qolmaydi. To'lab bo'lgan bo'lsa pul qo'liga qaytadi
    (`Qarz.pulni_qaytar`).
    """
    qator = get_object_or_404(QarzQator.objects.select_related("qarz__qarzdor", "mahsulot"),
                              pk=pk)
    qarz = qator.qarz

    if not qarz.yakunlangan:
        messages.error(request, 'Faqat yakunlangan hujjatdan tovar qaytariladi. Ochiq savatdagi qatorni o‘chiring.')
        return redirect('qarz:qarz_tahrir', pk=qarz.pk)

    def sahifa(**qoshimcha):
        return render(request, "qaytarish.html", {
            "qator": qator,
            "hujjat": f"hujjat #{qarz.pk} · {qarz.qarzdor.toliq_ism}",
            "sana": qarz.sana,
            "jami": qarz.sof_jami,
            "jami_dollar": qarz.sof_jami_dollar,
            "orqaga": reverse("qarz:qarzdor_karta", args=[qarz.qarzdor_id]),
            **qoshimcha,
        })

    if request.method != "POST":
        return sahifa()

    takror = qaytarish_takrormi(request.POST, qator)
    if takror:
        messages.warning(request, takror)
        return (redirect("qarz:qator_qaytarish", pk=qator.pk) if qator.qolgan_miqdor > 0
                else redirect("qarz:qarzdor_karta", pk=qarz.qarzdor_id))

    miqdor, summa, summa_dollar, xato = qaytarishni_oqi(request.POST, qator)
    if xato:
        messages.error(request, xato)
        return redirect("qarz:qator_qaytarish", pk=qator.pk)

    if summa > qarz.sof_jami or summa_dollar > qarz.sof_jami_dollar:
        messages.error(request, "Qaytarilgan pul qarz summasidan ko'p bo'lmasin.")
        return redirect("qarz:qator_qaytarish", pk=qator.pk)

    ogoh = qaytarish_ogohi(qator, miqdor, summa, summa_dollar, qarz.kurs,
                           puli_bor=qarz.sof_jami > 0 or qarz.sof_jami_dollar > 0)
    tasdiq = f"{miqdor}|{summa}|{summa_dollar}"
    if ogoh and request.POST.get("tasdiq") != tasdiq:
        return sahifa(ogoh=ogoh, tasdiq=tasdiq, yozilgan=request.POST)

    qaytar(qator.mahsulot_id, miqdor,
           f"Qarz #{qarz.pk} dan qaytarildi — {qarz.qarzdor.toliq_ism}",
           HarakatTuri.QAYTARISH)
    qator.qaytarilgan += miqdor
    qator.save(update_fields=["qaytarilgan"])

    qolga = [f"{valyuta_matni(p, belgi == '$')} {belgi}"
             for p, belgi in zip(qarz.pulni_qaytar(summa, summa_dollar), ("so'm", "$")) if p > 0]
    messages.success(request, "Qaytarish yozildi, tovar omborga qaytdi. "
                     f"{qator.mahsulot_nomi}: {qaytish(qator)}." + (
        f" Qarzi to'langan, qo'lga qaytarildi: {' va '.join(qolga)}." if qolga else ""))
    return redirect("qarz:qarzdor_karta", pk=qarz.qarzdor_id)


def oldindanni_oqi(post, jami, jami_dollar):
    """Qarz yakunlanayotganda darrov to'langan pulni o'qiydi.

    Hujjat summasidan ortiq to'lash mumkin emas — aks holda qarzdorning
    balansi manfiyga ketib, «qarzi −5 000 so'm» degan ma'nosiz son chiqadi.

    (oldindan, oldindan_dollar, xato) qaytaradi.
    """
    oldindan, xato = pulga(post.get("oldindan"), "Oldindan to'lov (so'm)")
    if xato:
        return None, None, xato

    oldindan_dollar, xato = pulga(post.get("oldindan_dollar"), "Oldindan to'lov (dollar)", DOLLAR_CHEGARA)
    if xato:
        return None, None, xato

    if oldindan > jami:
        return None, None, (f"Oldindan to'lov qarz summasidan ko'p: {pul_matn(oldindan)} > "
                            f"{pul_matn(jami)} so'm.")
    if oldindan_dollar > jami_dollar:
        return None, None, (f"Oldindan to'lov dollarlik summadan ko'p: "
                            f"{tekis(oldindan_dollar)} > {tekis(jami_dollar)} $.")
    return oldindan, oldindan_dollar, None


def oldindan_yoz(qarz, oldindan, oldindan_dollar):
    """Oldindan to'langan pulni oddiy `Tolov` bo'lib yozadi.

    Alohida maydon emas, chunki balans hisobi bitta joyda — to'lovlar
    yig'indisida — qolishi kerak. `qarz` to'ldirilgani uchun kartochkada
    qaysi hujjatga tushgani ko'rinadi.

    Ekranda ko'rsatish uchun qisqa matn qaytaradi.
    """
    yozilgan = []
    for summa, valyuta, belgi in ((oldindan, Valyuta.SOM, "so'm"),
                                  (oldindan_dollar, Valyuta.DOLLAR, "$")):
        if summa > 0:
            Tolov.objects.create(qarzdor=qarz.qarzdor, qarz=qarz, summa=summa,
                                 valyuta=valyuta, izoh=f"Hujjat #{qarz.pk} — oldindan")
            yozilgan.append(f"{valyuta_matni(summa, belgi == '$')} {belgi}")
    return " va ".join(yozilgan)


def qarz_yakunlash(request, pk):
    """Qarz hujjatini yopadi. Qarz summasi qo'lda kiritiladi.

    Narx qatorlarda yozilmaydi — savdolashib kelishilgan summa
    kalkulyatorda hisoblanib, shu yerda yoziladi. So'mlik va dollarlik
    qism alohida: qarzdorning ikkita mustaqil hisobi bo'ladi.
    """
    qarz = hujjat(request, Qarz, pk)
    if request.method == "POST":
        yopiq = yopiq_hujjat(request, qarz)
        if yopiq:
            return yopiq
        if qarz.qatorlar_soni == 0:
            qarzdor_pk = qarz.qarzdor_id
            qarz.delete()
            messages.info(request, "Bo'sh qarz bekor qilindi.")
            return redirect("qarz:qarzdor_karta", pk=qarzdor_pk)

        jami, jami_dollar, kurs, xato = summalarni_oqi(request.POST, "Qarz")
        if xato:
            messages.error(request, xato)
            return redirect("qarz:qarz_tahrir", pk=qarz.pk)

        oldindan, oldindan_dollar, xato = oldindanni_oqi(request.POST, jami, jami_dollar)
        if xato:
            messages.error(request, xato)
            return redirect("qarz:qarz_tahrir", pk=qarz.pk)

        try:
            with transaction.atomic():
                savol, chegirma_izohi = chegirma.tekshir(request, qarz, jami, jami_dollar, kurs,
                                                         reverse("qarz:qarz_tahrir", args=[qarz.pk]))
                if savol:
                    return savol
                izoh = " · ".join(filter(None, (chegirma_izohi, request.POST.get("izoh", "").strip())))
                # Sana — yopilgan payt (chekdagidek): kecha ochilgan qarz bugungi savdoga tushadi
                yopildi = Qarz.objects.filter(pk=qarz.pk, yakunlangan=False).update(
                    jami=jami, jami_dollar=jami_dollar, kurs=kurs, sana=timezone.now(),
                    izoh=izoh[:200], yakunlangan=True)
                if not yopildi:
                    return redirect('qarz:qarzdor_karta', pk=qarz.qarzdor_id)
                hujjatni_ayir(qarz)
                tolandi = oldindan_yoz(qarz, oldindan, oldindan_dollar)
        except OmborXatosi as exc:
            messages.error(request, str(exc) + ' Hujjat yakunlanmadi.')
            return redirect('qarz:qarz_tahrir', pk=qarz.pk)
        messages.success(request, "Qarz daftarga yozildi." +
                         (f" Oldindan to'langani: {tolandi}." if tolandi else ""))
    return redirect("qarz:qarzdor_karta", pk=qarz.qarzdor_id)


@transaction.atomic
def tolov_qoshish(request, qarzdor_pk):
    """Qarzdor to'lov qildi.

    To'lov o'z valyutasidagi qarzni yopadi: so'm to'lov so'm qarzini, dollar
    to'lov dollar qarzini. Qarzdan ortiq to'lov qabul qilinmaydi — aks holda
    balans manfiyga ketib, «Qolgan qarzi −5 000 so'm» kabi ma'nosiz son chiqadi.
    """
    qarzdor = get_object_or_404(Qarzdor, pk=qarzdor_pk)
    if request.method == "POST":
        form = TolovForm(request.POST)
        if not form.is_valid():
            messages.error(request, "To'lov summasi xato.")
            return redirect("qarz:qarzdor_karta", pk=qarzdor.pk)

        summa = form.cleaned_data["summa"]
        dollarmi = form.cleaned_data["valyuta"] == Valyuta.DOLLAR
        pul = "dollar" if dollarmi else "so'm"
        kalit = form.cleaned_data["kalit"]
        avvalgi = Tolov.objects.filter(kalit=kalit).first() if kalit else None
        if avvalgi:
            messages.info(request, f"Bu to'lov allaqachon yozilgan: {valyuta_matni(avvalgi.summa, avvalgi.dollarmi)} "
                                   f"{'$' if avvalgi.dollarmi else SOM}. Yana to'lov bo'lsa, qaytadan yozing.")
            return redirect("qarz:qarzdor_karta", pk=qarzdor.pk)
        qoldiq = qarzdor.balans_dollar if dollarmi else qarzdor.balans

        if summa <= 0:
            messages.error(request, "To'lov summasi noldan katta bo'lishi kerak.")
        elif qoldiq <= 0:
            messages.error(request, f"{qarzdor.toliq_ism} ning {pul} qarzi yo'q — "
                                    f"to'lov yozishning hojati yo'q.")
        elif summa > qoldiq:
            messages.error(request, f"Qolgan {pul} qarzi {valyuta_matni(qoldiq, dollarmi)}. "
                                    f"Bundan ortiq to'lov yozib bo'lmaydi.")
        else:
            tolov = form.save(commit=False)
            tolov.qarzdor, tolov.kalit = qarzdor, kalit
            tolov.save()
            qolgan = qarzdor.balans_dollar if dollarmi else qarzdor.balans
            if qolgan > 0:
                messages.success(request, f"To'lov qabul qilindi. "
                                          f"Qolgan {pul} qarzi {valyuta_matni(qolgan, dollarmi)}.")
            else:
                messages.success(request, f"To'lov qabul qilindi. {pul.capitalize()} "
                                          f"qarzi to'liq yopildi.")
    return redirect("qarz:qarzdor_karta", pk=qarzdor.pk)


def tolov_ochirish(request, pk):
    """To'lovni bekor qiladi."""
    tolov = get_object_or_404(Tolov, pk=pk)
    qarzdor_pk = tolov.qarzdor_id
    if request.method == "POST" and tolov.qaytarilganmi:
        messages.error(request, "Bu — qaytgan tovar uchun qo'lga berilgan pul, uni o'chirib bo'lmaydi.")
    elif request.method == "POST":
        tolov.delete()
        messages.success(request, "To'lov o'chirildi.")
    return redirect("qarz:qarzdor_karta", pk=qarzdor_pk)


def hudud_qoshish(request):
    """Hududlar sahifasidagi bitta matn maydonidan yangi hudud qo'shadi."""
    orqaga = reverse("qarz:qarzdorlar") + "?korinish=hududlar"
    if request.method != "POST":
        return redirect(orqaga)
    nom = " ".join(request.POST.get("nom", "").split())
    if not nom:
        messages.error(request, "Hudud nomini yozing.")
    elif len(nom) > Hudud._meta.get_field("nom").max_length:
        messages.error(request, "Hudud nomi juda uzun.")
    elif Hudud.objects.filter(nom__iexact=nom).exists():
        messages.error(request, f"«{nom}» hududi allaqachon bor.")
    else:
        oxirgi = Hudud.objects.aggregate(m=Max("tartib"))["m"] or 0
        Hudud.objects.create(nom=nom, tartib=oxirgi + 1)
        messages.success(request, f"«{nom}» hududi qo'shildi.")
    return redirect(orqaga)


def qarzdorlar_royxati(request):
    """Qarzdorlar bo'limi — uch ko'rinishda.

    Boshida ikkita katta tugma: butun ro'yxat yoki hududlar. «Hududlar»
    bosilsa har bir hudud alohida tugma bo'lib chiqadi, hudud bosilsa
    o'sha hududning qarzdorlari ko'rinadi. Do'konda qarzdorlar hudud
    bo'yicha eslanadi, shuning uchun shu yo'l qisqaroq.
    """
    hudud_id = request.GET.get("hudud", "")
    korinish = request.GET.get("korinish", "")

    if hudud_id:
        korinish = "royxat"
    elif korinish not in ("royxat", "hududlar"):
        korinish = "tanlov"

    hudud = None
    qarzdorlar = []
    jami_balans = Decimal("0")
    jami_balans_dollar = Decimal("0")
    kartalar = []

    if korinish == "royxat":
        tanlangan = Qarzdor.objects.select_related("hudud")
        if hudud_id:
            hudud = get_object_or_404(Hudud, pk=hudud_id)
            tanlangan = tanlangan.filter(hudud=hudud)
        qarzdorlar = sorted(balansli(tanlangan), key=lambda q: (q.balans, q.balans_dollar), reverse=True)
        jami_balans = sum((q.balans for q in qarzdorlar), Decimal("0"))
        jami_balans_dollar = sum((q.balans_dollar for q in qarzdorlar), Decimal("0"))

    elif korinish == "hududlar":
        kartalar = hudud_kartalari()

    return render(request, "qarz/qarzdorlar.html", {
        "korinish": korinish,
        "qarzdorlar": qarzdorlar,
        "hudud": hudud,
        "hudud_kartalari": kartalar,
        "jami_balans": jami_balans,
        "jami_balans_dollar": jami_balans_dollar,
    })
