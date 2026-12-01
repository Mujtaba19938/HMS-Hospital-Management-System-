"""Phase 8: colour contrast of the design tokens (WCAG AA) and query counts of the Reports page.

Text needs 4.5:1 against the surface it sits on; non-text parts that carry meaning (focus ring, chart marks
the page relies on) need 3:1. The values are read from tokens.css, so changing a colour re-runs the check.
"""
import re
from pathlib import Path

from django.db import connection
from django.test import SimpleTestCase
from django.test.utils import CaptureQueriesContext

from .test_overview import OverviewTestCase

TOKENS = (Path(__file__).resolve().parents[2] / 'static' / 'css' / 'tokens.css').read_text(encoding='utf-8')


def block(selector):
    body = re.search(re.escape(selector) + r' \{(.*?)\n\}', TOKENS, re.S).group(1)
    return dict(re.findall(r'--([\w-]+):\s*(#[0-9a-fA-F]{6})', body))


def luminance(hex_colour):
    channels = [int(hex_colour[i:i + 2], 16) / 255 for i in (1, 3, 5)]
    linear = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in channels]
    return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]


def ratio(a, b):
    high, low = sorted((luminance(a), luminance(b)), reverse=True)
    return (high + 0.05) / (low + 0.05)


THEMES = {'light': {**block(':root'), }, 'dark': block(':root[data-theme="dark"]')}
SURFACES = ('bg', 'surface', 'surface-soft', 'surface-hover')


class ContrastTests(SimpleTestCase):
    def check(self, theme, foreground, background, minimum=4.5):
        colours = THEMES[theme]
        value = ratio(colours[foreground], colours[background])
        self.assertGreaterEqual(value, minimum, f'{theme}: {foreground} on {background} is {value:.2f}:1')

    def test_body_and_muted_text_on_every_surface(self):
        for theme in THEMES:
            for surface in SURFACES:
                self.check(theme, 'text', surface)
                self.check(theme, 'text-muted', surface)

    def test_trend_and_status_colours_on_cards(self):
        for theme in THEMES:
            for name in ('positive', 'negative', 'warning'):
                self.check(theme, name, 'surface')

    def test_button_and_navigation_text(self):
        for theme in THEMES:
            self.check(theme, 'accent-text', 'accent')
            self.check(theme, 'nav-active-text', 'nav-active-bg')

    def test_focus_ring_is_visible_against_the_page_and_cards(self):
        for theme in THEMES:
            self.check(theme, 'focus', 'bg', 3)
            self.check(theme, 'focus', 'surface', 3)

    def test_error_text_on_the_error_banner(self):
        for theme in THEMES:
            self.check(theme, 'text', 'error-bg')

    def test_the_dark_theme_block_in_the_media_query_matches_the_explicit_one(self):
        media = re.search(r'@media \(prefers-color-scheme: dark\) \{\s*:root:not\(\[data-theme="light"\]\) \{(.*?)\n  \}', TOKENS, re.S).group(1)
        automatic = dict(re.findall(r'--([\w-]+):\s*(#[0-9a-fA-F]{6})', media))
        self.assertEqual(automatic, THEMES['dark'])


class ReportQueryCountTests(OverviewTestCase):
    QUERY = 'start=2030-01-01&end=2030-01-31'

    def count(self, tab):
        with CaptureQueriesContext(connection) as context:
            self.assertEqual(self.client.get(f'/reports/?tab={tab}&{self.QUERY}').status_code, 200)
        return len(context)

    def test_every_tab_stays_within_a_small_number_of_queries(self):
        for tab in ('summary', 'appointments', 'admissions', 'pharmacy', 'billing', 'emergency'):
            self.assertLessEqual(self.count(tab), 40, tab)

    def test_more_rows_do_not_mean_more_queries(self):
        from datetime import date, timedelta

        from .fixtures import make_appointment, make_invoice, make_payment
        before = {tab: self.count(tab) for tab in ('appointments', 'billing', 'admissions')}
        for index in range(25):
            make_appointment(self.data['p1'], self.data['d1'], date(2030, 1, 14) + timedelta(days=index % 10), f'{9 + index // 10:02d}:00', 'Completed')
            invoice = make_invoice(self.data['p1'], date(2030, 1, 14), 'Consultation', 100)
            make_payment(invoice, 100, date(2030, 1, 15))
        after = {tab: self.count(tab) for tab in before}
        self.assertEqual(before, after)

    def test_the_csv_export_also_has_a_fixed_query_count(self):
        with CaptureQueriesContext(connection) as context:
            self.client.get(f'/reports/export/?tab=billing&{self.QUERY}')
        self.assertLessEqual(len(context), 20)
