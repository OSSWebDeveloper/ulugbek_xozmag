"""Yig'ilgan APK ni saytga qo'yadi: telefonlardagi eski ilovalar shundan keyin yangilashni so'raydi.

    qur.bat assembleRelease
    py -3 sms_ilova/chiqar.py xozmag        (yoki aeq)
    py -3 sms_ilova/chiqar.py xozmag --holat        saytda hozir qaysi versiya turibdi

Saytni joylashga bog'liq emas: fayllar `~/xozmag_malumot/sms_apk/` ga boradi (qarz/sms_ilova.py).
Avval APK, keyin `ilova.json` yoziladi: yuklash yarmida uzilsa telefonlar eskisini ko'raveradi.
"""
import argparse
import hashlib
import json
import sys
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from joylash_pythonanywhere import sorov  # noqa: E402

DOKONLAR = {    # flavor: (PA akkaunti, serverdagi ma'lumot papkasi, Android paketi)
    "xozmag": ("xozmag", "xozmag_malumot", "uz.xozmag.sms"),
    "aeq": ("MRClaydsmasterpiece", "aeq_malumot", "uz.aeq.sms"),
}
YIGILGAN = Path("D:/android/build/xozmag_sms/outputs/apk")


def apk_ol(dokon, papka=None):
    """(fayl, ilova.json mazmuni). Boshqa do'konniki yoki imzosiz APK bo'lsa to'xtaydi."""
    papka = papka or YIGILGAN / dokon / "release"
    try:
        m = json.loads((papka / "output-metadata.json").read_text(encoding="utf-8"))
    except OSError:
        raise SystemExit(f"XATO: {papka} da APK yo'q. Avval: qur.bat assembleRelease")
    q = m["elements"][0]
    fayl = papka / q["outputFile"]
    if m["applicationId"] != DOKONLAR[dokon][2]:
        raise SystemExit(f"XATO: bu {m['applicationId']}, {dokon} emas")
    if "unsigned" in fayl.name:
        raise SystemExit("XATO: APK imzolanmagan, telefon uni eskisining ustiga o'rnatmaydi")
    versiya = (Path(__file__).resolve().parent / "versiya.txt").read_text(encoding="utf-8").strip()
    if q["versionName"] != versiya:
        raise SystemExit(f"XATO: APK {q['versionName']}, versiya.txt da {versiya}. Qayta yig'ing")
    baytlar = fayl.read_bytes()
    return baytlar, {"versiya": versiya, "sha256": hashlib.sha256(baytlar).hexdigest(), "hajm": len(baytlar)}


def main():
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("dokon", choices=DOKONLAR)
    p.add_argument("--holat", action="store_true")
    a = p.parse_args()
    user, malumot, _ = DOKONLAR[a.dokon]
    token = (Path.home() / f".{a.dokon}_pa_token").read_text(encoding="utf-8-sig").strip()
    papka = f"files/path/home/{user}/{malumot}/sms_apk/"
    kod, matn = sorov(user, token, "GET", papka + "ilova.json")
    if kod not in (200, 404):
        raise SystemExit(f"XATO {kod}: {matn[:200]}")
    bor = json.loads(matn)["versiya"] if kod == 200 else ""
    print(f"  Saytda: {bor or 'APK yoq'}")
    if a.holat:
        return
    baytlar, ilova = apk_ol(a.dokon)
    if bor and tuple(map(int, bor.split("."))) > tuple(map(int, ilova["versiya"].split("."))):
        raise SystemExit(f"XATO: saytda yangirog'i turibdi ({bor})")
    for nom, ichi in ((f"{ilova['versiya']}.apk", baytlar), ("ilova.json", json.dumps(ilova).encode())):
        kod, matn = sorov(user, token, "POST", papka + nom, fayl=ichi)
        if kod not in (200, 201):
            raise SystemExit(f"XATO: {nom} yuklanmadi: {kod} {matn[:200]}")
        print(f"  {nom} yuklandi ({len(ichi) // 1024} KB)")
    manzil = f"https://{user.lower()}.pythonanywhere.com/sms/ilova/"
    with urllib.request.urlopen(urllib.request.Request(manzil, method="HEAD"), timeout=120) as r:
        if int(r.headers["Content-Length"]) != ilova["hajm"]:
            raise SystemExit("XATO: sayt boshqa hajmdagi faylni beryapti")
    print(f"Tayyor: {a.dokon} v{ilova['versiya']}  {manzil}")


if __name__ == "__main__":
    main()
