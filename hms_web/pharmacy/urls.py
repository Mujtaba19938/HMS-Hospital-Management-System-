from django.urls import path

from . import views

app_name = 'pharmacy'

urlpatterns = [
    path('', views.medicine_list, name='medicine-list'),
    path('new/', views.medicine_new, name='medicine-new'),
    path('prescriptions/', views.prescription_lookup, name='prescriptions'),
    path('prescriptions/<str:prescription_id>/', views.prescription_detail, name='prescription'),
    path('prescriptions/<str:prescription_id>/<int:line>/dispense/', views.prescription_dispense, name='dispense'),
    path('<str:medicine_id>/', views.medicine_detail, name='medicine-detail'),
    path('<str:medicine_id>/edit/', views.medicine_edit, name='medicine-edit'),
    path('<str:medicine_id>/stock/', views.medicine_stock, name='medicine-stock'),
    path('<str:medicine_id>/issue/', views.medicine_issue, name='medicine-issue'),
]
