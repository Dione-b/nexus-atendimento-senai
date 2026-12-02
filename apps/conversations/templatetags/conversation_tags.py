"""Tags de template do atendimento Web (issue #13)."""
from django import template
from django.conf import settings

from apps.rag.pipeline import INSUFFICIENT_MESSAGE

register = template.Library()


@register.simple_tag
def mensagem_sem_conhecimento():
    """Texto de "conhecimento insuficiente" (RN04/US17) para o template.

    Usa a mesma regra de ``apps.rag.pipeline._insufficient_message``:
    a variável ``RAG_INSUFFICIENT_MESSAGE`` quando definida, senão o
    texto padrão do projeto. Permite ao template diferenciar
    visualmente a resposta sem fontes suficientes.
    """
    return settings.RAG_INSUFFICIENT_MESSAGE.strip() or INSUFFICIENT_MESSAGE
