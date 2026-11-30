"""Views do app conversations (conversas e mensagens — US02, US04).

Toda view exige autenticação e filtra por ``request.user``, garantindo o
isolamento de conversas entre usuários (RN05).
"""

from django.contrib.auth.decorators import login_required
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from .models import Conversation, Message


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
    mensagens = conversa.messages.all()
    return render(
        request,
        "conversations/conversation_detail.html",
        {"conversa": conversa, "mensagens": mensagens},
    )


@login_required
@require_POST
def message_send(request, pk):
    """Persiste uma mensagem do usuário na conversa (RN05, RN09)."""
    conversa = get_object_or_404(Conversation, pk=pk, user=request.user)
    content = (request.POST.get("content") or "").strip()
    if content:
        Message.objects.create(
            conversation=conversa, role=Message.Role.USER, content=content
        )

    if request.headers.get("HX-Request"):
        mensagens = conversa.messages.all()
        return render(
            request,
            "conversations/partials/message_list.html",
            {"mensagens": mensagens},
        )

    return redirect("conversations:conversation_detail", pk=conversa.pk)
