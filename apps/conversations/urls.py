"""URLs do app conversations (conversas e mensagens — US02, US04)."""

from django.urls import path

from . import views

app_name = "conversations"

urlpatterns = [
    path("", views.conversation_list, name="conversation_list"),
    path("nova/", views.conversation_create, name="conversation_create"),
    path("<int:pk>/", views.conversation_detail, name="conversation_detail"),
    path("<int:pk>/mensagem/", views.message_send, name="message_send"),
    path("<int:pk>/mensagens/", views.message_list, name="message_list"),
]
