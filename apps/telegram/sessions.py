"""Gerenciamento de sessões e contexto de conversa do Telegram (issue #19).

Responsabilidades:
- mapear cada usuário do Telegram (``from.id`` / ``chat.id``) para um ``User``
  isolado da plataforma (RN05);
- manter uma ``Conversation`` ativa (canal ``telegram``) por ``chat.id`` (US08);
- encerrar sessões inativas após ``TELEGRAM_SESSION_TIMEOUT_MINUTES``;
- iniciar nova conversa limpa ao comando ``/novo`` (US09);
- recuperar histórico recente da conversa ativa do próprio usuário (``/historico``).
"""

from __future__ import annotations

import logging
from datetime import timedelta

from django.conf import settings
from django.contrib.auth import get_user_model
from django.db import transaction
from django.utils import timezone

from apps.conversations.models import Conversation, Message
from apps.telegram.models import TelegramSession

logger = logging.getLogger(__name__)


def get_session_timeout_minutes() -> int:
    """Tempo limite de inatividade da sessão em minutos (configurável via .env)."""
    return int(getattr(settings, "TELEGRAM_SESSION_TIMEOUT_MINUTES", 30))


def get_history_max_messages() -> int:
    """Quantidade máxima de mensagens exibidas no comando /historico."""
    return int(getattr(settings, "TELEGRAM_HISTORY_MAX_MESSAGES", 10))


def _build_display_name(user_key: int, telegram_user: dict | None) -> str:
    """Monta o nome amigável do cliente a partir dos metadados do Telegram."""
    if isinstance(telegram_user, dict):
        first = str(telegram_user.get("first_name") or "").strip()
        last = str(telegram_user.get("last_name") or "").strip()
        full_name = f"{first} {last}".strip()
        if full_name:
            return full_name[:150]
        username = str(telegram_user.get("username") or "").strip()
        if username:
            return f"@{username}"[:150]
    return f"Telegram {user_key}"


def _extract_telegram_user_id(chat_id: int, telegram_user: dict | None) -> int:
    """Extrai um identificador estável do usuário do Telegram."""
    if isinstance(telegram_user, dict) and isinstance(telegram_user.get("id"), int):
        return telegram_user["id"]
    return int(chat_id)


def get_or_create_telegram_user(
    chat_id: int, telegram_user: dict | None = None
):
    """Obtém ou cria o ``User`` local correspondente ao cliente do Telegram (RN05)."""
    User = get_user_model()

    # Identidade única entre canais (issue #27): chat já vinculado a uma
    # conta Web resolve para ela — mesma pessoa nos dois canais (RN05).
    vinculado = User.objects.filter(telegram_chat_id=chat_id).first()
    if vinculado:
        return vinculado

    user_key = _extract_telegram_user_id(chat_id, telegram_user)
    username = f"telegram_{user_key}"
    email = f"telegram_{user_key}@telegram.nexus.local"
    display_name = _build_display_name(user_key, telegram_user)

    user, created = User.objects.get_or_create(
        username=username,
        defaults={
            "email": email,
            "name": display_name,
            "role": User.Role.CLIENTE,
        },
    )
    if created:
        user.set_unusable_password()
        user.save(update_fields=["password"])
        logger.info("Usuário Telegram criado: username=%s chat_id=%s", username, chat_id)
    return user


def vincular_por_codigo(
    chat_id: int, codigo: str, telegram_user: dict | None = None
):
    """Vincula o chat à conta dono do código de vínculo (issue #27).

    Devolve o usuário vinculado ou ``None`` para código inválido.

    - um chat pertence a um só cliente: um vínculo anterior é liberado;
    - conversas e sessões do placeholder ``telegram_<id>`` passam para a
      conta real, preservando o histórico (RN05);
    - nada de dado sensível é exposto: só o chat ID é gravado (RNF).
    """
    # Import local: o módulo accounts não depende do telegram (sem ciclo).
    from apps.accounts import vinculo

    usuario = vinculo.usuario_por_codigo(codigo)
    if usuario is None:
        return None

    with transaction.atomic():
        # Unicidade (RN05): nenhum outro usuário pode manter este chat.
        User = get_user_model()
        User.objects.filter(telegram_chat_id=chat_id).exclude(
            pk=usuario.pk
        ).update(telegram_chat_id=None)

        usuario.telegram_chat_id = chat_id
        usuario.save(update_fields=["telegram_chat_id"])

        # Assume o histórico do placeholder criado antes do vínculo.
        user_key = _extract_telegram_user_id(chat_id, telegram_user)
        placeholder = (
            User.objects.filter(username=f"telegram_{user_key}")
            .exclude(pk=usuario.pk)
            .first()
        )
        if placeholder:
            Conversation.objects.filter(user=placeholder).update(user=usuario)
            TelegramSession.objects.filter(user=placeholder).update(user=usuario)
            placeholder.is_active = False
            placeholder.save(update_fields=["is_active"])
            logger.info(
                "Histórico do placeholder transferido: placeholder=%s conta=%s",
                placeholder.pk,
                usuario.pk,
            )

    logger.info("Chat do Telegram vinculado: chat_id=%s usuario=%s", chat_id, usuario.pk)
    return usuario


def close_expired_sessions(*, now=None, timeout_minutes: int | None = None) -> int:
    """Encerra todas as sessões ativas que ultrapassaram o limite de inatividade."""
    reference = now or timezone.now()
    limit = (
        get_session_timeout_minutes()
        if timeout_minutes is None
        else timeout_minutes
    )
    cutoff = reference - timedelta(minutes=limit)
    closed = TelegramSession.objects.filter(
        is_active=True,
        last_activity_at__lt=cutoff,
    ).update(is_active=False, closed_at=reference)
    if closed:
        logger.info("Sessões Telegram encerradas por inatividade: %s", closed)
    return closed


def get_active_session(chat_id: int, *, now=None) -> TelegramSession | None:
    """Retorna a sessão ativa do ``chat_id``, encerrando-a caso tenha expirado."""
    reference = now or timezone.now()
    session = (
        TelegramSession.objects.select_related("conversation", "user")
        .filter(chat_id=chat_id, is_active=True)
        .first()
    )
    if session is None:
        return None

    if session.is_expired(timeout_minutes=get_session_timeout_minutes(), now=reference):
        session.close(now=reference)
        logger.info(
            "Sessão Telegram expirada por inatividade: session_id=%s chat_id=%s",
            session.pk,
            chat_id,
        )
        return None

    return session


@transaction.atomic
def start_new_session(
    chat_id: int,
    telegram_user: dict | None = None,
    *,
    now=None,
) -> TelegramSession:
    """Encerra a sessão ativa do ``chat_id`` (se houver) e inicia uma nova conversa (US09)."""
    reference = now or timezone.now()
    TelegramSession.objects.filter(chat_id=chat_id, is_active=True).update(
        is_active=False,
        closed_at=reference,
    )

    user = get_or_create_telegram_user(chat_id, telegram_user)
    telegram_user_id = _extract_telegram_user_id(chat_id, telegram_user)
    conversation = Conversation.objects.create(
        user=user,
        channel=Conversation.Channel.TELEGRAM,
    )
    session = TelegramSession.objects.create(
        chat_id=chat_id,
        telegram_user_id=telegram_user_id,
        user=user,
        conversation=conversation,
        is_active=True,
        last_activity_at=reference,
    )
    logger.info(
        "Nova sessão Telegram iniciada: session_id=%s conversation_id=%s chat_id=%s",
        session.pk,
        conversation.pk,
        chat_id,
    )
    return session


@transaction.atomic
def get_or_create_active_session(
    chat_id: int,
    telegram_user: dict | None = None,
    *,
    now=None,
) -> tuple[TelegramSession, bool]:
    """Obtém a sessão ativa do ``chat_id`` ou cria uma nova se não houver/tiver expirado.

    Retorna ``(session, created)`` onde ``created`` é True quando uma nova
    conversa foi iniciada (primeira interação ou após expiração por inatividade).
    """
    reference = now or timezone.now()
    session = get_active_session(chat_id, now=reference)
    if session is not None:
        session.touch(now=reference)
        return session, False

    return start_new_session(chat_id, telegram_user, now=reference), True


def get_recent_history(
    chat_id: int,
    *,
    limit: int | None = None,
    now=None,
) -> list[Message]:
    """Retorna as mensagens recentes da conversa ativa do ``chat_id`` (RN05)."""
    session = get_active_session(chat_id, now=now)
    if session is None:
        return []

    max_messages = get_history_max_messages() if limit is None else max(1, limit)
    recent_desc = list(
        session.conversation.messages.order_by("-created_at", "-pk")[:max_messages]
    )
    recent_desc.reverse()
    return recent_desc
