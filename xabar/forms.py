from django import forms

from .models import Xabar


class MatnMaydoni(forms.CharField):
    """Brauzer qator uzilishini \\r\\n qilib yuboradi — uzunlik ekrandagidek sanalsin."""

    def to_python(self, value):
        return super().to_python(value).replace("\r\n", "\n")


class XabarForm(forms.ModelForm):
    matn = MatnMaydoni(label="Matn", max_length=2000,
                       widget=forms.Textarea(attrs={"class": "kirish bx-matn-maydon", "rows": 5}))
    kalit = forms.UUIDField(widget=forms.HiddenInput)

    class Meta:
        model = Xabar
        # «Kimga» yo'q: xabar hammaga boradi, do'kon hisobi mobil login borligini bilmasin
        fields = ["sarlavha", "matn", "daraja"]
        widgets = {
            "sarlavha": forms.TextInput(attrs={"class": "kirish", "autocomplete": "off"}),
            "daraja": forms.Select(attrs={"class": "kirish"}),
        }
