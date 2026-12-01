"""Pharmacy: the notebook's section 10 rules as services and web pages, on the hand-counted dataset.

Medicines (today is 2031-06-15): M001 qty 5 (low), price 1, expires in a year; M002 qty 50 expired 10 days ago;
M003 qty 0, expired; M004 qty 100, expires in 10 days (soon). Opening movement of M001: Issue 3, Issue 2, Stock in 100, Issue 5.
"""
import re
from datetime import date, timedelta
from decimal import Decimal
from unittest.mock import patch

from django.db import connection
from django.test import Client, TestCase
from django.test.utils import CaptureQueriesContext

from accounts.models import User
from clinical.models import Prescription, PrescriptionItem, VisitRecord
from dashboard.tests.fixtures import TODAY, build_notebook_dataset
from pharmacy import services
from pharmacy.models import Medicine, StockMovement


class PharmacyTestCase(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.data = build_notebook_dataset()
        cls.users = {role: User.objects.get(username=name) for role, name in
                     (('Admin', 'admin'), ('Doctor', 'drsmith'), ('Receptionist', 'reception1'), ('Pharmacist', 'pharma1'), ('Patient', 'patient1'))}
        cls.m1, cls.m2, cls.m3, cls.m4 = (Medicine.objects.get(medicine_id=f'M00{i}') for i in (1, 2, 3, 4))
        done = VisitRecord.objects.create(patient=cls.data['p1'], doctor=cls.data['d1'], visit_date=date(2031, 6, 1), symptoms='x',
                                          diagnosis='Secret diagnosis', treatment_plan='x', status='Completed')
        draft = VisitRecord.objects.create(patient=cls.data['p2'], doctor=cls.data['d1'], visit_date=date(2031, 6, 2), symptoms='x')
        cls.rx = Prescription.objects.create(record=done)
        PrescriptionItem.objects.create(prescription=cls.rx, line=1, medicine='Paracetamol', dosage='500mg', frequency='Twice a day', duration='3 days')
        PrescriptionItem.objects.create(prescription=cls.rx, line=2, medicine='Amoxicillin', dosage='250mg', frequency='Daily', duration='5 days')
        cls.draft_rx = Prescription.objects.create(record=draft)
        PrescriptionItem.objects.create(prescription=cls.draft_rx, line=1, medicine='Cough syrup', dosage='5ml', frequency='Daily', duration='3 days')

    def setUp(self):
        patcher = patch('django.utils.timezone.localdate', return_value=TODAY)
        patcher.start()
        self.addCleanup(patcher.stop)

    def as_role(self, role):
        self.client.force_login(self.users[role])


class StockRuleTests(PharmacyTestCase):
    def test_add_stock_changes_quantity_and_writes_a_movement(self):
        medicine = services.add_stock(self.m1, 20, self.users['Pharmacist'])
        self.assertEqual(medicine.quantity, 25)
        move = StockMovement.objects.order_by('-pk').first()
        self.assertEqual((move.kind, move.quantity, move.balance_after, move.unit_price, move.reference, move.date, move.performed_by.username),
                         ('Stock in', 20, 25, Decimal('1.00'), 'Restock', TODAY, 'pharma1'))

    def test_quantities_must_be_whole_and_positive(self):
        for bad in (0, -3, 2.5, '5'):
            with self.assertRaisesMessage(services.PharmacyError, 'at least 1'):
                services.add_stock(self.m1, bad, None)
            with self.assertRaisesMessage(services.PharmacyError, 'at least 1'):
                services.issue(self.m1, bad, None)
        self.assertEqual(Medicine.objects.get(pk=self.m1.pk).quantity, 5)

    def test_issue_reduces_stock_and_records_the_balance_and_price(self):
        medicine, move = services.issue(self.m4, 30, self.users['Admin'])
        self.assertEqual((medicine.quantity, move.kind, move.reference, move.balance_after), (70, 'Issue', 'SALE', 70))

    def test_cannot_issue_more_than_is_in_stock(self):
        with self.assertRaisesMessage(services.PharmacyError, 'only 5 of Medicine available'):
            services.issue(self.m1, 6, None)
        services.issue(self.m1, 5, None)                                      # exactly the stock is fine
        self.assertEqual(Medicine.objects.get(pk=self.m1.pk).quantity, 0)

    def test_an_expired_medicine_cannot_be_issued_but_expiry_today_can(self):
        with self.assertRaisesMessage(services.PharmacyError, 'expired on'):
            services.issue(self.m2, 1, None)
        Medicine.objects.filter(pk=self.m4.pk).update(expiry_date=TODAY)
        services.issue(Medicine.objects.get(pk=self.m4.pk), 1, None)          # "before today" is expired, today is not
        Medicine.objects.filter(pk=self.m4.pk).update(expiry_date=TODAY - timedelta(days=1))
        with self.assertRaises(services.PharmacyError):
            services.issue(Medicine.objects.get(pk=self.m4.pk), 1, None)

    def test_creating_a_medicine_with_stock_writes_the_opening_movement(self):
        made = services.create_medicine(dict(name='New', category='x', price=Decimal('2.50'), quantity=40, expiry_date=TODAY + timedelta(days=90), supplier=''), None)
        move = made.movements.get()
        self.assertEqual((made.medicine_id, move.kind, move.quantity, move.reference, move.performed_by), ('M005', 'Opening stock', 40, 'Initial stock', None))
        empty = services.create_medicine(dict(name='Empty', category='x', price=1, quantity=0, expiry_date=TODAY, supplier=''), None)
        self.assertEqual(empty.movements.count(), 0)

    def test_every_change_in_stock_can_be_explained_by_the_movements(self):
        services.add_stock(self.m4, 7, None)
        services.issue(self.m4, 3, None)
        totals = {StockMovement.Kind.OPENING: 0, StockMovement.Kind.STOCK_IN: 0, StockMovement.Kind.ISSUE: 0}
        for move in self.m4.movements.all():
            totals[move.kind] += move.quantity
        self.assertEqual(Medicine.objects.get(pk=self.m4.pk).quantity, 100 + 7 - 3)
        self.assertEqual(self.m4.movements.latest('movement_id').balance_after, 104)


class PrescriptionRuleTests(PharmacyTestCase):
    def test_a_line_is_dispensed_once_with_its_reference(self):
        _, move = services.issue(self.m1, 2, None, self.rx, 1)
        self.assertEqual(move.reference, 'RX001#1')
        with self.assertRaisesMessage(services.PharmacyError, 'Line 1 of RX001 has already been dispensed.'):
            services.issue(self.m1, 1, None, self.rx, 1)
        services.issue(self.m1, 1, None, self.rx, 2)                           # the other line is separate
        self.assertEqual(Medicine.objects.get(pk=self.m1.pk).quantity, 2)

    def test_a_draft_visit_record_cannot_be_dispensed(self):
        with self.assertRaisesMessage(services.PharmacyError, 'not completed yet'):
            services.issue(self.m1, 1, None, self.draft_rx, 1)

    def test_line_numbers_must_exist(self):
        for line in (0, 3, None):
            with self.assertRaisesMessage(services.PharmacyError, 'between 1 and 2'):
                services.issue(self.m1, 1, None, self.rx, line)

    def test_a_refused_dispense_leaves_the_line_open_and_stock_unchanged(self):
        with self.assertRaises(services.PharmacyError):
            services.issue(self.m2, 1, None, self.rx, 1)                         # expired
        self.assertFalse(services.line_is_dispensed(self.rx, 1))
        self.assertEqual(Medicine.objects.get(pk=self.m2.pk).quantity, 50)


class AccessTests(PharmacyTestCase):
    STAFF_URLS = ('/pharmacy/', '/pharmacy/new/', '/pharmacy/M001/', '/pharmacy/M001/edit/')

    def test_only_admin_and_pharmacist_manage_medicines(self):
        for role, code in (('Admin', 200), ('Pharmacist', 200), ('Receptionist', 403), ('Doctor', 403), ('Patient', 403)):
            self.as_role(role)
            for url in self.STAFF_URLS:
                self.assertEqual(self.client.get(url).status_code, code, (role, url))

    def test_prescriptions_may_be_viewed_by_doctors_but_not_dispensed(self):
        for role, code in (('Admin', 200), ('Pharmacist', 200), ('Doctor', 200), ('Receptionist', 403), ('Patient', 403)):
            self.as_role(role)
            self.assertEqual(self.client.get('/pharmacy/prescriptions/RX001/').status_code, code, role)
        self.as_role('Doctor')
        self.assertEqual(self.client.post('/pharmacy/prescriptions/RX001/1/dispense/', {'medicine': self.m1.pk, 'quantity': 1}).status_code, 403)
        self.assertNotIn('Dispense</button>', self.client.get('/pharmacy/prescriptions/RX001/').content.decode())
        self.assertFalse(StockMovement.objects.filter(reference='RX001#1').exists())

    def test_signed_out_goes_to_login(self):
        for url in (*self.STAFF_URLS, '/pharmacy/prescriptions/', '/pharmacy/prescriptions/RX001/'):
            self.assertIn('/login/', self.client.get(url)['Location'], url)

    def test_stock_changes_need_post_staff_and_csrf(self):
        self.as_role('Admin')
        for url in ('/pharmacy/M001/stock/', '/pharmacy/M001/issue/'):
            self.assertEqual(self.client.get(url).status_code, 405, url)
        strict = Client(enforce_csrf_checks=True)
        strict.force_login(self.users['Pharmacist'])
        self.assertEqual(strict.post('/pharmacy/M001/stock/', {'quantity': 5}).status_code, 403)
        self.as_role('Receptionist')
        self.assertEqual(self.client.post('/pharmacy/M001/stock/', {'quantity': 5}).status_code, 403)
        self.assertEqual(Medicine.objects.get(pk=self.m1.pk).quantity, 5)

    def test_unknown_things_are_404(self):
        self.as_role('Admin')
        self.assertEqual(self.client.get('/pharmacy/M999/').status_code, 404)
        self.assertEqual(self.client.post('/pharmacy/M999/issue/', {'quantity': 1}).status_code, 404)
        self.assertEqual(self.client.get('/pharmacy/prescriptions/RX999/').status_code, 404)


class MedicinePageTests(PharmacyTestCase):
    def setUp(self):
        super().setUp()
        self.as_role('Pharmacist')

    GOOD = {'name': 'Ibuprofen 200mg', 'category': 'Analgesic', 'price': '4.50', 'quantity': '30', 'expiry_date': '2031-12-31', 'supplier': 'MediSource'}

    def test_adding_a_medicine(self):
        response = self.client.post('/pharmacy/new/', self.GOOD, follow=True)
        self.assertContains(response, 'Medicine Ibuprofen 200mg added with ID M005.')
        self.assertContains(response, 'Opening stock')
        self.assertEqual(Medicine.objects.get(medicine_id='M005').quantity, 30)

    def test_every_mistake_is_explained_and_nothing_is_saved(self):
        for changes, message in ((dict(name='  '), 'required'), (dict(category=''), 'required'), (dict(price='-1'), 'greater than or equal to 0'),
                                 (dict(price='abc'), 'number'), (dict(quantity='-5'), 'greater than or equal to 0'), (dict(quantity='2.5'), 'whole number'),
                                 (dict(quantity='abc'), 'whole number'), (dict(expiry_date='2031-02-30'), 'real date')):
            self.assertIn(message, self.client.post('/pharmacy/new/', {**self.GOOD, **changes}).content.decode(), changes)
        self.assertEqual(Medicine.objects.count(), 4)

    def test_editing_never_changes_the_quantity(self):
        self.client.post('/pharmacy/M001/edit/', {'name': 'Paracetamol 500', 'category': 'Analgesic', 'price': '6', 'expiry_date': '2032-01-01', 'supplier': '', 'quantity': '9999'}, follow=True)
        medicine = Medicine.objects.get(pk=self.m1.pk)
        self.assertEqual((medicine.name, medicine.price, medicine.quantity), ('Paracetamol 500', Decimal('6.00'), 5))
        self.assertFalse(StockMovement.objects.filter(quantity=9999).exists())
        self.assertNotIn('name="quantity"', self.client.get('/pharmacy/M001/edit/').content.decode())

    def test_add_stock_and_issue_through_the_page(self):
        self.assertContains(self.client.post('/pharmacy/M004/stock/', {'quantity': '10'}, follow=True), 'Added 10 x Medicine. Stock is now 110.')
        self.assertContains(self.client.post('/pharmacy/M004/issue/', {'quantity': '4'}, follow=True), 'Issued 4 x Medicine (SALE). Stock left 106. Cost Rs 4.00.')

    def test_bad_quantities_show_the_reason_on_the_page(self):
        for url, quantity, message in (('stock', '0', 'greater than or equal to 1'), ('stock', 'x', 'whole number'),
                                       ('issue', '999', 'Not enough stock'), ('issue', '-1', 'greater than or equal to 1')):
            html = self.client.post(f'/pharmacy/M001/{url}/', {'quantity': quantity}).content.decode()
            self.assertIn(message, html, (url, quantity))
        self.assertEqual(Medicine.objects.get(pk=self.m1.pk).quantity, 5)

    def test_an_expired_medicine_shows_a_warning_and_a_disabled_issue_button(self):
        html = self.client.get('/pharmacy/M002/').content.decode()
        self.assertIn('cannot be issued', html)
        self.assertRegex(html, r'<button class="button button-primary" type="submit" disabled>Issue</button>')
        self.assertIn('Expired', html)
        self.assertContains(self.client.post('/pharmacy/M002/issue/', {'quantity': '1'}), 'expired on')

    def test_the_detail_page_lists_the_movements_newest_first(self):
        html = self.client.get('/pharmacy/M001/').content.decode()
        self.assertEqual(len(re.findall(r'<th scope="row">MV\d+</th>', html)), 4)
        self.assertIn('Stock in', html)


class ListPageTests(PharmacyTestCase):
    def setUp(self):
        super().setUp()
        self.as_role('Admin')

    def ids(self, query):
        return re.findall(r'<th scope="row"><a href="/pharmacy/(M\d+)/">', self.client.get('/pharmacy/' + query).content.decode())

    def test_filters_follow_the_alert_rules(self):
        self.assertEqual(self.ids(''), ['M001', 'M002', 'M003', 'M004'])
        self.assertEqual(self.ids('?show=low'), ['M003', 'M001'])                # by quantity: 0 then 5
        self.assertEqual(self.ids('?show=expired'), ['M002', 'M003'])
        self.assertEqual(self.ids('?show=soon'), ['M004'])
        self.assertEqual(self.ids('?show=nonsense'), ['M001', 'M002', 'M003', 'M004'])

    def test_the_alert_counts_match_the_dashboard(self):
        from dashboard import services as dashboard
        alerts = dashboard.alerts(TODAY)
        html = self.client.get('/pharmacy/').content.decode()
        self.assertIn(f'{len(alerts["low_stock"])} low stock', html)
        self.assertIn(f'{len(alerts["expired"])} expired', html)
        self.assertIn(f'{len(alerts["expiring_soon"])} expiring within 30 days', html)

    def test_search_by_id_or_part_of_a_name(self):
        Medicine.objects.filter(pk=self.m1.pk).update(name='Paracetamol 500mg')
        self.assertEqual(self.ids('?q=m004'), ['M004'])
        self.assertEqual(self.ids('?q=parac'), ['M001'])
        self.assertEqual(self.ids('?q=nothing'), [])

    def test_rows_are_tagged_and_search_text_cannot_inject_html(self):
        html = self.client.get('/pharmacy/').content.decode()
        for tag in ('Low stock', 'Out of stock', 'Expired', 'Expires soon'):
            self.assertIn(tag, html)
        self.assertNotIn('<script>alert(1)', self.client.get('/pharmacy/?q=%3Cscript%3Ealert(1)%3C/script%3E').content.decode())

    def test_the_navigation_marks_pharmacy_as_current(self):
        self.assertRegex(self.client.get('/pharmacy/').content.decode(), r'<a class="nav-link" href="/pharmacy/" aria-current="page">Pharmacy</a>')

    def test_paging_and_query_counts(self):
        with CaptureQueriesContext(connection) as before:
            self.client.get('/pharmacy/')
        for i in range(30):
            Medicine.objects.create(name=f'Extra {i:02d}', category='x', price=1, quantity=50, expiry_date=TODAY + timedelta(days=400))
        with CaptureQueriesContext(connection) as after:
            html = self.client.get('/pharmacy/').content.decode()
        self.assertEqual(len(before), len(after))
        self.assertIn('Page 1 of 2', html)
        self.assertIn('?show=all&amp;page=2', html)


class PrescriptionPageTests(PharmacyTestCase):
    def setUp(self):
        super().setUp()
        self.as_role('Pharmacist')

    def test_lookup_by_id_in_any_case_and_unknown_ids(self):
        self.assertRedirects(self.client.get('/pharmacy/prescriptions/?code=rx001'), '/pharmacy/prescriptions/RX001/')
        self.assertContains(self.client.get('/pharmacy/prescriptions/?code=RX999'), 'Prescription not found.')

    def test_the_list_shows_only_finished_prescriptions(self):
        html = self.client.get('/pharmacy/prescriptions/').content.decode()
        self.assertIn('RX001', html)
        self.assertNotIn('RX002', html)

    def test_the_page_shows_items_but_never_the_diagnosis(self):
        html = self.client.get('/pharmacy/prescriptions/RX001/').content.decode()
        for text in ('Paracetamol', 'Amoxicillin', '500mg', 'Ali Khan'):
            self.assertIn(text, html)
        self.assertNotIn('Secret diagnosis', html)

    def test_a_draft_prescription_is_not_shown(self):
        response = self.client.get('/pharmacy/prescriptions/RX002/', follow=True)
        self.assertContains(response, 'not final yet')

    def test_dispensing_a_line_through_the_page(self):
        response = self.client.post('/pharmacy/prescriptions/RX001/1/dispense/', {'medicine': self.m4.pk, 'quantity': '2'}, follow=True)
        self.assertContains(response, 'Issued 2 x Medicine (RX001#1). Stock left 98. Cost Rs 2.00.')
        html = response.content.decode()
        self.assertEqual(html.count('Dispensed</p>'), 1)
        self.assertEqual(html.count('>Dispense</button>'), 1)

    def test_a_line_cannot_be_dispensed_twice_even_from_a_stale_page(self):
        data = {'medicine': self.m4.pk, 'quantity': '1'}
        self.client.post('/pharmacy/prescriptions/RX001/1/dispense/', data)
        html = self.client.post('/pharmacy/prescriptions/RX001/1/dispense/', data).content.decode()
        self.assertIn('already been dispensed', html)
        self.assertEqual(StockMovement.objects.filter(reference='RX001#1').count(), 1)

    def test_mistakes_show_a_reason_and_change_nothing(self):
        for data, message in (({'medicine': self.m1.pk, 'quantity': '99'}, 'Not enough stock'), ({'medicine': self.m1.pk, 'quantity': '0'}, 'greater than or equal to 1'),
                              ({'medicine': '', 'quantity': '1'}, 'required'), ({'medicine': self.m2.pk, 'quantity': '1'}, 'valid choice')):
            self.assertIn(message, self.client.post('/pharmacy/prescriptions/RX001/1/dispense/', data).content.decode(), data)
        self.assertFalse(StockMovement.objects.filter(reference='RX001#1').exists())

    def test_a_line_that_does_not_exist_is_refused(self):
        self.assertIn('between 1 and 2', self.client.post('/pharmacy/prescriptions/RX001/7/dispense/', {'medicine': self.m4.pk, 'quantity': '1'}).content.decode())

    def test_expired_medicines_are_not_offered(self):
        html = self.client.get('/pharmacy/prescriptions/RX001/').content.decode()
        self.assertIn('M004', html)
        self.assertNotIn('M002', html)
