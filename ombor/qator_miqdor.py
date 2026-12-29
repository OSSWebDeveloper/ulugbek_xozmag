"""Sotuv va qarz qatori miqdorini o'zgartirish: almashtirish yoki − / + (1 ga kamaytirish/oshirish)."""
from decimal import Decimal
from django import forms
from django.contrib import messages
from django.db import transaction
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect
from .forms import VergulliDecimal
from .xizmat import OmborXatosi, qator_miqdorini_qoy


class MiqdorForm(forms.Form):
    amal = forms.ChoiceField(choices=[('almashtirish', 'Almashtirish'), ('oshir', 'Oshirish'),
                                               ('kamaytir', 'Kamaytirish')], required=False)
    miqdor = VergulliDecimal(max_digits=12, decimal_places=3, min_value=Decimal('.001'))
    eski_miqdor = VergulliDecimal(max_digits=12, decimal_places=3, min_value=Decimal('.001'))

    def clean(self):
        data = super().clean()
        if 'miqdor' in data and 'eski_miqdor' in data:
            yangi = data['miqdor']
            if data.get('amal') == 'oshir':
                yangi = data['eski_miqdor'] + yangi
            elif data.get('amal') == 'kamaytir':
                yangi = data['eski_miqdor'] - yangi
            if yangi < Decimal('.001') or yangi > Decimal('999999999.999') or yangi != yangi.quantize(Decimal('.001')):
                raise forms.ValidationError('Natija musbat bo‘lsin va ko‘pi bilan 3 kasr xonasi bo‘lsin.')
            data['yangi_miqdor'] = yangi
        return data


def _json_javob(hujjat, qator, xato=None, status=200):
    """− / + tugmasi uchun (js/kassa_qadam.js): sahifa qayta yuklanmaydi — faqat qator miqdori va «Jami»."""
    from qarz.templatetags.xozmag import qator_summasi, tekis
    from .hisob import hisobla
    qator.refresh_from_db(fields=['miqdor'])
    h = hisobla(list(hujjat.qatorlar.all()))
    data = {'ok': xato is None, 'miqdor': f'{qator.miqdor.normalize():f}', 'matn': tekis(qator.miqdor),
            'summa': qator_summasi(qator) or '—', 'qoldiq': f'{qator.mahsulot.qoldiq:f}',
            'jami': {'toliq': h['toliq'], 'som': tekis(h['som']), 'dollar': tekis(h['dollar'])}}
    if xato:
        data['xato'] = xato
    return JsonResponse(data, status=status)


@transaction.atomic
def yangila(request, pk, model, hujjat_turi, sahifa, yopiqni_tekshir):
    qator = get_object_or_404(model, pk=pk)
    document_model = model._meta.get_field(hujjat_turi).related_model
    from config.kassa import hujjat as kassa_hujjati
    hujjat = kassa_hujjati(request, document_model, getattr(qator, hujjat_turi + '_id'))
    tez = request.headers.get('X-Requested-With') == 'fetch'
    if request.method != 'POST':
        return redirect(sahifa, pk=hujjat.pk)
    if tez:
        request.fon_sorovi = True   # seans bazaga yozilmaydi (xabar/middleware.py): har bosishda ortiqcha yozuv edi
    closed = yopiqni_tekshir(request, hujjat)
    if closed:
        return JsonResponse({'ok': False, 'qayta_yukla': True}, status=409) if tez else closed
    form = MiqdorForm(request.POST)
    if not form.is_valid():
        matn = 'Miqdor va natija musbat son bo‘lsin (ko‘pi bilan 3 kasr xonasi).'
        if tez:
            return _json_javob(hujjat, qator, matn, 400)
        messages.error(request, matn)
        return redirect(sahifa, pk=hujjat.pk)
    try:
        qator_miqdorini_qoy(qator, form.cleaned_data['yangi_miqdor'], form.cleaned_data['eski_miqdor'],
                            f'{hujjat_turi.capitalize()} #{hujjat.pk}: qator miqdori o‘zgartirildi')
        if not tez:
            request.session[hujjat_turi + '_yangi_qator'] = qator.pk
    except OmborXatosi as exc:
        if tez:
            return _json_javob(hujjat, qator, str(exc), 409)
        messages.error(request, str(exc))
    if tez:
        return _json_javob(hujjat, qator)
    return redirect(sahifa, pk=hujjat.pk)
