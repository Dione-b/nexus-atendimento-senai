"""Template tags do app feedback."""

from django import template

from ..forms import FeedbackForm

register = template.Library()


@register.simple_tag
def feedback_form(mensagem):
    """Formulário (desalocado) para avaliar a resposta informada.

    Permite que ``partials/message.html`` monte o formulário sem depender
    de uma variável ``form`` no contexto da view que o renderiza.
    """
    return FeedbackForm()


@register.simple_tag
def avaliacao_existente(mensagem):
    """Avaliação já registrada para a resposta (US05), se houver.

    Há no máximo uma avaliação por mensagem (RN05/US23), então basta a
    primeira. Usa o prefetch de ``feedbacks`` feito pela view — sem
    consultas extras por mensagem.
    """
    return next(iter(mensagem.feedbacks.all()), None)
