"""Hisobot -> Cheklar ro'yxati -> Import: boshqa dasturdagi cheklarni Excel orqali kiritish."""
import io
from datetime import datetime, timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse
from django.utils import timezone
from openpyxl import Workbook, load_workbook

from config.sinov import KirganTest
from ombor.models import Mahsulot, OmborHarakati
from ombor.test_excel_qarzdor import yangi_qarzdor
from qarz.models import Hudud, Qarz, QarzQator, Qarzdor, Tolov
from sotuv.models import ChekImport, Sotuv, SotuvQator

SARLAVHA = ["Sana", "Chek", "Turi", "Kassir", "Tovar nomi", "Birlik", "Miqdor", "Narxi", "Valyuta",
            "To'landi (so'm)", "To'landi ($)", "Qarzga (so'm)", "Qarzga ($)",
            "Familiya", "Ism", "Telefon", "Hudud", "Izoh"]
KUN1 = datetime(2026, 11, 25, 10, 15)
KUN2 = datetime(2026, 11, 26, 16, 40)


def xlsx(satrlar, sarlavha=SARLAVHA, varaq="Cheklar"):
    wb = Workbook()
    ws = wb.active
    ws.title = varaq
    ws.append(sarlavha)
    for s in satrlar:
        ws.append(s)
    b = io.BytesIO()
    wb.save(b)
    return b.getvalue()


def satr(sana, chek, turi, nom, miqdor, narx, valyuta="so'm", tolandi=None, tolandi_d=None,
         qarzga=None, qarzga_d=None, familiya=None, ism=None, telefon=None, hudud=None,
         kassir="sinov", birlik=None, izoh=None):
    return [sana, chek, turi, kassir, nom, birlik, miqdor, narx, valyuta, tolandi, tolandi_d,
            qarzga, qarzga_d, familiya, ism, telefon, hudud, izoh]


class ChekImportTest(KirganTest):
    def setUp(self):
        super().setUp()
        # Boshqa dasturda kodi boshqacha — tovar nomi bo'yicha topilishi kerak
        self.sement = Mahsulot.objects.create(kod='0007', nom='Sement M400', qoldiq=40,
                                              narx=65000, birlik='qop')
        self.boyoq = Mahsulot.objects.create(kod='0008', nom="Bo'yoq oq", qoldiq=10, narx=45,
                                             valyuta='dollar')
        self.karimov = yangi_qarzdor('Karimov', 'Anvar', telefon='901234567', hudud='Hudud 3')

    def yukla(self, baytlar, nom='eski dastur.xlsx', ayir=False):
        data = {'fayl': SimpleUploadedFile(nom, baytlar), 'izoh': 'sinov'}
        if ayir:
            data['qoldiqdan_ayir'] = 'on'
        return self.client.post(reverse('sotuv:hisobot_import'), data)

    def qoralama(self, satrlar, ayir=False, **k):
        r = self.yukla(xlsx(satrlar, **k), ayir=ayir)
        self.assertEqual(r.status_code, 302, getattr(r, 'context', None) and r.context['form'].errors)
        return ChekImport.objects.latest('pk')

    def amal(self, imp, amal):
        return self.client.post(reverse('sotuv:hisobot_import_amal', args=[imp.pk]),
                                {'amal': amal}, follow=True)

    def asosiy_fayl(self):
        return [
            # 101 — naqd, ikki tovar: biri omborda (nomi bo'yicha), biri yo'q
            satr(KUN1, 101, "Naqd", "sement m400", 2, 65000, tolandi=130000),
            satr(KUN1, 101, "Naqd", "Mix 100 mm", 1.5, 22000, birlik="kg"),
            # 102 — qarz, dollarda, yangi qarzdor, 10 $ darrov to'langan
            satr(KUN2, 102, "Qarz", "Bo'yoq oq", 1, 45, valyuta="$", tolandi_d=10, qarzga_d=35,
                 familiya="Toshmatov", ism="Ali", telefon="+998 93 111 22 33", hudud="Yangi hudud"),
            # 103 — naqd + qarz, bazadagi qarzdor (telefon bo'yicha)
            satr(KUN2, 103, "Naqd + qarz", "Sement M400", 3, None, tolandi=100000, qarzga=95000,
                 familiya="Karimov", ism="Anvar", telefon="90 123 45 67"),
        ]

    # ---------- Qoralama ----------

    def test_hisobot_has_import_button(self):
        r = self.client.get(reverse('sotuv:hisobot'))
        self.assertContains(r, reverse('sotuv:hisobot_import'))

    def test_upload_makes_draft_only(self):
        imp = self.qoralama(self.asosiy_fayl())
        self.assertEqual(imp.holat, ChekImport.QORALAMA)
        self.assertFalse(Sotuv.objects.exists())
        self.assertEqual(Qarz.objects.count(), 0)
        self.assertEqual(Mahsulot.objects.count(), 2)
        r = self.client.get(reverse('sotuv:hisobot_import_korish', args=[imp.pk]))
        self.assertContains(r, 'Mix 100 mm')
        self.assertContains(r, 'Toshmatov Ali')
        s = r.context['sanoq']
        self.assertEqual((s['qollanadi'], s['sotuv'], s['qarz'], s['xato']), (3, 2, 1, 0))
        self.assertEqual(s['tolandi'], Decimal('230000'))
        self.assertEqual(s['qarzga'], Decimal('95000'))
        self.assertEqual(s['qarzga_d'], Decimal('35'))
        self.assertEqual((s['yangi_tovarlar'], s['yangi_qarzdorlar']), (1, 1))

    # ---------- Qo'llash ----------

    def test_apply_creates_receipts_debts_and_keeps_stock(self):
        imp = self.qoralama(self.asosiy_fayl())
        r = self.amal(imp, 'qollash')
        self.assertContains(r, 'Cheklar kiritildi')
        imp.refresh_from_db()
        self.assertEqual(imp.holat, ChekImport.QOLLANDI)

        s101 = Sotuv.objects.get(izoh__contains='chek 101')
        self.assertTrue(s101.yakunlangan)
        self.assertEqual(timezone.localtime(s101.sana).replace(tzinfo=None), KUN1)
        self.assertEqual(s101.jami, Decimal('130000'))
        self.assertEqual(s101.kassir.username, self.LOGIN)
        self.assertEqual(s101.qatorlar.count(), 2)
        mix = Mahsulot.objects.get(nom='Mix 100 mm')
        self.assertFalse(mix.faol)
        self.assertEqual((mix.qoldiq, mix.birlik), (0, 'kg'))
        self.assertEqual(s101.qatorlar.get(mahsulot=self.sement).miqdor, 2)

        # Qarz hujjati (qatorlari bilan) + darrov to'langan qismi
        q102 = Qarz.objects.get(izoh__contains='chek 102')
        self.assertIsNone(q102.sotuv_id)
        self.assertEqual(q102.jami_dollar, Decimal('45'))
        self.assertEqual(q102.qatorlar.get().mahsulot, self.boyoq)
        toshmatov = q102.qarzdor
        self.assertEqual((toshmatov.familiya, toshmatov.hudud.nom), ('Toshmatov', 'Yangi hudud'))
        self.assertEqual(toshmatov.balans_dollar, Decimal('35'))
        self.assertEqual(Tolov.objects.get(qarz=q102).summa, Decimal('10'))

        # Naqd + qarz: chek + chekka bog'langan qarz, bazadagi qarzdorga
        s103 = Sotuv.objects.get(izoh__contains='chek 103')
        self.assertEqual(s103.jami, Decimal('100000'))
        self.assertEqual(s103.qarz.qarzdor, self.karimov)
        self.assertEqual(s103.umumiy_jami, Decimal('195000'))
        self.assertEqual(Qarzdor.objects.count(), 2)

        # Ombor qoldig'i o'zgarmaydi
        self.sement.refresh_from_db()
        self.assertEqual(self.sement.qoldiq, 40)
        self.assertFalse(OmborHarakati.objects.exists())

        # Hisobotda shu kunlar bo'yicha ko'rinadi
        r = self.client.get(reverse('sotuv:hisobot'), {'dan': '2026-11-25', 'gacha': '2026-11-26'})
        self.assertEqual(r.context['soni'], 2)
        self.assertEqual(r.context['jami_som'], Decimal('230000'))

    def test_same_file_again_is_skipped(self):
        self.amal(self.qoralama(self.asosiy_fayl()), 'qollash')
        imp2 = self.qoralama(self.asosiy_fayl())
        s = ChekImport.objects.get(pk=imp2.pk)
        self.assertEqual(s.reja['cheklar'][0]['takror'], 'avvalgi importda kiritilgan')
        r = self.amal(imp2, 'qollash')
        self.assertContains(r, "Qo&#x27;llanadigan chek yo&#x27;q")
        self.assertEqual(Sotuv.objects.count(), 2)

    def test_two_drafts_of_same_file_apply_once(self):
        a = self.qoralama(self.asosiy_fayl())
        b = self.qoralama(self.asosiy_fayl())
        self.amal(a, 'qollash')
        self.amal(b, 'qollash')
        self.assertEqual(Sotuv.objects.count(), 2)
        b.refresh_from_db()
        self.assertEqual(b.holat, ChekImport.QORALAMA)

    def test_money_from_price_when_no_money_columns(self):
        imp = self.qoralama([
            satr(KUN1, "A1", "Naqd", "Sement M400", 2, 60000),
            satr(KUN1, "A2", "Qarz", "Sement M400", 1, 61000, familiya="Karimov", ism="Anvar"),
        ])
        self.amal(imp, 'qollash')
        self.assertEqual(Sotuv.objects.get().jami, Decimal('120000'))
        q = Qarz.objects.get()
        self.assertEqual((q.jami, q.qarzdor), (Decimal('61000'), self.karimov))

    def test_rows_without_receipt_number_grouped_when_consecutive(self):
        imp = self.qoralama([
            satr(KUN1, None, "Naqd", "Sement M400", 1, 65000),
            satr(KUN1, None, "Naqd", "Bo'yoq oq", 1, 45, valyuta="$"),
            satr(KUN2, None, "Naqd", "Sement M400", 1, 65000),
        ])
        self.amal(imp, 'qollash')
        self.assertEqual(Sotuv.objects.count(), 2)
        birinchi = Sotuv.objects.order_by('sana').first()
        self.assertEqual((birinchi.jami, birinchi.jami_dollar), (Decimal('65000'), Decimal('45')))

    def test_same_new_debtor_with_different_phone_formats_is_one(self):
        imp = self.qoralama([
            satr(KUN1, 1, "Qarz", "Sement M400", 1, 65000, familiya="Rahimov", ism="Bekzod",
                 telefon="+998 90 555 44 33", hudud="Hudud 2"),
            satr(KUN1, 2, "Qarz", "Sement M400", 1, 65000, familiya="Rahimov", ism="Bekzod",
                 telefon="905554433"),
            satr(KUN2, 3, "Qarz", "Sement M400", 1, 65000, familiya="rahimov", ism="bekzod"),
        ])
        self.assertEqual(len(imp.reja['yangi_qarzdorlar']), 1)
        self.amal(imp, 'qollash')
        q = Qarzdor.objects.get(familiya='Rahimov')
        self.assertEqual((q.hudud.nom, q.balans), ('Hudud 2', Decimal('195000')))
        # Bazadagi qarzdor telefonida +998 bo'lsa ham topiladi
        imp2 = self.qoralama([satr(KUN2, 9, "Qarz", "Sement M400", 1, 1000, familiya="Karimov",
                                   ism="Anvar", telefon="+998901234567")])
        self.assertEqual(imp2.reja['cheklar'][0]['qarzdor']['id'], self.karimov.pk)

    def test_errors_are_skipped(self):
        imp = self.qoralama([
            satr(KUN1, 1, "Qarz", "Sement M400", 1, 65000),                  # qarzdor yo'q
            satr("kecha", 2, "Naqd", "Sement M400", 1, 65000),               # sana yomon
            satr(KUN1, 3, "Naqd", "Sement M400", 0, 65000),                  # miqdor 0
            satr(KUN1, 4, "Naqd", "Sement M400", 1, None),                   # summa noma'lum
            satr(KUN1, 5, "Naqd", "Sement M400", 1, 65000),
        ])
        xatolar = [c['xato'] for c in imp.reja['cheklar']]
        self.assertIn('qarzdor', xatolar[0])
        self.assertIn('Sana', xatolar[1])
        self.assertIn('miqdor', xatolar[2])
        self.assertIn('summa', xatolar[3])
        self.assertEqual(xatolar[4], '')
        self.amal(imp, 'qollash')
        self.assertEqual(Sotuv.objects.count(), 1)

    def test_russian_headers_and_title_rows(self):
        wb = Workbook()
        ws = wb.active
        ws.title = 'Отчёт'
        ws.append(['Отчёт по продажам'])
        ws.append([])
        ws.append(['Дата', '№ чека', 'Наименование', 'Кол-во', 'Цена', 'Сумма', 'Кассир'])
        ws.append(['25.11.2026 10:15', 7, 'Сement-yo‘q tovar', 2, 1000, 2000, 'boshqa'])
        b = io.BytesIO()
        wb.save(b)
        r = self.yukla(b.getvalue())
        self.assertEqual(r.status_code, 302)
        imp = ChekImport.objects.latest('pk')
        c = imp.reja['cheklar'][0]
        self.assertEqual((c['xato'], c['tolandi'], c['kassir']), ('', '2000.00', None))
        self.amal(imp, 'qollash')
        s = Sotuv.objects.get()
        self.assertIsNone(s.kassir)
        self.assertIn('kassir: boshqa', s.izoh)

    def test_template_download_and_empty_template_rejected(self):
        r = self.client.get(reverse('sotuv:hisobot_import_shablon'))
        wb = load_workbook(io.BytesIO(r.content))
        self.assertEqual(wb.sheetnames, ['Cheklar', 'Namuna', "Yo'riqnoma"])
        r = self.yukla(r.content)
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "birorta ham chek qatori yo")
        self.assertFalse(ChekImport.objects.exists())

    def test_wrong_file(self):
        r = self.yukla(xlsx([["x", 1]], sarlavha=["Nimadir", "Boshqa"]))
        self.assertContains(r, "cheklar varag")
        r = self.yukla(b'not excel')
        self.assertContains(r, "ochib bo")

    def test_site_own_export_sheet_is_readable(self):
        s = Sotuv.objects.create(kassir=get_user_model().objects.get(username=self.LOGIN),
                                 yakunlangan=True, jami=50000)
        SotuvQator.objects.create(sotuv=s, mahsulot=self.sement, miqdor=1, narx=65000)
        Qarz.objects.create(qarzdor=self.karimov, sotuv=s, jami=15000, yakunlangan=True)
        Sotuv.objects.filter(pk=s.pk).update(sana=timezone.now() - timedelta(days=1))
        r = self.client.get(reverse('ombor:eksport'))
        baytlar = b''.join(r.streaming_content) if r.streaming else r.content
        imp = self.qoralama_bayt(baytlar)
        self.assertEqual(imp.varaq, 'Sotuvlar')
        c = imp.reja['cheklar'][0]
        self.assertEqual((c['xato'], c['hujjat'], c['tolandi'], c['qarzga']),
                         ('', 'sotuv', '50000.00', '15000.00'))
        self.assertEqual(c['qarzdor']['id'], self.karimov.pk)

    def qoralama_bayt(self, baytlar):
        r = self.yukla(baytlar)
        self.assertEqual(r.status_code, 302)
        return ChekImport.objects.latest('pk')

    # ---------- Bekor qilish ----------

    def test_undo_removes_everything_created(self):
        imp = self.qoralama(self.asosiy_fayl())
        self.amal(imp, 'qollash')
        r = self.amal(imp, 'bekor')
        self.assertContains(r, 'Import bekor qilindi')
        self.assertFalse(Sotuv.objects.exists())
        self.assertFalse(Qarz.objects.exists())
        self.assertFalse(Tolov.objects.exists())
        self.assertEqual(list(Qarzdor.objects.all()), [self.karimov])
        self.assertFalse(Mahsulot.objects.filter(nom='Mix 100 mm').exists())
        self.assertEqual(Mahsulot.objects.count(), 2)
        self.assertTrue(Hudud.objects.filter(nom='Yangi hudud').exists())  # hudud qolaveradi
        # Bekor qilingandan keyin shu fayl yana kiritiladi
        imp2 = self.qoralama(self.asosiy_fayl())
        self.assertEqual(imp2.reja['cheklar'][0]['takror'], '')

    def test_undo_blocked_after_return(self):
        imp = self.qoralama(self.asosiy_fayl())
        self.amal(imp, 'qollash')
        SotuvQator.objects.filter(mahsulot=self.sement).update(qaytarilgan=1)
        r = self.amal(imp, 'bekor')
        self.assertContains(r, 'Bekor qilib bo')
        self.assertEqual(Sotuv.objects.count(), 2)

    def test_undo_blocked_after_payment(self):
        for valyuta, summa in (("so'm", 500000), ("$", 50)):
            with self.subTest(valyuta=valyuta):
                imp = self.qoralama([satr(KUN1, f"T{summa}", "Qarz", "Sement M400", 1, summa,
                                          valyuta=valyuta, familiya="Karimov", ism="Anvar")])
                self.amal(imp, 'qollash')
                t = Tolov.objects.create(qarzdor=self.karimov, summa=summa,
                                         valyuta='som' if valyuta == "so'm" else 'dollar')
                r = self.client.get(reverse('sotuv:hisobot_import_korish', args=[imp.pk]))
                self.assertContains(r, 'keyin qaytarish yoki to')
                self.assertContains(r, 'Karimov Anvar allaqachon pul to')
                r = self.amal(imp, 'bekor')
                self.assertContains(r, 'keyin qaytarish yoki to')
                self.assertContains(r, 'Karimov Anvar allaqachon pul to')
                imp.refresh_from_db()
                self.assertEqual(imp.holat, ChekImport.QOLLANDI)
                self.assertEqual((self.karimov.balans, self.karimov.balans_dollar), (0, 0))
                t.delete()
                self.assertContains(self.amal(imp, 'bekor'), 'Import bekor qilindi')   # to'lovsiz o'chadi

    def test_undo_allowed_when_other_debt_covers_payment(self):
        Qarz.objects.create(qarzdor=self.karimov, jami=500000, yakunlangan=True)
        imp = self.qoralama([satr(KUN1, 1, "Qarz", "Sement M400", 1, 500000,
                                  familiya="Karimov", ism="Anvar")])
        self.amal(imp, 'qollash')
        Tolov.objects.create(qarzdor=self.karimov, summa=500000)
        r = self.amal(imp, 'bekor')
        self.assertContains(r, 'Import bekor qilindi')
        self.assertEqual(self.karimov.balans, 0)

    def qarz_importi(self, chek=1):
        imp = self.qoralama([satr(KUN1, chek, "Qarz", "Sement M400", 1, 65000,
                                  familiya="Karimov", ism="Anvar")])
        self.amal(imp, 'qollash')
        imp.refresh_from_db()
        return imp

    def bekor_holati(self, imp):
        self.amal(imp, 'bekor')
        imp.refresh_from_db()
        return imp.holat

    def test_undo_allowed_for_debtor_with_older_advance(self):
        Tolov.objects.create(qarzdor=self.karimov, summa=100000)
        self.assertEqual(self.bekor_holati(self.qarz_importi()), ChekImport.BEKOR)
        self.assertEqual(self.karimov.balans, -100000)

    def test_undo_blocked_for_advance_debtor_who_paid_later(self):
        Tolov.objects.create(qarzdor=self.karimov, summa=10000)
        imp = self.qarz_importi()
        Tolov.objects.create(qarzdor=self.karimov, summa=55000)
        self.assertEqual(self.bekor_holati(imp), ChekImport.QOLLANDI)

    def test_undo_blocked_after_back_dated_payment(self):
        imp = self.qarz_importi()
        t = Tolov.objects.create(qarzdor=self.karimov, summa=65000)
        Tolov.objects.filter(pk=t.pk).update(sana=timezone.now() - timedelta(days=400))
        self.assertEqual(self.bekor_holati(imp), ChekImport.QOLLANDI)

    def test_undo_allowed_when_later_payment_was_given_back(self):
        Tolov.objects.create(qarzdor=self.karimov, summa=100000)
        imp = self.qarz_importi()
        Tolov.objects.create(qarzdor=self.karimov, summa=5000)
        Tolov.objects.create(qarzdor=self.karimov, summa=-5000)     # tovar qaytdi, pul qaytarildi
        self.assertEqual(self.bekor_holati(imp), ChekImport.BEKOR)

    def test_undo_ignores_later_payment_in_other_currency(self):
        Tolov.objects.create(qarzdor=self.karimov, summa=100000)
        imp = self.qarz_importi()
        Qarz.objects.create(qarzdor=self.karimov, jami_dollar=20, yakunlangan=True)
        Tolov.objects.create(qarzdor=self.karimov, summa=20, valyuta='dollar')
        self.assertEqual(self.bekor_holati(imp), ChekImport.BEKOR)

    def test_undo_of_import_applied_before_payment_mark_was_stored(self):
        Tolov.objects.create(qarzdor=self.karimov, summa=100000)
        imp = self.qarz_importi()
        imp.natija.pop('tolov_chegara', None)
        imp.save(update_fields=['natija'])
        t = Tolov.objects.create(qarzdor=self.karimov, summa=5000)
        self.assertEqual(self.bekor_holati(imp), ChekImport.QOLLANDI)
        t.delete()
        self.assertEqual(self.bekor_holati(imp), ChekImport.BEKOR)

    def test_undo_keeps_debtor_used_later(self):
        imp = self.qoralama(self.asosiy_fayl())
        self.amal(imp, 'qollash')
        toshmatov = Qarzdor.objects.get(familiya='Toshmatov')
        Qarz.objects.create(qarzdor=toshmatov, jami=1000, yakunlangan=True)
        self.amal(imp, 'bekor')
        self.assertTrue(Qarzdor.objects.filter(pk=toshmatov.pk).exists())
        imp.refresh_from_db()
        self.assertEqual(imp.natija['qolgan']['qarzdorlar'], [toshmatov.pk])

    # ---------- Ombor qoldig'idan ayirish ----------

    def test_stock_deducted_when_option_on_and_restored_on_undo(self):
        imp = self.qoralama([
            satr(KUN1, 1, "Naqd", "Sement M400", 3, 65000),
            satr(KUN1, 1, "Naqd", "Bo'yoq oq", 12, 45, valyuta="$"),   # omborda 10 ta
            satr(KUN2, 2, "Qarz", "Sement M400", 2, 65000, familiya="Karimov", ism="Anvar"),
        ], ayir=True)
        self.assertTrue(imp.qoldiqdan_ayir)
        yetmaydi = imp.reja['qoldiq_yetmaydi']
        self.assertEqual([(t['nom'], t['kerak'], t['bor']) for t in yetmaydi],
                         [("Bo'yoq oq", '12.000', '10.000')])
        r = self.client.get(reverse('sotuv:hisobot_import_korish', args=[imp.pk]))
        self.assertContains(r, 'qoldiq yetmaydi')
        r = self.amal(imp, 'qollash')
        self.assertContains(r, 'Ombor qoldig')
        self.sement.refresh_from_db()
        self.boyoq.refresh_from_db()
        self.assertEqual((self.sement.qoldiq, self.boyoq.qoldiq), (35, 0))
        chiqimlar = OmborHarakati.objects.filter(tur='chiqim').order_by('pk')
        self.assertEqual([h.miqdor for h in chiqimlar], [3, 10, 2])
        self.assertEqual(timezone.localtime(chiqimlar[0].sana).replace(tzinfo=None), KUN1)
        imp.refresh_from_db()
        self.assertEqual(len(imp.natija['yetmadi']), 1)
        self.amal(imp, 'bekor')
        self.sement.refresh_from_db()
        self.boyoq.refresh_from_db()
        self.assertEqual((self.sement.qoldiq, self.boyoq.qoldiq), (40, 10))
        self.assertFalse(OmborHarakati.objects.exists())

    def test_stock_untouched_when_option_off(self):
        imp = self.qoralama([satr(KUN1, 1, "Naqd", "Sement M400", 3, 65000)])
        self.assertNotIn('qoldiq_yetmaydi', imp.reja)
        self.amal(imp, 'qollash')
        self.sement.refresh_from_db()
        self.assertEqual(self.sement.qoldiq, 40)

    def test_delete_draft(self):
        imp = self.qoralama(self.asosiy_fayl())
        r = self.amal(imp, 'ochirish')
        self.assertContains(r, "Qoralama o")
        self.assertFalse(ChekImport.objects.exists())
