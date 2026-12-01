"""The notebook's dashboard and report tests (DB01-DB13, DR01-DR09), ported to the Django services.

The data and the expected numbers are the ones counted by hand in the notebook. See fixtures.py.
"""
from datetime import date
from decimal import Decimal

from django.test import SimpleTestCase, TestCase

from dashboard.services import DateRange, build_dashboard, change, daily_report, make_report, monthly_report
from inpatient.models import Admission, Bed

from .fixtures import TODAY, build_notebook_dataset, make_payment

ALL_ZERO = {'Booked': 0, 'Checked-in': 0, 'Completed': 0, 'Cancelled': 0, 'No-show': 0}


class DashboardTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.data = build_notebook_dataset()

    def dashboard(self):
        return build_dashboard(today=TODAY)

    def test_db01_patients_total_and_active(self):
        self.assertEqual(self.dashboard()['patients'], {'total': 4, 'active': 3})

    def test_db02_doctors_total_and_active(self):
        self.assertEqual(self.dashboard()['doctors'], {'total': 3, 'active': 2})

    def test_db03_staff_excludes_patient_accounts(self):
        self.assertEqual(self.dashboard()['staff'], {'total': 6, 'active': 4})

    def test_db04_appointments_by_status(self):
        appointments = self.dashboard()['appointments']
        self.assertEqual(appointments['total'], 8)
        self.assertEqual(appointments['by_status'], {'Booked': 3, 'Checked-in': 1, 'Completed': 2, 'Cancelled': 1, 'No-show': 1})

    def test_db05_a_cancelled_appointment_is_not_counted_as_completed(self):
        by_status = self.dashboard()['appointments']['by_status']
        self.assertEqual(by_status['Completed'], 2)
        self.assertEqual(by_status['Cancelled'], 1)

    def test_db06_todays_appointments_by_status(self):
        self.assertEqual(self.dashboard()['appointments']['today_by_status'], {**ALL_ZERO, 'Booked': 1})

    def test_db07_admissions_and_beds(self):
        self.assertEqual(self.dashboard()['admissions'],
                         {'current': 2, 'total': 3, 'occupied_beds': 2, 'available_beds': 2, 'maintenance_beds': 1})

    def test_db08_pharmacy_alerts(self):
        self.assertEqual(self.dashboard()['pharmacy'], {'medicines': 4, 'low_stock': 2, 'expired': 2, 'expiring_soon': 1})

    def test_db09_billing_revenue_comes_from_payments(self):
        billing = self.dashboard()['billing']
        self.assertEqual(billing['invoices'], 3)
        self.assertEqual(billing['total_invoiced'], Decimal('1800.00'))
        self.assertEqual(billing['total_received'], Decimal('900.00'))
        self.assertEqual(billing['total_outstanding'], Decimal('900.00'))
        self.assertEqual(billing['by_status'], {'Unpaid': 1, 'Partially Paid': 1, 'Paid': 1})

    def test_db10_emergency_open_cases_exclude_closed(self):
        self.assertEqual(self.dashboard()['emergency'],
                         {'open_cases': 2, 'by_priority': {'Critical': 1, 'High': 0, 'Medium': 0, 'Low': 1}})

    def test_db11_outstanding_is_invoiced_minus_received(self):
        billing = self.dashboard()['billing']
        self.assertEqual(billing['total_outstanding'], billing['total_invoiced'] - billing['total_received'])

    def test_db12_a_new_payment_changes_revenue_received_but_not_the_invoice_total(self):
        make_payment(self.data['inv2'], 100, date(2030, 2, 10))
        billing = self.dashboard()['billing']
        self.assertEqual(billing['total_received'], Decimal('1000.00'))
        self.assertEqual(billing['total_invoiced'], Decimal('1800.00'))
        self.assertEqual(billing['total_outstanding'], Decimal('800.00'))
        self.assertEqual(billing['by_status']['Partially Paid'], 2)

    def test_db13_a_discharge_changes_bed_occupancy(self):
        admission = Admission.objects.get(admission_id='AD001')
        admission.status, admission.discharge_date, admission.room_days = 'Discharged', date(2030, 2, 10), 31
        admission.save()
        Bed.objects.filter(bed_id='B101').update(status='Available')
        admissions = self.dashboard()['admissions']
        self.assertEqual((admissions['occupied_beds'], admissions['available_beds'], admissions['current']), (1, 3, 1))

    def test_a_missing_status_shows_zero_instead_of_disappearing(self):
        from appointments.models import Appointment
        from dashboard.services.summary import count_by
        self.assertEqual(count_by(Appointment.objects.none(), 'status', Appointment.Status.values), ALL_ZERO)


class ReportTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.data = build_notebook_dataset()

    def test_dr01_daily_report(self):
        report = daily_report(date(2030, 1, 10))
        self.assertEqual(report['new_patients'], 0)
        self.assertEqual(report['appointments']['total'], 3)
        self.assertEqual(report['appointments']['by_status'], {**ALL_ZERO, 'Booked': 1, 'Completed': 1, 'Cancelled': 1})
        self.assertEqual(report['admissions_started'], 1)
        self.assertEqual(report['discharges'], 0)
        self.assertEqual(report['invoices'], {'count': 1, 'total_invoiced': Decimal('1000.00')})
        self.assertEqual(report['payments'], {'count': 1, 'total_received': Decimal('400.00')})
        self.assertEqual(report['medicine_issues'], {'count': 1, 'units': 3})
        self.assertEqual(report['emergency_cases'], 2)        # the case that arrived at 23:59 is still on the 10th

    def test_dr02_monthly_report_january(self):
        report = monthly_report('2030-01')
        self.assertEqual((report['start'], report['end']), (date(2030, 1, 1), date(2030, 1, 31)))
        self.assertEqual(report['new_patients'], 3)
        self.assertEqual(report['appointments']['total'], 6)
        self.assertEqual(report['appointments']['by_status'], {'Booked': 1, 'Checked-in': 1, 'Completed': 2, 'Cancelled': 1, 'No-show': 1})
        self.assertEqual((report['admissions_started'], report['discharges']), (2, 1))
        self.assertEqual(report['invoices'], {'count': 2, 'total_invoiced': Decimal('1500.00')})
        self.assertEqual(report['payments'], {'count': 2, 'total_received': Decimal('600.00')})
        self.assertEqual(report['medicine_issues'], {'count': 2, 'units': 5})
        self.assertEqual(report['emergency_cases'], 2)

    def test_dr03_monthly_report_february_the_31st_is_out_and_the_1st_is_in(self):
        report = monthly_report('2030-02')
        self.assertEqual(report['new_patients'], 1)
        self.assertEqual(report['appointments']['total'], 1)
        self.assertEqual((report['admissions_started'], report['discharges']), (1, 0))
        self.assertEqual(report['invoices'], {'count': 1, 'total_invoiced': Decimal('300.00')})
        self.assertEqual(report['payments'], {'count': 1, 'total_received': Decimal('300.00')})
        self.assertEqual(report['medicine_issues'], {'count': 1, 'units': 5})
        self.assertEqual(report['emergency_cases'], 1)

    def test_dr04_a_custom_range_includes_both_end_dates(self):
        report = make_report(DateRange(date(2030, 1, 10), date(2030, 1, 11)))
        self.assertEqual(report['appointments']['total'], 5)
        self.assertEqual(report['appointments']['by_date'], {'2030-01-10': 3, '2030-01-11': 2})

    def test_dr05_a_range_with_no_records_gives_zeros(self):
        report = make_report(DateRange(date(2031, 1, 1), date(2031, 1, 31)))
        self.assertEqual(report['new_patients'], 0)
        self.assertEqual(report['appointments']['total'], 0)
        self.assertEqual(report['appointments']['by_status'], ALL_ZERO)
        self.assertEqual(report['payments']['total_received'], Decimal('0.00'))
        self.assertEqual(report['emergency_cases'], 0)

    def test_dr09_months_add_up_to_the_whole_year(self):
        whole = make_report(DateRange(date(2030, 1, 1), date(2030, 12, 31)))
        january, february = monthly_report('2030-01'), monthly_report('2030-02')
        self.assertEqual(whole['payments']['total_received'], Decimal('900.00'))
        self.assertEqual(whole['payments']['total_received'], january['payments']['total_received'] + february['payments']['total_received'])
        self.assertEqual(whole['invoices']['total_invoiced'], Decimal('1800.00'))
        self.assertEqual(whole['appointments']['total'], 7)      # the appointment dated "today" (2031) is not in 2030


class DateRangeTests(SimpleTestCase):
    def test_dr06_start_after_end_is_rejected(self):
        with self.assertRaisesMessage(ValueError, 'The start date cannot be after the end date.'):
            DateRange(date(2030, 2, 1), date(2030, 1, 1))

    def test_dr07_invalid_dates_are_rejected_with_a_clear_message(self):
        for start, end in (('2030-13-01', '2030-12-31'), ('yesterday', '2030-12-31'), ('2030-1-1', '2030-12-31')):
            with self.assertRaisesMessage(ValueError, 'Start date: Date must be a real date written YYYY-MM-DD'):
                DateRange.parse(start, end)
        with self.assertRaisesMessage(ValueError, 'End date: Date must be a real date'):
            DateRange.parse('2030-01-01', '31/12/2030')

    def test_dr08_invalid_months_are_rejected(self):
        for bad in ('2030-13', 'January', '2030-1', '2030/01', '', '2030-00'):
            with self.assertRaisesMessage(ValueError, 'Month must be written YYYY-MM', msg=bad):
                DateRange.month(bad)

    def test_a_month_covers_the_whole_month_including_leap_february(self):
        self.assertEqual(DateRange.month('2030-01'), DateRange(date(2030, 1, 1), date(2030, 1, 31)))
        self.assertEqual(DateRange.month('2032-02').end, date(2032, 2, 29))

    def test_a_range_counts_both_end_dates(self):
        self.assertEqual(DateRange.day(date(2030, 1, 1)).days, 1)
        self.assertEqual(DateRange(date(2030, 1, 10), date(2030, 1, 11)).days, 2)

    def test_the_previous_period_has_the_same_length_and_ends_the_day_before(self):
        january = DateRange.month('2030-01')
        self.assertEqual(january.previous(), DateRange(date(2029, 12, 1), date(2029, 12, 31)))
        self.assertEqual(january.previous().days, january.days)

    def test_the_last_n_days_ends_today(self):
        self.assertEqual(DateRange.last_days(30, today=date(2030, 3, 31)), DateRange(date(2030, 3, 2), date(2030, 3, 31)))

    def test_change_never_invents_a_percentage_when_there_is_nothing_to_compare_with(self):
        self.assertIsNone(change(5, 0)['pct'])
        self.assertEqual(change(300, 1500)['pct'], -80.0)
        self.assertEqual(change(300, 1500)['difference'], Decimal('-1200'))
