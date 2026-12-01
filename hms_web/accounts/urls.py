from django.contrib.auth.views import LogoutView
from django.urls import path

from . import views

# No app_name here: settings.LOGIN_URL is the plain name 'login'.
urlpatterns = [
    path('login/', views.HmsLoginView.as_view(), name='login'),
    path('logout/', LogoutView.as_view(), name='logout'),       # sign out with a POST form (CSRF-protected)
    path('welcome/', views.welcome, name='welcome'),
]
