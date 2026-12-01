from django.urls import path

from . import views

app_name = 'billing'

urlpatterns = [
    path('', views.invoice_list, name='invoice-list'),
    path('new/', views.invoice_new, name='invoice-new'),
    path('<str:invoice_id>/', views.invoice_detail, name='invoice-detail'),
    path('<str:invoice_id>/pay/', views.payment_new, name='payment-new'),
]
