"""Date ranges. One rule for the whole dashboard: a range includes BOTH its first and last day."""
import calendar
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal

from django.utils import timezone

CENT = Decimal('0.01')


def cents(value):
    """Round money to cents.

    SQLite adds decimal columns as floating-point numbers, which leaves tiny errors
    (0.1 + 0.7 is 0.7999999999999999), so every summed amount goes through here.
    """
    return Decimal(value or 0).quantize(CENT)


def parse_date(text):
    """Strict YYYY-MM-DD. Raises ValueError with a message that can be shown to the user."""
    text = str(text).strip()
    try:
        if len(text) != 10:
            raise ValueError
        return date.fromisoformat(text)
    except ValueError:
        raise ValueError('Date must be a real date written YYYY-MM-DD, for example 2030-01-07.') from None


def add_months(day, months):
    """The first day of the month that is `months` months after the month of `day`."""
    index = day.year * 12 + (day.month - 1) + months
    return date(index // 12, index % 12 + 1, 1)


@dataclass(frozen=True)
class DateRange:
    start: date
    end: date

    def __post_init__(self):
        if self.start > self.end:
            raise ValueError('The start date cannot be after the end date.')

    @property
    def days(self):
        return (self.end - self.start).days + 1

    def previous(self):
        """The period of the same length that ends the day before this one starts (used for 'compared to')."""
        return DateRange(self.start - timedelta(days=self.days), self.start - timedelta(days=1))

    def contains(self, day):
        return self.start <= day <= self.end

    def year_earlier(self):
        """The same dates one year before (29 February becomes 28 February)."""
        def back(day):
            try:
                return day.replace(year=day.year - 1)
            except ValueError:
                return day.replace(year=day.year - 1, day=28)
        return DateRange(back(self.start), back(self.end))

    @classmethod
    def day(cls, day):
        return cls(day, day)

    @classmethod
    def last_days(cls, count, today=None):
        today = today or timezone.localdate()
        return cls(today - timedelta(days=count - 1), today)

    @classmethod
    def month(cls, text):
        """A whole calendar month from 'YYYY-MM'."""
        text = str(text).strip()
        try:
            if len(text) != 7:
                raise ValueError
            year, month = int(text[:4]), int(text[5:])
            if text[4] != '-' or not 1 <= month <= 12:
                raise ValueError
        except ValueError:
            raise ValueError('Month must be written YYYY-MM, for example 2030-01.') from None
        return cls(date(year, month, 1), date(year, month, calendar.monthrange(year, month)[1]))

    @classmethod
    def parse(cls, start_text, end_text):
        try:
            start = parse_date(start_text)
        except ValueError as error:
            raise ValueError(f'Start date: {error}') from None
        try:
            end = parse_date(end_text)
        except ValueError as error:
            raise ValueError(f'End date: {error}') from None
        return cls(start, end)


GRANULARITIES = ('daily', 'weekly', 'monthly')
MAX_BUCKETS = 120               # more bars than this cannot be read, so a long period is shown more coarsely


def make_buckets(date_range, granularity):
    """Split a period into consecutive pieces: single days, blocks of 7 days from the start, or calendar months
    (the first and last month cut to the period). Every day of the period is in exactly one piece."""
    if granularity not in GRANULARITIES:
        raise ValueError('Granularity must be daily, weekly or monthly.')
    buckets, cursor = [], date_range.start
    while cursor <= date_range.end:
        if granularity == 'monthly':
            end = min(date(cursor.year, cursor.month, calendar.monthrange(cursor.year, cursor.month)[1]), date_range.end)
        else:
            end = min(cursor + timedelta(days=0 if granularity == 'daily' else 6), date_range.end)
        buckets.append(DateRange(cursor, end))
        cursor = end + timedelta(days=1)
    return buckets


def effective_granularity(date_range, requested):
    """The granularity actually used: the one asked for, or the next coarser one if it would give too many bars."""
    index = GRANULARITIES.index(requested)
    while index < len(GRANULARITIES) - 1 and len(make_buckets(date_range, GRANULARITIES[index])) > MAX_BUCKETS:
        index += 1
    return GRANULARITIES[index]


def align_buckets(buckets, base_start, compare_range):
    """For each piece of the chosen period, the matching piece of the compared period: the same number of days after
    its start and the same length. None when that piece would fall after the end of the compared period."""
    aligned = []
    for bucket in buckets:
        start = compare_range.start + timedelta(days=(bucket.start - base_start).days)
        if start > compare_range.end:
            aligned.append(None)
        else:
            aligned.append(DateRange(start, min(start + timedelta(days=bucket.days - 1), compare_range.end)))
    return aligned


def bucket_label(bucket, granularity, year_hint=None):
    """A short axis label: 'Nov 24', 'Nov 24-30' or 'Nov' (with the year when it differs from year_hint)."""
    start, end = bucket.start, bucket.end
    if granularity == 'daily':
        return f'{start:%b} {start.day}'
    if granularity == 'weekly':
        return f'{start:%b} {start.day}–{end.day}' if start.month == end.month else f'{start:%b} {start.day}–{end:%b} {end.day}'
    return f'{start:%b}' if year_hint in (None, start.year) else f'{start:%b} {start.year}'


def change(current, previous):
    """How much a figure moved compared with the previous period.

    `pct` is None when there is nothing to compare with (previous is 0), never a made-up number.
    """
    current, previous = Decimal(current), Decimal(previous)
    difference = current - previous
    pct = None if previous == 0 else round(float(difference / previous * 100), 1)
    return {'current': current, 'previous': previous, 'difference': difference, 'pct': pct}
