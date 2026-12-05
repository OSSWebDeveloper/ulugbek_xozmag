import io
from decimal import Decimal

from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse
from openpyxl import load_workbook

from config.sinov import KirganTest
from ombor import excel
from ombor.models import Mahsulot, OmborYangilanish, Valyuta
from ombor.tests_excel import SHABLON, xlsx
from qarz.models import Hudud, Qarz, Qarzdor, Tolov


def yangi_qarzdor(familiya, ism, telefon='', hudud='Markaz', qarz=0, dollar=0, tolov=0):
    q = Qarzdor.objects.create(familiya=familiya, ism=ism, telefon=telefon,
                               hudud=Hudud.objects.get_or_create(nom=hudud)[0])
    if qarz or dollar:
        Qarz.objects.create(qarzdor=q, jami=qarz, jami_dollar=dollar, yakunlangan=True)
    if tolov:
        Tolov.objects.create(qarzdor=q, summa=tolov, valyuta=Valyuta.SOM)
    return q


class QarzdorVaraqTest(KirganTest):
    def setUp(self):
        super().setUp()
        Mahsulot.objects.create(kod='0001', nom='Bolg‘a', qoldiq=5, narx=1000)

    def eksport(self):
        r = self.client.get(reverse('ombor:eksport'))
        return b''.join(r.streaming_content) if r.streaming else r.content

    def yukla(self, baytlar, nom='ombor.xlsx'):
        return excel.fayldan_qoralama(SimpleUploadedFile(nom, baytlar), True)

    def test_export_has_debtors_on_second_sheet(self):
        yangi_qarzdor('Karimov', 'Ali', '+998 90 123-45-67', qarz=500000, dollar=20, tolov=150000)
        wb = load_workbook(io.BytesIO(self.eksport()))
        self.assertEqual(wb.sheetnames[:2], ['Ombor', 'Qarzdorlar'])
        ws = wb['Qarzdorlar']
        self.assertEqual([c.value for c in ws[1]],
                         ['Familiya', 'Ism', 'Telefon', 'Hudud', 'Izoh', "Qarz (so'm)", 'Qarz ($)'])
        satr = [c.value for c in ws[2]]
        self.assertEqual(satr[:4], ['Karimov', 'Ali', '+998 90 123-45-67', 'Markaz'])
        self.assertEqual((Decimal(str(satr[5])), Decimal(str(satr[6]))), (350000, 20))

    def test_round_trip_to_empty_site_and_undo(self):
        yangi_qarzdor('Karimov', 'Ali', '901234567', qarz=500000, tolov=150000)
        yangi_qarzdor('Usmonova', 'Dilnoza', hudud='Bozor', dollar=35)
        yangi_qarzdor('Toshev', 'Bek', qarz=100, tolov=300)      # oldindan to'lagan: -200
        fayl = self.eksport()
        Qarzdor.objects.all().delete()
        Hudud.objects.all().delete()

        y = self.yukla(fayl)
        from ombor.excel_qarzdor import sanoq
        self.assertEqual(sanoq(y.qarzdor_reja)['yangi'], 3)
        self.assertFalse(Qarzdor.objects.exists())               # qoralama hali qo'llanmagan
        excel.qollash(y)
        balans = {q.familiya: (q.balans, q.balans_dollar, q.hudud.nom, q.telefon)
                  for q in Qarzdor.objects.all()}
        self.assertEqual(balans, {'Karimov': (350000, 0, 'Markaz', '901234567'),
                                  'Usmonova': (0, 35, 'Bozor', ''),
                                  'Toshev': (-200, 0, 'Markaz', '')})
        # Qayta yuklash — hech narsa o'zgarmaydi
        from ombor.excel_qarzdor import sanoq as s2
        y2 = self.yukla(fayl)
        self.assertEqual(s2(y2.qarzdor_reja)['bir_xil'], 3)
        y2.delete()
        y.refresh_from_db()
        excel.bekor_qil(y)
        self.assertFalse(Qarzdor.objects.exists())

    def test_existing_debtor_balance_follows_file(self):
        q = yangi_qarzdor('Karimov', 'Ali', '901234567', qarz=500000)
        fayl = self.eksport()
        Tolov.objects.create(qarzdor=q, summa=100000, valyuta=Valyuta.SOM)   # bu saytda to'lagan
        Qarz.objects.create(qarzdor=q, jami_dollar=5, yakunlangan=True)
        y = self.yukla(fayl)
        excel.qollash(y)
        q.refresh_from_db()
        self.assertEqual((q.balans, q.balans_dollar), (500000, 0))
        self.assertEqual(Qarzdor.objects.count(), 1)
        y.refresh_from_db()
        excel.bekor_qil(y)
        self.assertEqual((q.balans, q.balans_dollar), (400000, 5))

    def test_file_without_debtor_sheet_and_duplicates(self):
        y = excel.fayldan_qoralama(xlsx([SHABLON, ['0001', 'Bolg‘a', 'dona', 5, 1000, 'UZS']]))
        self.assertIsNone(y.qarzdor_reja)
        yangi_qarzdor('Karimov', 'Ali', qarz=10)
        wb = load_workbook(io.BytesIO(self.eksport()))
        wb['Qarzdorlar'].append(['Karimov', 'Ali', None, 'Markaz', None, 20, 0])
        wb['Qarzdorlar'].append([None, None, '99', None, None, 'abc', 0])
        buf = io.BytesIO(); wb.save(buf)
        y = self.yukla(buf.getvalue())
        xatolar = [r['xato'] for r in y.qarzdor_reja if r['amal'] == 'xato']
        self.assertEqual(len(xatolar), 2)
        self.assertIn('takrorlangan', xatolar[0])
        sahifa = self.client.get(reverse('ombor:yangilanish', args=[y.pk]))
        self.assertContains(sahifa, 'Qarzdorlar (2-varoq)')
        self.assertContains(sahifa, 'takrorlangan')

    def test_template_has_empty_debtor_sheet(self):
        r = self.client.get(reverse('ombor:shablon'))
        wb = load_workbook(io.BytesIO(r.content))
        self.assertIn('Qarzdorlar', wb.sheetnames)
