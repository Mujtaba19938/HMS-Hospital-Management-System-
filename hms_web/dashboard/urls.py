from django.urls import path

from . import views

app_name = 'dashboard'

urlpatterns = [
    path('', views.overview, name='overview'),
    path('widgets/<slug:key>/', views.widget_partial, name='widget'),            # one card as HTML
    path('api/widgets/<slug:key>/', views.widget_json, name='widget-json'),       # one card as JSON
    path('reports/', views.reports, name='reports'),
    path('reports/export/', views.reports_csv, name='reports-csv'),
    path('layout/', views.layout_save, name='layout-save'),                      # POST: save this person's cards
    path('layout/reset/', views.layout_reset, name='layout-reset'),              # POST: back to the default cards
]
