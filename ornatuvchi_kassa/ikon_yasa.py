"""static/img/bizaropos.ico ni yasaydi — saytdagi logotip (ko'k kvadrat + oq do'kon belgisi).

Tray, Desktop yorlig'i va o'rnatuvchi exe shu ikonkadan foydalanadi. Belgi templates/ikonlar.html
dagi `i-dokon` (24x24, stroke 2) bilan bir xil chiziladi; fon .yon-menyu .logo dagi gradient.
Ishga tushirish:  python ornatuvchi_kassa/ikon_yasa.py
"""
import math
from pathlib import Path

from PIL import Image, ImageDraw

ILDIZ = Path(__file__).resolve().parent.parent
KATTA = 1024                      # 4x katta chizib, keyin kichraytiriladi — silliq chiqadi
URGU, URGU_QUYUQ = (0x46, 0x8F, 0xF3), (0x2F, 0x7A, 0xE0)
OLCHAMLAR = [16, 20, 24, 32, 40, 48, 64, 128, 256]


def fon():
    """150° gradient, burchaklari yumaloq kvadrat."""
    g = Image.new('RGB', (KATTA, KATTA))
    px = g.load()
    burchak = math.radians(150)
    dx, dy = math.sin(burchak), -math.cos(burchak)
    for y in range(KATTA):
        for x in range(KATTA):
            t = ((x - KATTA / 2) * dx + (y - KATTA / 2) * dy) / KATTA + 0.5
            t = min(1, max(0, t))
            px[x, y] = tuple(round(a + (b - a) * t) for a, b in zip(URGU, URGU_QUYUQ))
    maska = Image.new('L', (KATTA, KATTA), 0)
    ImageDraw.Draw(maska).rounded_rectangle((0, 0, KATTA - 1, KATTA - 1), radius=int(KATTA * 0.24), fill=255)
    rasm = Image.new('RGBA', (KATTA, KATTA), (0, 0, 0, 0))
    rasm.paste(g, (0, 0), maska)
    return rasm


def belgi(rasm, ulush=0.66):
    """i-dokon: tom, uchta yarim doira, devor, eshik — oq, yumaloq uchli chiziq."""
    d = ImageDraw.Draw(rasm)
    k = KATTA * ulush / 24                       # 1 SVG birligi = k piksel
    o = (KATTA - 24 * k) / 2
    w = 2 * k * 1.1                              # kichik o'lchamda ham ko'rinsin
    oq = (255, 255, 255, 255)

    def p(x, y):
        return (o + x * k, o + y * k)

    def nuqta(x, y):
        cx, cy = p(x, y)
        d.ellipse((cx - w / 2, cy - w / 2, cx + w / 2, cy + w / 2), fill=oq)

    def chiziq(*nuqtalar):
        d.line([p(*n) for n in nuqtalar], fill=oq, width=round(w), joint='curve')
        for n in nuqtalar:
            nuqta(*n)

    chiziq((3, 9.5), (4.5, 4), (19.5, 4), (21, 9.5))          # tom
    for x0 in (3, 9, 15):                                     # yarim doiralar (pastga)
        cx, cy = p(x0 + 3, 9.5)
        r = 3 * k
        d.arc((cx - r, cy - r, cx + r, cy + r), 0, 180, fill=oq, width=round(w))
    chiziq((5, 12), (5, 20), (19, 20), (19, 12))              # devor
    chiziq((9.5, 20), (9.5, 15), (14.5, 15), (14.5, 20))      # eshik
    return rasm


def main():
    rasm = belgi(fon())
    chiqish = ILDIZ / 'static/img/bizaropos.ico'
    rasm.resize((256, 256), Image.LANCZOS).save(chiqish, sizes=[(s, s) for s in OLCHAMLAR])
    rasm.resize((256, 256), Image.LANCZOS).save(ILDIZ / 'build/ikon_256.png') if (ILDIZ / 'build').is_dir() else None
    print('yozildi:', chiqish)


if __name__ == '__main__':
    main()
