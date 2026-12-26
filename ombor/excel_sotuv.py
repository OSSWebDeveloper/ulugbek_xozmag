"""Ombor Excel faylining 3-varog'i — «Sotuvlar»: oxirgi 30 kunlik sotuv tarixi
(zaxira faylida — sanasidan qat'i nazar oxirgi 200 ta chek).

Faqat ma'lumot uchun (zaxira): fayl qayta yuklanganda bu varaq o'qilmaydi — ombor qoldig'i
1-varoqda allaqachon sotuvlardan keyingi holatda, tarixni qayta yozish qoldiqni buzadi.

Har bir qator — chekdagi bitta tovar. Ikki xil hujjat tushadi:
  * Sotuv cheki (yakunlangan, bekor qilinmagan); pul yetmay qolgan qismi bo'lsa — «Naqd + qarz»;
  * «Qarz yozish» ekranidagi qarz hujjati (chekka bog'lanmagan) — «Qarz».
Chekning puli (to'landi / qarzga) faqat chekning birinchi qatorida yoziladi — ustun bo'yicha
yig'indi olinsa ikki marta hisoblanmaydi.
"""
from datetime import timedelta
from decimal import Decimal

from django.utils import timezone

VARAQ = "Sotuvlar"
KUN = 30
USTUNLAR = [
    ("Sana", 17), ("Chek", 9), ("Turi", 13), ("Kassir", 14), ("Qarzdor", 22),
    ("Kod", 8), ("Tovar nomi", 38), ("Birlik", 8), ("Miqdor", 10), ("Qaytarilgan", 12),
    ("Narxi", 13), ("Valyuta", 8), ("Summa", 15),
    ("To'landi (so'm)", 16), ("To'landi ($)", 12), ("Qarzga (so'm)", 16), ("Qarzga ($)", 12),
]
_FORMAT = {"Sana": "dd.mm.yyyy hh:mm", "Miqdor": "#,##0.###", "Qaytarilgan": "#,##0.###",
           "Narxi": "#,##0.####", "Summa": "#,##0.##",
           "To'landi (so'm)": "#,##0", "To'landi ($)": "#,##0.00",
           "Qarzga (so'm)": "#,##0", "Qarzga ($)": "#,##0.00"}


def _kassir(u):
    if u is None:
        return None
    return u.get_full_name() or u.username


def _qarzdor(q):
    return q.qarzdor.toliq_ism if q is not None else None


def _qatorlar(hujjat, kod_nomi):
    for q in hujjat.qatorlar.all():
        qolgan = q.miqdor - q.qaytarilgan
        summa = (q.narx * qolgan).quantize(Decimal("0.01")) if q.narx is not None else None
        yield [q.mahsulot.kod if q.mahsulot_id else None, q.mahsulot_nomi, q.birlik or None,
               q.miqdor, q.qaytarilgan or None, q.narx, kod_nomi(q.valyuta), summa]


def hujjatlar(dan=None, soni=0):
    """(sana, chek, turi, kassir, qarzdor, [tolandi, tolandi$, qarzga, qarzga$], hujjat) — eng yangisi birinchi.
    `soni` berilsa sana cheklanmaydi: oxirgi shuncha chek olinadi."""
    from qarz.models import Qarz
    from sotuv.models import Sotuv
    if dan is None and not soni:
        dan = timezone.now() - timedelta(days=KUN)
    vaqt = {"sana__gte": dan} if dan else {}
    sotuvlar = (Sotuv.objects.filter(yakunlangan=True, bekor_qilingan=False, **vaqt)
                .select_related("kassir", "qarz__qarzdor")
                .prefetch_related("qatorlar__mahsulot").order_by("-sana", "-pk"))
    natija = []
    if soni:
        sotuvlar = sotuvlar[:soni]
    for s in sotuvlar:
        q = s.qarz_hujjati
        natija.append((s.sana, f"S-{s.pk}", "Naqd + qarz" if q else "Naqd", _kassir(s.kassir),
                       _qarzdor(q), [s.sof_jami, s.sof_jami_dollar,
                                     q.sof_jami if q else 0, q.sof_jami_dollar if q else 0], s))
    # «Qarz yozish» ekranidagi qarzlar; chekdan qolgan qarzlar yuqorida o'z cheki bilan.
    # Tovarsiz qarz (Excel'dan «Boshlang'ich qarz») — sotuv emas.
    qarzlar = (Qarz.objects.filter(yakunlangan=True, sotuv__isnull=True, qatorlar__isnull=False, **vaqt)
               .distinct().order_by("-sana", "-pk")
               .select_related("kassir", "qarzdor").prefetch_related("qatorlar__mahsulot"))
    if soni:
        qarzlar = qarzlar[:soni]
    for q in qarzlar:
        natija.append((q.sana, f"Q-{q.pk}", "Qarz", _kassir(q.kassir), _qarzdor(q),
                       [0, 0, q.sof_jami, q.sof_jami_dollar], q))
    natija.sort(key=lambda h: h[0], reverse=True)
    return natija[:soni] if soni else natija


def varaq_yoz(wb, indeks=2, dan=None, soni=0):
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter
    from .excel import valyuta_yozuvi
    ws = wb.create_sheet(VARAQ, indeks)
    nomlar = [n for n, _ in USTUNLAR]
    ws.append(nomlar)
    for i, (_, eni) in enumerate(USTUNLAR, start=1):
        c = ws.cell(row=1, column=i)
        c.font = Font(bold=True, color="FFFFFF")
        c.fill = PatternFill("solid", fgColor="2F7AE0")
        c.alignment = Alignment(horizontal="center", vertical="center")
        ws.column_dimensions[get_column_letter(i)].width = eni
    ws.row_dimensions[1].height = 24
    ws.freeze_panes = "C2"
    n = 1
    for sana, chek, turi, kassir, qarzdor, pul, hujjat in hujjatlar(dan, soni):
        # Excel vaqt mintaqasini bilmaydi — Toshkent vaqti yoziladi
        mahalliy = timezone.localtime(sana).replace(tzinfo=None)
        bosh = [mahalliy, chek, turi, kassir, qarzdor]
        birinchi = True
        for satr in _qatorlar(hujjat, valyuta_yozuvi):
            ws.append(bosh + satr + ([v or None for v in pul] if birinchi else [None] * 4))
            birinchi = False
            n += 1
    for nom, fmt in _FORMAT.items():
        j = nomlar.index(nom) + 1
        for (katak,) in ws.iter_rows(min_row=2, max_row=n, min_col=j, max_col=j):
            katak.number_format = fmt
    kod = nomlar.index("Kod") + 1
    for (katak,) in ws.iter_rows(min_row=2, max_row=n, min_col=kod, max_col=kod):
        katak.number_format = "@"
    ws.auto_filter.ref = f"A1:{get_column_letter(len(nomlar))}{n}"
    return ws
