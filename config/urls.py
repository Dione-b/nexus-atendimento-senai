"""
URLs do projeto Nexus Atendimento.

O painel administrativo é servido pelo site próprio do Nexus, que aplica
a RN01 (somente administradores).
"""

from django.conf import settings
from django.conf.urls.static import static
from django.contrib.auth.views import LoginView, LogoutView
from django.urls import include, path

from apps.accounts.admin_site import nexus_admin_site
from apps.monitoring.views import health
from apps.telegram.views import webhook as telegram_webhook
from config.views import home

urlpatterns = [
    # Entrada do atendimento Web (issue #52 — US01, US03): página inicial
    # com apresentação/CTA e login do cliente fora do Django Admin.
    path("", home, name="home"),
    path(
        "accounts/login/",
        LoginView.as_view(template_name="registration/login.html"),
        name="login",
    ),
    path("accounts/logout/", LogoutView.as_view(), name="logout"),
    # Health check do container e do monitoramento (issue #29).
    path("health/", health, name="health"),
    # Django Admin (Sprint 01 — issue #4): também serve de login para o
    # administrador acessar a base de conhecimento e o painel.
    path("admin/", nexus_admin_site.urls),
    # Painel administrativo completo (issue #26 — US20, US21, US25, RN01).
    path("painel/", include("apps.monitoring.urls", namespace="monitoring")),
    path(
        "painel/atendimentos/",
        include("apps.conversations.admin_urls", namespace="conversations_admin"),
    ),
    path("painel/usuarios/", include("apps.accounts.urls", namespace="accounts")),
    # Área do cliente (issue #27 — US01): login, sair e código de vínculo.
    path("conta/", include("apps.accounts.urls_cliente", namespace="cliente")),
    # Base de conhecimento (Sprint 02 — US10).
    path("base-conhecimento/", include("apps.knowledge.urls", namespace="knowledge")),
    # Conversas / Atendimento Web (Sprint 04 — US02, US04).
    path("conversas/", include("apps.conversations.urls", namespace="conversations")),
    # Avaliação das respostas (Sprint 04 — US05, issue #16).
    path("feedback/", include("apps.feedback.urls", namespace="feedback")),
    # Webhook do Telegram (Sprint 05 — issues #18 e #53): recebe as mensagens
    # encaminhadas pelo api.telegram.org após o registro via telegram_webhook.
    path("telegram/webhook/", telegram_webhook, name="telegram_webhook"),
    # As demais rotas serão incluídas nas próximas sprints.
]

handler403 = "config.views.permission_denied"

# Serviço de arquivos estáticos e mídia apenas em desenvolvimento.
if settings.DEBUG:
    urlpatterns += static(settings.STATIC_URL, document_root=settings.STATIC_ROOT)
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
