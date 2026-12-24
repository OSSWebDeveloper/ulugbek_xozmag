"""Ombor -> «PDF'dan kirim» sahifalari. Mexanizmi `ombor/nakladnoy.py` da."""
from decimal import Decimal

from django import forms
from django.contrib import messages
from django.core.paginator import Paginator
from django.db.models import Count, Q
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from . import nakladnoy as nk
from .forms import VergulliDecimal
from .models import Mahsulot, Nakladnoy, NakladnoyQator as Qator


class PdfForm(forms.Form):
    fayl = forms.FileField(label="PDF fayl", error_messages={
        "required": "PDF faylni tanlang.", "empty": "Fayl bo'sh."})

    def clean_fayl(self):
        f = self.cleaned_data["fayl"]
        if not f.name.lower().endswith(".pdf"):
            raise forms.ValidationError("Faqat .pdf fayl qabul qilinadi.")
        if f.size > 10 * 1024 * 1024:
            raise forms.ValidationError("Fayl 10 MB dan katta.")
        return f


class QatorForm(forms.Form):
    qoshiladi = VergulliDecimal(max_digits=12, decimal_places=3, min_value=Decimal("0.001"))


def royxat(request):
    """Yuklangan PDF kirimlar tarixi; POST — yangi fayl (ombor sahifasidagi tugma ham shu yerga)."""
    if request.method == "POST":
        form = PdfForm(request.POST, request.FILES)
        if not form.is_valid():
            for xatolar in form.errors.values():
                for x in xatolar:
                    messages.error(request, x)
            return redirect("ombor:nakladnoylar")
        try:
            n, yangimi = nk.fayldan_qoralama(form.cleaned_data["fayl"])
        except nk.NakladnoyXatosi as e:
            messages.error(request, str(e))
            return redirect("ombor:nakladnoylar")
        if not yangimi:
            messages.warning(request, "Bu hujjat oldin yuklangan — qoralamasi ochildi.")
        return redirect("ombor:nakladnoy", n.pk)
    qs = Nakladnoy.objects.annotate(soni=Count("qatorlar", filter=Q(qatorlar__chiqarilgan=False))).order_by("-yaratilgan")
    return render(request, "ombor/nakladnoylar.html", {
        "nakladnoylar": Paginator(qs, 30).get_page(request.GET.get("page"))})


def korish(request, pk):
    n = get_object_or_404(Nakladnoy, pk=pk)
    qatorlar = list(n.qatorlar.select_related("mahsulot"))
    kerak = {t for q in qatorlar for t in q.takliflar}
    tovarlar = Mahsulot.objects.in_bulk(kerak)
    for q in qatorlar:
        q.taklif_tovarlari = [tovarlar[t] for t in q.takliflar if t in tovarlar]
    takror_hujjat, savol = "", []
    if n.holat == n.QORALAMA:
        takror_hujjat, takrorlar = nk.takrorlar(n)
        for q in qatorlar:
            q.takror = takrorlar.get(q.pk, "")
        qatorlar.sort(key=lambda q: (q.tayyor, not q.takror))    # hal qilinmaganlari tepada
        if takror_hujjat:
            savol.append(takror_hujjat)
        if takrorlar:
            savol.append(f"{len(takrorlar)} ta tovar allaqachon kirim qilinganga o'xshaydi.")
        if n.ogohlar:
            savol.append("PDF o'qilishida ogohlantirish bor, sonlarni tekshiring.")
    ishlaydigan = [q for q in qatorlar if not q.chiqarilgan]
    kutmoqda = sum(not q.tasdiqlangan for q in ishlaydigan)
    return render(request, "ombor/nakladnoy.html", {
        "n": n, "qatorlar": qatorlar, "kutmoqda": kutmoqda,
        "tayyor": len(ishlaydigan) - kutmoqda, "chiqarilgan": len(qatorlar) - len(ishlaydigan),
        "takror_hujjat": takror_hujjat, "takror_soni": sum(bool(getattr(q, "takror", "")) for q in qatorlar),
        "savol": "\n".join([*savol, "", "Baribir omborga qo'shilsinmi?"]) if savol else "",
        "qollasa_boladi": bool(ishlaydigan) and not kutmoqda,
    })


def _sonlarni_saqla(request, n):
    """Jadvalda tuzatilgan sonlar (`son-<qator>`) har qanday tugma bilan birga keladi.
    Xato yozilgan qatorlar raqamini qaytaradi."""
    xato = []
    for q in n.qatorlar.filter(chiqarilgan=False, tasdiqlangan=True, mahsulot__isnull=False):
        qiymat = request.POST.get(f"son-{q.pk}")
        if qiymat is None:
            continue
        form = QatorForm({"qoshiladi": qiymat})
        if not form.is_valid():
            xato.append(str(q.tartib))
        elif form.cleaned_data["qoshiladi"] != q.qoshiladi:
            q.qoshiladi = form.cleaned_data["qoshiladi"]
            q.save(update_fields=["qoshiladi"])
    if xato:
        messages.error(request, f"Son xato yozilgan, qator: {', '.join(xato)}.")
    return xato


@require_POST
def amal(request, pk):
    n = get_object_or_404(Nakladnoy, pk=pk)
    a = request.POST.get("amal")
    try:
        if a == "qollash":
            if n.holat == n.QORALAMA and _sonlarni_saqla(request, n):
                return redirect("ombor:nakladnoy", pk)
            nk.qollash(n, takrorga_rozi=request.POST.get("takror") == "1")
            messages.success(request, f"{n.nomi}: "
                             f"{n.qatorlar.filter(chiqarilgan=False).count()} ta tovar omborga qo'shildi.")
            return redirect("ombor:royxat")
        elif a == "bekor":
            nk.bekor_qil(n)
            messages.success(request, "Kirim bekor qilindi — qo'shilgan miqdor ayrildi.")
        elif n.holat != n.QORALAMA:
            raise nk.NakladnoyXatosi("Faqat qoralamani o'zgartirish mumkin.")
        elif a == "ochirish":
            n.delete()
            messages.success(request, "Qoralama o'chirildi, ombor o'zgarmadi.")
            return redirect("ombor:nakladnoylar")
        else:
            raise Http404
    except nk.NakladnoyXatosi as e:
        messages.error(request, str(e))
    return redirect("ombor:nakladnoy", pk)


@require_POST
def qator(request, pk):
    """Qoralama qatori: tovar tanlash, yangi tovar ochish, miqdorni tuzatish, chiqarish."""
    q = get_object_or_404(Qator.objects.select_related("nakladnoy", "mahsulot"), pk=pk)
    n = q.nakladnoy
    manzil = redirect("ombor:nakladnoy", n.pk)
    if n.holat != n.QORALAMA:
        messages.error(request, "Kirim qilingan hujjatni o'zgartirib bo'lmaydi.")
        return manzil
    if _sonlarni_saqla(request, n):
        return manzil
    q.refresh_from_db()
    a = request.POST.get("amal")
    if a == "tanla":
        tanlangan = request.POST.get("mahsulot", "")
        m = Mahsulot.objects.filter(pk=tanlangan).first() if tanlangan.isdigit() else None
        if m is None:
            messages.error(request, "Tovar topilmadi.")
            return manzil
        nk.tovarni_qoy(q, m, Qator.QOLDA)
    elif a == "boshqa":
        q.mahsulot, q.moslik, q.tasdiqlangan, q.ogohlantirish = None, Qator.YOQ, False, ""
        q.qoshiladi = q.miqdor
        if not q.takliflar:
            q.takliflar = nk.Izlovchi().oxshashlar(q.kalit)
    elif a in ("saqla", "yangi"):
        form = QatorForm(request.POST)
        if not form.is_valid():
            messages.error(request, f"{q.tartib}-qator: miqdor xato yozilgan.")
            return manzil
        q.qoshiladi = form.cleaned_data["qoshiladi"]
        if a == "yangi":
            if Mahsulot.objects.filter(nom=q.nom[:120]).exists():
                messages.error(request, "Bu nomli tovar omborda bor — ro'yxatdan tanlang.")
                return manzil
            q.mahsulot, q.moslik = None, Qator.YANGI
        elif q.mahsulot is None:
            messages.error(request, "Avval tovarni tanlang.")
            return manzil
        q.tasdiqlangan, q.ogohlantirish = True, ""
    elif a == "chiqar":
        q.chiqarilgan = not q.chiqarilgan
    else:
        raise Http404
    q.save()
    return manzil
