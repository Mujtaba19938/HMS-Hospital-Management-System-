import csv
import json

from django.core.serializers.json import DjangoJSONEncoder
from django.http import Http404, HttpResponse, HttpResponseBadRequest, JsonResponse
from django.shortcuts import render
from django.utils import timezone
from django.views.decorators.http import require_POST

from accounts.models import User
from accounts.permissions import role_required

from . import layout, registry, services
from . import viewmodels as vm

ADMIN = User.Role.ADMIN


def _query_and_context(request):
    """What the person asked to see (?start= &end= &compare= &gran=) and what the cards share."""
    today = timezone.localdate()
    query = registry.parse_query(request.GET, today)
    return query, registry.WidgetContext.from_query(query, today)


def _cards(keys, context):
    """The cards to draw, in order, each with its data and size."""
    return [{**registry.card_context(key, data), 'template': registry.WIDGET_BY_KEY[key].template}
            for key, data in registry.build_all(context, keys).items()]


@role_required(ADMIN)
def overview(request):
    """The admin Overview: the cards this person has chosen, for the chosen period, next to the compared period."""
    query, context = _query_and_context(request)
    keys = layout.visible_keys(request.user)
    presets = registry.presets(query, context.today)
    request.hms_alerts = context.alerts        # the header's alerts bell reuses these instead of counting again
    return render(request, 'dashboard/overview.html', {
        'cards': _cards(keys, context),
        'query': query,
        'query_errors': query.errors,
        'range_label': registry.format_range(query.date_range),
        'compare_label': registry.format_range(query.compare_range),
        'compare_name': query.compare_name,
        'presets': presets,
        'granularities': registry.granularity_choices(query),
        'catalogue': [{'key': w.key, 'title': w.title, 'description': w.description, 'span': w.span, 'rows': w.rows}
                      for w in registry.WIDGETS],
        'visible_keys': keys,
        'is_default_layout': keys == layout.default_keys(),
        'commands': registry.command_items(presets),
        'max_days': registry.MAX_RANGE_DAYS,
    })


@role_required(ADMIN)
def widget_partial(request, key):
    """One card as HTML, so the page can refresh or add a single card without reloading."""
    widget = registry.WIDGET_BY_KEY.get(key)
    if widget is None:
        raise Http404('No such card.')
    query, context = _query_and_context(request)
    if query.errors:
        return HttpResponseBadRequest(' '.join(query.errors))
    return render(request, widget.template, registry.card_context(key, widget.build(context)))


@role_required(ADMIN)
def widget_json(request, key):
    """One card's data as JSON: the same dictionary the template draws."""
    widget = registry.WIDGET_BY_KEY.get(key)
    if widget is None:
        raise Http404('No such card.')
    query, context = _query_and_context(request)
    if query.errors:
        return JsonResponse({'error': ' '.join(query.errors)}, status=400)
    return JsonResponse({'key': key, 'title': widget.title, 'range': registry.range_meta(query), 'data': widget.build(context)},
                        encoder=DjangoJSONEncoder)


@role_required(ADMIN)
@require_POST
def layout_save(request):
    """Save which cards this person shows and in what order. Body: {"widgets": ["funnel", "billing", ...]}."""
    try:
        body = json.loads(request.body or b'{}')
        keys = layout.save_keys(request.user, body.get('widgets') if isinstance(body, dict) else None)
    except (ValueError, TypeError) as error:
        return JsonResponse({'error': str(error) or 'The layout was not understood.'}, status=400)
    return JsonResponse({'widgets': keys})


@role_required(ADMIN)
@require_POST
def layout_reset(request):
    """Go back to the default layout."""
    return JsonResponse({'widgets': layout.reset(request.user)})


# ------------------------------------------------------------------------------ reports

def _report_request(request):
    """The tab and period from ?tab= &start= &end=. A mistake falls back to the Summary tab / the last 30 days."""
    today = timezone.localdate()
    tab = request.GET.get('tab', 'summary')
    problems = []
    if tab not in services.TAB_KEYS:
        problems.append('That report does not exist, so the Summary is shown.')
        tab = 'summary'
    date_range, error = registry.parse_range(request.GET, today)
    if error:
        problems.append(error + ' Showing the last 30 days instead.')
    return tab, date_range, problems, today


def _report_query(tab, date_range, **extra):
    from urllib.parse import urlencode
    return '?' + urlencode({'tab': tab, 'start': date_range.start.isoformat(), 'end': date_range.end.isoformat(), **extra})


@role_required(ADMIN)
def reports(request):
    """The Reports page: one tab per area of the hospital, for a chosen period, with CSV export and a print view."""
    from datetime import timedelta
    tab, date_range, problems, today = _report_request(request)
    report = services.build_report(tab, date_range, today)
    first_of_month = today.replace(day=1)
    last_month_end = first_of_month - timedelta(days=1)
    choices = [('Today', services.DateRange.day(today)), ('Last 7 days', services.DateRange.last_days(7, today)),
               ('Last 30 days', services.DateRange.last_days(30, today)),
               ('This month', services.DateRange(first_of_month, today)),
               ('Last month', services.DateRange(last_month_end.replace(day=1), last_month_end))]
    return render(request, 'dashboard/reports.html', {
        'report': report, 'tab': tab, 'problems': problems, 'range': date_range,
        'range_label': registry.format_range(date_range) if date_range.days > 1 else f'{date_range.start:%b} {date_range.start.day}, {date_range.start.year}',
        'tabs': [{'key': key, 'label': label, 'active': key == tab, 'query': _report_query(key, date_range)} for key, label in services.TABS],
        'presets': [{'label': label, 'active': chosen == date_range, 'query': _report_query(tab, chosen)} for label, chosen in choices],
        'csv_query': _report_query(tab, date_range),
        'heatmap': vm.heatmap_vm(report['heatmap']) if 'heatmap' in report else None,
    })


@role_required(ADMIN)
def reports_csv(request):
    """The tab being looked at, as a CSV file for a spreadsheet."""
    tab, date_range, problems, today = _report_request(request)
    if problems:
        return HttpResponseBadRequest(' '.join(problems))
    report = services.build_report(tab, date_range, today)
    response = HttpResponse(content_type='text/csv; charset=utf-8')
    response['Content-Disposition'] = f'attachment; filename="hms-{tab}-{date_range.start}-{date_range.end}.csv"'
    response.write('﻿')            # so Excel reads accents and symbols correctly
    csv.writer(response).writerows(services.csv_rows(report))
    return response
