"""How numbers are written on the dashboard. One place, so every card says "Rs 1,234" the same way."""
from core.constants import CURRENCY_LABEL


def compact(value):
    """65200 -> '65.2k', 2400000 -> '2.4M', 211 -> '211'."""
    value = float(value)
    size = abs(value)
    if size >= 1_000_000:
        return f'{value / 1_000_000:.1f}M'.replace('.0M', 'M')
    if size >= 1_000:
        return f'{value / 1_000:.1f}k'.replace('.0k', 'k')
    return f'{value:,.0f}'


def money(amount, short=False):
    """'Rs 483,950' (or 'Rs 484k' when short)."""
    return f'{CURRENCY_LABEL} {compact(amount) if short else format(float(amount), ",.0f")}'


def percent(value):
    """A whole-number percentage, or a dash when there is nothing to show."""
    return '—' if value is None else f'{value:.0f}%'


def signed(value, suffix=''):
    """+34, -12, 0. Zero has no sign."""
    value = float(value)
    if round(value) == 0 and abs(value) < 0.5:
        return f'0{suffix}'
    text = f'{value:,.0f}'
    return (text if value < 0 else '+' + text) + suffix


def trend(change):
    """'up', 'down', 'flat' or 'none' (nothing to compare with) for a services.change() result."""
    if change['previous'] == 0:
        return 'none'
    if change['difference'] > 0:
        return 'up'
    return 'down' if change['difference'] < 0 else 'flat'
