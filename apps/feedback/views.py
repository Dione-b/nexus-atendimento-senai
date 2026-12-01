"""Views do app feedback (avaliações das respostas — US05/US23)."""

from django.core.exceptions import PermissionDenied
from django.shortcuts import get_object_or_404, render
from django.views.decorators.http import require_POST

from apps.conversations.models import Message

from .forms import FeedbackForm
from .models import Feedback


@require_POST
def avaliar(request, message_id):
    """Registra (ou atualiza) a avaliação do cliente em uma resposta (US05).

    - RN05: só o dono da conversa avalia as mensagens dela. Mensagem de
      outra conversa (ou inexistente) responde 404, sem revelar que existe.
    - Reavaliação atualiza o mesmo registro — nada de duplicar no admin
      (US23).
    - Devolve o próprio formulário parcial, trocado via HTMX sem
      recarregar a página.
    """
    if not request.user.is_authenticated:
        raise PermissionDenied("Acesso restrito a clientes autenticados.")

    mensagem = get_object_or_404(
        Message, pk=message_id, conversation__user=request.user
    )

    form = FeedbackForm(request.POST)
    if form.is_valid():
        Feedback.objects.update_or_create(
            message=mensagem,
            defaults={
                "rating": form.cleaned_data["rating"],
                "comment": form.cleaned_data["comment"],
            },
        )

    return render(
        request,
        "partials/feedback_form.html",
        {
            "mensagem": mensagem,
            "form": form,
            "avaliacao": Feedback.objects.filter(message=mensagem).first(),
        },
    )
