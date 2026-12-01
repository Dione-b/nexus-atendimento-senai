"""URLs do app monitoring (painel administrativo — US20)."""

from django.urls import path

from . import views

app_name = "monitoring"

urlpatterns = [
    path("", views.dashboard_index, name="dashboard"),
]
