"""Tratamento de comandos e atualizações recebidas do Telegram (Sprint 05)."""

import logging

from django.conf import settings

from apps.telegram import client

logger = logging.getLogger(__name__)

DEFAULT_WELCOME_MESSAGE = (
    "Olá! Bem-vindo à Nexus Atendimento.\n\n"
    "Sou a assistente virtual de atendimento ao cliente. "
    "Envie sua dúvida sobre nossos produtos, serviços, entregas, "
    "garantia ou políticas que terei prazer em ajudar!"
)


def get_welcome_message() -> str:
    """Retorna a mensagem de boas-vindas configurada ou o padrão do código."""
    configured = getattr(settings, "TELEGRAM_WELCOME_MESSAGE", "").strip()
    return configured or DEFAULT_WELCOME_MESSAGE


def is_start_command(text: str) -> bool:
    """Identifica se o texto recebido é o comando `/start` (com ou sem @bot/parâmetros)."""
    if not text:
        return False
    first_token = text.strip().split()[0].lower()
    return first_token == "/start" or first_token.startswith("/start@")


def handle_update(update: dict) -> bool:
    """Processa um update recebido do Telegram.

    Na issue #17 (US06), trata o comando `/start` enviando a mensagem de
    boas-vindas. O encaminhamento das demais mensagens para o pipeline RAG
    será integrado nas próximas issues da Sprint 05.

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

    if chat_id is None or not isinstance(text, str):
        return False

    if is_start_command(text):
        client.send_message(chat_id=chat_id, text=get_welcome_message())
        logger.info("Mensagem de boas-vindas (/start) enviada para chat_id=%s.", chat_id)
        return True

    return False
