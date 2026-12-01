"""Guardrails: validação de entradas, bloqueio de Prompt Injection e
proteção de informações sensíveis (RN08, RN10)."""

from __future__ import annotations

import html


def as_untrusted_data(text: str) -> str:
    """Prepara um texto de documento para entrar no prompt como dado (RN10).

    O contexto vai ao LLM delimitado por tags (``<contexto>``/``<documento>``).
    Escapar ``<``, ``>`` e ``&`` impede que um documento feche essas tags ou
    crie tags falsas para "sair" do bloco de dados e se passar por instrução.
    """
    return html.escape(str(text or ""), quote=False)
