"""FAQ videolarini PythonAnywhere'ga yuklaydi (config/faq.py). Kodni joylashga bog'liq emas.

    py faq_yukla.py                 saytda yo'q videolarni yuklaydi
    py faq_yukla.py --hammasi       hammasini qaytadan (video almashganda)
    py faq_yukla.py --holat         saytda nechta video borligini ko'rsatadi, hech narsa o'zgartirmaydi

Videolar shu papkadagi `faq_video/` dan olinadi, `~/xozmag_malumot/faq_video/` ga boradi. `/faq/video/`
nginx'ga ulanadi: video kassaning yagona jarayonini band qilmaydi (lekin login so'ralmaydi).
"""
import argparse
import json
import re
from pathlib import Path

from joylash_pythonanywhere import sorov, token_ol

ILDIZ = Path(__file__).resolve().parent
URL = "/faq/video/"


def nomlar():
    """config/faq.py dagi videolar (Django'siz o'qiladi)."""
    return re.findall(r'"([\w.]+\.mp4)", \d+\)', (ILDIZ / "config/faq.py").read_text(encoding="utf-8"))


def main():
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--akkaunt", default="xozmag")
    p.add_argument("--hammasi", action="store_true")
    p.add_argument("--holat", action="store_true")
    a = p.parse_args()
    user, token = a.akkaunt, token_ol()
    domen = f"{user}.pythonanywhere.com"
    papka = f"/home/{user}/xozmag_malumot/faq_video/"

    kod, matn = sorov(user, token, "GET", "files/path" + papka)
    if kod not in (200, 404):
        raise SystemExit(f"XATO {kod}: {matn[:200]}")
    bor = set(json.loads(matn)) if kod == 200 else set()
    kerak = nomlar()
    print(f"  Saytda {len(bor & set(kerak))} / {len(kerak)} ta video")
    if a.holat:
        return
    yoq = [n for n in kerak if not (ILDIZ / "faq_video" / n).is_file()]
    if yoq:
        raise SystemExit("XATO: faq_video/ da yo'q: " + ", ".join(yoq))
    for n in kerak:
        if n in bor and not a.hammasi:
            continue
        baytlar = (ILDIZ / "faq_video" / n).read_bytes()
        kod, matn = sorov(user, token, "POST", "files/path" + papka + n, fayl=baytlar)
        if kod not in (200, 201):
            raise SystemExit(f"XATO: {n} yuklanmadi: {kod} {matn[:200]}")
        print(f"  {n} yuklandi ({len(baytlar) // 1024} KB)")

    kod, matn = sorov(user, token, "GET", f"webapps/{domen}/static_files/")
    if kod != 200:
        raise SystemExit(f"XATO {kod}: {matn[:200]}")
    if URL not in {s["url"] for s in json.loads(matn)}:
        kod, matn = sorov(user, token, "POST", f"webapps/{domen}/static_files/", {"url": URL, "path": papka})
        if kod not in (200, 201):
            raise SystemExit(f"XATO: {URL} ulanmadi: {kod} {matn[:200]}")
        kod, matn = sorov(user, token, "POST", f"webapps/{domen}/reload/")
        print(f"  {URL} ulandi, qayta yuklash: {kod}")
    print(f"Tayyor: https://{domen}/faq/")


if __name__ == "__main__":
    main()
