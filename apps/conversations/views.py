"""Views do app conversations.

- Views de cliente (US02, US04): exigem autenticação e filtram por
  ``request.user``, garantindo isolamento de conversas entre usuários (RN05).
- Views administrativas do painel (US21): exigem o papel ``administrador`` (RN01).
"""

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db.models import Count, Prefetch, Q
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_GET, require_POST

from apps.accounts.permissions import administrador_required
from apps.feedback.models import Feedback
from apps.rag.models import Retrieval
from apps.rag.pipeline import answer_question

from .models import Conversation, Message
from .ratelimit import aviso_de_limite


@login_required
def conversation_list(request):
    """Lista as conversas do usuário logado (US04) e oferece criação."""
    conversas = Conversation.objects.filter(user=request.user).order_by("-created_at")
    return render(
        request,
        "conversations/conversation_list.html",
        {"conversas": conversas},
    )


@login_required
@require_POST
def conversation_create(request):
    """Cria uma nova conversa no canal Web e redireciona para ela."""
    conversa = Conversation.objects.create(
        user=request.user, channel=Conversation.Channel.WEB
    )
    return redirect("conversations:conversation_detail", pk=conversa.pk)


@login_required
def conversation_detail(request, pk):
    """Exibe as mensagens de uma conversa do próprio usuário (RN05)."""
    conversa = get_object_or_404(Conversation, pk=pk, user=request.user)
    mensagens = _mensagens_prontas(conversa)
    return render(
        request,
        "conversations/conversation_detail.html",
        {"conversa": conversa, "mensagens": mensagens},
    )


@login_required
@require_POST
def message_send(request, pk):
    """Processa a pergunta pelo pipeline RAG e devolve as mensagens.

    O pipeline grava a pergunta do cliente (RN09) e a resposta com as
    fontes auditadas — mesma função usada pelo canal Telegram (RN06).
    """
    conversa = get_object_or_404(Conversation, pk=pk, user=request.user)

    # Limite de mensagens por minuto (issue #27): proteção contra abuso,
    # recusada antes de qualquer processamento.
    aviso_limite = aviso_de_limite(request.user)
    if aviso_limite:
        messages.warning(request, aviso_limite)
        return _resposta_lista_ou_redirect(request, conversa)

    content = (request.POST.get("content") or "").strip()

    # Tamanho máximo da pergunta (issue #49): recusa antes do pipeline,
    # sem gravar nada e sem gastar chamada de busca/LLM.
    if len(content) > settings.CHAT_MAX_MESSAGE_CHARS:
        messages.warning(
            request,
            f"Sua pergunta é muito longa. O limite é de "
            f"{settings.CHAT_MAX_MESSAGE_CHARS} caracteres.",
        )
        return _resposta_lista_ou_redirect(request, conversa)

    if content:
        answer_question(content, conversa)

    return _resposta_lista_ou_redirect(request, conversa)


def _resposta_lista_ou_redirect(request, conversa):
    """Parcial da lista para o HTMX; redirect no POST tradicional (padrão do chat)."""
    if request.headers.get("HX-Request"):
        return _render_message_list(request, conversa)
    return redirect("conversations:conversation_detail", pk=conversa.pk)


@login_required
@require_GET
def message_list(request, pk):
    """Devolve só a lista de mensagens, para recarregar o histórico via HTMX.

    Filtra por ``request.user``: conversa de outro cliente responde 404 (RN05).
    """
    conversa = get_object_or_404(Conversation, pk=pk, user=request.user)
    return _render_message_list(request, conversa)


def _mensagens_prontas(conversa):
    """Mensagens com fontes (RN09) e avaliações prontas para o template.

    O template acessa ``retrievals`` e ``feedbacks`` por mensagem; sem o
    prefetch isso vira N+1 (issue #50). O ``select_related`` evita uma
    consulta por mensagem ao checar o dono no template (RN05).
    """
    return (
        conversa.messages.select_related("conversation").prefetch_related(
            Prefetch(
                "retrievals",
                queryset=Retrieval.objects.select_related(
                    "chunk__document"
                ).order_by("-similarity"),
            ),
            "feedbacks",
        )
    )


def _render_message_list(request, conversa):
    """Renderiza o partial com as mensagens da conversa."""
    return render(
        request,
        "conversations/partials/message_list.html",
        {"mensagens": _mensagens_prontas(conversa)},
    )


@administrador_required
def admin_conversation_list(request):
    """Lista atendimentos realizados com filtro por canal e busca (US21)."""
    busca = request.GET.get("q", "").strip()
    canal = request.GET.get("canal", "").strip()

    conversas = (
        Conversation.objects.select_related("user")
        .annotate(
            total_mensagens=Count("messages", distinct=True),
            total_feedbacks=Count("messages__feedbacks", distinct=True),
        )
        .order_by("-created_at")
    )

    if busca:
        conversas = conversas.filter(
            Q(user__name__icontains=busca)
            | Q(user__username__icontains=busca)
            | Q(user__email__icontains=busca)
            | Q(messages__content__icontains=busca)
        ).distinct()

    if canal in Conversation.Channel.values:
        conversas = conversas.filter(channel=canal)

    contexto = {
        "conversas": conversas,
        "canais": Conversation.Channel.choices,
        "busca": busca,
        "canal_selecionado": canal,
    }

    if request.headers.get("HX-Request"):
        return render(
            request,
            "dashboard/partials/conversation_list_items.html",
            contexto,
        )

    return render(request, "dashboard/conversation_list.html", contexto)


@administrador_required
def admin_conversation_detail(request, pk):
    """Exibe o histórico completo de um atendimento, fontes (RN09) e feedbacks."""
    mensagens_qs = (
        Message.objects.order_by("created_at")
        .prefetch_related(
            Prefetch(
                "retrievals",
                queryset=Retrieval.objects.select_related("chunk__document").order_by(
                    "-similarity"
                ),
            ),
            Prefetch(
                "feedbacks",
                queryset=Feedback.objects.order_by("pk"),
            ),
        )
    )
    conversa = get_object_or_404(
        Conversation.objects.select_related("user").prefetch_related(
            Prefetch("messages", queryset=mensagens_qs)
        ),
        pk=pk,
    )

    return render(
        request,
        "dashboard/conversation_detail.html",
        {
            "conversa": conversa,
            "mensagens": conversa.messages.all(),
        },
    )
