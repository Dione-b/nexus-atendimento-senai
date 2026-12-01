"""URLs do app feedback (avaliações das respostas)."""

from django.urls import path

from . import views

app_name = "feedback"

urlpatterns = [
    # US05 — avaliar uma resposta do assistente.
    path("avaliar/<int:message_id>/", views.avaliar, name="avaliar"),
]
