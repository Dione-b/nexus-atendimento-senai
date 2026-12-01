"""Views do app monitoring: painel de métricas e health check (issue #29)."""

import logging

from django.db import connection
from django.http import JsonResponse
from django.shortcuts import render
from django.views.decorators.http import require_GET

from .metrics import summarize

logger = logging.getLogger("apps.monitoring")

# Períodos aceitos no painel (dias). Qualquer outro valor cai no padrão.
PERIODS = (1, 7, 30)
DEFAULT_PERIOD = 7


def dashboard(request):
    """Painel de métricas no admin.

    A rota é registrada pelo NexusAdminSite com `admin_view`, então só
    administradores chegam aqui (RN01).
    """
    try:
        dias = int(request.GET.get("dias", DEFAULT_PERIOD))
    except (TypeError, ValueError):
        dias = DEFAULT_PERIOD
    if dias not in PERIODS:
        dias = DEFAULT_PERIOD

    from apps.accounts.admin_site import nexus_admin_site

    context = {
        # Contexto padrão do admin (cabeçalho, menu lateral, usuário).
        **nexus_admin_site.each_context(request),
        "title": "Métricas de qualidade, custo e latência",
        "summary": summarize(dias),
        "periods": PERIODS,
    }
    return render(request, "dashboard/metrics.html", context)


@require_GET
def health(request):
    """Health check do container: confirma que o banco responde.

    Não expõe detalhes internos (RN08): só o estado geral.
    """
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1")
    except Exception:
        logger.exception("health_check_falhou")
        return JsonResponse({"status": "error"}, status=503)
    return JsonResponse({"status": "ok"})
