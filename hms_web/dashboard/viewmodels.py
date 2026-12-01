"""Turns the numbers from dashboard.services into exactly what each card draws: bar heights,
SVG paths, dot counts, formatted text. Pure functions with no database and no HTML, so the shapes
can be tested without a browser. Every card is described in plain text as well as drawn, for
screen readers and for anyone who cannot see colour."""
import math

from .formatting import compact, money, percent, signed, trend

MAX_DOTS = 8            # tallest column of a dot-matrix card
RING_RADIUS = 42        # bed-occupancy ring, in SVG units


def _n(value):
    """A number for an SVG or CSS attribute: one decimal, never a locale-specific format."""
    return f'{value:.1f}'


def _plural(count, word):
    return f'{count:,} {word}' + ('' if count == 1 else 's')


# ------------------------------------------------------------------------------- funnel

def funnel_vm(data):
    stages = data['stages']
    top = max((stage['count'] for stage in stages), default=0)
    heights = [0.0 if not top or not stage['count'] else max(stage['count'] / top * 100, 3.0) for stage in stages]

    columns = []
    for index, (stage, height) in enumerate(zip(stages, heights)):
        next_height = heights[index + 1] if index + 1 < len(stages) else None
        tooltip = _plural(stage['count'], 'appointment')
        if stage['conversion'] is not None:
            tooltip += f" | Conversion: {percent(stage['conversion'])} | Drop-off: {signed(stage['drop_off'], '%')}"
        columns.append({
            'key': stage['key'], 'label': stage['label'], 'count': stage['count'], 'count_text': compact(stage['count']),
            'height': _n(height), 'tooltip': tooltip,
            'conversion': stage['conversion'], 'conversion_text': percent(stage['conversion']),
            'drop_off': stage['drop_off'], 'drop_off_text': '' if stage['drop_off'] is None else signed(stage['drop_off'], '%'),
            # The sloping join between this bar and the next one, drawn in a 100 x 100 box
            'connector': None if next_height is None else f'0,{_n(100 - height)} 100,{_n(100 - next_height)} 100,100 0,100',
        })

    # The step where the most is lost is the one the card highlights first (and the one it names).
    drops = [(stage['drop_off'], index) for index, stage in enumerate(stages) if stage['drop_off'] is not None]
    worst_drop, worst_index = min(drops) if drops else (0, 0)
    leaks = worst_drop < 0
    outcomes = data['outcomes']
    return {
        'empty': not top,
        'columns': columns,
        'focus_key': stages[worst_index]['key'] if leaks else (stages[0]['key'] if stages else ''),
        'biggest_drop_text': (f"Biggest drop: {stages[worst_index - 1]['label']} to {stages[worst_index]['label']} "
                              f"({signed(worst_drop, '%')})") if leaks else '',
        'outcomes': [{'label': 'Cancelled', 'count': outcomes['cancelled']}, {'label': 'No-show', 'count': outcomes['no_show']},
                     {'label': 'Still booked', 'count': outcomes['still_booked']}],
        'outcomes_text': (f"{outcomes['cancelled']:,} cancelled, {outcomes['no_show']:,} no-show, "
                          f"{outcomes['still_booked']:,} still booked"),
    }


# ------------------------------------------------------------------------------- billing

BILLING_COLOURS = {'Consultation': 'green', 'Room': 'blue', 'Medicine': 'pink', 'Lab & other': 'amber'}


def billing_vm(summary, compare_name='the previous period'):
    amounts = {row['type']: row for row in summary['by_type']}
    merged = [(label, amounts[label]['amount'], amounts[label]['share_pct']) for label in ('Consultation', 'Room', 'Medicine')]
    lab = amounts['Laboratory']['amount'] + amounts['Other']['amount']
    merged.append(('Lab & other', lab, round(amounts['Laboratory']['share_pct'] + amounts['Other']['share_pct'], 1)))

    change = summary['invoiced_change']
    received_change = summary['received_change']
    return {
        'has_data': summary['invoiced'] > 0 or summary['received'] > 0,
        'invoiced_text': money(summary['invoiced']),
        'invoiced': float(summary['invoiced']),
        'change_text': None if change['pct'] is None else signed(change['pct'], '%'),
        'trend': trend(change),
        'compare_name': compare_name,
        'rows': [{'label': label, 'colour': BILLING_COLOURS[label], 'amount_text': money(amount),
                  'share': share, 'width': _n(share)} for label, amount, share in merged],
        'received_text': money(summary['received']),
        'received_change_text': None if received_change['pct'] is None else signed(received_change['pct'], '%'),
        'received_trend': trend(received_change),
        'outstanding_text': money(summary['outstanding']),
        'open_invoices_text': _plural(summary['open_invoices'], 'invoice') + ' not fully paid',
    }


# ---------------------------------------------------------------- return-patient step line

PLOT_LEFT, PLOT_TOP, PLOT_WIDTH, PLOT_HEIGHT = 34, 26, 262, 104      # inside an SVG viewBox of 310 x 168


def return_rate_vm(rows, granularity='monthly'):
    count = len(rows)
    unit = {'daily': 'day', 'weekly': 'week', 'monthly': 'month'}[granularity]
    window = {'daily': 'the last 30 days', 'weekly': 'the last 12 weeks', 'monthly': 'the last six months'}[granularity]

    def x(index):
        return PLOT_LEFT + (PLOT_WIDTH * index / (count - 1) if count > 1 else PLOT_WIDTH / 2)

    def y(rate):
        return PLOT_TOP + PLOT_HEIGHT * (1 - rate / 100)

    points = [{
        'x': _n(x(i)), 'y': _n(y(row['rate_pct'])), 'period': row['period'], 'title': row['title'], 'label': row['label'],
        'seen': row['patients_seen'], 'returning': row['returning'], 'rate': row['rate_pct'],
        'rate_text': percent(row['rate_pct']) if row['patients_seen'] else 'no visits',
        'has_data': row['patients_seen'] > 0,
    } for i, row in enumerate(rows)]
    with_data = [p for p in points if p['has_data']]

    path = area = ''
    if len(with_data) == 1:
        only = with_data[0]
        path = f"M{_n(float(only['x']) - 14)} {only['y']} H{_n(float(only['x']) + 14)}"
    elif with_data:
        # A "step" line: along to the next point, then up or down to its value
        path = f"M{with_data[0]['x']} {with_data[0]['y']}" + ''.join(f" H{p['x']} V{p['y']}" for p in with_data[1:])
        base = _n(PLOT_TOP + PLOT_HEIGHT)
        area = f"{path} V{base} H{with_data[0]['x']} Z"

    peak = max(with_data, key=lambda p: (p['rate'], -points.index(p))) if with_data else None
    latest = with_data[-1] if with_data else None
    every = max(1, math.ceil(count / 7))          # label every n-th point so the labels never run together
    return {
        'empty': not with_data, 'unit': unit, 'window': window, 'granularity': granularity,
        'points': points, 'path': path, 'area': area,
        'peak': peak,
        'y_ticks': [{'y': _n(y(value)), 'text': f'{value}%'} for value in (0, 50, 100)],
        'x_labels': [{'x': p['x'], 'text': p['label']} for i, p in enumerate(points) if i % every == 0],
        'plot': {'left': PLOT_LEFT, 'right': PLOT_LEFT + PLOT_WIDTH, 'top': PLOT_TOP, 'bottom': PLOT_TOP + PLOT_HEIGHT},
        'summary': '' if latest is None else (f"For {latest['title']}, {percent(latest['rate'])} of the {latest['seen']:,} "
                                              f"patients seen had visited before."),
    }


# -------------------------------------------------------------------------- dot-matrix cards

def dots_vm(block, title, colour, compare_short='previous period'):
    counts = block['counts']
    top = max(counts.values()) if counts else 0
    change = block['change']
    columns = []
    for day, count in counts.items():
        dots = 0 if not top or not count else max(1, math.ceil(count / top * MAX_DOTS))
        columns.append({'day': day, 'initial': day[0], 'count': count, 'dots': list(range(dots)), 'peak': day == block['peak']})
    peak_index = next((i for i, column in enumerate(columns) if column['peak']), None)
    return {
        'title': title, 'colour': colour, 'empty': block['total'] == 0,
        'total': block['total'], 'total_text': f"{block['total']:,}",
        'peak': block['peak'], 'peak_index': peak_index,
        'peak_text': f"Peak: {block['peak']}" if block['peak'] else 'No data',
        'columns': columns,
        'delta_text': signed(change['difference']), 'delta_pct_text': None if change['pct'] is None else signed(change['pct'], '%'),
        'trend': trend(change), 'previous_text': f"{block['previous_total']:,}", 'compare_short': compare_short,
    }


# ------------------------------------------------------------------------------ insights

def insights_vm(items, limit=3):
    slides = [{'key': i['key'], 'tone': i['tone'], 'headline': i['headline'], 'text': i['text']} for i in items[:limit]]
    return {'slides': slides, 'empty': not slides, 'count': len(slides), 'more': max(0, len(items) - limit)}


# ------------------------------------------------------------------------- bed occupancy

def occupancy_vm(beds):
    circumference = 2 * math.pi * RING_RADIUS
    rate = beds['rate_pct']
    dash = 0.0 if rate is None else circumference * rate / 100
    return {
        'empty': beds['total'] == 0, 'rate': rate, 'rate_text': percent(rate),
        'dash': _n(dash), 'gap': _n(circumference - dash), 'radius': RING_RADIUS,
        'occupied': beds['occupied'], 'available': beds['available'], 'maintenance': beds['maintenance'],
        'usable': beds['usable'], 'total': beds['total'],
        'summary': (f"{beds['occupied']} of {beds['usable']} usable beds are occupied" if beds['usable'] else 'No usable beds'),
    }


# ----------------------------------------------------------------------- needs attention

def attention_vm(alert_data, today, limit=5):
    low = alert_data['low_stock']
    expired = alert_data['expired']
    soon = alert_data['expiring_soon']
    open_cases, critical = alert_data['open_emergency'], alert_data['critical_emergency']

    def stock_text(quantity):
        return 'Out of stock' if quantity == 0 else f'{quantity} left'

    def expiry(row, expired_already):
        days = (row['expiry_date'] - today).days
        if expired_already:
            text = 'Expired today' if days == 0 else f'Expired {-days} day{"" if days == -1 else "s"} ago'
        else:
            text = 'Expires today' if days == 0 else f'Expires in {days} day{"" if days == 1 else "s"}'
        return {'name': row['name'], 'text': text, 'expired': expired_already}

    expiry_rows = [expiry(row, True) for row in expired] + [expiry(row, False) for row in soon]
    return {
        'emergency': {'open': open_cases, 'critical': critical,
                      'text': (f"{open_cases:,} open, {critical:,} critical" if open_cases else 'No open cases')},
        'low_stock': [{'name': row['name'], 'text': stock_text(row['quantity'])} for row in low[:limit]],
        'low_stock_more': max(0, len(low) - limit), 'low_stock_count': len(low),
        'expiry': expiry_rows[:limit], 'expiry_more': max(0, len(expiry_rows) - limit), 'expiry_count': len(expiry_rows),
        'total': len(low) + len(expiry_rows) + open_cases,
        'empty': not (low or expiry_rows or open_cases),
    }


# ------------------------------------------------------------------- activity over time

def _nice_top(value):
    """The next round number at or above value (1, 2, 2.5, 5 times a power of ten), so the axis reads easily."""
    if value <= 0:
        return 1
    size = 10 ** math.floor(math.log10(value))
    for step in (1, 2, 2.5, 5, 10):
        if value <= step * size:
            return step * size
    return 10 * size


def _trend_metric(buckets, key, text, change_data, compare_short):
    """One chart of the activity card: a bar per piece of the period, a tick for the compared piece.
    Heights are percentages of a round top value, so the page's CSS decides how tall the chart is."""
    values = [float(b[key]) for b in buckets]
    compares = [None if b[f'{key}_compare'] is None else float(b[f'{key}_compare']) for b in buckets]
    top = _nice_top(max(values + [c for c in compares if c is not None], default=0))
    every = max(1, math.ceil(len(buckets) / 12))      # label every n-th bar so the labels never run together

    bars = []
    for i, (bucket, value, compare) in enumerate(zip(buckets, values, compares)):
        bars.append({
            'pct': _n(value / top * 100), 'cmp_pct': None if compare is None else _n(compare / top * 100),
            'label': bucket['label'], 'title': bucket['title'], 'value': value, 'value_text': text(bucket[key]),
            'compare_text': None if compare is None else text(bucket[f'{key}_compare']), 'show_label': i % every == 0,
            'tooltip': f"{bucket['title']}: {text(bucket[key])}"
                       + ('' if compare is None else f" ({compare_short}: {text(bucket[f'{key}_compare'])})"),
        })
    pct = change_data['pct']
    return {
        'key': key, 'bars': bars,
        'ticks': [{'pct': _n(f * 100), 'text': compact(top * f)} for f in (0, 0.5, 1)],
        'total_text': text(change_data['current']), 'compare_total_text': text(change_data['previous']),
        'change_text': None if pct is None else signed(pct, '%'), 'trend': trend(change_data),
        'empty': not any(values) and not any(c or 0 for c in compares),
    }


def trend_vm(data, compare_short='previous period'):
    totals = data['totals']
    unit = {'daily': 'day', 'weekly': 'week', 'monthly': 'month'}[data['granularity']]
    visits = _trend_metric(data['buckets'], 'visits', lambda v: f'{v:,}', totals['visits_change'], compare_short)
    revenue = _trend_metric(data['buckets'], 'revenue', lambda v: money(v), totals['revenue_change'], compare_short)
    return {
        'empty': visits['empty'] and revenue['empty'], 'unit': unit, 'granularity': data['granularity'],
        'coarsened': data['coarsened'], 'requested': data['requested'], 'compare_short': compare_short,
        'metrics': [visits, revenue], 'count': len(data['buckets']),
        'summary': (f"{totals['visits']:,} completed visits and {money(totals['revenue'])} received, "
                    f"compared with {totals['visits_compare']:,} visits and {money(totals['revenue_compare'])} in the {compare_short}."),
    }


# --------------------------------------------------------------------------- heatmap

def heatmap_vm(data):
    """Busiest hours: one cell per hour and weekday, shaded in five steps relative to the busiest cell.
    Each cell also carries its number, so colour is never the only message."""
    top = data['max']
    rows = []
    for hour in data['hours']:
        cells = []
        for day in data['weekdays']:
            count = data['matrix'][hour][day]
            level = 0 if not count else max(1, math.ceil(count / top * 4))
            cells.append({'day': day, 'count': count, 'level': level, 'title': f'{day} {hour:02d}:00: {_plural(count, "appointment")}'})
        rows.append({'hour': hour, 'label': f'{hour:02d}:00', 'cells': cells})
    busiest = max(((cell['count'], row['label'], cell['day']) for row in rows for cell in row['cells']), default=None)
    return {
        'empty': not rows, 'weekdays': data['weekdays'], 'rows': rows, 'max': top,
        'summary': '' if not busiest or not busiest[0] else f'Busiest: {busiest[2]} at {busiest[1]} ({_plural(busiest[0], "appointment")}).',
    }
