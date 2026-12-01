"""
URL configuration for the HMS dashboard project.

accounts owns login, logout and the welcome page; dashboard owns the Overview. Reports and the
other pages are added in later phases (see DASHBOARD_PLAN.md).
"""
from django.contrib import admin
from django.urls import include, path

urlpatterns = [
    path('admin/', admin.site.urls),
    path('patients/', include('patients.urls')),
    path('appointments/', include('appointments.urls')),
    path('admissions/', include('inpatient.urls')),
    path('pharmacy/', include('pharmacy.urls')),
    path('billing/', include('billing.urls')),
    path('emergency/', include('emergency.urls')),
    path('', include('accounts.urls')),
    path('', include('dashboard.urls')),
]
