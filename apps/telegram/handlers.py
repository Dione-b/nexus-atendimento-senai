"""Tratamento de comandos e atualizações recebidas do Telegram (Sprint 05).

- Issue #17 (US06): comando ``/start`` com mensagem de boas-vindas.
- Issue #19 (US08, US09, RN05): manutenção da conversa ativa por ``chat.id``,
  comandos ``/novo`` e ``/historico``, encerramento de sessões inativas e
  reutilização do pipeline RAG (RN06) com histórico recente da conversa.
"""

from __future__ import annotations

import logging

from django.conf import settings

from apps.conversations.models import Message
from apps.rag import pipeline
from apps.telegram import client, sessions

logger = logging.getLogger(__name__)

TELEGRAM_MAX_MESSAGE_LENGTH = 4096
HISTORY_ITEM_MAX_CHARS = 300

DEFAULT_WELCOME_MESSAGE = (
    "Olá! Bem-vindo à Nexus Atendimento.\n\n"
    "Sou a assistente virtual de atendimento ao cliente. "
    "Envie sua dúvida sobre nossos produtos, serviços, entregas, "
    "garantia ou políticas que terei prazer em ajudar!"
)

NEW_CONVERSATION_MESSAGE = (
    "Nova conversa iniciada! O histórico anterior foi encerrado.\n\n"
    "Como posso ajudar você agora?"
)

EMPTY_HISTORY_MESSAGE = (
    "Você ainda não possui histórico de mensagens nesta conversa. "
    "Envie sua dúvida para começar!"
)

UNKNOWN_COMMAND_MESSAGE = (
    "Comando não reconhecido. Use /novo para iniciar uma nova conversa, "
    "/historico para consultar suas mensagens recentes ou envie sua dúvida diretamente."
)

LINK_USAGE_MESSAGE = (
    "Envie /vincular <código> para conectar esta conversa à sua conta Nexus.\n"
    "Seu código fica em “Minha conta” no site."
)

LINK_INVALID_MESSAGE = (
    "Código inválido. Confira o código em “Minha conta” e envie novamente."
)

LINK_SUCCESS_MESSAGE = (
    "Conta vinculada! A partir de agora este chat usa o seu perfil Nexus "
    "e o histórico continua junto."
)

LINK_PRIVATE_ONLY_MESSAGE = (
    "O vínculo só pode ser feito em conversa privada com o bot."
)


def get_welcome_message() -> str:
    """Retorna a mensagem de boas-vindas configurada ou o padrão do código."""
    configured = getattr(settings, "TELEGRAM_WELCOME_MESSAGE", "").strip()
    return configured or DEFAULT_WELCOME_MESSAGE


def _is_command(text: str, command: str) -> bool:
    """Identifica se o texto inicia com ``command`` (com ou sem @bot/parâmetros)."""
    if not text:
        return False
    tokens = text.strip().split()
    if not tokens:
        return False
    first_token = tokens[0].lower()
    return first_token == command or first_token.startswith(f"{command}@")


def is_start_command(text: str) -> bool:
    """Identifica o comando ``/start``."""
    return _is_command(text, "/start")


def is_new_command(text: str) -> bool:
    """Identifica o comando ``/novo`` (iniciar nova conversa — US09)."""
    return _is_command(text, "/novo")


def is_history_command(text: str) -> bool:
    """Identifica o comando ``/historico`` (consultar histórico recente)."""
    return _is_command(text, "/historico")


def is_link_command(text: str) -> bool:
    """Identifica o comando ``/vincular`` (ligar o chat à conta — issue #27)."""
    return _is_command(text, "/vincular")


def _truncate(text: str, limit: int) -> str:
    """Limita o tamanho do texto com reticências, sem ultrapassar ``limit``."""
    if len(text) <= limit:
        return text
    if limit <= 3:
        return text[:limit]
    return f"{text[: limit - 3].rstrip()}..."


def format_history(messages: list[Message]) -> str:
    """Formata o histórico recente da conversa ativa para exibição no Telegram."""
    if not messages:
        return EMPTY_HISTORY_MESSAGE

    lines = ["Histórico recente da sua conversa:"]
    for message in messages:
        speaker = "Você" if message.role == Message.Role.USER else "Assistente"
        snippet = _truncate((message.content or "").strip(), HISTORY_ITEM_MAX_CHARS)
        lines.append(f"- {speaker}: {snippet}")

    return _truncate("\n".join(lines), TELEGRAM_MAX_MESSAGE_LENGTH)


def format_pipeline_reply(result: pipeline.PipelineResult) -> str:
    """Monta a resposta do pipeline RAG para o Telegram, com as fontes (US16)."""
    body = (result.text or "").strip()
    if not result.sources:
        return _truncate(body, TELEGRAM_MAX_MESSAGE_LENGTH)

    source_lines = []
    seen_documents: set[str] = set()
    for index, source in enumerate(result.sources, start=1):
        document_name = (source.document or "").strip()
        if not document_name or document_name in seen_documents:
            continue
        seen_documents.add(document_name)
        source_lines.append(f"[Fonte {index}] {document_name}")

    if not source_lines:
        return _truncate(body, TELEGRAM_MAX_MESSAGE_LENGTH)

    formatted = f"{body}\n\nFontes:\n" + "\n".join(source_lines)
    return _truncate(formatted, TELEGRAM_MAX_MESSAGE_LENGTH)


def _vincular(text: str, chat: dict | None, chat_id: int, telegram_user: dict | None) -> str:
    """Processa ``/vincular <código>`` (issue #27 — identidade entre canais).

    Só aceita conversa privada: vincular um grupo ligaria a conta de todo
    mundo a um único cliente.
    """
    if isinstance(chat, dict) and chat.get("type") not in (None, "private"):
        return LINK_PRIVATE_ONLY_MESSAGE

    partes = text.split(maxsplit=1)
    codigo = partes[1].strip() if len(partes) == 2 else ""
    if not codigo:
        return LINK_USAGE_MESSAGE

    usuario = sessions.vincular_por_codigo(chat_id, codigo, telegram_user)
    if usuario is None:
        return LINK_INVALID_MESSAGE
    return LINK_SUCCESS_MESSAGE


def handle_update(update: dict) -> bool:
    """Processa um update recebido do Telegram.

    Comandos suportados:
    - ``/start``: envia a mensagem de boas-vindas (US06).
    - ``/novo``: encerra a sessão atual e inicia nova conversa limpa (US09).
    - ``/historico``: exibe as mensagens recentes da conversa ativa do usuário (RN05).
    - ``/vincular``: liga o chat à conta do site pelo código de "Minha conta"
      — identidade única nos dois canais (issue #27, RN05).
    - Demais mensagens de texto: mantém a sessão ativa por ``chat.id`` (US08) e
      encaminha a pergunta ao pipeline RAG compartilhado (RN06), anexando o
      histórico recente da conversa ao prompt.

    Retorna True quando uma resposta foi enviada e False quando o update foi ignorado.
    """
    if not isinstance(update, dict):
        return False

    message = update.get("message")
    if not isinstance(message, dict):
        return False

    chat = message.get("chat")
    chat_id = chat.get("id") if isinstance(chat, dict) else None
    text = message.get("text")

    if not isinstance(chat_id, int) or isinstance(chat_id, bool) or not isinstance(text, str):
        return False

    clean_text = text.strip()
    if not clean_text:
        return False

    telegram_user = message.get("from") if isinstance(message.get("from"), dict) else None

    if is_start_command(clean_text):
        client.send_message(chat_id=chat_id, text=get_welcome_message())
        logger.info("Mensagem de boas-vindas (/start) enviada para chat_id=%s.", chat_id)
        return True

    if is_new_command(clean_text):
        sessions.start_new_session(chat_id=chat_id, telegram_user=telegram_user)
        client.send_message(chat_id=chat_id, text=NEW_CONVERSATION_MESSAGE)
        logger.info("Nova conversa (/novo) iniciada para chat_id=%s.", chat_id)
        return True

    if is_history_command(clean_text):
        recent_messages = sessions.get_recent_history(chat_id=chat_id)
        client.send_message(chat_id=chat_id, text=format_history(recent_messages))
        logger.info("Histórico (/historico) enviado para chat_id=%s.", chat_id)
        return True

    if is_link_command(clean_text):
        reply = _vincular(clean_text, chat, chat_id, telegram_user)
        client.send_message(chat_id=chat_id, text=reply)
        logger.info("Comando /vincular processado para chat_id=%s.", chat_id)
        return True

    if clean_text.startswith("/"):
        client.send_message(chat_id=chat_id, text=UNKNOWN_COMMAND_MESSAGE)
        logger.info("Comando não reconhecido recebido de chat_id=%s.", chat_id)
        return True

    session, _ = sessions.get_or_create_active_session(
        chat_id=chat_id,
        telegram_user=telegram_user,
    )
    result = pipeline.answer_question(clean_text, session.conversation)
    reply_text = format_pipeline_reply(result)
    client.send_message(chat_id=chat_id, text=reply_text)
    logger.info(
        "Resposta RAG enviada para chat_id=%s conversation_id=%s.",
        chat_id,
        session.conversation_id,
    )
    return True
