from django.urls import path

from . import views

app_name = 'emergency'

urlpatterns = [
    path('', views.case_queue, name='case-queue'),
    path('all/', views.case_list, name='case-list'),
    path('new/', views.case_new, name='case-new'),
    path('<str:case_id>/', views.case_detail, name='case-detail'),
    path('<str:case_id>/<str:action>/', views.case_action, name='case-action'),
]
