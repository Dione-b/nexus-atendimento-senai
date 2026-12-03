"""URLs da área do cliente (issue #27): conta e código de vínculo.

Ficam em ``/conta/``. Login e logout são os da rota global
``accounts/login/`` e ``accounts/logout/`` (issue #52), já montados em
``config/urls.py`` — aqui só entra o que é específico do vínculo.
"""

from django.urls import path

from . import views

app_name = "cliente"

urlpatterns = [
    path("", views.conta, name="conta"),
    path("vinculo/novo/", views.conta_novo_codigo, name="conta_novo_codigo"),
]
