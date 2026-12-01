"""URLs do app accounts (gestão de usuários e permissões — US25)."""

from django.urls import path

from . import views

app_name = "accounts"

urlpatterns = [
    path("", views.user_list, name="user_list"),
    path("<int:pk>/papel/", views.user_change_role, name="user_change_role"),
]
