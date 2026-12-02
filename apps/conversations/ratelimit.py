"""Limite de mensagens por usuário no chat Web (issue #27 — RNF Segurança).

Conta quantas mensagens cada usuário enviou na janela corrente de 60
segundos, usando o cache do Django (sem dependência nova). Limite 0
desativa a proteção (CHAT_RATE_LIMIT_PER_MINUTE).

O contador é por processo/instância do cache — suficiente para o MVP;
em produção multi-processo, troque o backend do cache por um compartilhado
(ex.: Redis) mantendo esta mesma função.
"""

from __future__ import annotations

import time

from django.conf import settings
from django.core.cache import cache

# Vida do contador: cobre a janela atual e a seguinte (fuso de bordas).
TTL_SEGUNDOS = 120

AVISO = (
    "Você enviou muitas mensagens em seguida. "
    "Aguarde um minuto e tente novamente."
)


def aviso_de_limite(usuario) -> str | None:
    """Registra o envio e devolve o aviso quando o limite é ultrapassado.

    Retorna ``None`` enquanto o usuário estiver dentro do limite.
    """
    limite = settings.CHAT_RATE_LIMIT_PER_MINUTE
    if limite <= 0 or usuario is None or not usuario.is_authenticated:
        return None

    janela = int(time.time() // 60)
    chave = f"chat-msg:{usuario.pk}:{janela}"
    contador = cache.get(chave, 0) + 1
    cache.set(chave, contador, timeout=TTL_SEGUNDOS)

    if contador > limite:
        return AVISO
    return None
