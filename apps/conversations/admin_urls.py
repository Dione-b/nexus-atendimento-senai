"""URLs administrativas do app conversations (consulta de atendimentos — US21)."""

from django.urls import path

from . import views

app_name = "conversations_admin"

urlpatterns = [
    path("", views.admin_conversation_list, name="admin_list"),
    path("<int:pk>/", views.admin_conversation_detail, name="admin_detail"),
]
