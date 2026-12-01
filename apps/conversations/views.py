"""Views do app conversations (consulta de atendimentos no painel — US21).

Todas as views administrativas exigem o papel ``administrador`` (RN01).
"""

from django.db.models import Count, Prefetch, Q
from django.shortcuts import get_object_or_404, render

from apps.accounts.permissions import administrador_required
from apps.feedback.models import Feedback
from apps.rag.models import Retrieval

from .models import Conversation, Message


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
