"""SMS qaysi telefondan ketishini hostdagi `~/xozmag_malumot/.sms_telefon` fayliga yozadi.

    py -3 sms_ilova/telefon_tanla.py 1a2b-3c4d-5e6f-7a8b     (belgi ilova ekranida turadi)
    py -3 sms_ilova/telefon_tanla.py --ochir                 SMS to'xtaydi
"""
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from joylash_pythonanywhere import sorov, token_ol  # noqa: E402

belgi = "".join(sys.argv[1:]).replace("-", "").strip().lower()
if belgi != "ochir" and not re.fullmatch(r"[0-9a-f]{16}", belgi):
    raise SystemExit(__doc__)
kod, javob = sorov("xozmag", token_ol(), "POST", "files/path/home/xozmag/xozmag_malumot/.sms_telefon",
                   fayl=b"" if belgi == "ochir" else belgi.encode())
print("Yozildi" if kod in (200, 201) else f"XATO {kod}: {javob[:200]}")
