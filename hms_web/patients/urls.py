from django.urls import path

from . import views

app_name = 'patients'

urlpatterns = [
    path('', views.patient_list, name='patient-list'),
    path('new/', views.patient_new, name='patient-new'),
    path('<str:patient_id>/', views.patient_detail, name='patient-detail'),
    path('<str:patient_id>/edit/', views.patient_edit, name='patient-edit'),
    path('<str:patient_id>/<slug:status>/', views.patient_set_status, name='patient-status'),
]
