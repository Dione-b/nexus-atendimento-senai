"""URLs do app monitoring (painel administrativo — US20, US22)."""

from django.urls import path

from . import views

app_name = "monitoring"

urlpatterns = [
    path("", views.dashboard_index, name="dashboard"),
    # Painel de falhas de processamento (issue #23 — US22).
    path("falhas/", views.failures_list, name="failures"),
]
