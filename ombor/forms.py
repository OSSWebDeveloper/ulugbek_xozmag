"""Ombor formalari."""
import uuid
from decimal import Decimal

from django import forms

from config.brend import TAROZI

from .models import KOD_MAX, Birlik, Mahsulot, Valyuta, keyingi_kod, kod_yasa, tekis_matn
from .xizmat import tozala


class VergulliDecimal(forms.DecimalField):
    """Sonni vergul bilan ham qabul qiladi: `2,5` -> `2.5`.

    Do'konda vergul bilan yozish odat; oddiy DecimalField uni rad etadi.
    Pul maydonlarida son guruhlangan keladi («45 000») — bo'shliqlar ham
    olib tashlanadi (`ombor.xizmat.tozala`).
    """

    def to_python(self, qiymat):
        if isinstance(qiymat, str):
            qiymat = tozala(qiymat)
        return super().to_python(qiymat)


class MahsulotForm(forms.ModelForm):
    """Tovar kartochkasi.

    «Birlik o'zgaradi» richagi yoqilsa forma qadoq bo'yicha savol beradi:
    necha qadoq keldi, qaysi birlikda keldi, qaysi birlikda sotiladi, bitta
    qadoqda nechta. Qoldiq shundan hisoblanadi — operator metrni o'zi
    ko'paytirib o'tirmaydi. Sotish va do'kon xarid narxlari alohida yuritiladi.
    """

    birlik_ozgaradi = forms.BooleanField(
        label="Birlik o'zgaradi", required=False,
        widget=forms.CheckboxInput(attrs={"class": "richag-kirish", "id": "birlik-ozgaradi"}),
    )
    qadoq_soni = VergulliDecimal(
        label="Necha qadoq keldi", max_digits=12, decimal_places=3, min_value=0, required=False,
        widget=forms.TextInput(attrs={"class": "kirish raqam-maydon", "id": "qadoq-soni",
                                      "inputmode": "decimal", "autocomplete": "off",
                                      "placeholder": "0"}),
    )
    class Meta:
        model = Mahsulot
        fields = ["kod", "shtrix_kod", "nom", "valyuta", "birlik", "olish_birligi", "olish_miqdori", "narx", "kelish_narxi", "kelish_valyutasi",
                  "qoldiq", "chegara", "faol"]
        field_classes = {
            "qoldiq": VergulliDecimal,
            "chegara": VergulliDecimal,
            "olish_miqdori": VergulliDecimal,
            "narx": VergulliDecimal,
            "kelish_narxi": VergulliDecimal,
        }
        widgets = {
            "shtrix_kod": forms.TextInput(attrs={"class": "kirish", "inputmode": "numeric", "autocomplete": "off", "placeholder": "Skanerlang yoki kiriting (ixtiyoriy)"}),
            "kod": forms.TextInput(attrs={"class": "kirish raqam-maydon", "inputmode": "numeric",
                                          "autocomplete": "off", "maxlength": 5,
                                          "placeholder": "bo'sh — o'zi beriladi"}),
            "nom": forms.TextInput(attrs={"class": "kirish", "autocomplete": "off",
                                          "placeholder": "Tovar nomi"}),
            "valyuta": forms.Select(attrs={
                "class": "kirish",
                "title": "Dollarda kelgan tovar summasi kassada alohida yoziladi, "
                         "so'mga qo'shilmaydi",
            }),
            "birlik": forms.Select(attrs={"class": "kirish"}),
            "olish_birligi": forms.Select(attrs={"class": "kirish"}),
            "olish_miqdori": forms.TextInput(attrs={"class": "kirish raqam-maydon",
                                                    "inputmode": "decimal", "autocomplete": "off",
                                                    "placeholder": "masalan 100"}),
            "narx": forms.TextInput(attrs={"class": "kirish raqam-maydon pul-maydon", "id": "id_narx",
                                           "inputmode": "decimal", "autocomplete": "off",
                                           "placeholder": "0"}),
            "kelish_narxi": forms.TextInput(attrs={"class": "kirish raqam-maydon pul-maydon",
                                                   "inputmode": "decimal", "autocomplete": "off",
                                                   "placeholder": "Do'kon sotib olgan narx"}),
            "kelish_valyutasi": forms.Select(attrs={"class": "kirish"}),
            "qoldiq": forms.TextInput(attrs={"class": "kirish raqam-maydon",
                                             "inputmode": "decimal", "autocomplete": "off",
                                             "placeholder": "0"}),
            "chegara": forms.TextInput(attrs={"class": "kirish raqam-maydon",
                                              "inputmode": "decimal", "autocomplete": "off",
                                              "placeholder": "qo'yilmagan"}),
        }

    def clean_chegara(self):
        chegara = self.cleaned_data.get("chegara")
        if chegara is not None and chegara < 0:
            raise forms.ValidationError("Chiziq manfiy bo'lmaydi.")
        return chegara

    def clean_shtrix_kod(self):
        value = (self.cleaned_data.get('shtrix_kod') or '').strip()
        if not value:
            return None
        if not value.isascii() or not value.isdigit() or len(value) not in (8, 12, 13, 14):
            raise forms.ValidationError('Shtrix kod 8, 12, 13 yoki 14 ta raqamdan iborat bo‘lsin.')
        if (TAROZI and len(value) == 13 and value.startswith('2')) or (len(value) == 12 and value.startswith(('77', '88'))):
            raise forms.ValidationError(f"Bu prefiks {'tarozi yoki ' if TAROZI else ''}chek kodlari uchun ajratilgan.")
        return value

    def clean_kod(self):
        """Kod — tovar turgan joyi: «27» yozilsa ham «00027» bo'ladi."""
        kod = tozala(self.cleaned_data.get("kod") or "").replace(".", "")
        if not kod:
            if self.instance.pk:
                return self.instance.kod
            if keyingi_kod() is None:
                raise forms.ValidationError("Bo'sh kod qolmadi — keraksiz tovar kodini bo'shating.")
            return ""
        if not kod.isdigit() or not 1 <= int(kod) <= KOD_MAX:
            raise forms.ValidationError("Kod 0001 dan 99999 gacha bo'lishi kerak.")
        return kod_yasa(kod)

    def __init__(self, *args, yangi=False, **kwargs):
        super().__init__(*args, **kwargs)
        self.yangi = yangi
        if not yangi:
            # Mavjud tovarda "necha qadoq keldi" ma'nosiz — qoldiq allaqachon bor,
            # yangi partiya Kirim ekranidan kiritiladi.
            del self.fields["qadoq_soni"]
            # Sahifa ochilgandagi qoldiq: saqlaguncha sotuv bo'lganini shundan bilamiz
            self.fields["eski_qoldiq"] = forms.DecimalField(
                max_digits=12, decimal_places=3, required=False, widget=forms.HiddenInput,
                initial=self.instance.qoldiq)
        self.fields["qoldiq"].required = False
        self.fields["olish_miqdori"].required = False
        self.fields["narx"].required = False
        self.fields["kelish_narxi"].required = False
        self.fields["kelish_valyutasi"].required = False
        self.fields["kelish_valyutasi"].choices = [
            ("", "Sotuv valyutasi bilan bir xil"),
            *[(code, label) for code, label in Valyuta.choices],
        ]
        # Tanlanmasa so'm: do'kondagi tovarlarning ko'pi so'mda keladi
        self.fields["valyuta"].required = False
        self.fields["olish_birligi"].choices = [("", "— tanlang —")] + [
            (q, n) for q, n in self.fields["olish_birligi"].choices if q
        ]
        if not self.is_bound:
            self.fields["birlik_ozgaradi"].initial = self.instance.ikki_birlikmi
            sonli = ("qoldiq", "chegara", "olish_miqdori", "narx", "kelish_narxi")
            if self.instance.pk is None:
                # Yangi tovarda modeldagi standart qiymatlar (0 va 1) maydonda
                # yozuv bo'lib turmasin — placeholder ko'rinib tursin.
                for maydon in sonli:
                    self.initial[maydon] = None
            else:
                # Tahrirlashda ortiqcha nollar ko'rinmasin: 45.00 -> 45, 2.500 -> 2,5
                for maydon in sonli:
                    qiymat = getattr(self.instance, maydon)
                    self.initial[maydon] = tekis_matn(qiymat) if qiymat is not None else ""

    # ---------- Tekshiruv ----------

    def clean_valyuta(self):
        return self.cleaned_data.get("valyuta") or Valyuta.SOM

    def clean(self):
        t = super().clean()
        ozgaradi = t.get("birlik_ozgaradi")
        birlik = t.get("birlik")
        olish_birligi = t.get("olish_birligi") or ""
        olish_miqdori = t.get("olish_miqdori")

        if t.get("narx") is None:
            t["narx"] = Decimal("0")
        xarid_narxi = t.get("kelish_narxi")
        if xarid_narxi is not None and xarid_narxi < 0:
            self.add_error("kelish_narxi", "Xarid narxi manfiy bo'lishi mumkin emas.")
        if xarid_narxi is not None:
            t["kelish_valyutasi"] = t.get("kelish_valyutasi") or t.get("valyuta") or Valyuta.SOM
        else:
            t["kelish_valyutasi"] = ""

        eski, hozir = t.get("eski_qoldiq"), self.instance.qoldiq
        if eski is not None and eski != hozir:
            if t.get("qoldiq") == eski:
                t["qoldiq"] = hozir     # qoldiqqa tegilmagan — oradagi sotuv yo'qolmasin
            else:
                self.add_error("qoldiq", f"Qoldiq bu orada o'zgardi: hozir {tekis_matn(hozir)}. "
                                         "Sahifani yangilab, qayta kiriting.")

        if not ozgaradi:
            # Oddiy tovar: qanday olinsa shunday sotiladi.
            t["olish_birligi"] = ""
            t["olish_miqdori"] = Decimal("1")
            if t.get("qoldiq") is None:
                t["qoldiq"] = Decimal("0")
            return t

        if not olish_birligi:
            self.add_error("olish_birligi", "Tovar qaysi birlikda kelishini tanlang.")
        elif olish_birligi == birlik:
            self.add_error("olish_birligi",
                           "Kelgan va sotiladigan birlik bir xil. Birlik o'zgarmasa "
                           "richagni o'chiring.")
        if olish_miqdori is None or olish_miqdori <= 0:
            self.add_error("olish_miqdori",
                           f"1 {olish_birligi or 'qadoq'} da nechta {birlik or 'birlik'} "
                           f"borligini yozing (noldan katta son).")
        if self.errors:
            return t

        # Yangi tovarda qoldiq qadoqdan hisoblanadi, qo'lda yozilmaydi.
        if self.yangi:
            qadoq = t.get("qadoq_soni") or Decimal("0")
            t["qoldiq"] = (qadoq * olish_miqdori).quantize(Decimal("0.001"))
        elif t.get("qoldiq") is None:
            t["qoldiq"] = Decimal("0")
        return t


class KirimForm(forms.Form):
    """Omborga tovar kirimi.

    Tovar ikki birlikli bo'lsa (rulonda olinib metrda sotilsa) qaysi birlikda
    kiritilayotgani so'raladi; sotuv birligiga o'tkazish `sotuv_miqdori()` da.
    """

    kalit = forms.UUIDField(required=False, initial=uuid.uuid4, widget=forms.HiddenInput)
    # Maydon kassadagidek matn maydoni — yonidagi raqamlar klaviaturasi unga yozadi.
    miqdor = VergulliDecimal(
        label="Kirim miqdori", max_digits=12, decimal_places=3, min_value=0,
        widget=forms.TextInput(attrs={"class": "kirish raqam-maydon", "id": "kirim-miqdor",
                                      "inputmode": "decimal", "autocomplete": "off",
                                      "placeholder": "0"}),
    )
    birlik = forms.ChoiceField(label="Qaysi birlikda", required=False,
                               widget=forms.RadioSelect(attrs={"class": "birlik-radio"}))
    chegara = VergulliDecimal(
        label="Chiziq (eng kam qoldiq)", max_digits=12, decimal_places=3, min_value=0, required=False,
        widget=forms.TextInput(attrs={"class": "kirish raqam-maydon", "id": "kirim-chegara",
                                      "inputmode": "decimal", "autocomplete": "off",
                                      "placeholder": "qo'yilmagan"}),
    )
    izoh = forms.CharField(
        label="Izoh", max_length=200, required=False,
        widget=forms.TextInput(attrs={"class": "kirish", "placeholder": "Kimdan / izoh"}),
    )

    def __init__(self, *args, mahsulot=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.mahsulot = mahsulot
        if mahsulot is not None and mahsulot.chegara is not None:
            self.fields["chegara"].initial = tekis_matn(mahsulot.chegara)
        if mahsulot is not None and mahsulot.ikki_birlikmi:
            self.fields["birlik"].choices = [
                (mahsulot.olish_birligi, mahsulot.olish_birligi),
                (mahsulot.birlik, mahsulot.birlik),
            ]
            # Standart — sotuv birligi: odatdagidek «10» (kg) yozilganda 10 pachka tushib ketmasin,
            # pachkani xodim o'zi bosadi
            self.fields["birlik"].initial = mahsulot.birlik
            self.fields["birlik"].required = True
        else:
            del self.fields["birlik"]

    def clean_miqdor(self):
        """Nol kirim ma'nosiz — tarixga bo'sh yozuv qoldiradi."""
        miqdor = self.cleaned_data["miqdor"]
        if miqdor <= 0:
            raise forms.ValidationError("Miqdor noldan katta bo'lishi kerak.")
        return miqdor

    def kiritilgan_birlik(self):
        """Foydalanuvchi tanlagan birlik (yoki tovarning sotuv birligi)."""
        if not self.mahsulot:
            return ""
        return self.cleaned_data.get("birlik") or self.mahsulot.birlik

    def sotuv_miqdori(self):
        """Kiritilgan miqdor sotuv birligida."""
        return self.mahsulot.sotuvga_aylantir(
            self.cleaned_data["miqdor"], self.kiritilgan_birlik(),
        )


# ---------- Excel orqali yangilash ----------

class QoldiqTuzatishForm(forms.Form):
    eski_qoldiq = forms.DecimalField(max_digits=12, decimal_places=3, widget=forms.HiddenInput)
    qoldiq = VergulliDecimal(
        label="Yangi qoldiq", max_digits=12, decimal_places=3, min_value=0,
        widget=forms.TextInput(attrs={"class": "kirish raqam-maydon", "inputmode": "decimal",
                                      "autocomplete": "off", "autofocus": True}),
    )
    sabab = forms.CharField(
        label="Sabab (ixtiyoriy)", required=False, max_length=120,
        widget=forms.TextInput(attrs={"class": "kirish", "placeholder": "Masalan: singan, yaroqsiz yoki sanoq tuzatildi"}),
    )

    def clean(self):
        data = super().clean()
        if 'qoldiq' in data and data.get('eski_qoldiq') == data['qoldiq']:
            raise forms.ValidationError("Qoldiq o‘zgarmadi. Yangi qoldiqni kiriting.")
        return data


class ExcelYuklashForm(forms.Form):
    fayl = forms.FileField(label="Excel fayl (.xlsx)",
                           widget=forms.ClearableFileInput(attrs={"accept": ".xlsx", "class": "kirish"}))
    izoh = forms.CharField(label="Izoh", required=False, max_length=200,
                           widget=forms.TextInput(attrs={"class": "kirish", "autocomplete": "off",
                                                         "placeholder": "Masalan: oktabr sanog'i"}))
    # Standart: fayl omborni ALMASHTIRADI — faylda yo'q tovarlar yashiriladi (o'chmaydi: tarix va
    # «Bekor qilish» saqlanadi). Faqat ayrim ustunli fayl (masalan Kod + Qoldiq) boshqalarga tegmaydi.
    yoqlarini_yashir = forms.BooleanField(
        label="Oldingi omborni almashtirish", required=False, initial=True,
        widget=forms.CheckboxInput(attrs={"class": "richag-kirish"}))

    def clean_fayl(self):
        f = self.cleaned_data["fayl"]
        if not f.name.lower().endswith(".xlsx"):
            raise forms.ValidationError("Faqat .xlsx fayl qabul qilinadi (eski .xls bo'lsa "
                                        "Excel'da «Сохранить как» .xlsx qiling).")
        if f.size > 15 * 1024 * 1024:
            raise forms.ValidationError("Fayl 15 MB dan katta.")
        return f


class QatorForm(forms.Form):
    """Qoralamadagi qatorni tuzatish — qiymatlar Excel'dagidek matn."""

    kod = forms.CharField(label="Kod", required=False, max_length=10,
                          help_text="Bo'sh bo'lsa navbatdagi bo'sh kod beriladi")
    nom = forms.CharField(label="Tovar nomi", max_length=120)
    birlik = forms.ChoiceField(label="Birlik", choices=Birlik.choices)
    qoldiq = forms.CharField(label="Qoldiq", required=False, max_length=30)
    narx = forms.CharField(label="Narxi", required=False, max_length=30)
    valyuta = forms.ChoiceField(label="Valyuta", choices=Valyuta.choices)
    kelish_narxi = forms.CharField(label="Kelish narxi", required=False, max_length=30,
                                   help_text="Bo'sh — kelish narxi noma'lum")
    kelish_valyutasi = forms.ChoiceField(label="Kelish valyutasi", required=False,
                                         choices=[("", "— tovar valyutasi —")] + Valyuta.choices)

    MAYDONLAR = ("kod", "nom", "birlik", "qoldiq", "narx", "valyuta", "kelish_narxi",
                 "kelish_valyutasi")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for f in self.fields.values():
            f.widget.attrs["class"] = "kirish"
            f.widget.attrs["autocomplete"] = "off"

    def clean(self):
        from .excel import qatorni_tekshir
        d = super().clean()
        if self.errors:
            return d
        holat, xato, ogoh = qatorni_tekshir({m: d.get(m) for m in self.MAYDONLAR})
        if xato:
            raise forms.ValidationError(xato)
        # Ko'rinish (faol) qatorning o'zida qanday bo'lsa shunday qoladi: xarid narxi
        # faylidagi qatorni tuzatish yashirilgan tovarni ochib yubormasin
        holat["faol"] = self.initial.get("faol", True)
        d["holat"], d["ogohlantirish"] = holat, ogoh
        return d

class ShtrixKodForm(forms.ModelForm):
    clean_shtrix_kod = MahsulotForm.clean_shtrix_kod

    class Meta:
        model = Mahsulot
        fields = ['shtrix_kod']
