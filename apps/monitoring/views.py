"""Views do app monitoring.

- Painel administrativo (US20, US21 — issue #26): exige o papel
  ``administrador`` (RN01).
- Painel de métricas de qualidade, custo e latência e health check do
  container (issue #29 — RNF Observabilidade).
"""

import logging

from django.db import connection
from django.db.models import Avg, Count
from django.http import JsonResponse
from django.shortcuts import render
from django.views.decorators.http import require_GET

from apps.accounts.models import User
from apps.accounts.permissions import administrador_required
from apps.conversations.models import Conversation, Message
from apps.feedback.models import Feedback
from apps.knowledge.models import Document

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


LIMITE_ATENDIMENTOS_RECENTES = 10


def _calcular_metricas_dashboard() -> dict:
    """Agrega indicadores principais do painel administrativo (US20)."""
    # Conversas por canal
    total_conversas = Conversation.objects.count()
    conversas_web = Conversation.objects.filter(
        channel=Conversation.Channel.WEB
    ).count()
    conversas_telegram = Conversation.objects.filter(
        channel=Conversation.Channel.TELEGRAM
    ).count()
    total_mensagens = Message.objects.count()

    # Documentos por status
    total_documentos = Document.objects.count()
    documentos_indexados = Document.objects.filter(
        status=Document.Status.INDEXADO
    ).count()
    documentos_pendentes = Document.objects.filter(
        status=Document.Status.PENDENTE
    ).count()
    documentos_erro = Document.objects.filter(
        status=Document.Status.ERRO
    ).count()

    # Taxa e média de feedback
    respostas_assistente = Message.objects.filter(
        role=Message.Role.ASSISTANT
    ).count()
    respostas_avaliadas = (
        Message.objects.filter(
            role=Message.Role.ASSISTANT,
            feedbacks__isnull=False,
        )
        .distinct()
        .count()
    )
    if respostas_assistente > 0:
        taxa_feedback = round((respostas_avaliadas / respostas_assistente) * 100, 1)
    else:
        taxa_feedback = 0.0

    resumo_feedback = Feedback.objects.aggregate(
        total=Count("id"),
        media=Avg("rating"),
    )
    total_feedbacks = resumo_feedback["total"] or 0
    media_feedback = (
        round(resumo_feedback["media"], 1)
        if resumo_feedback["media"] is not None
        else None
    )

    # Usuários por papel
    total_usuarios = User.objects.count()
    total_admins = User.objects.filter(role=User.Role.ADMINISTRADOR).count()
    total_clientes = User.objects.filter(role=User.Role.CLIENTE).count()

    return {
        "total_conversas": total_conversas,
        "conversas_web": conversas_web,
        "conversas_telegram": conversas_telegram,
        "total_mensagens": total_mensagens,
        "total_documentos": total_documentos,
        "documentos_indexados": documentos_indexados,
        "documentos_pendentes": documentos_pendentes,
        "documentos_erro": documentos_erro,
        "respostas_assistente": respostas_assistente,
        "respostas_avaliadas": respostas_avaliadas,
        "taxa_feedback": taxa_feedback,
        "total_feedbacks": total_feedbacks,
        "media_feedback": media_feedback,
        "total_usuarios": total_usuarios,
        "total_admins": total_admins,
        "total_clientes": total_clientes,
    }


@administrador_required
def dashboard_index(request):
    """Painel administrativo com resumo de métricas e atendimentos recentes (US20)."""
    metricas = _calcular_metricas_dashboard()
    atendimentos_recentes = (
        Conversation.objects.select_related("user")
        .annotate(
            total_mensagens=Count("messages", distinct=True),
            total_feedbacks=Count("messages__feedbacks", distinct=True),
        )
        .order_by("-created_at")[:LIMITE_ATENDIMENTOS_RECENTES]
    )

    return render(
        request,
        "dashboard/index.html",
        {
            "metricas": metricas,
            "atendimentos_recentes": atendimentos_recentes,
        },
    )
