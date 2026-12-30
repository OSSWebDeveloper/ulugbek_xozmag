# Saytdagi bazani tiklash

## Joylashda nima bo'ladi

`py joylash_pythonanywhere.py` yangi versiyani avval bazaning **nusxasida** sinaydi. Sinovdan o'tmasa yoki
`migrate` yiqilsa, sayt **avvalgi versiyada** ishlayveradi, baza o'zgarmaydi, skript esa `XATO` deb yozadi.
Sababi serverdagi `~/xozmag_joylash.log` faylida (`RAD` qatori). Xatoni tuzatib qayta joylang.

Har yangilashdan oldin bazaning nusxasi olinadi (oxirgi 3 tasi turadi):
`~/xozmag_malumot/joylash_nusxa/SANA-VAQT_vESKI_VERSIYA.sqlite3.gz`

## Nusxadan qaytarish

Faqat baza haqiqatan buzilgan bo'lsa. **Nusxadan keyin qilingan sotuv va qarzlar yo'qoladi.**

1. Kassalarda ishni to'xtating.
2. PythonAnywhere → **Consoles** → Bash (nom o'rniga kerakli nusxani yozing):

```bash
cd ~/xozmag_malumot
ls joylash_nusxa/
cp db.sqlite3 db.buzilgan.sqlite3
gunzip -c joylash_nusxa/NUSXA_NOMI.sqlite3.gz > db.tiklangan
python3 -c "import sqlite3; print(sqlite3.connect('db.tiklangan').execute('PRAGMA integrity_check').fetchone())"
```

3. `('ok',)` chiqsa:

```bash
rm -f db.sqlite3-journal db.sqlite3-wal db.sqlite3-shm
mv db.tiklangan db.sqlite3
```

4. **Web** bo'limida **Reload** tugmasini bosing.
5. Hammasi joyida bo'lsa `rm db.buzilgan.sqlite3` (diskda joy kam).

Yangi versiya o'rnatilgan bo'lsa, qayta yuklashda u nusxaga `migrate` ni yana qo'llaydi (bu odatda kerakli narsa).
Eski versiyaga ham qaytish kerak bo'lsa, o'z kompyuteringizda o'sha versiyaning tegiga o'ting
(`git checkout vX.Y.Z`), `py joylash_pythonanywhere.py` ni ishga tushiring, **keyin** bazani tiklang.
