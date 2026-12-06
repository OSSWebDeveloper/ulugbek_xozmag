import io
from datetime import timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse
from django.utils import timezone
from openpyxl import load_workbook

from config.sinov import KirganTest
from ombor import excel
from ombor.models import Mahsulot
from ombor.test_excel_qarzdor import yangi_qarzdor
from qarz.models import Qarz, QarzQator
from sotuv.models import Sotuv, SotuvQator


class SotuvVaraqTest(KirganTest):
    def setUp(self):
        super().setUp()
        self.bolga = Mahsulot.objects.create(kod='0001', nom='Bolg‘a', qoldiq=5, narx=1000)
        self.mix = Mahsulot.objects.create(kod='0002', nom='Mix', qoldiq=50, narx=200, birlik='kg')

    def eksport(self):
        r = self.client.get(reverse('ombor:eksport'))
        return b''.join(r.streaming_content) if r.streaming else r.content

    def sotuv(self, kun=0, **k):
        s = Sotuv.objects.create(kassir=get_user_model().objects.get(username=self.LOGIN),
                                 yakunlangan=True, **k)
        Sotuv.objects.filter(pk=s.pk).update(sana=timezone.now() - timedelta(days=kun))
        return s

    def varaq(self):
        wb = load_workbook(io.BytesIO(self.eksport()))
        self.assertEqual(wb.sheetnames[:3], ['Ombor', 'Qarzdorlar', 'Sotuvlar'])
        ws = wb['Sotuvlar']
        sarlavha = [c.value for c in ws[1]]
        return [dict(zip(sarlavha, [c.value for c in satr])) for satr in ws.iter_rows(min_row=2)]

    def test_last_30_days_lines_with_money_on_first_line(self):
        s = self.sotuv(kun=3, jami=2500)
        SotuvQator.objects.create(sotuv=s, mahsulot=self.bolga, miqdor=2, narx=1000)
        SotuvQator.objects.create(sotuv=s, mahsulot=self.mix, miqdor=Decimal('2.5'), narx=200,
                                  qaytarilgan=Decimal('0.5'))
        eski = self.sotuv(kun=31, jami=1000)
        SotuvQator.objects.create(sotuv=eski, mahsulot=self.bolga, miqdor=1)
        bekor = Sotuv.objects.create(bekor_qilingan=True)
        SotuvQator.objects.create(sotuv=bekor, mahsulot=self.bolga, miqdor=1)

        q = self.varaq()
        self.assertEqual(len(q), 2)
        self.assertEqual([r['Chek'] for r in q], [f'S-{s.pk}'] * 2)
        self.assertEqual((q[0]['Kod'], q[0]['Tovar nomi'], q[0]['Turi']), ('0001', 'Bolg‘a', 'Naqd'))
        self.assertEqual(Decimal(str(q[0]['Summa'])), 2000)
        self.assertEqual(Decimal(str(q[1]['Summa'])), 400)        # (2.5 - 0.5) × 200
        self.assertEqual(Decimal(str(q[0]["To'landi (so'm)"])), 2500)
        self.assertIsNone(q[1]["To'landi (so'm)"])                # chek puli bir marta
        mahalliy = timezone.localtime(Sotuv.objects.get(pk=s.pk).sana).replace(tzinfo=None)
        self.assertLess(abs(q[0]['Sana'] - mahalliy), timedelta(seconds=1))

    def test_debt_part_and_debt_screen(self):
        ali = yangi_qarzdor('Karimov', 'Ali')
        s = self.sotuv(kun=1, jami=500)
        SotuvQator.objects.create(sotuv=s, mahsulot=self.bolga, miqdor=1, narx=1000)
        Qarz.objects.create(qarzdor=ali, sotuv=s, jami=500, yakunlangan=True)
        qz = Qarz.objects.create(qarzdor=ali, jami=600, yakunlangan=True)
        QarzQator.objects.create(qarz=qz, mahsulot=self.mix, miqdor=3, narx=200)
        Qarz.objects.create(qarzdor=ali, jami=9999, yakunlangan=True)   # tovarsiz — sotuv emas

        q = {r['Chek']: r for r in self.varaq()}
        self.assertEqual(set(q), {f'S-{s.pk}', f'Q-{qz.pk}'})
        self.assertEqual(q[f'S-{s.pk}']['Turi'], 'Naqd + qarz')
        self.assertEqual(q[f'S-{s.pk}']['Qarzdor'], ali.toliq_ism)
        self.assertEqual(Decimal(str(q[f'S-{s.pk}']["Qarzga (so'm)"])), 500)
        self.assertEqual(q[f'Q-{qz.pk}']['Turi'], 'Qarz')
        self.assertIsNone(q[f'Q-{qz.pk}']["To'landi (so'm)"])
        self.assertEqual(Decimal(str(q[f'Q-{qz.pk}']["Qarzga (so'm)"])), 600)

    def test_reupload_ignores_sales_sheet_and_template_has_none(self):
        s = self.sotuv(jami=1000)
        SotuvQator.objects.create(sotuv=s, mahsulot=self.bolga, miqdor=1)
        y = excel.fayldan_qoralama(SimpleUploadedFile('ombor.xlsx', self.eksport()), True)
        self.assertEqual(y.qatorlar.exclude(amal='bir_xil').count(), 0)
        wb = load_workbook(io.BytesIO(excel.excel_yoz([])))
        self.assertNotIn('Sotuvlar', wb.sheetnames)

    def test_drive_backup_has_debtors_and_sales(self):
        from config import drive_zaxira as dz
        import tempfile
        from pathlib import Path
        from unittest import mock
        yangi_qarzdor('Karimov', 'Ali', qarz=100)
        s = self.sotuv(jami=1000)
        SotuvQator.objects.create(sotuv=s, mahsulot=self.bolga, miqdor=1)
        with tempfile.TemporaryDirectory() as t, mock.patch.object(dz, 'NAVBAT', Path(t)):
            fayl = dz.fayl_yasa(timezone.localdate())
            wb = load_workbook(fayl)
            self.assertEqual(wb.sheetnames[:3], ['Ombor', 'Qarzdorlar', 'Sotuvlar'])
            self.assertEqual(wb['Qarzdorlar'].max_row, 2)
            self.assertEqual(wb['Sotuvlar'].max_row, 2)
            wb.close()
