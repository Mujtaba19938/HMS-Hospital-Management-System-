"""Billing: the notebook's section 11 rules as services and web pages, on the hand-counted dataset.

Dataset: INV001 (P001, Consultation 1000, paid 400+200, Partially Paid), INV002 (P001, Room 500, Unpaid),
INV003 (P003? no: P001, Medicine 300 dated 2030-02-05, Paid). Unbilled charges: A004 (P001, Completed, Dr. Two, fee 1000),
A002 (P002, Completed, Dr. One, fee 1000), AD002 (P003, discharged, 7 days x 2000 = 14000). Today is 2031-06-15.
"""
import re
from datetime import date
from decimal import Decimal
from unittest.mock import patch

from django.db import connection
from django.test import Client, TestCase
from django.test.utils import CaptureQueriesContext

from accounts.models import User
from billing import services
from billing.models import Invoice, InvoiceItem, Payment
from clinical.models import Prescription, VisitRecord
from dashboard.tests.fixtures import TODAY, build_notebook_dataset, make_invoice, make_payment
from pharmacy.models import Medicine
from pharmacy import services as pharmacy
from patients.models import Patient

D = Decimal


class BillingTestCase(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.data = build_notebook_dataset()
        cls.users = {role: User.objects.get(username=name) for role, name in
                     (('Admin', 'admin'), ('Doctor', 'drsmith'), ('Receptionist', 'reception1'), ('Pharmacist', 'pharma1'), ('Patient', 'patient1'))}
        cls.p1, cls.p2, cls.p3 = (Patient.objects.get(patient_id=i) for i in ('P001', 'P002', 'P003'))

    def setUp(self):
        patcher = patch('django.utils.timezone.localdate', return_value=TODAY)
        patcher.start()
        self.addCleanup(patcher.stop)

    def as_role(self, role):
        self.client.force_login(self.users[role])


def manual(kind='Laboratory', description='Blood test', quantity=1, price='800'):
    return {'charge_type': kind, 'description': description, 'quantity': quantity, 'unit_price': D(price)}


class UnbilledChargeTests(BillingTestCase):
    def test_each_module_contributes_its_charge(self):
        (a,) = services.unbilled_charges(self.p1)
        self.assertEqual((a['charge_type'], a['quantity'], a['unit_price'], a['amount'], a['source']), ('Consultation', 1, D('1000.00'), D('1000.00'), 'appointment:A004'))
        (room,) = services.unbilled_charges(self.p3)
        self.assertEqual((room['charge_type'], room['quantity'], room['unit_price'], room['amount'], room['source']), ('Room', 7, D('2000.00'), D('14000.00'), 'admission:AD002'))

    def test_only_completed_appointments_and_discharged_admissions_count(self):
        sources = {c['source'] for p in (self.p1, self.p2, self.p3) for c in services.unbilled_charges(p)}
        self.assertEqual(sources, {'appointment:A004', 'appointment:A002', 'admission:AD002'})      # not Booked, Cancelled, No-show or the current stays

    def test_medicine_issued_against_a_prescription_is_billed_to_that_patient_only(self):
        record = VisitRecord.objects.create(patient=self.p2, doctor=self.data['d1'], visit_date=date(2031, 6, 1), symptoms='x', diagnosis='x', treatment_plan='x', status='Completed')
        rx = Prescription.objects.create(record=record)
        rx.items.create(line=1, medicine='Para', dosage='1', frequency='d', duration='3')
        medicine = Medicine.objects.get(medicine_id='M004')
        _, move = pharmacy.issue(medicine, 4, None, rx, 1)
        pharmacy.issue(medicine, 2, None)                                        # a plain sale is not billed here
        (charge,) = [c for c in services.unbilled_charges(self.p2) if c['charge_type'] == 'Medicine']
        self.assertEqual((charge['source'], charge['quantity'], charge['unit_price']), (f'movement:{move.movement_id}', 4, D('1.00')))
        self.assertEqual([c for c in services.unbilled_charges(self.p1) if c['charge_type'] == 'Medicine'], [])

    def test_a_charge_is_never_offered_twice(self):
        services.create_invoice(self.p1, [], 0, True, self.users['Admin'])
        self.assertEqual(services.unbilled_charges(self.p1), [])


class InvoiceRuleTests(BillingTestCase):
    def test_automatic_plus_manual_lines_make_the_subtotal(self):
        inv = services.create_invoice(self.p1, [manual(quantity=2, price='400.50')], 0, True, self.users['Receptionist'])
        self.assertEqual((inv.subtotal, inv.discount, inv.total, inv.date, inv.invoice_id), (D('1801.00'), D('0'), D('1801.00'), TODAY, 'INV004'))
        self.assertEqual(sorted(i.charge_type for i in inv.items.all()), ['Consultation', 'Laboratory'])

    def test_automatic_collection_can_be_switched_off(self):
        inv = services.create_invoice(self.p1, [manual()], 0, False, self.users['Admin'])
        self.assertEqual(inv.items.count(), 1)
        self.assertEqual(len(services.unbilled_charges(self.p1)), 1)             # still waiting to be billed

    def test_an_invoice_with_nothing_on_it_is_refused(self):
        services.create_invoice(self.p1, [], 0, True, self.users['Admin'])
        with self.assertRaisesMessage(services.BillingError, 'no charges to invoice'):
            services.create_invoice(self.p1, [], 0, True, self.users['Admin'])

    def test_discount_rules(self):
        admin, receptionist = self.users['Admin'], self.users['Receptionist']
        with self.assertRaisesMessage(services.BillingError, 'Only an Admin can authorize a discount'):
            services.create_invoice(self.p1, [], 10, True, receptionist)
        with self.assertRaisesMessage(services.BillingError, 'cannot exceed 20% of the subtotal (Rs 200.00)'):
            services.create_invoice(self.p1, [], 200.01, True, admin)
        with self.assertRaisesMessage(services.BillingError, 'cannot be negative'):
            services.create_invoice(self.p1, [], -1, True, admin)
        self.assertEqual(Invoice.objects.count(), 3)
        inv = services.create_invoice(self.p1, [], 200, True, admin)                # exactly 20% is allowed
        self.assertEqual((inv.subtotal, inv.discount, inv.total), (D('1000.00'), D('200.00'), D('800.00')))

    def test_a_double_billed_charge_is_stopped_by_the_database(self):
        InvoiceItem.objects.create(invoice=Invoice.objects.first(), charge_type='Consultation', description='x', unit_price=1, amount=1, source='appointment:A004')
        self.assertEqual(services.unbilled_charges(self.p1), [])
        from django.db import IntegrityError, transaction
        with self.assertRaises(IntegrityError), transaction.atomic():
            InvoiceItem.objects.create(invoice=Invoice.objects.first(), charge_type='Consultation', description='y', unit_price=1, amount=1, source='appointment:A004')


class PaymentRuleTests(BillingTestCase):
    def setUp(self):
        super().setUp()
        self.invoice = services.create_invoice(self.p1, [], 0, True, self.users['Admin'])             # INV004, total 1000, dated today

    def pay(self, amount, method='Cash', day=TODAY):
        return services.record_payment(self.invoice, amount, method, day, self.users['Receptionist'])

    def test_payments_add_up_and_the_total_never_changes(self):
        self.pay('250.50')
        self.pay('749.50', 'Card')
        self.invoice.refresh_from_db()
        self.assertEqual((self.invoice.total, self.invoice.paid, self.invoice.balance, self.invoice.status), (D('1000.00'), D('1000.00'), D('0.00'), 'Paid'))
        self.assertEqual(Payment.objects.filter(invoice=self.invoice).count(), 2)

    def test_status_follows_the_payments(self):
        self.assertEqual(self.invoice.status, 'Unpaid')
        self.pay(100)
        self.assertEqual(Invoice.objects.get(pk=self.invoice.pk).status, 'Partially Paid')

    def test_every_rule_refuses_with_its_own_message(self):
        for args, message in (((0,), 'greater than zero'), ((-5,), 'greater than zero'), ((1000.01,), 'cannot exceed the outstanding balance (Rs 1,000.00)'),
                              ((100, 'Cash', date(2031, 6, 14)), 'before the invoice date')):
            with self.assertRaisesMessage(services.BillingError, message):
                self.pay(*args)
        self.assertEqual(Payment.objects.filter(invoice=self.invoice).count(), 0)

    def test_a_fully_paid_invoice_takes_no_more_money(self):
        self.pay(1000)
        with self.assertRaisesMessage(services.BillingError, 'already fully paid'):
            self.pay(1)

    def test_the_balance_includes_earlier_payments(self):
        self.pay(600)
        with self.assertRaisesMessage(services.BillingError, 'outstanding balance (Rs 400.00)'):
            self.pay(401)

    def test_floating_point_sums_do_not_misjudge_a_paid_invoice(self):
        inv = make_invoice(self.p2, TODAY, 'Consultation', '0.80')
        for amount in ('0.10', '0.70'):
            services.record_payment(inv, amount, 'Cash', TODAY, None)
        self.assertEqual(Invoice.objects.get(pk=inv.pk).status, 'Paid')


class AccessTests(BillingTestCase):
    URLS = ('/billing/', '/billing/new/', '/billing/new/?patient=P001', '/billing/INV001/')

    def test_only_admin_and_receptionist_get_in(self):
        for role, code in (('Admin', 200), ('Receptionist', 200), ('Doctor', 403), ('Pharmacist', 403), ('Patient', 403)):
            self.as_role(role)
            for url in self.URLS:
                self.assertEqual(self.client.get(url).status_code, code, (role, url))

    def test_signed_out_goes_to_login(self):
        for url in self.URLS:
            self.assertIn('/login/', self.client.get(url)['Location'], url)

    def test_other_roles_cannot_post(self):
        self.as_role('Doctor')
        self.assertEqual(self.client.post('/billing/INV001/pay/', {'amount': '1', 'method': 'Cash', 'date': '2031-06-15'}).status_code, 403)
        self.assertEqual(self.client.post('/billing/new/?patient=P001', {}).status_code, 403)
        self.assertEqual(Payment.objects.count(), 3)

    def test_csrf_is_enforced(self):
        strict = Client(enforce_csrf_checks=True)
        strict.force_login(self.users['Admin'])
        self.assertEqual(strict.post('/billing/INV001/pay/', {'amount': '1', 'method': 'Cash', 'date': '2031-06-15'}).status_code, 403)
        self.assertEqual(strict.post('/billing/new/?patient=P001', {}).status_code, 403)
        self.assertEqual(Payment.objects.count(), 3)

    def test_unknown_invoices_are_404_and_get_on_pay_goes_back_to_the_invoice(self):
        self.as_role('Admin')
        self.assertEqual(self.client.get('/billing/INV999/').status_code, 404)
        self.assertEqual(self.client.post('/billing/INV999/pay/', {}).status_code, 404)
        self.assertRedirects(self.client.get('/billing/INV001/pay/'), '/billing/INV001/')


class ListPageTests(BillingTestCase):
    def setUp(self):
        super().setUp()
        self.as_role('Receptionist')

    def ids(self, query):
        return re.findall(r'<th scope="row"><a href="/billing/(INV\d+)/">', self.client.get('/billing/' + query).content.decode())

    def test_newest_first_and_status_filters(self):
        self.assertEqual(self.ids(''), ['INV003', 'INV002', 'INV001'])
        self.assertEqual(self.ids('?status=Unpaid'), ['INV002'])
        self.assertEqual(self.ids('?status=Partially Paid'), ['INV001'])
        self.assertEqual(self.ids('?status=Paid'), ['INV003'])
        self.assertEqual(self.ids('?status=Nonsense'), ['INV003', 'INV002', 'INV001'])

    def test_search(self):
        self.assertEqual(self.ids('?q=inv002'), ['INV002'])
        self.assertEqual(self.ids('?q=P001'), ['INV003', 'INV002', 'INV001'])
        self.assertEqual(self.ids('?q=khan&status=Paid'), ['INV003'])
        self.assertEqual(self.ids('?q=nobody'), [])

    def test_amounts_and_status_are_shown(self):
        html = self.client.get('/billing/').content.decode()
        self.assertRegex(html, r'(?s)INV001</a></th>.*?1000.00</td><td class="amount">600.00</td><td class="amount">400.00</td>.*?Partially Paid')

    def test_the_status_filter_agrees_with_every_invoice_even_with_float_noise(self):
        inv = make_invoice(self.p2, TODAY, 'Consultation', '0.80')
        for amount in ('0.10', '0.70'):
            make_payment(inv, amount, TODAY)
        self.assertIn(inv.invoice_id, self.ids('?status=Paid'))
        self.assertNotIn(inv.invoice_id, self.ids('?status=Partially Paid'))

    def test_html_in_the_search_is_escaped_and_the_nav_marks_billing(self):
        html = self.client.get('/billing/?q=%3Cscript%3Ealert(1)%3C/script%3E').content.decode()
        self.assertNotIn('<script>alert(1)', html)
        self.assertRegex(html, r'<a class="nav-link" href="/billing/" aria-current="page">Billing</a>')

    def test_query_count_does_not_grow_with_the_data(self):
        with CaptureQueriesContext(connection) as before:
            self.client.get('/billing/')
        for i in range(30):
            make_payment(make_invoice(self.p2, TODAY, 'Other', '10'), '5', TODAY)
        with CaptureQueriesContext(connection) as after:
            html = self.client.get('/billing/').content.decode()
        self.assertEqual(len(before), len(after))
        self.assertIn('Page 1 of 2', html)


class DetailAndPaymentPageTests(BillingTestCase):
    def setUp(self):
        super().setUp()
        self.as_role('Receptionist')

    def test_the_invoice_page_shows_charges_totals_and_payments(self):
        html = self.client.get('/billing/INV001/').content.decode()
        for text in ('Consultation', 'Rs 1000.00', 'Rs 600.00', 'Rs 400.00', 'Partially Paid', 'PAY001', 'PAY002'):
            self.assertIn(text, html)

    def test_recording_a_payment_through_the_page(self):
        response = self.client.post('/billing/INV001/pay/', {'amount': '400', 'method': 'Card', 'date': '2031-06-15'}, follow=True)
        self.assertContains(response, 'Payment PAY004 of Rs 400.00 recorded. Outstanding Rs 0.00 (Paid).')
        self.assertContains(response, 'This invoice is fully paid.')
        self.assertNotContains(response, 'Record a payment')

    def test_each_mistake_is_explained_and_nothing_is_saved(self):
        base = {'amount': '100', 'method': 'Cash', 'date': '2031-06-15'}
        for changes, message in ((dict(amount='0'), 'greater than zero'), (dict(amount='abc'), 'must be a number'), (dict(amount='401'), 'outstanding balance (Rs 400.00)'),
                                 (dict(amount='10.123'), 'at most 2 decimal places'), (dict(method=''), 'required'), (dict(method='Bitcoin'), 'valid choice'),
                                 (dict(date='2031-02-30'), 'real date'), (dict(date='2029-12-31'), 'before the invoice date')):
            html = self.client.post('/billing/INV001/pay/', {**base, **changes}).content.decode()
            self.assertIn(message, html, changes)
        self.assertEqual(Payment.objects.filter(invoice__invoice_id='INV001').count(), 2)

    def test_the_invoice_date_check_uses_the_invoice_not_today(self):
        # INV001 is dated 2030-01-10, so 2030-01-09 is too early and 2030-01-10 is fine
        self.assertIn('before the invoice date', self.client.post('/billing/INV001/pay/', {'amount': '1', 'method': 'Cash', 'date': '2030-01-09'}).content.decode())
        self.assertEqual(self.client.post('/billing/INV001/pay/', {'amount': '1', 'method': 'Cash', 'date': '2030-01-10'}).status_code, 302)

    def test_the_methods_are_the_notebooks(self):
        html = self.client.get('/billing/INV001/').content.decode()
        for method in ('Cash', 'Card', 'Bank Transfer', 'Mobile Wallet'):
            self.assertIn(f'>{method}</option>', html)


class NewInvoicePageTests(BillingTestCase):
    def setUp(self):
        super().setUp()
        self.as_role('Admin')

    def test_step_one_asks_for_a_patient_and_says_when_not_found(self):
        self.assertIn('Patient ID', self.client.get('/billing/new/').content.decode())
        self.assertIn('Patient not found.', self.client.get('/billing/new/?patient=P999').content.decode())

    def test_step_two_previews_the_automatic_charges(self):
        html = self.client.get('/billing/new/?patient=P003').content.decode()
        self.assertIn('Room, bed B102', html)
        self.assertIn('14000.00', html)
        self.assertEqual(html.count('<fieldset class="charge-line'), 4)

    def test_creating_an_invoice_with_a_manual_line(self):
        response = self.client.post('/billing/new/?patient=P001', self._data(**{'line-0-charge_type': 'Laboratory', 'line-0-description': 'Blood test',
                                                                              'line-0-quantity': '2', 'line-0-unit_price': '800'}), follow=True)
        self.assertContains(response, 'Invoice INV004 created for Ali Khan: subtotal Rs 2,600.00, discount Rs 0.00, total Rs 2,600.00.')
        self.assertEqual(Invoice.objects.get(invoice_id='INV004').items.count(), 2)

    def _data(self, **extra):
        data = {'include_auto': 'on', 'discount': '0', 'line-TOTAL_FORMS': '4', 'line-INITIAL_FORMS': '0', 'line-MIN_NUM_FORMS': '0', 'line-MAX_NUM_FORMS': '1000'}
        for i in range(4):
            data.update({f'line-{i}-charge_type': '', f'line-{i}-description': '', f'line-{i}-quantity': '1', f'line-{i}-unit_price': ''})
        data.update(extra)
        return data

    def test_bad_manual_lines_are_explained_and_nothing_is_saved(self):
        for extra, message in (({'line-0-charge_type': 'Laboratory', 'line-0-description': 'x', 'line-0-unit_price': '-5'}, 'greater than or equal to 0'),
                               ({'line-0-charge_type': 'Laboratory', 'line-0-description': 'x', 'line-0-unit_price': 'abc'}, 'Charge must be a number'),
                               ({'line-0-charge_type': 'Laboratory', 'line-0-description': 'x', 'line-0-unit_price': '5', 'line-0-quantity': '0'}, 'greater than or equal to 1'),
                               ({'line-0-charge_type': 'Laboratory', 'line-0-description': 'x', 'line-0-unit_price': '5', 'line-0-quantity': '1.5'}, 'whole number'),
                               ({'line-0-charge_type': 'Laboratory', 'line-0-unit_price': '5'}, 'Give the description'),
                               ({'line-0-description': 'x', 'line-0-unit_price': '5'}, 'Give the type'),
                               ({'line-0-charge_type': 'Laboratory', 'line-0-description': 'x'}, 'Give the unit price'),
                               ({'line-0-charge_type': 'Magic', 'line-0-description': 'x', 'line-0-unit_price': '5'}, 'valid choice')):
            self.assertIn(message, self.client.post('/billing/new/?patient=P001', self._data(**extra)).content.decode(), extra)
        self.assertEqual(Invoice.objects.count(), 3)

    def test_empty_lines_are_skipped(self):
        response = self.client.post('/billing/new/?patient=P001', self._data(), follow=True)
        self.assertContains(response, 'Invoice INV004 created')
        self.assertEqual(Invoice.objects.get(invoice_id='INV004').items.count(), 1)       # only the automatic consultation

    def test_nothing_to_bill_is_explained(self):
        html = self.client.post('/billing/new/?patient=P004', self._data()).content.decode()
        self.assertIn('There are no charges to invoice.', html)

    def test_discount_through_the_page(self):
        self.assertContains(self.client.post('/billing/new/?patient=P001', self._data(discount='250'), follow=False), 'cannot exceed 20% of the subtotal (Rs 200.00)')
        self.assertContains(self.client.post('/billing/new/?patient=P001', self._data(discount='200'), follow=True), 'total Rs 800.00')

    def test_a_receptionist_has_no_discount_field_and_cannot_force_one(self):
        self.as_role('Receptionist')
        self.assertNotIn('name="discount"', self.client.get('/billing/new/?patient=P001').content.decode())
        response = self.client.post('/billing/new/?patient=P001', self._data(discount='100'), follow=True)
        self.assertEqual(Invoice.objects.get(invoice_id='INV004').discount, 0)
        self.assertContains(response, 'Invoice INV004 created')

    def test_a_charge_cannot_be_billed_twice_through_the_page(self):
        self.client.post('/billing/new/?patient=P001', self._data())
        html = self.client.post('/billing/new/?patient=P001', self._data()).content.decode()
        self.assertIn('There are no charges to invoice.', html)
        self.assertEqual(Invoice.objects.count(), 4)

    def test_the_form_has_a_label_for_every_field_and_unique_ids(self):
        html = self.client.get('/billing/new/?patient=P001').content.decode()
        ids = re.findall(r'\sid="([^"]+)"', html)
        self.assertEqual([i for i in set(ids) if ids.count(i) > 1], [])
        for target in re.findall(r'<label for="([^"]+)"', html):
            self.assertIn(target, ids)
