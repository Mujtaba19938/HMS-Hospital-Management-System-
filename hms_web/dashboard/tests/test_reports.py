"""Phase 7: the Reports page, its tabs, the CSV export and the print view, on the notebook's hand-counted data.

January 2030: 6 appointments (Booked 1, Checked-in 1, Completed 2, Cancelled 1, No-show 1), 2 admissions started and
1 discharge, 2 medicine issues (5 units), 2 invoices (1000 Consultation + 500 Room = 1500) with 2 payments (600),
and 2 emergency cases (1 Critical, 1 still open).
"""
import csv
import io
import re
from datetime import date
from pathlib import Path

from django.test import SimpleTestCase

from accounts.models import User
from dashboard import services as svc
from dashboard import viewmodels as vm
from dashboard.services import reports as reports_module
from dashboard.services.reports import _safe

from .test_overview import OverviewTestCase

JAN = svc.DateRange(date(2030, 1, 1), date(2030, 1, 31))
QUERY = 'start=2030-01-01&end=2030-01-31'


class ReportServiceTests(OverviewTestCase):
    def report(self, tab):
        return svc.build_report(tab, JAN, date(2031, 6, 15))

    def kpis(self, tab):
        return {k['label']: k['value'] for k in self.report(tab)['kpis']}

    def table(self, tab, title):
        return next(t for t in self.report(tab)['tables'] if t['title'] == title)

    def test_every_tab_builds(self):
        for key in svc.TAB_KEYS:
            report = self.report(key)
            self.assertEqual(report['tab'], key)
            svc.csv_rows(report)

    def test_summary_matches_the_notebook_report(self):
        k = self.kpis('summary')
        self.assertEqual((k['Appointments'], k['Admissions started'], k['Discharges'], k['Emergency cases']), (6, 2, 1, 2))
        self.assertEqual((k['Invoiced'], k['Received'], k['Medicine units issued']), (1500, 600, 5))

    def test_appointments_by_status_and_no_show_rate(self):
        self.assertEqual([r[:2] for r in self.table('appointments', 'By status')['rows']],
                         [['Booked', 1], ['Checked-in', 1], ['Completed', 2], ['Cancelled', 1], ['No-show', 1]])
        self.assertAlmostEqual(self.kpis('appointments')['No-show rate'], 100 / 3)       # 1 no-show out of 3 resolved
        self.assertEqual(sum(r[1] for r in self.table('appointments', 'By day')['rows']), 6)

    def test_appointments_by_doctor_adds_up(self):
        rows = self.table('appointments', 'By doctor')['rows']
        self.assertEqual(sum(r[1] for r in rows), 6)
        self.assertEqual(sum(r[2] for r in rows), 2)

    def test_the_heatmap_is_only_on_the_appointments_tab(self):
        self.assertIn('heatmap', self.report('appointments'))
        self.assertNotIn('heatmap', self.report('billing'))

    def test_billing_figures_and_invoice_status(self):
        k = self.kpis('billing')
        self.assertEqual((k['Invoiced'], k['Received'], k['Invoices'], k['Payments']), (1500, 600, 2, 2))
        invoices = self.table('billing', 'Invoices in the period')['rows']
        self.assertEqual([(r[0], r[3], r[4], r[5], r[6]) for r in invoices],
                         [('INV001', 1000, 600, 400, 'Partially Paid'), ('INV002', 500, 0, 500, 'Unpaid')])
        mix = {r[0]: r[1] for r in self.table('billing', 'Charges by type')['rows']}
        self.assertEqual((mix['Consultation'], mix['Room'], mix['Medicine']), (1000, 500, 0))

    def test_admissions(self):
        k = self.kpis('admissions')
        self.assertEqual((k['Admissions started'], k['Discharges'], k['Admitted right now']), (2, 1, 2))
        self.assertEqual(self.table('admissions', 'Beds right now')['rows'], [['Occupied', 2], ['Available', 2], ['Under maintenance', 1]])

    def test_pharmacy_issues_and_todays_stock_alerts(self):
        k = self.kpis('pharmacy')
        self.assertEqual((k['Issues'], k['Units issued']), (2, 5))
        why = [r[3] for r in self.table('pharmacy', 'Stock needing attention (as of today)')['rows']]
        self.assertEqual(sorted(why), ['Expired', 'Expired', 'Expires within 30 days', 'Low stock', 'Low stock'])

    def test_emergency(self):
        k = self.kpis('emergency')
        self.assertEqual((k['Cases'], k['Critical'], k['Still open']), (2, 1, 1))

    def test_an_empty_period_has_zeros_not_errors(self):
        empty = svc.DateRange(date(2020, 1, 1), date(2020, 1, 2))
        for key in svc.TAB_KEYS:
            svc.csv_rows(svc.build_report(key, empty, date(2031, 6, 15)))

    def test_long_lists_are_cut_on_the_page_but_not_in_the_csv(self):
        table = reports_module._table('t', [('A', 'int')], [[i] for i in range(250)])
        self.assertEqual((len(table['rows']), len(table['shown']), table['hidden_rows']), (250, 200, 50))

    def test_spreadsheet_formulas_are_defused(self):
        self.assertEqual([_safe(v) for v in ('=1+1', '+5', '-2', '@x', 'Ali', 7)], ["'=1+1", "'+5", "'-2", "'@x", 'Ali', 7])


class HeatmapViewModelTests(SimpleTestCase):
    def test_shades_are_relative_to_the_busiest_cell_and_each_cell_has_its_number(self):
        data = {'weekdays': ['Mon', 'Tue'], 'hours': [9, 10], 'max': 8,
                'matrix': {9: {'Mon': 8, 'Tue': 0}, 10: {'Mon': 1, 'Tue': 4}}}
        model = vm.heatmap_vm(data)
        self.assertEqual([[c['level'] for c in r['cells']] for r in model['rows']], [[4, 0], [1, 2]])
        self.assertEqual(model['rows'][0]['label'], '09:00')
        self.assertEqual(model['summary'], 'Busiest: Mon at 09:00 (8 appointments).')

    def test_no_appointments_is_empty(self):
        self.assertTrue(vm.heatmap_vm({'weekdays': [], 'hours': [], 'matrix': {}, 'max': 0})['empty'])


class ReportPageTests(OverviewTestCase):
    def page(self, query=''):
        response = self.client.get('/reports/' + query)
        self.assertEqual(response.status_code, 200)
        return response.content.decode()

    def test_the_page_has_every_tab_and_marks_the_current_one(self):
        html = self.page(f'?tab=billing&{QUERY}')
        self.assertEqual(re.findall(r'<a class="tab[^"]*" href="[^"]*"[^>]*>(\w+)</a>', html),
                         ['Summary', 'Appointments', 'Admissions', 'Pharmacy', 'Billing', 'Emergency'])
        self.assertEqual(len(re.findall(r'aria-current="page"', html)), 2)       # the top navigation and the tab
        self.assertIn('Billing report', html)

    def test_tabs_keep_the_chosen_period(self):
        html = self.page(f'?tab=summary&{QUERY}')
        self.assertIn('?tab=emergency&amp;start=2030-01-01&amp;end=2030-01-31', html)

    def test_the_figures_are_on_the_page(self):
        html = self.page(f'?tab=billing&{QUERY}')
        self.assertIn('Rs 1,500', html)
        self.assertIn('Partially Paid', html)

    def test_the_appointments_tab_draws_the_heatmap_with_numbers_in_the_cells(self):
        html = self.page(f'?tab=appointments&{QUERY}')
        self.assertIn('class="heatmap"', html)
        self.assertRegex(html, r'<td class="heat-4"[^>]*>3</td>')                # Thursday 09:00: Jan 10 (two) and Jan 31 (one)
        self.assertIn('Busiest: Thu at 09:00 (3 appointments).', html)

    def test_the_default_period_is_the_last_thirty_days_and_it_can_be_empty(self):
        self.assertIn('May 17 – Jun 15, 2031', self.page('?tab=appointments'))
        self.assertIn('No appointments in this period.', self.page('?tab=appointments&start=2020-01-01&end=2020-01-02'))

    def test_mistakes_are_explained_and_the_page_still_works(self):
        html = self.page('?tab=nonsense&start=2030-02-01&end=2030-01-01')
        self.assertIn('That report does not exist', html)
        self.assertIn('The start date cannot be after the end date.', html)
        self.assertIn('Summary report', html)

    def test_export_and_print_controls(self):
        html = self.page(f'?tab=billing&{QUERY}')
        self.assertIn('href="/reports/export/?tab=billing&amp;start=2030-01-01&amp;end=2030-01-31"', html)
        self.assertIn('data-print', html)
        self.assertIn('class="print-only brand-line"', html)

    def test_the_print_stylesheet_hides_the_chrome(self):
        css = (Path(__file__).resolve().parents[2] / 'static' / 'css' / 'reports.css').read_text(encoding='utf-8')
        printing = css[css.index('@media print'):]
        for needed in ('.site-header', '.no-print', 'break-inside: avoid'):
            self.assertIn(needed, printing)

    def test_every_table_has_headers_and_ids_stay_unique(self):
        html = self.page(f'?tab=billing&{QUERY}')
        self.assertEqual(html.count('<table'), html.count('<thead>'))
        ids = re.findall(r'\sid="([^"]+)"', html)
        self.assertEqual([i for i in set(ids) if ids.count(i) > 1], [])
        for target in re.findall(r'aria-labelledby="([^"]+)"', html):
            self.assertIn(target, ids)

    def test_only_admins_see_reports(self):
        self.client.logout()
        self.assertEqual(self.client.get('/reports/').status_code, 302)
        self.assertEqual(self.client.get('/reports/export/').status_code, 302)
        self.client.force_login(User.objects.get(username='drsmith'))
        self.assertEqual(self.client.get('/reports/').status_code, 403)
        self.assertEqual(self.client.get('/reports/export/').status_code, 403)

    def test_the_nav_links_to_reports_for_admins_only(self):
        self.assertIn('href="/reports/"', self.html())
        self.client.force_login(User.objects.get(username='drsmith'))
        self.assertNotIn('href="/reports/"', self.client.get('/welcome/').content.decode())


class CsvExportTests(OverviewTestCase):
    def export(self, tab):
        response = self.client.get(f'/reports/export/?tab={tab}&{QUERY}')
        self.assertEqual(response.status_code, 200)
        return response, list(csv.reader(io.StringIO(response.content.decode('utf-8-sig'))))

    def test_headers_and_file_name(self):
        response, _ = self.export('billing')
        self.assertTrue(response['Content-Type'].startswith('text/csv'))
        self.assertEqual(response['Content-Disposition'], 'attachment; filename="hms-billing-2030-01-01-2030-01-31.csv"')

    def test_the_file_holds_the_title_period_figures_and_every_row(self):
        _, rows = self.export('billing')
        self.assertEqual(rows[0], ['HMS report: Billing'])
        self.assertIn(['From', '2030-01-01'], rows)
        self.assertIn(['Invoiced', '1500.00'], rows)          # plain numbers, no "Rs" or commas, so a spreadsheet can add them up
        self.assertIn(['INV001', '2030-01-10', 'Ali Khan', '1000.00', '600.00', '400.00', 'Partially Paid'], rows)

    def test_every_tab_exports(self):
        for key in svc.TAB_KEYS:
            self.export(key)

    def test_a_mistaken_request_is_a_400_not_a_wrong_file(self):
        self.assertEqual(self.client.get('/reports/export/?tab=nonsense').status_code, 400)
        self.assertEqual(self.client.get('/reports/export/?start=2030-02-01&end=2030-01-01').status_code, 400)

    def test_the_csv_matches_the_page(self):
        _, rows = self.export('summary')
        page = self.client.get(f'/reports/?tab=summary&{QUERY}').content.decode()
        self.assertIn(['Appointments', '6'], rows)
        self.assertRegex(page, r'<dt>Appointments</dt><dd>6</dd>')
