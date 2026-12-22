"""Hisobot -> Cheklar ro'yxati -> «Import» sahifalari. Mexanizmi `sotuv/chek_import.py` da."""
from urllib.parse import quote

from django import forms
from django.contrib import messages
from django.core.paginator import Paginator
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from . import chek_import
from .models import ChekImport

XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


class ImportForm(forms.Form):
    fayl = forms.FileField(label="Excel fayl (.xlsx)",
                           widget=forms.ClearableFileInput(attrs={"accept": ".xlsx", "class": "kirish"}))
    izoh = forms.CharField(label="Izoh", required=False, max_length=200,
                           widget=forms.TextInput(attrs={"class": "kirish", "autocomplete": "off",
                                                         "placeholder": "Masalan: eski dasturdan, noyabr"}))
    qoldiqdan_ayir = forms.BooleanField(
        label="Ombor qoldig'idan ayirish", required=False, initial=False,
        widget=forms.CheckboxInput(attrs={"class": "richag-kirish"}))

    def clean_fayl(self):
        f = self.cleaned_data["fayl"]
        if not f.name.lower().endswith(".xlsx"):
            raise forms.ValidationError("Faqat .xlsx fayl qabul qilinadi (.xls yoki .csv bo'lsa "
                                        "Excel'da «Сохранить как» .xlsx qiling).")
        if f.size > 15 * 1024 * 1024:
            raise forms.ValidationError("Fayl 15 MB dan katta.")
        return f


def sahifa(request):
    form = ImportForm(request.POST or None, request.FILES or None)
    if request.method == "POST" and form.is_valid():
        d = form.cleaned_data
        try:
            imp = chek_import.fayldan_qoralama(d["fayl"], d["izoh"], request.user,
                                               qoldiqdan_ayir=d["qoldiqdan_ayir"])
        except chek_import.ImportXatosi as e:
            for sabab in e.sabablar:
                form.add_error("fayl", sabab)
        else:
            messages.success(request, "Fayl o'qildi. Hali hech narsa yozilmadi — cheklarni "
                                      "ko'rib chiqib «Qo'llash»ni bosing.")
            return redirect("sotuv:hisobot_import_korish", imp.pk)
    importlar = ChekImport.objects.select_related("foydalanuvchi")[:30]
    return render(request, "sotuv/chek_import.html", {
        "form": form,
        "importlar": [(i, chek_import.sanoq(i.reja)) for i in importlar],
    })


def shablon(request):
    javob = HttpResponse(chek_import.shablon_baytlari(), content_type=XLSX)
    javob["Content-Disposition"] = f"attachment; filename*=UTF-8''{quote('Cheklar importi shabloni.xlsx')}"
    return javob


TURLAR = [("qollanadi", "Qo'llanadi"), ("xato", "Xato"), ("takror", "Takror"),
          ("qarz", "Qarzli")]


def korish(request, pk):
    imp = get_object_or_404(ChekImport, pk=pk)
    turi = request.GET.get("turi") or ""
    cheklar = imp.reja.get("cheklar", [])
    if turi == "xato":
        cheklar = [c for c in cheklar if c["xato"]]
    elif turi == "takror":
        cheklar = [c for c in cheklar if c["takror"] and not c["xato"]]
    elif turi == "qollanadi":
        cheklar = [c for c in cheklar if not c["xato"] and not c["takror"]]
    elif turi == "qarz":
        cheklar = [c for c in cheklar if c["qarzdor"]]
    sanoq = chek_import.sanoq(imp.reja)
    return render(request, "sotuv/chek_import_korish.html", {
        "imp": imp, "sanoq": sanoq, "turi": turi, "turlar": TURLAR,
        "cheklar": Paginator(cheklar, 100).get_page(request.GET.get("page")),
        "toqnash": chek_import.bekor_toqnashuvlari(imp) if imp.holat == ChekImport.QOLLANDI else [],
    })


@require_POST
def amal(request, pk):
    imp = get_object_or_404(ChekImport, pk=pk)
    amal_ = request.POST.get("amal")
    try:
        if amal_ == "qollash":
            imp = chek_import.qollash(imp)
            n = imp.natija
            messages.success(request, f"Cheklar kiritildi: {len(n['sotuvlar'])} ta sotuv cheki, "
                                      f"{len(n['qarzlar'])} ta qarz hujjati, "
                                      f"{len(n['qarzdorlar'])} ta yangi qarzdor, "
                                      f"{len(n['tovarlar'])} ta yangi tovar.")
            if imp.qoldiqdan_ayir:
                yetmadi = n.get("yetmadi", [])
                messages.info(request, f"Ombor qoldig'idan ayirildi ({len(n.get('harakatlar', []))} ta "
                                       f"chiqim)." + (f" {len(yetmadi)} ta qatorda qoldiq yetmadi — "
                                                      f"0 gacha tushdi." if yetmadi else ""))
        elif amal_ == "bekor":
            imp = chek_import.bekor_qil(imp)
            qolgan = imp.natija.get("qolgan", {})
            matn = "Import bekor qilindi — kiritilgan cheklar o'chirildi."
            if qolgan.get("qarzdorlar") or qolgan.get("tovarlar"):
                matn += (f" Keyin ishlatilgani uchun {len(qolgan.get('qarzdorlar', []))} ta qarzdor "
                         f"va {len(qolgan.get('tovarlar', []))} ta tovar qoldirildi.")
            messages.success(request, matn)
        elif amal_ == "ochirish":
            if imp.holat != ChekImport.QORALAMA:
                raise chek_import.ImportXatosi("Faqat qoralamani o'chirish mumkin.")
            imp.delete()
            messages.success(request, "Qoralama o'chirildi, hech narsa o'zgarmadi.")
            return redirect("sotuv:hisobot_import")
        else:
            raise Http404
    except chek_import.ImportXatosi as e:
        for sabab in e.sabablar:
            messages.error(request, sabab)
    return redirect("sotuv:hisobot_import_korish", imp.pk)
