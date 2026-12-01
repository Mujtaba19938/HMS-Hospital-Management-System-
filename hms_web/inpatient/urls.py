from django.urls import path

from . import views

app_name = 'inpatient'

urlpatterns = [
    path('', views.admission_list, name='admission-list'),
    path('new/', views.admission_new, name='admission-new'),
    path('beds/new/', views.bed_new, name='bed-new'),
    path('beds/<str:bed_id>/<slug:action>/', views.bed_status, name='bed-status'),
    path('<str:admission_id>/', views.admission_detail, name='admission-detail'),
    path('<str:admission_id>/discharge/', views.admission_discharge, name='admission-discharge'),
]
