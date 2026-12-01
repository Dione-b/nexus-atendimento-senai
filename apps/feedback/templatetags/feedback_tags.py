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
