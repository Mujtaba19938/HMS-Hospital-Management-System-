"""Everything the dashboard shows is calculated here, from the stored records.

    from dashboard.services import DateRange, build_dashboard, make_report, appointment_funnel, ...
"""
from .ranges import (  # noqa: F401
    GRANULARITIES, MAX_BUCKETS, DateRange, align_buckets, bucket_label, cents, change, effective_granularity, make_buckets,
)
from .summary import build_dashboard, daily_report, make_report, monthly_report  # noqa: F401
from .widgets import (  # noqa: F401
    activity_series, alerts, appointment_funnel, appointments_by_weekday, bed_occupancy, billing_summary, busiest_hours,
    insights, new_patients_by_weekday, no_show_rate, return_patient_rate, return_rate_series,
)
from .reports import TAB_KEYS, TABS, build_report, csv_rows  # noqa: F401
