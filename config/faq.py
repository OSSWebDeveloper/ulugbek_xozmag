"""FAQ: tez-tez beriladigan savollar. Hozircha har bir savolning javobi — bitta qisqa video.

Videolar git'da emas (ombor ochiq, hostda har joylashda uch nusxa bo'lib joyni to'ldirardi):
`MALUMOT_DIR/faq_video/` da turadi, saytni joylash unga tegmaydi. Fayli yo'q savol ko'rsatilmaydi.
Hostda `/faq/video/` ni nginx o'zi beradi (faq_yukla.py ulaydi): video kassaning yagona jarayonini band
qilmaydi. Host Range'ni bilmaydi, shuning uchun faq.js videoni butunlay yuklab oladi. Quyidagi `video` — shu
kompyuterdagi sayt uchun.
"""
import re
from pathlib import Path

from django.conf import settings
from django.http import FileResponse, Http404, HttpResponse
from django.shortcuts import render
from django.views.decorators.http import require_safe

from . import brend

BOLIMLAR = (    # (nomi, ikon, ((savol, video fayli, davomi soniyada), ...))
    ("Sotuv", "i-savdo", (
        ("Tovarni qanday sotaman va chek chiqaraman?", "1_birinchi_sotuv.mp4", 68),
        ("Chekka xato tovar yoki miqdor tushib qolsa, qanday tuzataman?", "6_xatoni_tuzatish.mp4", 40),
        ("Xaridor dollarda to'lasa, nima qilaman?", "8_dollarda_tolov.mp4", 47),
        ("Tarozi etiketkasi bor tovarni qanday sotaman?", "5_tarozi_etiketkasi.mp4", 54),
        ("Chekni qayta qanday chiqaraman?", "7_chekni_qayta_chiqarish.mp4", 45),
        ("Xaridor tovarni qaytarib kelsa, nima qilaman?", "4_tovarni_qaytarish.mp4", 51),
    )),
    ("Qarz", "i-odamlar", (
        ("Qarzga qanday sotaman?", "2_qarzga_sotish.mp4", 57),
        ("Qarzdor pul olib kelsa, qayerga yozaman?", "3_qarzni_qaytarish.mp4", 52),
    )),
    ("Ombor", "i-quti", (
        ("Yangi tovarni qanday qo'shaman?", "9_yangi_tovar.mp4", 50),
        ("Yangi tovarga 5 xonali kod qanday beriladi, kilolab sotiladigani-chi?", "16_yangi_tovar_10000_kod.mp4", 98),
        ("Tovar narxini qanday o'zgartiraman?", "10_narxni_ozgartirish.mp4", 48),
        ("PDF hujjatdan tovarlarni qanday kirim qilaman?", "20_pdf_dan_kirim.mp4", 110),
        ("Tugab qolayotgan tovarlarni qayerdan bilaman?", "21_kam_qolgan_tovarlar.mp4", 83),
    )),
    ("Hisobot", "i-chek", (
        ("Kunlik savdo va qarzlarni qayerda ko'raman?", "11_kunlik_hisobot.mp4", 49),
        ("Sof foydani qanday bilaman?", "15_sof_foyda.mp4", 58),
        ("Hisobot telefonga SMS bo'lib kelishi uchun nima qilaman?", "22_sms_xabarnoma.mp4", 119),
    )),
    ("Nosozlik", "i-ogoh", (
        ("Skaner o'qimayapti, nima qilaman?", "12_skaner_oqimayapti.mp4", 44),
        ("Chek chiqmayapti, nima qilaman?", "13_chek_chiqmayapti.mp4", 50),
        ("Tarozini qanday ulayman?", "tarozi_ulash.mp4", 76),
        ("Tarozi ulanmayapti, nima qilaman?", "14_tarozi_ulanmayapti.mp4", 45),
    )),
)
VIDEOLAR = {fayl for _, _, savollar in BOLIMLAR for _, fayl, _ in savollar}
TAROZIGA_OID = {"5_tarozi_etiketkasi.mp4", "tarozi_ulash.mp4", "14_tarozi_ulanmayapti.mp4"}
SMSGA_OID = {"22_sms_xabarnoma.mp4"}


def papka():
    return Path(settings.MALUMOT_DIR) / "faq_video"


def bolimlar():
    """Shu do'konda bor bo'limlarga oid va fayli joyida turgan savollar; bo'sh bo'lim chiqmaydi."""
    yopiq = (set() if brend.TAROZI else TAROZIGA_OID) | (SMSGA_OID if settings.LOKAL else set())
    natija, raqam = [], 0
    for nom, ikon, savollar in BOLIMLAR:
        ichi = []
        for savol, fayl, soniya in savollar:
            if fayl in yopiq or not (papka() / fayl).is_file():
                continue
            raqam += 1
            ichi.append({"raqam": raqam, "savol": savol, "fayl": fayl, "muqova": f"rasm/faq/{fayl[:-4]}.jpg",
                         "davomi": f"{soniya // 60}:{soniya % 60:02d}"})
        if ichi:
            natija.append({"nom": nom, "ikon": ikon, "savollar": ichi})
    return natija


@require_safe
def sahifa(request):
    from . import yordamchi         # u ham shu faylni import qiladi
    return render(request, "faq.html", {"bolimlar": bolimlar(), "yordamchi": yordamchi.sahifa_uchun(request)})


@require_safe
def video(request, nom):
    if nom not in VIDEOLAR:     # papkadagi boshqa fayl berilmaydi
        raise Http404
    try:
        fayl = open(papka() / nom, "rb")
    except OSError:
        raise Http404
    request.fon_sorovi = True       # seans yozilmaydi (xabar/middleware.py)
    hajm = (papka() / nom).stat().st_size
    boshi, oxiri = 0, hajm - 1
    oraliq = re.fullmatch(r"bytes=(\d*)-(\d*)", request.headers.get("Range", ""))
    qisman = bool(oraliq and any(oraliq.groups()))
    if qisman:
        a, b = oraliq.groups()
        if a:
            boshi, oxiri = int(a), min(int(b), oxiri) if b else oxiri
        else:                       # bytes=-500 — oxirgi 500 bayt
            boshi = max(hajm - int(b), 0)
        if boshi > oxiri:
            fayl.close()
            return HttpResponse(status=416, headers={"Content-Range": f"bytes */{hajm}"})
    fayl.seek(boshi)
    javob = FileResponse(_Qism(fayl, oxiri - boshi + 1), status=206 if qisman else 200, content_type="video/mp4")
    javob["Content-Length"] = oxiri - boshi + 1
    javob["Accept-Ranges"] = "bytes"
    javob["Cache-Control"] = "private, max-age=86400"
    if qisman:
        javob["Content-Range"] = f"bytes {boshi}-{oxiri}/{hajm}"
    return javob


class _Qism:
    """Faylning joriy joyidan `qoldi` baytgacha o'qiydi."""

    def __init__(self, fayl, qoldi):
        self.fayl, self.qoldi = fayl, qoldi

    def read(self, soni=-1):
        bolak = self.fayl.read(self.qoldi if soni < 0 else min(soni, self.qoldi))
        self.qoldi -= len(bolak)
        return bolak

    def close(self):
        self.fayl.close()
