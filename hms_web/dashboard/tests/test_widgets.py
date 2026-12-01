"""Tests for the calculations behind each Overview card, on data small enough to count by hand."""
from datetime import date, time, timedelta
from decimal import Decimal

from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext

from appointments.models import Appointment
from clinical.models import VisitRecord
from dashboard.services import (
    DateRange, alerts, appointment_funnel, appointments_by_weekday, bed_occupancy, billing_summary, build_dashboard,
    busiest_hours, insights, make_report, new_patients_by_weekday, return_patient_rate)

from .fixtures import TODAY, build_notebook_dataset, make_appointment, make_doctor, make_invoice, make_patient, make_payment

JANUARY = DateRange.month('2030-01')


class DatasetWidgetTests(TestCase):
    """Cards that can be checked against the notebook's hand-counted data."""

    @classmethod
    def setUpTestData(cls):
        cls.data = build_notebook_dataset()

    def test_appointments_by_weekday_leaves_out_cancelled_ones(self):
        # January: Thu 10th (A001, A002; A003 is cancelled), Fri 11th (A004, A005), Thu 31st (A007)
        block = appointments_by_weekday(JANUARY)
        self.assertEqual(block['counts'], {'Mon': 0, 'Tue': 0, 'Wed': 0, 'Thu': 3, 'Fri': 2, 'Sat': 0, 'Sun': 0})
        self.assertEqual((block['total'], block['peak']), (5, 'Thu'))

    def test_the_previous_period_is_compared_but_a_percentage_is_not_invented(self):
        block = appointments_by_weekday(JANUARY)
        self.assertEqual(block['previous_total'], 0)
        self.assertEqual(block['change']['difference'], 5)
        self.assertIsNone(block['change']['pct'])

    def test_new_patients_by_weekday_and_the_tie_rule(self):
        # P001 Sat 5th, P002 Tue 15th, P004 Thu 31st: one each, so the earliest weekday wins
        block = new_patients_by_weekday(JANUARY)
        self.assertEqual(block['counts'], {'Mon': 0, 'Tue': 1, 'Wed': 0, 'Thu': 1, 'Fri': 0, 'Sat': 1, 'Sun': 0})
        self.assertEqual((block['total'], block['peak']), (3, 'Tue'))

    def test_billing_summary_for_january(self):
        summary = billing_summary(JANUARY)
        self.assertEqual(summary['invoiced'], Decimal('1500.00'))        # INV001 1000 + INV002 500
        self.assertEqual(summary['received'], Decimal('600.00'))         # PAY001 400 + PAY002 200
        mix = {row['type']: (row['amount'], row['share_pct']) for row in summary['by_type']}
        self.assertEqual(mix['Consultation'], (Decimal('1000.00'), 66.7))
        self.assertEqual(mix['Room'], (Decimal('500.00'), 33.3))
        self.assertEqual(mix['Medicine'], (Decimal('0.00'), 0.0))

    def test_billing_summary_compares_with_the_previous_period(self):
        february = billing_summary(DateRange.month('2030-02'))
        self.assertEqual(february['invoiced'], Decimal('300.00'))
        self.assertEqual(february['invoiced_change']['difference'], Decimal('-1200.00'))     # previous 28 days: 1500
        self.assertEqual(february['invoiced_change']['pct'], -80.0)
        self.assertEqual(february['received_change']['pct'], -50.0)                           # 300 against 600

    def test_outstanding_is_for_all_time_and_open_invoices_are_counted(self):
        summary = billing_summary(JANUARY)
        self.assertEqual(summary['outstanding'], Decimal('900.00'))
        self.assertEqual(summary['open_invoices'], 2)                    # INV001 partly paid, INV002 unpaid

    def test_a_payment_moves_received_but_not_invoiced(self):
        make_payment(self.data['inv2'], 100, date(2030, 1, 25))
        summary = billing_summary(JANUARY)
        self.assertEqual((summary['invoiced'], summary['received']), (Decimal('1500.00'), Decimal('700.00')))

    def test_bed_occupancy_ignores_beds_under_maintenance(self):
        self.assertEqual(bed_occupancy(), {'occupied': 2, 'available': 2, 'maintenance': 1, 'total': 5, 'usable': 4, 'rate_pct': 50.0})

    def test_alerts_list_the_right_medicines_in_order(self):
        result = alerts(today=TODAY)
        self.assertEqual([m['medicine_id'] for m in result['low_stock']], ['M003', 'M001'])      # emptiest first
        self.assertEqual([m['medicine_id'] for m in result['expired']], ['M002', 'M003'])
        self.assertEqual([m['medicine_id'] for m in result['expiring_soon']], ['M004'])
        self.assertEqual((result['open_emergency'], result['critical_emergency']), (2, 1))

    def test_insights_only_report_what_is_true_right_now(self):
        found = {item['key']: item for item in insights(JANUARY, today=TODAY)}
        self.assertEqual(list(found), ['emergency', 'low_stock', 'expiry', 'bed_occupancy', 'outstanding'])   # no no-show insight: too little data
        self.assertEqual(found['emergency']['tone'], 'warning')
        self.assertEqual(found['emergency']['text'], 'open emergency cases, 1 critical.')
        self.assertEqual(found['low_stock']['value'], 2)
        self.assertEqual(found['expiry']['value'], 3)                   # 2 expired + 1 expiring soon
        self.assertEqual(found['bed_occupancy']['headline'], '50%')
        self.assertEqual(found['outstanding']['headline'], 'Rs 900')
        self.assertEqual(found['outstanding']['text'], 'is still unpaid across 2 invoices.')

    def test_the_tone_is_neutral_when_no_emergency_is_critical(self):
        from emergency.models import EmergencyCase
        EmergencyCase.objects.filter(priority='Critical').update(status='Closed')
        found = {item['key']: item for item in insights(JANUARY, today=TODAY)}
        self.assertEqual(found['emergency']['tone'], 'neutral')


class FunnelTests(TestCase):
    """Booked -> Showed up -> Visit recorded -> Billed -> Paid in full."""

    @classmethod
    def setUpTestData(cls):
        doctor = make_doctor('Dr. One')
        patient = make_patient('Ali Khan', date(2029, 1, 1))
        day = date(2030, 1, 10)
        slots = iter(f'{hour:02d}:{minute:02d}' for hour in range(9, 14) for minute in (0, 30))

        def appointment(status):
            return make_appointment(patient, doctor, day, next(slots), status)

        def record(appt, status='Completed'):
            return VisitRecord.objects.create(patient=patient, doctor=doctor, appointment=appt, visit_date=day, symptoms='x', status=status)

        appointment('Booked')
        appointment('Cancelled')
        appointment('No-show')
        appointment('Checked-in')
        record(appointment('Completed'), status='Draft')               # a draft record does not count
        appointment('Completed')                                        # completed, no record at all
        record(appointment('Completed'))                                # recorded, not billed
        unpaid = appointment('Completed')
        record(unpaid)
        make_invoice(patient, day, 'Consultation', 1000, source=f'appointment:{unpaid.appointment_id}')     # billed, unpaid
        paid = appointment('Completed')
        record(paid)
        invoice = make_invoice(patient, day, 'Consultation', 1500, source=f'appointment:{paid.appointment_id}')
        make_payment(invoice, 1000, day)
        make_payment(invoice, 500, day)                                  # billed and paid in full
        later = make_appointment(patient, doctor, date(2030, 2, 5), '09:00', 'Completed')
        record(later)                                                    # February: outside the January range
        cls.february_appointment = later

    def test_each_step_is_a_subset_of_the_one_before(self):
        funnel = appointment_funnel(JANUARY)
        counts = [stage['count'] for stage in funnel['stages']]
        self.assertEqual([stage['key'] for stage in funnel['stages']], ['booked', 'showed_up', 'visit_recorded', 'billed', 'paid'])
        self.assertEqual(counts, sorted(counts, reverse=True))          # the numbers can only go down

    def test_the_counts_conversions_and_drop_offs(self):
        funnel = appointment_funnel(JANUARY)
        rows = [(s['count'], s['conversion'], s['drop_off']) for s in funnel['stages']]
        # January has 9 appointments: Booked 1, Cancelled 1, No-show 1, Checked-in 1 and Completed 5.
        # 6 showed up (1 checked in + 5 completed); 3 of the completed have a Completed visit record
        # (a draft record and a missing record do not count); 2 of those are billed; 1 of those is paid in full.
        self.assertEqual(rows, [(9, None, None), (6, 66.7, -33.3), (3, 50.0, -50.0), (2, 66.7, -33.3), (1, 50.0, -50.0)])

    def test_the_other_outcomes_are_listed_separately(self):
        self.assertEqual(appointment_funnel(JANUARY)['outcomes'], {'cancelled': 1, 'no_show': 1, 'still_booked': 1})

    def test_other_months_are_not_mixed_in(self):
        february = appointment_funnel(DateRange.month('2030-02'))
        self.assertEqual([s['count'] for s in february['stages']], [1, 1, 1, 0, 0])
        self.assertEqual(february['stages'][3]['conversion'], 0.0)
        self.assertIsNone(february['stages'][4]['conversion'])          # nothing billed, so no conversion to quote


class ReturnRateTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        doctor = make_doctor('Dr. One')
        x, y, z = (make_patient(name, date(2029, 1, 1)) for name in ('X', 'Y', 'Z'))
        for patient, day, status in ((x, date(2030, 4, 10), 'Completed'), (x, date(2030, 5, 12), 'Completed'),
                                     (y, date(2030, 4, 11), 'Cancelled'),        # cancelled: not a visit
                                     (y, date(2030, 5, 13), 'Completed'),
                                     (z, date(2030, 3, 5), 'Completed'), (z, date(2030, 5, 14), 'Completed')):
            make_appointment(patient, doctor, day, '09:00', status)

    def test_share_of_patients_seen_each_month_who_had_been_seen_before(self):
        rows = return_patient_rate(months=3, today=date(2030, 6, 10))
        self.assertEqual([(r['period'], r['label'], r['title']) for r in rows],
                         [('2030-04-01', 'Apr', 'April 2030'), ('2030-05-01', 'May', 'May 2030'), ('2030-06-01', 'Jun', 'Jun 1 – Jun 10, 2030')])
        self.assertEqual([(r['patients_seen'], r['returning'], r['rate_pct']) for r in rows],
                         [(1, 0, 0.0), (3, 2, 66.7), (0, 0, 0.0)])

    def test_months_roll_back_across_a_year_boundary(self):
        rows = return_patient_rate(months=3, today=date(2030, 2, 10))
        self.assertEqual([r['period'] for r in rows], ['2029-12-01', '2030-01-01', '2030-02-01'])


class HeatmapTests(TestCase):
    def test_appointments_by_hour_and_weekday_without_cancelled_ones(self):
        patient, d1, d2 = make_patient('X', date(2029, 1, 1)), make_doctor('Dr. One'), make_doctor('Dr. Two')
        thursday, friday, saturday = date(2030, 1, 10), date(2030, 1, 11), date(2030, 1, 12)
        make_appointment(patient, d1, thursday, '09:00', 'Completed')
        make_appointment(patient, d2, thursday, '09:00', 'Booked')
        make_appointment(patient, d1, thursday, '09:30', 'Cancelled')      # left out
        make_appointment(patient, d1, friday, '10:00', 'Completed')
        make_appointment(patient, d1, saturday, '14:00', 'No-show')
        heat = busiest_hours(JANUARY)
        self.assertEqual(heat['hours'], [9, 10, 11, 12, 13, 14])           # no gaps between the first and last hour
        self.assertEqual(heat['max'], 2)
        self.assertEqual(heat['matrix'][9]['Thu'], 2)
        self.assertEqual(heat['matrix'][10]['Fri'], 1)
        self.assertEqual(heat['matrix'][14]['Sat'], 1)
        self.assertEqual(heat['matrix'][11], {day: 0 for day in heat['weekdays']})


class NoShowInsightTests(TestCase):
    def setUp(self):
        self.patient, self.doctor = make_patient('X', date(2029, 1, 1)), make_doctor('Dr. One')
        self.current, self.previous = DateRange(date(2030, 3, 11), date(2030, 3, 20)), DateRange(date(2030, 3, 1), date(2030, 3, 10))

    def fill(self, period, completed, missed):
        statuses = ['Completed'] * completed + ['No-show'] * missed
        for offset, status in enumerate(statuses):
            make_appointment(self.patient, self.doctor, period.start + timedelta(days=offset), '09:00', status)

    def no_show(self):
        return next((i for i in insights(self.current, today=TODAY) if i['key'] == 'no_show'), None)

    def test_a_fall_is_good_news(self):
        self.fill(self.current, 8, 2)        # 20%
        self.fill(self.previous, 6, 4)       # 40%
        item = self.no_show()
        self.assertEqual((item['tone'], item['headline'], item['value']), ('positive', '20%', -20.0))
        self.assertEqual(item['text'], 'No-show rate fell by 20 points compared with the previous period.')

    def test_a_rise_is_a_warning(self):
        self.fill(self.current, 6, 4)
        self.fill(self.previous, 8, 2)
        item = self.no_show()
        self.assertEqual((item['tone'], item['value']), ('warning', 20.0))
        self.assertIn('rose by 20 points', item['text'])

    def test_no_change_is_neutral(self):
        self.fill(self.current, 8, 2)
        self.fill(self.previous, 8, 2)
        self.assertEqual((self.no_show()['tone'], self.no_show()['text']),
                         ('neutral', 'No-show rate was unchanged compared with the previous period.'))

    def test_too_little_data_gives_no_insight_rather_than_a_guess(self):
        self.fill(self.current, 3, 1)        # only 4 resolved appointments
        self.fill(self.previous, 6, 4)
        self.assertIsNone(self.no_show())


class EmptyHospitalTests(TestCase):
    """With no records at all, every calculation returns zeros and 'nothing to show', never an error."""

    def test_nothing_divides_by_zero(self):
        empty_statuses = {'Booked': 0, 'Checked-in': 0, 'Completed': 0, 'Cancelled': 0, 'No-show': 0}
        dashboard = build_dashboard(today=TODAY)
        self.assertEqual(dashboard['patients'], {'total': 0, 'active': 0})
        self.assertEqual(dashboard['appointments']['by_status'], empty_statuses)
        self.assertEqual(dashboard['billing']['total_invoiced'], Decimal('0.00'))
        self.assertEqual(dashboard['billing']['by_status'], {'Unpaid': 0, 'Partially Paid': 0, 'Paid': 0})
        self.assertEqual(dashboard['emergency']['open_cases'], 0)

        funnel = appointment_funnel(JANUARY)
        self.assertEqual([s['count'] for s in funnel['stages']], [0, 0, 0, 0, 0])
        self.assertTrue(all(s['conversion'] is None for s in funnel['stages']))

        block = appointments_by_weekday(JANUARY)
        self.assertEqual((block['total'], block['peak']), (0, None))
        self.assertIsNone(block['change']['pct'])

        summary = billing_summary(JANUARY)
        self.assertEqual((summary['invoiced'], summary['received'], summary['outstanding']), (Decimal('0.00'),) * 3)
        self.assertTrue(all(row['share_pct'] == 0.0 for row in summary['by_type']))

        self.assertTrue(all(r['rate_pct'] == 0.0 and r['patients_seen'] == 0 for r in return_patient_rate(today=TODAY)))
        self.assertEqual(busiest_hours(JANUARY), {'weekdays': busiest_hours(JANUARY)['weekdays'], 'hours': [], 'matrix': {}, 'max': 0})
        self.assertIsNone(bed_occupancy()['rate_pct'])
        self.assertEqual(insights(JANUARY, today=TODAY), [])
        self.assertEqual(make_report(JANUARY)['appointments']['total'], 0)
        result = alerts(today=TODAY)
        self.assertEqual((result['low_stock'], result['expired'], result['expiring_soon'], result['open_emergency']), ([], [], [], 0))


class QueryCountTests(TestCase):
    """The number of database queries must not grow with the number of records (no N+1 problem)."""

    @classmethod
    def setUpTestData(cls):
        cls.data = build_notebook_dataset()

    def queries(self, function):
        with CaptureQueriesContext(connection) as context:
            function()
        return len(context)

    def calculations(self):
        return {
            'build_dashboard': lambda: build_dashboard(today=TODAY),
            'make_report': lambda: make_report(JANUARY),
            'funnel': lambda: appointment_funnel(JANUARY),
            'billing': lambda: billing_summary(JANUARY),
            'return_rate': lambda: return_patient_rate(today=TODAY),
            'heatmap': lambda: busiest_hours(JANUARY),
            'insights': lambda: insights(JANUARY, today=TODAY),
        }

    def test_queries_stay_small(self):
        limits = {'build_dashboard': 25, 'make_report': 15, 'funnel': 6, 'billing': 12, 'return_rate': 8, 'heatmap': 2, 'insights': 22}
        for name, function in self.calculations().items():
            self.assertLessEqual(self.queries(function), limits[name], name)

    def test_more_records_do_not_mean_more_queries(self):
        before = {name: self.queries(function) for name, function in self.calculations().items()}
        patient, doctor = self.data['p1'], self.data['d1']
        for index in range(30):
            appointment = make_appointment(patient, doctor, date(2030, 1, 14) + timedelta(days=index % 10), f'{9 + index // 10:02d}:00', 'Completed')
            invoice = make_invoice(patient, date(2030, 1, 14), 'Consultation', 100, source=f'appointment:{appointment.appointment_id}')
            make_payment(invoice, 100, date(2030, 1, 15))
        after = {name: self.queries(function) for name, function in self.calculations().items()}
        self.assertEqual(before, after)
