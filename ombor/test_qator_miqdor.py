from decimal import Decimal
from django.urls import reverse
from config.sinov import KirganTest
from ombor.models import Mahsulot
from ombor.xizmat import hujjatga_qosh
from qarz.models import Qarz, Qarzdor, Hudud
from sotuv.models import Sotuv


class QatorMiqdorTests(KirganTest):
    def setUp(self):
        super().setUp()
        self.m = Mahsulot.objects.create(nom='Lampochka', birlik='dona', qoldiq=100)
        self.sale = Sotuv.objects.create()
        self.row = hujjatga_qosh(self.sale.qatorlar, self.m, Decimal('1'), 'Sinov')
        self.url = reverse('sotuv:qator_miqdor', args=[self.row.pk])

    def test_one_scan_to_twenty_leaves_stock_until_finalization(self):
        self.client.post(self.url, {'miqdor': '20', 'eski_miqdor': '1'})
        self.row.refresh_from_db(); self.m.refresh_from_db()
        self.assertEqual(self.row.miqdor, 20)
        self.assertEqual(self.m.qoldiq, 100)
        self.assertEqual(self.sale.qatorlar.count(), 1)
        self.assertFalse(self.m.harakatlar.exists())

    def test_lower_cart_quantity_leaves_stock_unchanged(self):
        self.client.post(self.url, {'miqdor': '20', 'eski_miqdor': '1'})
        self.client.post(self.url, {'miqdor': '2', 'eski_miqdor': '20'})
        self.m.refresh_from_db()
        self.assertEqual(self.m.qoldiq, 100)

    def test_shortage_invalid_and_stale_do_not_change_anything(self):
        for value, old in [('101','1'), ('0','1'), ('-1','1'), ('NaN','1'), ('1.0001','1'), ('20','2')]:
            self.client.post(self.url, {'miqdor': value, 'eski_miqdor': old})
            self.row.refresh_from_db(); self.m.refresh_from_db()
            self.assertEqual(self.row.miqdor, 1)
            self.assertEqual(self.m.qoldiq, 100)
        self.assertEqual(self.m.harakatlar.count(), 0)

    def test_closed_sale_and_get_cannot_change_stock(self):
        self.client.get(self.url, {'miqdor': '20', 'eski_miqdor': '1'})
        self.sale.yakunlangan = True
        self.sale.save()
        self.client.post(self.url, {'miqdor': '20', 'eski_miqdor': '1'})
        self.row.refresh_from_db(); self.m.refresh_from_db()
        self.assertEqual(self.row.miqdor, 1)
        self.assertEqual(self.m.qoldiq, 100)

    def test_kg_decimal_and_debt_screen(self):
        person = Qarzdor.objects.create(ism='Sinov', hudud=Hudud.objects.create(nom='Sinov'))
        debt = Qarz.objects.create(qarzdor=person)
        row = hujjatga_qosh(debt.qatorlar, self.m, Decimal('1'), 'Sinov')
        url = reverse('qarz:qator_miqdor', args=[row.pk])
        self.client.post(url, {'miqdor': '3,115', 'eski_miqdor': '1'})
        row.refresh_from_db(); self.m.refresh_from_db()
        self.assertEqual(row.miqdor, Decimal('3.115'))
        self.assertEqual(self.m.qoldiq, Decimal('100'))

    def test_plus_minus_step_buttons(self):
        from unittest.mock import patch
        with patch('sotuv.views.oxirgi_kurs', return_value=None):
            response = self.client.get(reverse('sotuv:tahrir', args=[self.sale.pk]))
        self.assertContains(response, 'name="amal" value="oshir"')
        self.assertContains(response, 'name="amal" value="kamaytir"')
        self.assertContains(response, 'title="1 ga kamaytirish" disabled')
        self.client.post(self.url, {'amal': 'oshir', 'miqdor': '1', 'eski_miqdor': '1'})
        self.client.post(self.url, {'amal': 'oshir', 'miqdor': '1', 'eski_miqdor': '2'})
        self.row.refresh_from_db(); self.m.refresh_from_db()
        self.assertEqual(self.row.miqdor, 3)
        self.assertEqual(self.m.qoldiq, 100)
        with patch('sotuv.views.oxirgi_kurs', return_value=None):
            response = self.client.get(reverse('sotuv:tahrir', args=[self.sale.pk]))
        self.assertNotContains(response, 'title="1 ga kamaytirish" disabled')
        self.client.post(self.url, {'amal': 'kamaytir', 'miqdor': '1', 'eski_miqdor': '3'})
        self.row.refresh_from_db()
        self.assertEqual(self.row.miqdor, 2)
        # eskirgan so'rov yoki nolga tushirish o'zgartirmaydi
        self.client.post(self.url, {'amal': 'kamaytir', 'miqdor': '1', 'eski_miqdor': '3'})
        self.client.post(self.url, {'amal': 'kamaytir', 'miqdor': '2', 'eski_miqdor': '2'})
        self.row.refresh_from_db()
        self.assertEqual(self.row.miqdor, 2)

    def test_debt_plus_minus(self):
        person = Qarzdor.objects.create(ism='Sinov2', hudud=Hudud.objects.create(nom='Sinov2'))
        debt = Qarz.objects.create(qarzdor=person)
        row = hujjatga_qosh(debt.qatorlar, self.m, Decimal('2'), 'Sinov')
        url = reverse('qarz:qator_miqdor', args=[row.pk])
        response = self.client.get(reverse('qarz:qarz_tahrir', args=[debt.pk]))
        self.assertContains(response, 'name="amal" value="oshir"')
        self.client.post(url, {'amal': 'kamaytir', 'miqdor': '1', 'eski_miqdor': '2'})
        row.refresh_from_db()
        self.assertEqual(row.miqdor, 1)

    def test_multiply_removed(self):
        from unittest.mock import patch
        with patch('sotuv.views.oxirgi_kurs', return_value=None):
            response = self.client.get(reverse('sotuv:tahrir', args=[self.sale.pk]))
        self.assertNotContains(response, 'data-miqdor-och')
        self.assertNotContains(response, 'miqdor-dialog')
        self.assertNotContains(response, 'kassa_miqdor.js')
        self.assertNotContains(response, 'kopaytirish')
        self.client.post(self.url, {'amal': 'kopaytirish', 'miqdor': '4', 'eski_miqdor': '1'})
        self.row.refresh_from_db()
        self.assertEqual(self.row.miqdor, 1)

    def test_fetch_step_returns_json_without_reload(self):
        from ombor.models import Mahsulot as M
        M.objects.filter(pk=self.m.pk).update(narx=1500)
        self.row.narx = Decimal('1500'); self.row.valyuta = 'som'; self.row.save()
        h = {'HTTP_X_REQUESTED_WITH': 'fetch'}
        r = self.client.post(self.url, {'amal': 'almashtirish', 'miqdor': '4', 'eski_miqdor': '1'}, **h)
        self.assertEqual(r.status_code, 200)
        d = r.json()
        self.assertEqual((d['ok'], d['miqdor'], d['matn']), (True, '4', '4'))
        self.assertEqual(d['jami'], {'toliq': True, 'som': '6 000', 'dollar': '0'})
        self.row.refresh_from_db(); self.m.refresh_from_db()
        self.assertEqual(self.row.miqdor, 4)
        self.assertEqual(self.m.qoldiq, 100)
        self.assertNotIn('sessionid', r.cookies)   # seans har bosishda bazaga yozilmaydi
        # eskirgan so'rov: 409 va serverdagi haqiqiy miqdor
        r = self.client.post(self.url, {'amal': 'almashtirish', 'miqdor': '9', 'eski_miqdor': '1'}, **h)
        self.assertEqual(r.status_code, 409)
        self.assertEqual(r.json()['miqdor'], '4')
        self.assertTrue(r.json()['xato'])
        # noto'g'ri qiymat: 400
        r = self.client.post(self.url, {'amal': 'almashtirish', 'miqdor': '0', 'eski_miqdor': '4'}, **h)
        self.assertEqual(r.status_code, 400)
        # yopilgan chek: sahifani qayta yuklash so'raladi
        self.sale.yakunlangan = True; self.sale.save()
        r = self.client.post(self.url, {'amal': 'almashtirish', 'miqdor': '5', 'eski_miqdor': '4'}, **h)
        self.assertTrue(r.json()['qayta_yukla'])
        self.row.refresh_from_db()
        self.assertEqual(self.row.miqdor, 4)

    def test_page_loads_step_script(self):
        from unittest.mock import patch
        with patch('sotuv.views.oxirgi_kurs', return_value=None):
            response = self.client.get(reverse('sotuv:tahrir', args=[self.sale.pk]))
        self.assertContains(response, 'kassa_qadam.js')
        self.assertContains(response, '<span class="miqdor-son">1</span>')

    def test_row_price_and_sum_columns(self):
        from unittest.mock import patch
        from ombor.models import Mahsulot as M
        d = M.objects.create(nom='Perforator', birlik='dona', qoldiq=10, narx=Decimal('12.5'), valyuta='dollar')
        hujjatga_qosh(self.sale.qatorlar, d, Decimal('3'), 'Sinov')
        self.row.narx = Decimal('45000'); self.row.valyuta = 'som'; self.row.miqdor = Decimal('2.5'); self.row.save()
        with patch('sotuv.views.oxirgi_kurs', return_value=None):
            r = self.client.get(reverse('sotuv:tahrir', args=[self.sale.pk]))
        self.assertContains(r, '<th class="son">Narxi</th>')
        self.assertContains(r, '<th class="son">Summa</th>')
        self.assertContains(r, '45 000 so&#x27;m</td>')
        self.assertContains(r, '<b>112 500 so&#x27;m</b>')
        self.assertContains(r, '12,5 $</td>')
        self.assertContains(r, '<b>37,5 $</b>')
        self.assertContains(r, 'data-narx="12.5000" data-valyuta="dollar"')
        j = self.client.post(self.url, {'amal': 'almashtirish', 'miqdor': '4', 'eski_miqdor': '2.5'},
                             HTTP_X_REQUESTED_WITH='fetch').json()
        self.assertEqual(j['summa'], "180 000 so'm")

    def test_row_without_price_shows_dash(self):
        from unittest.mock import patch
        with patch('sotuv.views.oxirgi_kurs', return_value=None):
            r = self.client.get(reverse('sotuv:tahrir', args=[self.sale.pk]))
        self.assertContains(r, '<td class="son qator-narx">—</td>')
        self.assertContains(r, '<td class="son qator-summa" ><b>—</b></td>')

    def test_kamaytirish_omborda_kam_qolsa_ham_mumkin(self):
        """Savat turganda tovarni boshqa kassa sotib qo'ydi: kamaytirsa bo'ladi, oshirsa bo'lmaydi."""
        self.row.miqdor = 5; self.row.save()
        Mahsulot.objects.filter(pk=self.m.pk).update(qoldiq=2)
        h = {'HTTP_X_REQUESTED_WITH': 'fetch'}
        r = self.client.post(self.url, {'amal': 'almashtirish', 'miqdor': '4', 'eski_miqdor': '5'}, **h)
        self.assertEqual((r.status_code, r.json()['miqdor'], r.json()['qoldiq']), (200, '4', '2.000'))
        r = self.client.post(self.url, {'amal': 'almashtirish', 'miqdor': '5', 'eski_miqdor': '4'}, **h)
        self.assertEqual((r.status_code, r.json()['miqdor']), (409, '4'))
        self.assertIn('2 dona bor', r.json()['xato'])

    def test_sahifada_ombordagi_qoldiq_bor(self):
        """− / + skripti ombordan ko'p qo'shmasligi uchun qoldiqni shu yerdan oladi."""
        response = self.client.get(reverse('sotuv:tahrir', args=[self.sale.pk]))
        self.assertContains(response, 'data-qoldiq="100.000" data-birlik="dona"')
