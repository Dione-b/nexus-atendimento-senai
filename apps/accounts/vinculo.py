"""Código de vínculo entre a conta Web e o chat do Telegram (issue #27).

Fluxo (decisão registrada em docs/decisoes.md, item 1.11):
1. o cliente faz login no site e vê seu código em ``/conta/``;
2. no Telegram ele envia ``/vincular <código>``;
3. o chat passa a ser resolvido para a mesma conta (identidade única,
   RN05) — sem expor dados sensíveis: o código é aleatório, curto e
   revogável (gerar um novo invalida o anterior).

O código **não é senha**: ele apenas conecta o canal ao dono da conta e
não dá acesso a nenhuma área (RNF Privacidade — minimização).
"""

from __future__ import annotations

import logging
import secrets

from django.db import IntegrityError

from .models import User

logger = logging.getLogger(__name__)

# Alfabeto sem caracteres ambiguos (sem 0/O, sem 1/I/L) para o cliente
# digitar no Telegram sem erro.
ALFABETO = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"
TAMANHO = 8


def _novo_codigo() -> str:
    """Gera um código curto e legível (31^8 combinações)."""
    return "".join(secrets.choice(ALFABETO) for _ in range(TAMANHO))


def _gerar_para(usuario: User) -> str:
    """Grava um código novo para o usuário, repetindo em caso de colisão."""
    for _tentativa in range(5):
        codigo = _novo_codigo()
        try:
            usuario.telegram_link_code = codigo
            usuario.save(update_fields=["telegram_link_code"])
        except IntegrityError:  # código já usado por outro usuário
            continue
        logger.info("Código de vínculo gerado: usuario=%s", usuario.pk)
        return codigo
    raise RuntimeError("Não foi possível gerar um código de vínculo único.")


def obter_codigo(usuario: User) -> str:
    """Devolve o código do usuário, gerando um na primeira vez."""
    if usuario.telegram_link_code:
        return usuario.telegram_link_code
    return _gerar_para(usuario)


def regenerar_codigo(usuario: User) -> str:
    """Gera um novo código, invalidando o anterior (revogação simples)."""
    return _gerar_para(usuario)


def usuario_por_codigo(codigo: str) -> User | None:
    """Localiza o usuário dono do código (None se não existir)."""
    codigo = (codigo or "").strip().upper()
    if not codigo:
        return None
    return User.objects.filter(
        telegram_link_code=codigo, is_active=True
    ).first()
