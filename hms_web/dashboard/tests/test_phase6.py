"""Phase 6: choosing the period and what to compare it with, daily/weekly/monthly detail, the activity chart
and each Admin's own card layout. Figures are counted by hand from the notebook's dataset:

January 2030 has 2 completed visits (10th and 11th) and 600 received (400 on the 10th, 200 on the 31st).
December 2029 (the previous period) and January 2029 (a year earlier) have none.
February 2030 has 300 received and no completed visits.
"""
import json
import re
from datetime import date
from decimal import Decimal

from django.test import Client, SimpleTestCase, TestCase

from accounts.models import User
from dashboard import layout, registry, services as svc
from dashboard import viewmodels as vm
from dashboard.models import DashboardLayout
from dashboard.services import DateRange

from .fixtures import TODAY, build_notebook_dataset
from .test_overview import JANUARY, OverviewTestCase, freeze_today

JAN = DateRange(date(2030, 1, 1), date(2030, 1, 31))


class BucketTests(SimpleTestCase):
    def test_daily_buckets_are_one_per_day(self):
        buckets = svc.make_buckets(JAN, 'daily')
        self.assertEqual((len(buckets), buckets[0].start, buckets[-1].end), (31, date(2030, 1, 1), date(2030, 1, 31)))

    def test_weekly_buckets_are_blocks_of_seven_days_from_the_start_and_the_last_one_is_short(self):
        buckets = svc.make_buckets(JAN, 'weekly')
        self.assertEqual([(b.start.day, b.end.day) for b in buckets], [(1, 7), (8, 14), (15, 21), (22, 28), (29, 31)])

    def test_monthly_buckets_are_calendar_months_cut_to_the_period(self):
        buckets = svc.make_buckets(DateRange(date(2030, 1, 20), date(2030, 3, 10)), 'monthly')
        self.assertEqual([(b.start, b.end) for b in buckets],
                         [(date(2030, 1, 20), date(2030, 1, 31)), (date(2030, 2, 1), date(2030, 2, 28)), (date(2030, 3, 1), date(2030, 3, 10))])

    def test_every_day_belongs_to_exactly_one_bucket(self):
        for granularity in svc.GRANULARITIES:
            buckets = svc.make_buckets(JAN, granularity)
            self.assertEqual(sum(b.days for b in buckets), 31, granularity)

    def test_a_long_period_is_drawn_with_coarser_pieces(self):
        two_years = DateRange(date(2028, 1, 1), date(2029, 12, 31))
        self.assertEqual(svc.effective_granularity(two_years, 'daily'), 'weekly')
        self.assertEqual(svc.effective_granularity(DateRange(date(2024, 1, 1), date(2029, 12, 31)), 'daily'), 'monthly')
        self.assertEqual(svc.effective_granularity(JAN, 'daily'), 'daily')
        self.assertLessEqual(len(svc.make_buckets(two_years, svc.effective_granularity(two_years, 'daily'))), svc.MAX_BUCKETS)

    def test_year_earlier_keeps_the_dates_and_handles_29_february(self):
        self.assertEqual(JAN.year_earlier(), DateRange(date(2029, 1, 1), date(2029, 1, 31)))
        leap = DateRange(date(2032, 2, 29), date(2032, 3, 1))
        self.assertEqual(leap.year_earlier(), DateRange(date(2031, 2, 28), date(2031, 3, 1)))

    def test_labels_are_short(self):
        daily, weekly, monthly = (svc.make_buckets(JAN, g)[0] for g in svc.GRANULARITIES)
        self.assertEqual(svc.bucket_label(daily, 'daily'), 'Jan 1')
        self.assertEqual(svc.bucket_label(weekly, 'weekly'), 'Jan 1–7')
        self.assertEqual(svc.bucket_label(monthly, 'monthly'), 'Jan')


class ActivitySeriesTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.data = build_notebook_dataset()

    def test_daily_series_counts_completed_visits_and_money_received_each_day(self):
        series = svc.activity_series(JAN, 'daily')
        days = {row['start']: row for row in series['buckets']}
        self.assertEqual((days['2030-01-10']['visits'], days['2030-01-10']['revenue']), (1, Decimal('400.00')))
        self.assertEqual((days['2030-01-11']['visits'], days['2030-01-11']['revenue']), (1, Decimal('0.00')))
        self.assertEqual((days['2030-01-31']['visits'], days['2030-01-31']['revenue']), (0, Decimal('200.00')))
        self.assertEqual((series['totals']['visits'], series['totals']['revenue']), (2, Decimal('600.00')))

    def test_a_cancelled_or_booked_appointment_is_not_a_visit(self):
        # Jan 10 also has a Booked and a Cancelled appointment, and Jan 31 a Checked-in one
        series = svc.activity_series(JAN, 'daily')
        self.assertEqual(sum(row['visits'] for row in series['buckets']), 2)

    def test_weekly_and_monthly_series_add_up_to_the_same_totals(self):
        weekly = svc.activity_series(JAN, 'weekly')
        self.assertEqual([(r['visits'], r['revenue']) for r in weekly['buckets']],
                         [(0, 0), (2, 400), (0, 0), (0, 0), (0, 200)])
        monthly = svc.activity_series(JAN, 'monthly')
        self.assertEqual([(r['visits'], r['revenue']) for r in monthly['buckets']], [(2, 600)])
        self.assertEqual(weekly['totals'], monthly['totals'] | {})

    def test_the_default_comparison_is_the_previous_period(self):
        totals = svc.activity_series(JAN, 'monthly')['totals']
        self.assertEqual((totals['visits_compare'], totals['revenue_compare']), (0, 0))
        self.assertIsNone(totals['visits_change']['pct'])                  # nothing to compare with: no made-up percentage

    def test_a_custom_comparison_period(self):
        february = DateRange(date(2030, 2, 1), date(2030, 2, 28))
        totals = svc.activity_series(JAN, 'monthly', february)['totals']
        self.assertEqual((totals['visits_compare'], totals['revenue_compare']), (0, Decimal('300.00')))
        self.assertEqual(totals['revenue_change']['pct'], 100.0)           # 600 against 300

    def test_each_piece_is_matched_with_the_piece_in_the_same_place_of_the_compared_period(self):
        february = DateRange(date(2030, 2, 1), date(2030, 2, 28))
        first = svc.activity_series(JAN, 'daily', february)['buckets']
        self.assertEqual(first[4]['revenue_compare'], Decimal('300.00'))     # 5th day of each period: Feb 5
        self.assertEqual(first[0]['revenue_compare'], 0)
        short = svc.activity_series(JAN, 'daily', DateRange(date(2030, 2, 1), date(2030, 2, 10)))['buckets']
        self.assertIsNone(short[20]['revenue_compare'])                     # the compared period has no 21st day

    def test_a_long_period_asked_daily_is_coarsened_and_says_so(self):
        series = svc.activity_series(DateRange(date(2028, 1, 1), date(2029, 12, 31)), 'daily')
        self.assertTrue(series['coarsened'])
        self.assertEqual((series['requested'], series['granularity']), ('daily', 'weekly'))
        self.assertLessEqual(len(series['buckets']), svc.MAX_BUCKETS)


class ReturnRateSeriesTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.data = build_notebook_dataset()

    def test_each_granularity_has_its_own_window(self):
        end = date(2030, 1, 31)
        self.assertEqual([len(svc.return_rate_series(end, g)) for g in ('daily', 'weekly', 'monthly')], [30, 12, 6])

    def test_the_series_ends_where_the_period_ends(self):
        self.assertEqual(svc.return_rate_series(date(2030, 1, 31), 'daily')[-1]['period'], '2030-01-31')
        self.assertEqual(svc.return_rate_series(date(2030, 1, 31), 'monthly')[-1]['period'], '2030-01-01')

    def test_a_patient_seen_for_the_first_time_is_not_returning(self):
        # p2 first completed visit is Jan 10, p1 first is Jan 11: both are new in January
        january = svc.return_rate_series(date(2030, 1, 31), 'monthly')[-1]
        self.assertEqual((january['patients_seen'], january['returning'], january['rate_pct']), (2, 0, 0.0))


class QueryParsingTests(SimpleTestCase):
    TODAY = date(2031, 6, 15)

    def parse(self, **params):
        return registry.parse_query(params, self.TODAY)

    def test_the_defaults(self):
        q = self.parse()
        self.assertEqual(q.date_range, DateRange(date(2031, 5, 17), date(2031, 6, 15)))
        self.assertEqual((q.compare_mode, q.granularity, q.errors), ('previous', 'daily', ()))
        self.assertEqual(q.compare_range, q.date_range.previous())

    def test_same_period_last_year(self):
        q = self.parse(start='2030-01-01', end='2030-01-31', compare='year')
        self.assertEqual(q.compare_range, DateRange(date(2029, 1, 1), date(2029, 1, 31)))
        self.assertEqual(q.compare_name, 'the same period last year')

    def test_a_chosen_comparison_period(self):
        q = self.parse(start='2030-01-01', end='2030-01-31', compare='custom', cstart='2030-02-01', cend='2030-02-28')
        self.assertEqual((q.compare_mode, q.compare_range), ('custom', DateRange(date(2030, 2, 1), date(2030, 2, 28))))

    def test_detail(self):
        self.assertEqual(self.parse(gran='weekly').granularity, 'weekly')

    def test_mistakes_fall_back_to_the_default_and_are_listed(self):
        for params, field in (({'compare': 'banana'}, 'compare_mode'), ({'gran': 'hourly'}, 'granularity'),
                              ({'compare': 'custom', 'cstart': '2030-02-01'}, 'compare_mode'),
                              ({'compare': 'custom', 'cstart': '2030-03-01', 'cend': '2030-02-01'}, 'compare_mode')):
            q = self.parse(**params)
            self.assertTrue(q.errors, params)
            self.assertIn(getattr(q, field), ('previous', 'daily'), params)

    def test_the_query_string_reproduces_the_choice_and_leaves_out_the_defaults(self):
        q = self.parse(start='2030-01-01', end='2030-01-31', compare='custom', cstart='2030-02-01', cend='2030-02-28', gran='monthly')
        again = registry.parse_query({k: v[0] for k, v in __import__('urllib.parse', fromlist=['parse_qs']).parse_qs(q.query_string()[1:]).items()}, self.TODAY)
        self.assertEqual((again.date_range, again.compare_range, again.granularity), (q.date_range, q.compare_range, q.granularity))
        plain = self.parse(start='2030-01-01', end='2030-01-31').query_string()
        self.assertNotIn('compare', plain)
        self.assertNotIn('gran', plain)
        self.assertEqual(self.parse(gran='weekly').query_string(gran='daily').count('gran'), 0)


class TrendViewModelTests(SimpleTestCase):
    def data(self, visits, compare=None):
        compare = compare or [None] * len(visits)
        buckets = [{'start': f'2030-01-{i + 1:02d}', 'end': f'2030-01-{i + 1:02d}', 'label': f'Jan {i + 1}', 'title': f'Jan {i + 1}, 2030',
                    'visits': v, 'revenue': Decimal(v * 100), 'visits_compare': c, 'revenue_compare': None if c is None else Decimal(c * 100)}
                   for i, (v, c) in enumerate(zip(visits, compare))]
        total, before = sum(visits), sum(c or 0 for c in compare)
        from dashboard.services import change
        return {'granularity': 'daily', 'requested': 'daily', 'coarsened': False, 'buckets': buckets,
                'totals': {'visits': total, 'visits_compare': before, 'revenue': Decimal(total * 100), 'revenue_compare': Decimal(before * 100),
                           'visits_change': change(total, before), 'revenue_change': change(total * 100, before * 100)}}

    def test_bars_are_a_percentage_of_a_round_top_value(self):
        model = vm.trend_vm(self.data([2, 5, 10]))
        visits = model['metrics'][0]
        self.assertEqual([b['pct'] for b in visits['bars']], ['20.0', '50.0', '100.0'])
        self.assertEqual([t['text'] for t in visits['ticks']], ['0', '5', '10'])

    def test_the_top_value_is_rounded_up_so_the_axis_reads_easily(self):
        self.assertEqual([vm._nice_top(v) for v in (0, 1, 7, 11, 23, 480, 4100)], [1, 1, 10, 20, 25, 500, 5000])

    def test_the_compared_period_is_drawn_as_a_mark_at_its_own_height(self):
        model = vm.trend_vm(self.data([4, 8], [8, None]))
        bars = model['metrics'][0]['bars']
        self.assertEqual((bars[0]['cmp_pct'], bars[1]['cmp_pct']), ('80.0', None))

    def test_totals_and_change_are_written_out(self):
        model = vm.trend_vm(self.data([5, 5], [4, 4]))
        visits = model['metrics'][0]
        self.assertEqual((visits['total_text'], visits['compare_total_text'], visits['change_text'], visits['trend']), ('10', '8', '+25%', 'up'))
        self.assertIn('10 completed visits', model['summary'])

    def test_no_activity_in_either_period_is_empty(self):
        self.assertTrue(vm.trend_vm(self.data([0, 0], [0, 0]))['empty'])

    def test_labels_are_thinned_so_they_never_run_together(self):
        model = vm.trend_vm(self.data([1] * 30))
        shown = [b['label'] for b in model['metrics'][0]['bars'] if b['show_label']]
        self.assertLessEqual(len(shown), 12)
        self.assertEqual(shown[0], 'Jan 1')


class LayoutRulesTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.one = User.objects.create_user('one', password='x', role='Admin')
        cls.two = User.objects.create_user('two', password='x', role='Admin')

    def test_nothing_saved_means_the_default_layout(self):
        self.assertEqual(layout.visible_keys(self.one), layout.default_keys())
        self.assertEqual(layout.default_keys(), [w.key for w in registry.WIDGETS])

    def test_a_saved_layout_keeps_its_order_and_belongs_to_one_person(self):
        layout.save_keys(self.one, ['billing', 'funnel'])
        self.assertEqual(layout.visible_keys(self.one), ['billing', 'funnel'])
        self.assertEqual(layout.visible_keys(self.two), layout.default_keys())

    def test_removing_every_card_is_a_real_choice(self):
        layout.save_keys(self.one, [])
        self.assertEqual(layout.visible_keys(self.one), [])

    def test_unknown_or_repeated_cards_are_refused(self):
        for bad in (['nonsense'], ['funnel', 'funnel'], 'funnel', [1], None):
            with self.assertRaises(ValueError, msg=bad):
                layout.save_keys(self.one, bad)
        self.assertFalse(DashboardLayout.objects.exists())

    def test_a_card_that_no_longer_exists_is_dropped_when_reading(self):
        DashboardLayout.objects.create(user=self.one, widgets=['funnel', 'gone', 'funnel', 'beds'])
        self.assertEqual(layout.visible_keys(self.one), ['funnel', 'beds'])

    def test_reset_goes_back_to_the_default(self):
        layout.save_keys(self.one, ['funnel'])
        layout.reset(self.one)
        self.assertEqual(layout.visible_keys(self.one), layout.default_keys())

    def test_hidden_widgets_are_the_ones_not_shown(self):
        self.assertEqual([w.key for w in layout.hidden_widgets(['funnel', 'billing'])], [w.key for w in registry.WIDGETS][2:])


class LayoutEndpointTests(OverviewTestCase):
    def post(self, url, body, client=None):
        return (client or self.client).post(url, json.dumps(body), content_type='application/json')

    def test_saving_the_layout_changes_what_the_page_shows_and_in_which_order(self):
        response = self.post('/layout/', {'widgets': ['billing', 'funnel']})
        self.assertEqual((response.status_code, response.json()), (200, {'widgets': ['billing', 'funnel']}))
        html = self.html()
        self.assertEqual(re.findall(r'<section class="card widget[^>]*data-widget="([^"]+)"', html), ['billing', 'funnel'])
        self.assertNotIn('id="card-beds"', html)

    def test_the_add_menu_data_lists_every_card_and_reset_is_offered_once_changed(self):
        html = self.html()
        catalogue = json.loads(re.search(r'<script id="widget-catalogue" type="application/json">(.*?)</script>', html, re.S).group(1))
        self.assertEqual([c['key'] for c in catalogue], registry.WIDGET_BY_KEY.keys().__iter__().__class__ and [w.key for w in registry.WIDGETS])
        self.assertIn('data-reset-layout hidden', html)
        self.post('/layout/', {'widgets': ['funnel']})
        self.assertNotIn('data-reset-layout hidden', self.html())

    def test_an_empty_layout_shows_a_friendly_message(self):
        self.post('/layout/', {'widgets': []})
        html = self.html()
        self.assertNotIn('<section class="card widget', html)
        self.assertIn('No cards are shown.', html)

    def test_reset_brings_the_default_back(self):
        self.post('/layout/', {'widgets': ['funnel']})
        response = self.post('/layout/reset/', {})
        self.assertEqual(response.json()['widgets'], layout.default_keys())
        self.assertEqual(len(re.findall(r'<section class="card widget', self.html())), 9)

    def test_a_bad_layout_is_a_400_with_a_reason_and_saves_nothing(self):
        for body in ({'widgets': ['nonsense']}, {'widgets': 'funnel'}, {}, []):
            response = self.post('/layout/', body)
            self.assertEqual(response.status_code, 400, body)
            self.assertIn('error', response.json())
        bad_json = self.client.post('/layout/', 'not json', content_type='application/json')
        self.assertEqual(bad_json.status_code, 400)
        self.assertFalse(DashboardLayout.objects.exists())

    def test_only_post_is_allowed(self):
        self.assertEqual(self.client.get('/layout/').status_code, 405)
        self.assertEqual(self.client.get('/layout/reset/').status_code, 405)

    def test_a_missing_csrf_token_is_refused(self):
        strict = Client(enforce_csrf_checks=True)
        strict.force_login(self.admin)
        self.assertEqual(self.post('/layout/', {'widgets': ['funnel']}, strict).status_code, 403)
        self.assertFalse(DashboardLayout.objects.exists())

    def test_the_page_hands_its_script_a_csrf_token(self):
        self.assertRegex(self.html(), r'data-csrf="[A-Za-z0-9]{32,}"')

    def test_only_admins_can_change_a_layout(self):
        self.client.logout()
        self.assertEqual(self.post('/layout/', {'widgets': []}).status_code, 302)           # sent to the login page
        self.client.force_login(User.objects.get(username='drsmith'))
        self.assertEqual(self.post('/layout/', {'widgets': []}).status_code, 403)
        self.assertEqual(self.post('/layout/reset/', {}).status_code, 403)
        self.assertFalse(DashboardLayout.objects.exists())

    def test_another_admin_keeps_their_own_layout(self):
        other = User.objects.create_user('boss2', password='x', role='Admin')
        self.post('/layout/', {'widgets': ['funnel']})
        self.client.force_login(other)
        self.assertEqual(len(re.findall(r'<section class="card widget', self.html())), 9)


class ControlsOnThePageTests(OverviewTestCase):
    def test_the_period_panel_offers_dates_a_comparison_and_apply(self):
        html = self.html()
        self.assertIn('name="start" value="2030-01-01"', html)
        self.assertIn('name="end" value="2030-01-31"', html)
        self.assertIn('<option value="previous" selected>', html)
        self.assertIn('Compared with the previous period: Dec 1 – Dec 31, 2029.', html)
        self.assertIn('>Apply</button>', html)

    def test_a_year_on_year_comparison_names_both_periods(self):
        html = self.html(JANUARY + '&compare=year')
        self.assertIn('compared to Jan 1 – Jan 31, 2029', html)
        self.assertIn('<option value="year" selected>', html)
        self.assertIn('Nothing was invoiced in the same period last year', html)      # the billing card names the comparison

    def test_a_custom_comparison_shows_its_dates(self):
        html = self.html(JANUARY + '&compare=custom&cstart=2030-02-01&cend=2030-02-28')
        self.assertIn('compared to Feb 1 – Feb 28, 2030', html)
        self.assertIn('name="cstart" value="2030-02-01"', html)

    def test_detail_links_keep_the_chosen_period_and_mark_the_current_one(self):
        html = self.html(JANUARY + '&compare=year')
        links = re.findall(r'<a class="segment[^"]*" href="([^"]+)" data-query="[^"]+"( aria-current="true")?>(\w+)</a>', html)
        self.assertEqual([name for _, _, name in links], ['Daily', 'Weekly', 'Monthly'])
        self.assertEqual([bool(current) for _, current, _ in links], [True, False, False])
        for href, _, name in links[1:]:
            self.assertIn('start=2030-01-01', href)
            self.assertIn('compare=year', href)
            self.assertIn(f'gran={name.lower()}', href)

    def test_weekly_detail_changes_the_charts(self):
        html = self.html(JANUARY + '&gran=weekly')
        self.assertIn('Share of each week', html)
        self.assertIn('Per week, next to the previous period', html)

    def test_a_long_period_asked_daily_says_the_bars_were_widened(self):
        html = self.html('?start=2029-01-01&end=2030-06-30')
        self.assertIn('A long period is drawn with weekly or monthly bars', html)
        self.assertIn('shown by week because the period is long', html)

    def test_a_mistaken_comparison_is_explained_and_the_page_still_works(self):
        html = self.html(JANUARY + '&compare=custom&cstart=2030-03-01&cend=2030-02-01&gran=hourly')
        self.assertIn('Comparison period: The start date cannot be after the end date.', html)
        self.assertIn('Detail must be daily, weekly or monthly.', html)
        self.assertIn('id="card-trend"', html)

    def test_the_activity_card_shows_both_charts_with_text_equivalents(self):
        html = self.html()
        self.assertIn('data-panel="visits"', html)
        self.assertIn('data-panel="revenue"', html)
        self.assertIn('Rs 600', html)
        self.assertIn('2 completed visits and Rs 600 received', html)

    def test_the_card_endpoints_follow_the_comparison_and_detail(self):
        payload = self.client.get(f'/api/widgets/trend/{JANUARY}&gran=monthly&compare=year').json()
        self.assertEqual((payload['range']['compare_mode'], payload['range']['granularity']), ('year', 'monthly'))
        self.assertEqual(payload['range']['compare_start'], '2029-01-01')
        self.assertEqual(payload['data']['granularity'], 'monthly')
        partial = self.client.get(f'/widgets/trend/{JANUARY}&gran=weekly')
        self.assertContains(partial, 'Per week')
        self.assertContains(partial, 'data-span="8"')

    def test_the_card_endpoints_refuse_a_mistaken_query(self):
        self.assertEqual(self.client.get('/widgets/trend/?gran=hourly').status_code, 400)
        self.assertEqual(self.client.get('/api/widgets/trend/?compare=banana').status_code, 400)

    def test_every_card_can_be_moved_and_removed_from_the_page(self):
        html = self.html()
        self.assertEqual(html.count('data-action="earlier"'), 9)
        self.assertEqual(html.count('data-action="later"'), 9)
        self.assertEqual(html.count('data-action="remove"'), 9)
        self.assertIn('aria-label="Remove Bed occupancy"', html)

    def test_each_card_carries_its_size_for_the_grid(self):
        html = self.html()
        sizes = dict(re.findall(r'data-span="(\d+)" data-rows="(\d+)"', html) and
                     [(m[2], (m[0], m[1])) for m in re.findall(r'data-span="(\d+)" data-rows="(\d+)" [^>]*data-widget="([^"]+)"', html)])
        self.assertEqual(sizes['funnel'], ('8', '1'))
        self.assertEqual(sizes['return-rate'], ('4', '2'))
        self.assertEqual(sizes['insights'], ('4', '2'))
        self.assertEqual(sizes['attention'], ('12', '1'))

    def test_the_page_uses_the_whole_screen(self):
        html = self.html()
        self.assertIn('<body class="is-wide">', html)
        self.assertIn('<main id="main" class="page-wide">', html)
        css = (__import__('pathlib').Path(__file__).resolve().parents[2] / 'static' / 'css' / 'app.css').read_text(encoding='utf-8')
        wide = re.search(r'\.page-wide \{[^}]*\}', css).group(0)
        self.assertNotIn('max-width', wide)
        self.assertNotIn('max-width', re.search(r'body\.is-wide \.site-header \{[^}]*\}', css).group(0).replace('max-width: none', ''))


class CommandBarCommandsTests(OverviewTestCase):
    def test_new_commands_exist_and_are_all_understood_by_the_script(self):
        html = self.html()
        data = json.loads(re.search(r'<script id="command-data" type="application/json">(.*?)</script>', html, re.S).group(1))
        by_id = {c['id']: c for c in data}
        self.assertEqual(by_id['weekly']['params'], {'gran': 'weekly'})
        self.assertEqual(by_id['compare-year']['params']['compare'], 'year')
        self.assertEqual(by_id['customize']['action'], 'customize')
        script = (__import__('pathlib').Path(__file__).resolve().parents[2] / 'static' / 'js' / 'command-bar.js').read_text(encoding='utf-8')
        for action in {c['action'] for c in data}:
            self.assertIn(f"'{action}'", script, action)
