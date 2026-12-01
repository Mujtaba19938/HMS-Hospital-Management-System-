"""The Overview cards. One list says what each card is called, how big it is, which template draws it and how its
data is built, and everything uses that list: the Overview page, the card-by-card HTML endpoint, the JSON endpoint
and the saved layouts. So a card can never look different in one place than in another."""
from dataclasses import dataclass
from functools import cached_property
from typing import Callable
from urllib.parse import urlencode

from django.utils import timezone

from . import services as svc
from . import viewmodels as vm
from .services import GRANULARITIES, DateRange

DEFAULT_DAYS = 30
MAX_RANGE_DAYS = 731          # about two years: keeps one page from asking the database for everything
DEFAULT_GRANULARITY = 'daily'
COMPARE_MODES = {
    # mode: (how the text names it, short name for badges)
    'previous': ('the previous period', 'previous period'),
    'year': ('the same period last year', 'last year'),
    'custom': ('the period you chose', 'chosen period'),
}


@dataclass(frozen=True)
class Query:
    """What the person asked to see: a period, what to compare it with, and day/week/month detail."""

    date_range: DateRange
    compare_mode: str
    compare_range: DateRange
    granularity: str
    errors: tuple = ()

    @property
    def compare_name(self):
        return COMPARE_MODES[self.compare_mode][0]

    @property
    def compare_short(self):
        return COMPARE_MODES[self.compare_mode][1]

    def params(self, **overrides):
        """The query string that reproduces this query (only what differs from the defaults), with changes."""
        values = {'start': self.date_range.start.isoformat(), 'end': self.date_range.end.isoformat()}
        if self.compare_mode != 'previous':
            values['compare'] = self.compare_mode
        if self.compare_mode == 'custom':
            values.update(cstart=self.compare_range.start.isoformat(), cend=self.compare_range.end.isoformat())
        if self.granularity != DEFAULT_GRANULARITY:
            values['gran'] = self.granularity
        values.update(overrides)
        if values.get('gran') == DEFAULT_GRANULARITY:
            values.pop('gran')
        if values.get('compare') == 'previous':
            values.pop('compare')
        return {key: value for key, value in values.items() if value not in (None, '')}

    def query_string(self, **overrides):
        return '?' + urlencode(self.params(**overrides))


def parse_range(params, today=None):
    """Read ?start=YYYY-MM-DD&end=YYYY-MM-DD. Returns (range, error). With nothing given, or with a mistake,
    the range is the last 30 days; the error text (or None) says what was wrong so the page can show it."""
    today = today or timezone.localdate()
    default = DateRange.last_days(DEFAULT_DAYS, today)
    start, end = params.get('start', ''), params.get('end', '')
    if not start and not end:
        return default, None
    if not start or not end:
        return default, 'Give both a start date and an end date.'
    try:
        chosen = DateRange.parse(start, end)
    except ValueError as error:
        return default, str(error)
    if chosen.days > MAX_RANGE_DAYS:
        return default, 'Choose a period of at most two years.'
    return chosen, None


def parse_query(params, today=None):
    """Everything the Overview can be asked: ?start=&end=, ?compare=previous|year|custom (&cstart=&cend=), ?gran=daily|weekly|monthly.
    A mistake never breaks the page: that part falls back to its default and the reason is listed in `errors`."""
    today = today or timezone.localdate()
    errors = []
    date_range, error = parse_range(params, today)
    if error:
        errors.append(error)

    mode = params.get('compare', 'previous') or 'previous'
    if mode not in COMPARE_MODES:
        errors.append('Compare with the previous period, the same period last year, or a custom period.')
        mode = 'previous'
    compare_range = date_range.previous()
    if mode == 'year':
        compare_range = date_range.year_earlier()
    elif mode == 'custom':
        try:
            compare_range = DateRange.parse(params.get('cstart', ''), params.get('cend', ''))
            if compare_range.days > MAX_RANGE_DAYS:
                raise ValueError('Choose a comparison period of at most two years.')
        except ValueError as problem:
            errors.append(f'Comparison period: {problem}')
            mode, compare_range = 'previous', date_range.previous()

    granularity = params.get('gran', DEFAULT_GRANULARITY) or DEFAULT_GRANULARITY
    if granularity not in GRANULARITIES:
        errors.append('Detail must be daily, weekly or monthly.')
        granularity = DEFAULT_GRANULARITY
    return Query(date_range, mode, compare_range, granularity, tuple(errors))


class WidgetContext:
    """What every card may need, worked out at most once per page (so the insights do not recount billing)."""

    def __init__(self, date_range, today=None, compare_range=None, granularity=DEFAULT_GRANULARITY, compare_mode='previous'):
        self.date_range = date_range
        self.today = today or timezone.localdate()
        self.compare_range = compare_range or date_range.previous()
        self.granularity = granularity
        self.compare_name, self.compare_short = COMPARE_MODES[compare_mode]

    @classmethod
    def from_query(cls, query, today=None):
        return cls(query.date_range, today, query.compare_range, query.granularity, query.compare_mode)

    @cached_property
    def alerts(self):
        return svc.alerts(self.today)

    @cached_property
    def billing(self):
        return svc.billing_summary(self.date_range, self.compare_range)

    @cached_property
    def beds(self):
        return svc.bed_occupancy()


@dataclass(frozen=True)
class Widget:
    key: str                       # used in URLs and as the card's id on the page ("card-<key>")
    title: str
    description: str               # shown in the "Add widget" menu
    template: str
    build: Callable                # WidgetContext -> a dictionary that the template draws
    span: int = 4                  # how many of the 12 columns wide
    rows: int = 1                  # how many grid rows tall (a tall card sits beside two short ones)
    default: bool = True           # shown for someone who has not chosen a layout


WIDGETS = [
    Widget('funnel', 'Appointments', 'The patient journey from booking to payment, with the biggest drop highlighted.',
           'dashboard/widgets/funnel.html', lambda c: vm.funnel_vm(svc.appointment_funnel(c.date_range)), span=8),
    Widget('billing', 'Billing', 'Money invoiced and received, the mix of charges, and what is still unpaid.',
           'dashboard/widgets/billing.html', lambda c: vm.billing_vm(c.billing, c.compare_name)),
    Widget('return-rate', 'Returning patients', 'The share of patients seen who had visited before, over time.',
           'dashboard/widgets/return_rate.html',
           lambda c: vm.return_rate_vm(svc.return_rate_series(c.date_range.end, c.granularity), c.granularity), rows=2),
    Widget('appointments', 'Appointments by weekday', 'Which weekday is busiest, compared with the other period.',
           'dashboard/widgets/dots.html',
           lambda c: vm.dots_vm(svc.appointments_by_weekday(c.date_range, c.compare_range), 'Appointments', 'green', c.compare_short)),
    Widget('insights', 'Insights', 'Up to three plain observations that are true right now.',
           'dashboard/widgets/insights.html',
           lambda c: vm.insights_vm(svc.insights(c.date_range, c.today, alert_data=c.alerts, billing=c.billing, beds=c.beds,
                                                 compare=c.compare_range, compare_name=c.compare_name)), rows=2),
    Widget('new-patients', 'New patients by weekday', 'When new patients register, compared with the other period.',
           'dashboard/widgets/dots.html',
           lambda c: vm.dots_vm(svc.new_patients_by_weekday(c.date_range, c.compare_range), 'New patients', 'blue', c.compare_short)),
    Widget('trend', 'Activity over time', 'Completed visits and money received per day, week or month, next to the other period.',
           'dashboard/widgets/trend.html',
           lambda c: vm.trend_vm(svc.activity_series(c.date_range, c.granularity, c.compare_range), c.compare_short), span=8),
    Widget('beds', 'Bed occupancy', 'How many beds are occupied, available or under maintenance right now.',
           'dashboard/widgets/occupancy.html', lambda c: vm.occupancy_vm(c.beds)),
    Widget('attention', 'Needs attention', 'Open emergencies, low stock and expiring medicines.',
           'dashboard/widgets/attention.html', lambda c: vm.attention_vm(c.alerts, c.today), span=12),
]
WIDGET_BY_KEY = {widget.key: widget for widget in WIDGETS}


def build_widget(key, context):
    return WIDGET_BY_KEY[key].build(context)


def build_all(context, keys=None):
    """{key: data} for the given cards (all of them by default), in that order."""
    return {key: build_widget(key, context) for key in (keys if keys is not None else [w.key for w in WIDGETS])}


def card_context(key, data):
    """What a card's template needs besides its data: its id, size and title."""
    widget = WIDGET_BY_KEY[key]
    return {'w': data, 'key': key, 'span': widget.span, 'rows': widget.rows, 'title': widget.title}


# ------------------------------------------------------------------------------ labels

def format_range(date_range):
    start, end = date_range.start, date_range.end
    if start.year == end.year:
        return f'{start:%b} {start.day} – {end:%b} {end.day}, {end.year}'
    return f'{start:%b} {start.day}, {start.year} – {end:%b} {end.day}, {end.year}'


def range_meta(query):
    return {'start': query.date_range.start.isoformat(), 'end': query.date_range.end.isoformat(), 'days': query.date_range.days,
            'compare_mode': query.compare_mode, 'compare_start': query.compare_range.start.isoformat(),
            'compare_end': query.compare_range.end.isoformat(), 'granularity': query.granularity,
            # kept under their older names too
            'previous_start': query.compare_range.start.isoformat(), 'previous_end': query.compare_range.end.isoformat()}


def presets(query, today):
    """The quick choices in the period panel: last 7, 30 and 90 days (the comparison and detail are kept)."""
    result = []
    for days in (7, 30, 90):
        chosen = DateRange.last_days(days, today)
        params = {'start': chosen.start.isoformat(), 'end': chosen.end.isoformat()}
        result.append({'label': f'Last {days} days', 'days': days, 'active': chosen == query.date_range, 'params': params,
                       'query': query.query_string(**params)})
    return result


def granularity_choices(query):
    return [{'key': key, 'label': key.capitalize(), 'active': key == query.granularity, 'query': query.query_string(gran=key)}
            for key in GRANULARITIES]


# ---------------------------------------------------------------------------- command bar

def command_items(preset_list):
    """What the command bar understands. Each entry names an action; the page's JavaScript carries it out."""
    items = [{'id': widget_key, 'label': f'/{widget_key}', 'description': text, 'action': 'focus', 'target': f'card-{widget_key}',
              'keywords': words}
             for widget_key, text, words in (
                 ('funnel', 'Appointment funnel', 'appointments journey booked showed up visit billed paid drop-off cancelled no-show'),
                 ('billing', 'Billing', 'money revenue invoiced received outstanding unpaid bills payments charges'),
                 ('return-rate', 'Returning patients', 'return retention repeat loyal patients chart'),
                 ('appointments', 'Appointments by weekday', 'busiest day peak weekday week'),
                 ('new-patients', 'New patients by weekday', 'registrations registered new patients weekday'),
                 ('insights', 'Insights', 'tips observations notes summary'),
                 ('trend', 'Activity over time', 'visits revenue trend bars chart timeline'),
                 ('beds', 'Bed occupancy', 'beds wards rooms admissions inpatients full'),
                 ('attention', 'Needs attention', 'alerts warnings stock low expired expiry emergency urgent'))]
    items += [{'id': f'{p["days"]}d', 'label': f'/{p["days"]}d', 'description': p['label'], 'action': 'query', 'params': p['params'],
               'keywords': f'range period days last {p["days"]}'} for p in preset_list]
    items += [{'id': key, 'label': f'/{key}', 'description': f'{key.capitalize()} detail', 'action': 'query', 'params': {'gran': key},
               'keywords': f'detail granularity chart bars {key}'} for key in GRANULARITIES]
    items += [{'id': 'compare-previous', 'label': '/compare-previous', 'description': 'Compare with the previous period',
               'action': 'query', 'params': {'compare': 'previous', 'cstart': '', 'cend': ''}, 'keywords': 'compare comparison before'},
              {'id': 'compare-year', 'label': '/compare-year', 'description': 'Compare with the same period last year',
               'action': 'query', 'params': {'compare': 'year', 'cstart': '', 'cend': ''}, 'keywords': 'compare comparison year annual'},
              {'id': 'customize', 'label': '/customize', 'description': 'Rearrange, remove or add cards',
               'action': 'customize', 'keywords': 'layout edit move remove add widget arrange'},
              {'id': 'dark', 'label': '/dark', 'description': 'Dark theme', 'action': 'theme', 'value': 'dark', 'keywords': 'theme night colours'},
              {'id': 'light', 'label': '/light', 'description': 'Light theme', 'action': 'theme', 'value': 'light', 'keywords': 'theme day colours'}]
    return items
