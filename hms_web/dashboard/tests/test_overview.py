"""The Overview page and the endpoints behind its cards, on the notebook's hand-counted data."""
import json
import re
import shutil
import subprocess
from pathlib import Path
from unittest.mock import patch

from django.conf import settings
from django.core.serializers.json import DjangoJSONEncoder
from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext

from accounts.models import User
from dashboard import registry

from .fixtures import TODAY, build_notebook_dataset

JANUARY = '?start=2030-01-01&end=2030-01-31'
CARD_KEYS = ['funnel', 'billing', 'return-rate', 'appointments', 'insights', 'new-patients', 'trend', 'beds', 'attention']


def freeze_today():
    """Pin "today" to the fixture date so alerts and "last 30 days" never depend on the real clock."""
    return patch('django.utils.timezone.localdate', return_value=TODAY)


class OverviewTestCase(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.data = build_notebook_dataset()
        cls.admin = User.objects.get(username='admin')

    def setUp(self):
        self.client.force_login(self.admin)
        patcher = freeze_today()
        patcher.start()
        self.addCleanup(patcher.stop)

    def html(self, query=JANUARY):
        response = self.client.get('/' + query)
        self.assertEqual(response.status_code, 200)
        return response.content.decode()


class OverviewContentTests(OverviewTestCase):
    def test_all_eight_cards_are_on_the_page(self):
        html = self.html()
        for key in CARD_KEYS:
            self.assertIn(f'id="card-{key}"', html, key)

    def test_the_funnel_shows_the_counts_tooltips_and_the_biggest_drop(self):
        # January 2030: 6 appointments, 3 showed up, none has a visit record, so nothing is billed or paid.
        html = self.html()
        self.assertIn('data-tooltip="6 appointments"', html)
        self.assertIn('data-tooltip="3 appointments | Conversion: 50% | Drop-off: -50%"', html)
        self.assertIn('data-tooltip="0 appointments | Conversion: 0% | Drop-off: -100%"', html)
        self.assertIn('Biggest drop: Showed up to Visit recorded (-100%)', html)
        self.assertIn('data-focus="visit_recorded"', html)
        self.assertIn('Not completed: 1 cancelled, 1 no-show, 1 still booked', html)

    def test_billing_shows_money_from_the_hand_counted_data(self):
        html = self.html()
        self.assertIn('Rs 1,500', html)                       # invoiced in January
        self.assertIn('Rs 600', html)                         # received in January
        self.assertIn('Rs 900', html)                         # still unpaid, all time
        self.assertIn('no earlier period', html)              # nothing was invoiced in December 2029: no invented percentage
        self.assertIn('2 invoices not fully paid', html)

    def test_the_weekday_cards_name_their_peak_day(self):
        html = self.html()
        self.assertIn('Peak: Thu', html)                      # appointments (3 on Thursdays)
        self.assertIn('Peak: Tue', html)                      # new patients (a three-way tie: the earliest weekday wins)

    def test_insights_alerts_and_beds_come_from_the_same_data(self):
        html = self.html()
        # The Insights card shows its first three insights; the rest are counted in the JSON ("more").
        self.assertIn('open emergency cases, 1 critical.', html)
        self.assertIn('medicines are low on stock', html)
        self.assertIn('medicines expired (2) or expire within 30 days (1).', html)
        self.assertEqual(self.client.get(f'/api/widgets/insights/{JANUARY}').json()['data']['more'], 2)
        self.assertIn('2 of 4 usable beds are occupied', html)        # the occupancy ring
        self.assertIn('7 alerts right now', html)             # 2 low stock + 3 expired or expiring + 2 open cases
        self.assertIn('Out of stock', html)

    def test_the_returning_patients_card_says_so_when_there_are_no_visits(self):
        self.assertIn('No completed visits in the last 30 days.', self.html(''))      # the chart ends where the chosen period ends

    def test_the_bell_counts_the_same_alerts(self):
        html = self.html()
        self.assertIn('aria-label="7 alerts: see what needs attention"', html)
        self.assertIn('class="bell-dot"', html)

    def test_the_default_period_is_the_last_thirty_days_compared_with_the_thirty_before(self):
        html = self.html('')
        self.assertIn('May 17 – Jun 15, 2031', html)
        self.assertIn('compared to Apr 17 – May 16, 2031', html)
        self.assertRegex(html, r'class="preset is-active" href="[^"]*" data-query="[^"]*" aria-current="true">Last 30 days')

    def test_a_chosen_period_is_shown_and_the_matching_preset_is_marked(self):
        html = self.html(JANUARY)
        self.assertIn('Jan 1 – Jan 31, 2030', html)
        self.assertNotIn('is-active', ''.join(re.findall(r'<a class="preset[^>]*>', html)))
        recent = self.html('?start=2031-06-09&end=2031-06-15')
        self.assertRegex(recent, r'class="preset is-active"[^>]*>Last 7 days')

    def test_a_mistaken_period_falls_back_and_says_what_was_wrong(self):
        cases = {
            '?start=2030-02-01&end=2030-01-01': 'The start date cannot be after the end date.',
            '?start=yesterday&end=2030-01-31': 'Start date: Date must be a real date',
            '?start=2030-01-01': 'Give both a start date and an end date.',
            '?start=2020-01-01&end=2030-01-31': 'Choose a period of at most two years.',
        }
        for query, message in cases.items():
            html = self.html(query)
            self.assertIn(message, html, query)
            self.assertIn('Showing the closest valid choice instead.', html)
            self.assertIn('May 17 – Jun 15, 2031', html)

    def test_the_command_bar_knows_every_card_and_every_target_exists(self):
        html = self.html()
        data = json.loads(re.search(r'<script id="command-data" type="application/json">(.*?)</script>', html, re.S).group(1))
        focus = [c for c in data if c['action'] == 'focus']
        self.assertEqual(sorted(c['id'] for c in focus), sorted(CARD_KEYS))
        for command in focus:
            self.assertIn(f'id="{command["target"]}"', html, command['label'])
        self.assertEqual(sorted(c['id'] for c in data if c['action'] == 'query' and c['id'].endswith('d') and c['id'][0].isdigit()), ['30d', '7d', '90d'])
        self.assertEqual(sorted(c['value'] for c in data if c['action'] == 'theme'), ['dark', 'light'])
        self.assertEqual(len({c['label'] for c in data}), len(data))               # no two commands share a name


class OverviewAccessibilityTests(OverviewTestCase):
    def test_ids_are_unique_and_every_reference_points_at_something(self):
        html = self.html()
        ids = re.findall(r'\sid="([^"]+)"', html)
        self.assertEqual([i for i in set(ids) if ids.count(i) > 1], [])
        for target in re.findall(r'aria-labelledby="([^"]+)"', html) + re.findall(r'aria-controls="([^"]+)"', html):
            self.assertIn(target, ids, target)

    def test_one_main_heading_and_every_card_is_labelled_by_its_own_heading(self):
        html = self.html()
        self.assertEqual(len(re.findall(r'<h1[ >]', html)), 1)
        sections = re.findall(r'<section class="card widget[^>]*>', html)
        self.assertEqual(len(sections), 9)
        for section in sections:
            self.assertIn('aria-labelledby="', section)

    def test_every_chart_has_a_text_equivalent(self):
        html = self.html()
        for svg in re.findall(r'<svg[^>]*role="img"[^>]*>', html):
            self.assertIn('aria-label="', svg)
        # funnel, returning patients, the two weekday cards, and the activity chart's two panels (visits and money)
        self.assertEqual(len(re.findall(r'<div class="sr-only">\s*<table>', html)), 6)
        self.assertEqual(len(re.findall(r'<caption>', html)), 6)

    def test_the_returning_patients_chart_is_described_too_once_it_has_data(self):
        from datetime import date

        from .fixtures import make_appointment
        make_appointment(self.data['p1'], self.data['d1'], date(2031, 5, 10), '09:00', 'Completed')
        make_appointment(self.data['p1'], self.data['d1'], date(2031, 6, 2), '09:00', 'Completed')
        html = self.html('')
        chart = re.search(r'<svg class="step-chart"[^>]*>', html).group(0)
        self.assertIn('role="img"', chart)
        self.assertIn('aria-label="Step chart of the returning-patient rate for the last 30 days.', chart)
        self.assertIn('<caption>Returning-patient rate by day</caption>', html)
        self.assertEqual(len(re.findall(r'<caption>', html)), len(re.findall(r'<div class="sr-only">\s*<table>', html)))

    def test_buttons_have_names(self):
        html = self.html()
        for attributes, inner in re.findall(r'<button([^>]*)>(.*?)</button>', html, re.S):
            text = re.sub(r'<[^>]+>', '', inner).strip()
            self.assertTrue('aria-label="' in attributes or text, attributes)

    def test_colour_is_never_the_only_message(self):
        html = self.html()
        # trends are written ("+36%", an arrow), billing bars have their amounts, the ring its percentage
        self.assertIn('class="meter-amount">Rs 1,000', html)
        self.assertIn('class="ring-text">50%', html)

    def test_nothing_is_loaded_from_another_website(self):
        self.assertEqual(re.findall(r'(?:src|href)="https?://[^"]*"', self.html()), [])


class EndpointTests(OverviewTestCase):
    def test_every_card_has_an_html_partial_and_a_json_endpoint(self):
        for key in CARD_KEYS:
            partial = self.client.get(f'/widgets/{key}/{JANUARY}')
            self.assertEqual(partial.status_code, 200, key)
            self.assertContains(partial, f'id="card-{key}"')
            self.assertNotContains(partial, '<html')                   # just the card, ready to be swapped into a page
            body = self.client.get(f'/api/widgets/{key}/{JANUARY}')
            self.assertEqual(body.status_code, 200, key)
            payload = body.json()
            self.assertEqual((payload['key'], payload['range']['start'], payload['range']['end']), (key, '2030-01-01', '2030-01-31'))
            self.assertIn('data', payload)

    def test_the_json_range_says_which_period_it_is_compared_with(self):
        payload = self.client.get(f'/api/widgets/billing/{JANUARY}').json()
        self.assertEqual(payload['range'], {'start': '2030-01-01', 'end': '2030-01-31', 'days': 31, 'compare_mode': 'previous',
                                           'compare_start': '2029-12-01', 'compare_end': '2029-12-31', 'granularity': 'daily',
                                           'previous_start': '2029-12-01', 'previous_end': '2029-12-31'})

    def test_the_json_is_the_data_the_page_draws(self):
        context = registry.WidgetContext(registry.DateRange.month('2030-01'), TODAY)   # defaults: previous period, daily
        for key in CARD_KEYS:
            expected = json.loads(json.dumps(registry.WIDGET_BY_KEY[key].build(context), cls=DjangoJSONEncoder))
            self.assertEqual(self.client.get(f'/api/widgets/{key}/{JANUARY}').json()['data'], expected, key)

    def test_the_json_carries_real_numbers(self):
        funnel = self.client.get(f'/api/widgets/funnel/{JANUARY}').json()['data']
        self.assertEqual([c['count'] for c in funnel['columns']], [6, 3, 0, 0, 0])
        beds = self.client.get('/api/widgets/beds/').json()['data']
        self.assertEqual((beds['occupied'], beds['available'], beds['rate']), (2, 2, 50.0))

    def test_an_unknown_card_is_a_404(self):
        self.assertEqual(self.client.get('/widgets/nothing/').status_code, 404)
        self.assertEqual(self.client.get('/api/widgets/nothing/').status_code, 404)

    def test_a_mistaken_period_is_a_400_with_the_reason(self):
        bad = '?start=2030-02-01&end=2030-01-01'
        response = self.client.get(f'/api/widgets/funnel/{bad}')
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json(), {'error': 'The start date cannot be after the end date.'})
        partial = self.client.get(f'/widgets/funnel/{bad}')
        self.assertEqual(partial.status_code, 400)
        self.assertContains(partial, 'The start date cannot be after the end date.', status_code=400)


class EndpointAccessTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.data = build_notebook_dataset()

    URLS = ['/', '/widgets/funnel/', '/api/widgets/funnel/', '/api/widgets/billing/']

    def test_a_visitor_is_sent_to_sign_in_for_every_page_and_endpoint(self):
        for url in self.URLS:
            response = self.client.get(url)
            self.assertEqual(response.status_code, 302, url)
            self.assertTrue(response['Location'].startswith('/login/?next='), url)

    def test_no_other_role_may_read_any_of_them(self):
        for username in ('drsmith', 'reception1', 'pharma1', 'patient1'):
            client = self.client_class()
            client.force_login(User.objects.get(username=username))
            for url in self.URLS:
                self.assertEqual(client.get(url).status_code, 403, f'{username} {url}')

    def test_other_roles_do_not_see_the_alerts_bell(self):
        self.client.force_login(User.objects.get(username='drsmith'))
        self.assertNotContains(self.client.get('/welcome/'), 'class="bell')


class EmptyHospitalOverviewTests(TestCase):
    """With no hospital data at all, every card says so instead of failing."""

    def test_the_page_renders_with_a_friendly_message_in_each_card(self):
        admin = User.objects.create_user('boss', password='x', role='Admin')
        self.client.force_login(admin)
        html = self.client.get('/').content.decode()
        for message in ('No appointments in this period.', 'No invoices or payments in this period.',
                        'No completed visits in the last 30 days.', 'None in this period.', 'No beds are set up yet.',
                        'Nothing needs your attention right now.', 'No low stock, expiring medicines or open emergency cases.'):
            self.assertIn(message, html)
        self.assertIn('No alerts', html)                                        # the bell


class QueryCountTests(OverviewTestCase):
    def test_the_whole_page_stays_within_a_small_number_of_queries(self):
        with CaptureQueriesContext(connection) as context:
            self.html()
        self.assertLessEqual(len(context), 70, len(context))

    def test_more_records_do_not_mean_more_queries(self):
        from datetime import date, timedelta

        from .fixtures import make_appointment, make_invoice, make_payment
        with CaptureQueriesContext(connection) as before:
            self.html()
        for index in range(25):
            appointment = make_appointment(self.data['p1'], self.data['d1'], date(2030, 1, 14) + timedelta(days=index % 10), f'{9 + index // 10:02d}:00', 'Completed')
            invoice = make_invoice(self.data['p1'], date(2030, 1, 14), 'Consultation', 100, source=f'appointment:{appointment.appointment_id}')
            make_payment(invoice, 100, date(2030, 1, 15))
        with CaptureQueriesContext(connection) as after:
            self.html()
        self.assertEqual(len(before), len(after))


class StaticAssetTests(TestCase):
    JS = ['js/theme.js', 'js/dashboard.js', 'js/command-bar.js']

    def test_the_dashboard_files_exist(self):
        from django.contrib.staticfiles import finders
        for path in ['css/dashboard.css'] + self.JS:
            self.assertIsNotNone(finders.find(path), path)

    @staticmethod
    def js_path(name):
        return Path(settings.BASE_DIR) / 'static' / name

    def test_the_javascript_has_no_syntax_errors(self):
        node = shutil.which('node')
        if node is None:
            self.skipTest('Node is not installed')
        for name in self.JS:
            result = subprocess.run([node, '--check', str(self.js_path(name))], capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, f'{name}: {result.stderr}')

    def test_the_script_only_changes_the_page_through_documented_hooks(self):
        # Everything the scripts look for must exist in the templates, so a renamed class cannot silently break them.
        templates = ''.join(p.read_text(encoding='utf-8') for p in (Path(settings.BASE_DIR) / 'dashboard' / 'templates').rglob('*.html'))
        templates += (Path(settings.BASE_DIR) / 'templates' / 'components' / 'command_bar.html').read_text(encoding='utf-8')
        for hook in ('funnel-col', 'funnel-tooltip', 'insight-slide', 'insight-step', 'widget-insights', 'data-widget="funnel"',
                     'data-focus', 'command-input', 'command-list', 'command-status', 'command-data'):
            self.assertIn(hook, templates, hook)
        theme_hook = (Path(settings.BASE_DIR) / 'templates' / 'components' / 'theme_toggle.html').read_text(encoding='utf-8')
        self.assertIn('data-theme-toggle', theme_hook)
