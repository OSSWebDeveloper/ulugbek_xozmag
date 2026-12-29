"""AI qidiruvni jonli saytga ulash. Kalit nusxa olingan joydan (buferdan) o'qiladi:
ekranga, jurnalga va kompyuterdagi faylga yozilmaydi, faqat serverdagi ai_qidiruv.json ga tushadi.

    py -3 ai_ulash.py            kalitni sinab, saytga qo'yadi
    py -3 ai_ulash.py --holat    yoqilganmi (sarfi mobil «AI» bo'limida)
    py -3 ai_ulash.py --ochir    o'chiradi (kalit serverdan ham o'chadi)

FAQ sahifasidagi AI yordamchi (config/yordamchi.py) shu kalit bilan ishlaydi:

    py -3 ai_ulash.py --yordamchi            yoqadi yoki bilimini yangilaydi (kalit serverdan olinadi)
    py -3 ai_ulash.py --yordamchi --ochir    faqat yordamchini o'chiradi
"""
import json
import os
import subprocess
import sys

import joylash_pythonanywhere as joylash

FOYDALANUVCHI = "xozmag"
PAPKA = "files/path/home/xozmag/xozmag_malumot/"
SDK = "anthropic==2.25.0"
LUGAT = ["germetik", "kley", "lampa", "rezetka", "silikon", "smesitel", "sverlo", "truba"]
SAVOL = "suv otkazmaydigan yelim"


def bufer():
    import tkinter
    oyna = tkinter.Tk()
    oyna.withdraw()
    try:
        return oyna.clipboard_get().strip()
    except tkinter.TclError:
        return ""
    finally:
        oyna.destroy()


def buferni_tozala():
    subprocess.run("echo.|clip", shell=True, check=False)


def server(usul, nom, fayl=None):
    return joylash.sorov(FOYDALANUVCHI, joylash.token_ol(), usul, PAPKA + nom, fayl=fayl)


def oqi(nom):
    kod, matn = server("GET", nom)
    if kod == 404:
        return {}
    if kod != 200:
        raise SystemExit("XATO: server javobi %s" % kod)
    return json.loads(matn)


def ishga_tushir(amal):
    """AI ga murojaat qiladigan `amal` ni bajaradi. Kalit yoki kredit yaroqsiz bo'lsa shu yerda to'xtaydi."""
    try:
        import anthropic
    except ImportError:
        print("Kerakli paket o'rnatilyapti (bir marta)...")
        subprocess.check_call([sys.executable, "-m", "pip", "install", "--user", "-q", SDK])
        import site
        if site.getusersitepackages() not in sys.path:
            sys.path.append(site.getusersitepackages())
        import anthropic
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
    import django
    django.setup()
    try:
        return amal()
    except anthropic.AuthenticationError:
        raise SystemExit("XATO: kalit noto'g'ri yoki o'chirilgan. Yangisini yarating.")
    except anthropic.APIStatusError as e:
        if "not scoped to a workspace" in str(e):
            raise SystemExit("XATO: kalitning Scope qismida Default workspace tanlanmagan. Yangisini yarating.")
        if "credit" in str(e).lower():
            raise SystemExit("XATO: hisobda pul yo'q. platform.claude.com, Billing, Buy credits.")
        raise SystemExit("XATO: AI javobi %s (%s)" % (e.status_code, type(e).__name__))
    except anthropic.APIConnectionError:
        raise SystemExit("XATO: AI serveriga ulanib bo'lmadi. Internetni tekshiring.")


def sina(sozlama):
    """Bitta haqiqiy so'rov."""
    def amal():
        from ombor import ai_qidiruv
        javob = ai_qidiruv.javob_ol(sozlama, LUGAT, SAVOL)
        return "".join(b.text for b in javob.content if b.type == "text").strip()
    return ishga_tushir(amal)


def yordamchini_ula():
    sozlama = oqi("ai_qidiruv.json")
    if not (sozlama.get("yoqilgan") and sozlama.get("kalit") and sozlama.get("provayder", "claude") == "claude"):
        raise SystemExit("XATO: avval Claude kaliti ulansin: py ai_ulash.py")
    eski = oqi("yordamchi.json")

    def amal():
        from config import yordamchi
        return yordamchi.tayyorla(sozlama, eski)
    natija = ishga_tushir(amal)
    kod, _ = server("POST", "yordamchi.json", json.dumps(natija).encode())
    if kod not in (200, 201):
        raise SystemExit("XATO: serverga yozilmadi (%s)" % kod)
    print("TAYYOR: yordamchi %s (%s)." % ("bilimi yangilandi" if eski else "ulandi", natija["model"]))


def yordamchi_holati():
    a = oqi("yordamchi.json")
    if not a:
        return "o'chiq"
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
    import django
    django.setup()
    from config.yordamchi import bilim_izi
    return "YOQILGAN" + ("" if a.get("bilim") == bilim_izi() else ", bilimi eskirgan: py ai_ulash.py --yordamchi")


def main():
    if "--holat" in sys.argv:
        s = oqi("ai_qidiruv.json")
        print("AI qidiruv:", "YOQILGAN" if s.get("yoqilgan") and s.get("kalit") else "o'chiq")
        print("AI yordamchi:", yordamchi_holati())
        return
    if "--ochir" in sys.argv:
        kod, _ = server("DELETE", "yordamchi.json" if "--yordamchi" in sys.argv else "ai_qidiruv.json")
        print("O'chirildi" if kod in (204, 404) else "XATO: server javobi %s" % kod)
        return
    if "--yordamchi" in sys.argv:
        yordamchini_ula()
        return
    input("API kalitni nusxalang (Copy), keyin shu yerda Enter bosing: ")
    api_kalit = bufer()
    if (not api_kalit.startswith("sk-ant-") or api_kalit.startswith("sk-ant-admin")
            or len(api_kalit.split()) != 1):
        raise SystemExit("XATO: nusxalangan narsa API kalit emas (u «sk-ant-» bilan boshlanadi).")
    sozlama = {"yoqilgan": True, "provayder": "claude", "kalit": api_kalit}
    print("Kalit sinalyapti...")
    print("AI javobi:", sina(sozlama))
    kod, _ = server("POST", "ai_qidiruv.json", json.dumps(sozlama).encode())
    if kod not in (200, 201):
        raise SystemExit("XATO: serverga yozilmadi (%s)" % kod)
    buferni_tozala()
    print("TAYYOR: AI qidiruv saytga ulandi.")


if __name__ == "__main__":
    main()
