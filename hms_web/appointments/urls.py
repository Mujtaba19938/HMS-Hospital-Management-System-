from django.urls import path

from . import views

app_name = 'appointments'

urlpatterns = [
    path('', views.appointment_list, name='appointment-list'),
    path('new/', views.appointment_new, name='appointment-new'),
    path('slots/', views.free_slots, name='slots'),
    path('<str:appointment_id>/', views.appointment_detail, name='appointment-detail'),
    path('<str:appointment_id>/reschedule/', views.appointment_reschedule, name='appointment-reschedule'),
    path('<str:appointment_id>/<slug:action>/', views.appointment_action, name='appointment-action'),
]
