"""The drawing data for each card, tested without a database or a browser: text, heights, SVG paths, dot counts."""
import math
from datetime import date
from decimal import Decimal

from django.test import SimpleTestCase

from dashboard import viewmodels as vm
from dashboard.formatting import compact, money, percent, signed, trend

KEYS = ['booked', 'showed_up', 'visit_recorded', 'billed', 'paid']
LABELS = ['Booked', 'Showed up', 'Visit recorded', 'Billed', 'Paid in full']


def funnel_data(counts, outcomes=(0, 0, 0)):
    """The shape appointment_funnel() returns, worked out the same way."""
    stages, previous = [], None
    for key, label, count in zip(KEYS, LABELS, counts):
        conversion = None if previous in (None, 0) else round(count / previous * 100, 1)
        stages.append({'key': key, 'label': label, 'count': count, 'conversion': conversion,
                       'drop_off': None if conversion is None else round(conversion - 100, 1)})
        previous = count
    cancelled, no_show, booked = outcomes
    return {'stages': stages, 'outcomes': {'cancelled': cancelled, 'no_show': no_show, 'still_booked': booked}, 'by_status': {}}


def change(current, previous):
    difference = Decimal(current) - Decimal(previous)
    return {'current': Decimal(current), 'previous': Decimal(previous), 'difference': difference,
            'pct': None if previous == 0 else round(float(difference / Decimal(previous) * 100), 1)}


class FormattingTests(SimpleTestCase):
    def test_compact_numbers(self):
        for value, text in ((0, '0'), (211, '211'), (999, '999'), (1000, '1k'), (65200, '65.2k'),
                            (1_000_000, '1M'), (2_400_000, '2.4M'), (-1500, '-1.5k')):
            self.assertEqual(compact(value), text, value)

    def test_money(self):
        self.assertEqual(money(Decimal('483950.00')), 'Rs 483,950')
        self.assertEqual(money(Decimal('0')), 'Rs 0')
        self.assertEqual(money(Decimal('484000'), short=True), 'Rs 484k')
        self.assertEqual(money(Decimal('483950'), short=True), 'Rs 483.9k')     # one decimal, like 65.2k

    def test_percent_rounds_and_shows_a_dash_when_there_is_nothing(self):
        self.assertEqual((percent(71.6), percent(0.0), percent(None)), ('72%', '0%', '—'))

    def test_signed_numbers_always_show_their_direction(self):
        self.assertEqual((signed(34), signed(-12), signed(0), signed(1234)), ('+34', '-12', '0', '+1,234'))
        self.assertEqual((signed(33.3, '%'), signed(-0.2)), ('+33%', '0'))

    def test_trend_needs_something_to_compare_with(self):
        self.assertEqual(trend(change(5, 0)), 'none')
        self.assertEqual((trend(change(6, 5)), trend(change(4, 5)), trend(change(5, 5))), ('up', 'down', 'flat'))


class FunnelViewModelTests(SimpleTestCase):
    def test_bar_heights_are_relative_to_the_biggest_step(self):
        model = vm.funnel_vm(funnel_data([100, 80, 40, 20, 10]))
        self.assertEqual([c['height'] for c in model['columns']], ['100.0', '80.0', '40.0', '20.0', '10.0'])

    def test_a_tiny_but_real_step_is_still_visible(self):
        model = vm.funnel_vm(funnel_data([1000, 1, 0, 0, 0]))
        self.assertEqual([c['height'] for c in model['columns']], ['100.0', '3.0', '0.0', '0.0', '0.0'])

    def test_each_bar_is_joined_to_the_next_and_the_last_has_no_join(self):
        columns = vm.funnel_vm(funnel_data([100, 80, 40, 20, 10]))['columns']
        self.assertEqual(columns[0]['connector'], '0,0.0 100,20.0 100,100 0,100')
        self.assertEqual(columns[2]['connector'], '0,60.0 100,80.0 100,100 0,100')
        self.assertIsNone(columns[4]['connector'])

    def test_tooltips_say_the_count_the_conversion_and_the_drop_off(self):
        columns = vm.funnel_vm(funnel_data([100, 80, 40, 20, 10]))['columns']
        self.assertEqual(columns[0]['tooltip'], '100 appointments')
        self.assertEqual(columns[1]['tooltip'], '80 appointments | Conversion: 80% | Drop-off: -20%')

    def test_a_single_appointment_is_singular(self):
        self.assertEqual(vm.funnel_vm(funnel_data([1, 1, 1, 1, 1]))['columns'][0]['tooltip'], '1 appointment')

    def test_the_biggest_loss_is_highlighted_and_named_first_one_wins_a_tie(self):
        model = vm.funnel_vm(funnel_data([100, 80, 40, 20, 10]))          # three steps lose 50%
        self.assertEqual(model['focus_key'], 'visit_recorded')
        self.assertEqual(model['biggest_drop_text'], 'Biggest drop: Showed up to Visit recorded (-50%)')

    def test_with_no_loss_the_first_step_is_highlighted_and_nothing_is_blamed(self):
        model = vm.funnel_vm(funnel_data([10, 10, 10, 10, 10]))
        self.assertEqual((model['focus_key'], model['biggest_drop_text']), ('booked', ''))

    def test_no_appointments_gives_an_empty_card(self):
        model = vm.funnel_vm(funnel_data([0, 0, 0, 0, 0]))
        self.assertTrue(model['empty'])
        self.assertEqual(model['focus_key'], 'booked')
        self.assertTrue(all(c['height'] == '0.0' for c in model['columns']))

    def test_the_people_who_did_not_complete_are_listed(self):
        model = vm.funnel_vm(funnel_data([100, 80, 40, 20, 10], outcomes=(21, 39, 1)))
        self.assertEqual(model['outcomes_text'], '21 cancelled, 39 no-show, 1 still booked')
        self.assertEqual([o['count'] for o in model['outcomes']], [21, 39, 1])


class BillingViewModelTests(SimpleTestCase):
    def summary(self, invoiced='1500.00', received='600.00', previous=300):
        rows = [('Consultation', '1000.00', 66.7), ('Room', '300.00', 20.0), ('Medicine', '100.00', 6.7),
                ('Laboratory', '70.00', 4.7), ('Other', '30.00', 2.0)]
        return {
            'invoiced': Decimal(invoiced), 'invoiced_change': change(invoiced, previous),
            'received': Decimal(received), 'received_change': change(received, 600),
            'by_type': [{'type': t, 'amount': Decimal(a), 'share_pct': s} for t, a, s in rows],
            'outstanding': Decimal('900.00'), 'open_invoices': 2,
        }

    def test_laboratory_and_other_are_shown_as_one_line(self):
        model = vm.billing_vm(self.summary())
        self.assertEqual([r['label'] for r in model['rows']], ['Consultation', 'Room', 'Medicine', 'Lab & other'])
        lab = model['rows'][3]
        self.assertEqual((lab['amount_text'], lab['share'], lab['colour']), ('Rs 100', 6.7, 'amber'))
        self.assertEqual([r['colour'] for r in model['rows']], ['green', 'blue', 'pink', 'amber'])

    def test_text_and_trend(self):
        model = vm.billing_vm(self.summary())
        self.assertEqual((model['invoiced_text'], model['received_text'], model['outstanding_text']), ('Rs 1,500', 'Rs 600', 'Rs 900'))
        self.assertEqual((model['change_text'], model['trend']), ('+400%', 'up'))
        self.assertEqual(model['open_invoices_text'], '2 invoices not fully paid')

    def test_no_earlier_period_means_no_percentage(self):
        model = vm.billing_vm(self.summary(previous=0))
        self.assertIsNone(model['change_text'])
        self.assertEqual(model['trend'], 'none')

    def test_nothing_to_show_when_nothing_was_invoiced_or_received(self):
        self.assertFalse(vm.billing_vm(self.summary(invoiced='0', received='0', previous=0))['has_data'])
        self.assertTrue(vm.billing_vm(self.summary())['has_data'])


class ReturnRateViewModelTests(SimpleTestCase):
    ROWS = [(0, 0, 0.0), (0, 0, 0.0), (31, 0, 0.0), (36, 31, 86.1), (38, 36, 94.7), (38, 36, 94.7)]
    LABELS = ['Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov']

    def rows(self, data=None):
        return [{'period': f'2026-{6 + i:02d}-01', 'title': f'{label} 2026', 'label': label, 'patients_seen': seen, 'returning': returning, 'rate_pct': rate}
                for i, (label, (seen, returning, rate)) in enumerate(zip(self.LABELS, data or self.ROWS))]

    @staticmethod
    def x(index):
        return f'{34 + 262 * index / 5:.1f}'

    @staticmethod
    def y(rate):
        return f'{26 + 104 * (1 - rate / 100):.1f}'

    def test_months_without_visits_are_left_out_of_the_line(self):
        model = vm.return_rate_vm(self.rows())
        self.assertEqual([p['has_data'] for p in model['points']], [False, False, True, True, True, True])
        self.assertEqual(model['points'][1]['rate_text'], 'no visits')

    def test_the_line_steps_along_then_up_or_down(self):
        model = vm.return_rate_vm(self.rows())
        expected = (f'M{self.x(2)} {self.y(0)} H{self.x(3)} V{self.y(86.1)} H{self.x(4)} V{self.y(94.7)} H{self.x(5)} V{self.y(94.7)}')
        self.assertEqual(model['path'], expected)

    def test_the_filled_area_closes_down_to_the_baseline(self):
        model = vm.return_rate_vm(self.rows())
        self.assertTrue(model['area'].startswith(model['path']))
        self.assertTrue(model['area'].endswith(f'V130.0 H{self.x(2)} Z'))

    def test_the_peak_is_the_first_month_with_the_highest_rate(self):
        peak = vm.return_rate_vm(self.rows())['peak']
        self.assertEqual((peak['label'], peak['rate_text']), ('Oct', '95%'))

    def test_one_month_of_data_is_drawn_as_a_short_bar_not_a_line(self):
        model = vm.return_rate_vm(self.rows([(0, 0, 0.0)] * 5 + [(10, 4, 40.0)]))
        x = float(self.x(5))
        self.assertEqual(model['path'], f'M{x - 14:.1f} {self.y(40)} H{x + 14:.1f}')
        self.assertEqual(model['area'], '')

    def test_no_data_at_all(self):
        model = vm.return_rate_vm(self.rows([(0, 0, 0.0)] * 6))
        self.assertTrue(model['empty'])
        self.assertEqual((model['path'], model['peak'], model['summary']), ('', None, ''))

    def test_axis_labels_and_the_plain_text_summary(self):
        model = vm.return_rate_vm(self.rows())
        self.assertEqual([label['text'] for label in model['x_labels']], self.LABELS)
        self.assertEqual([(t['text'], t['y']) for t in model['y_ticks']], [('0%', '130.0'), ('50%', '78.0'), ('100%', '26.0')])
        self.assertEqual(model['summary'], 'For Nov 2026, 95% of the 38 patients seen had visited before.')


class DotsViewModelTests(SimpleTestCase):
    def block(self, counts, peak, current=190, previous=223):
        days = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun']
        return {'counts': dict(zip(days, counts)), 'total': sum(counts), 'peak': peak,
                'previous_total': previous, 'change': change(sum(counts), previous)}

    def test_dots_scale_to_the_busiest_day(self):
        model = vm.dots_vm(self.block([54, 21, 33, 33, 35, 14, 0], 'Mon'), 'Appointments', 'green')
        self.assertEqual([len(c['dots']) for c in model['columns']], [8, 4, 5, 5, 6, 3, 0])

    def test_a_day_with_something_always_shows_at_least_one_dot(self):
        model = vm.dots_vm(self.block([1, 100, 0, 0, 0, 0, 0], 'Tue'), 'Appointments', 'green')
        self.assertEqual([len(c['dots']) for c in model['columns']][:3], [1, 8, 0])

    def test_the_peak_day_is_marked_and_named(self):
        model = vm.dots_vm(self.block([54, 21, 33, 33, 35, 14, 0], 'Mon'), 'Appointments', 'green')
        self.assertEqual((model['peak_text'], model['peak_index']), ('Peak: Mon', 0))
        self.assertEqual([c['peak'] for c in model['columns']], [True] + [False] * 6)

    def test_change_against_the_previous_period(self):
        model = vm.dots_vm(self.block([54, 21, 33, 33, 35, 14, 0], 'Mon'), 'Appointments', 'green')
        self.assertEqual((model['total_text'], model['delta_text'], model['delta_pct_text'], model['trend']), ('190', '-33', '-15%', 'down'))

    def test_a_card_with_nothing_in_it(self):
        model = vm.dots_vm(self.block([0] * 7, None, previous=0), 'New patients', 'blue')
        self.assertTrue(model['empty'])
        self.assertEqual((model['peak_text'], model['peak_index']), ('No data', None))
        self.assertEqual(sum(len(c['dots']) for c in model['columns']), 0)


class OccupancyViewModelTests(SimpleTestCase):
    def beds(self, occupied, available, maintenance, rate):
        usable = occupied + available
        return {'occupied': occupied, 'available': available, 'maintenance': maintenance,
                'total': usable + maintenance, 'usable': usable, 'rate_pct': rate}

    def test_the_ring_is_filled_in_proportion(self):
        model = vm.occupancy_vm(self.beds(7, 16, 1, 30.4))
        circumference = 2 * math.pi * 42
        self.assertAlmostEqual(float(model['dash']) + float(model['gap']), circumference, delta=0.15)
        self.assertAlmostEqual(float(model['dash']), circumference * 0.304, delta=0.1)
        self.assertEqual((model['rate_text'], model['summary']), ('30%', '7 of 23 usable beds are occupied'))

    def test_a_full_hospital_and_an_empty_one(self):
        full = vm.occupancy_vm(self.beds(10, 0, 0, 100.0))
        self.assertEqual(float(full['gap']), 0.0)
        none = vm.occupancy_vm(self.beds(0, 10, 0, 0.0))
        self.assertEqual((none['dash'], none['rate_text']), ('0.0', '0%'))

    def test_no_beds_at_all(self):
        model = vm.occupancy_vm(self.beds(0, 0, 0, None))
        self.assertTrue(model['empty'])
        self.assertEqual((model['rate_text'], model['summary']), ('—', 'No usable beds'))


class AttentionViewModelTests(SimpleTestCase):
    TODAY = date(2030, 6, 15)

    def alerts(self, **overrides):
        data = {
            'low_stock': [{'name': 'Saline', 'quantity': 0}, {'name': 'Domperidone', 'quantity': 4}],
            'expired': [{'name': 'Aspirin', 'expiry_date': date(2030, 6, 12)}, {'name': 'Loratadine', 'expiry_date': date(2030, 6, 14)},
                        {'name': 'Gauze', 'expiry_date': date(2030, 6, 15)}],
            'expiring_soon': [{'name': 'ORS', 'expiry_date': date(2030, 6, 15)}, {'name': 'Losartan', 'expiry_date': date(2030, 6, 16)},
                              {'name': 'Folic acid', 'expiry_date': date(2030, 6, 25)}],
            'open_emergency': 6, 'critical_emergency': 2,
        }
        data.update(overrides)
        return data

    def test_stock_and_expiry_are_worded_in_days(self):
        model = vm.attention_vm(self.alerts(), self.TODAY)
        self.assertEqual([r['text'] for r in model['low_stock']], ['Out of stock', '4 left'])
        self.assertEqual([r['text'] for r in model['expiry']],
                         ['Expired 3 days ago', 'Expired 1 day ago', 'Expired today', 'Expires today', 'Expires in 1 day'])

    def test_long_lists_are_cut_and_say_how_many_more(self):
        model = vm.attention_vm(self.alerts(), self.TODAY)
        self.assertEqual((model['expiry_count'], len(model['expiry']), model['expiry_more']), (6, 5, 1))
        self.assertEqual(vm.attention_vm(self.alerts(), self.TODAY, limit=1)['low_stock_more'], 1)

    def test_the_emergency_line_and_the_total(self):
        model = vm.attention_vm(self.alerts(), self.TODAY)
        self.assertEqual(model['emergency']['text'], '6 open, 2 critical')
        self.assertEqual(model['total'], 2 + 6 + 6)                   # low stock + expiry + open cases

    def test_all_clear(self):
        model = vm.attention_vm(self.alerts(low_stock=[], expired=[], expiring_soon=[], open_emergency=0, critical_emergency=0), self.TODAY)
        self.assertTrue(model['empty'])
        self.assertEqual((model['total'], model['emergency']['text']), (0, 'No open cases'))


class InsightsViewModelTests(SimpleTestCase):
    def item(self, key):
        return {'key': key, 'tone': 'neutral', 'value': 1, 'headline': key.upper(), 'text': f'{key} text'}

    def test_only_the_first_three_are_shown_and_the_rest_counted(self):
        model = vm.insights_vm([self.item(k) for k in 'abcde'])
        self.assertEqual([s['key'] for s in model['slides']], ['a', 'b', 'c'])
        self.assertEqual((model['count'], model['more'], model['empty']), (3, 2, False))

    def test_none_at_all(self):
        model = vm.insights_vm([])
        self.assertEqual((model['slides'], model['empty'], model['more']), ([], True, 0))
