"""Cliente HTTP enxuto para a Telegram Bot API (Sprint 05, issue #17).

O token é lido exclusivamente da variável de ambiente `TELEGRAM_BOT_TOKEN`
(via `settings.TELEGRAM_BOT_TOKEN`) e nunca deve ser exposto em logs ou
mensagens de erro (RNF Privacidade e RN08).
"""

import logging

import requests
from django.conf import settings

logger = logging.getLogger(__name__)


class TelegramConfigError(Exception):
    """Erro de configuração do bot (ex.: TELEGRAM_BOT_TOKEN ausente)."""


class TelegramAPIError(Exception):
    """Erro na comunicação com a Telegram Bot API."""


def get_token() -> str:
    """Retorna o token configurado ou levanta TelegramConfigError se vazio."""
    token = getattr(settings, "TELEGRAM_BOT_TOKEN", "").strip()
    if not token:
        raise TelegramConfigError(
            "TELEGRAM_BOT_TOKEN não configurado. Defina a variável no arquivo .env."
        )
    return token


def _sanitize(text: str, token: str) -> str:
    """Remove o token de qualquer mensagem antes de logar ou propagar erro."""
    if not token:
        return text
    return text.replace(token, "[REDACTED]")


def call_api(method: str, payload: dict | None = None, timeout: int | None = None):
    """Executa uma chamada POST na Telegram Bot API e retorna o campo `result`."""
    token = get_token()
    base_url = getattr(settings, "TELEGRAM_API_BASE_URL", "https://api.telegram.org").rstrip("/")
    request_timeout = timeout or getattr(settings, "TELEGRAM_TIMEOUT", 10)
    url = f"{base_url}/bot{token}/{method}"

    try:
        response = requests.post(url, json=payload or {}, timeout=request_timeout)
    except requests.RequestException as exc:
        safe_detail = _sanitize(str(exc), token)
        logger.error("Erro de rede ao chamar Telegram (%s): %s", method, safe_detail)
        raise TelegramAPIError(
            f"Falha de comunicação com a API do Telegram ao executar '{method}'."
        ) from None

    try:
        data = response.json()
    except ValueError:
        logger.error(
            "Resposta inválida (não JSON) do Telegram (%s): HTTP %s",
            method,
            response.status_code,
        )
        raise TelegramAPIError(
            f"Resposta inválida da API do Telegram (HTTP {response.status_code})."
        ) from None

    if not response.ok or not data.get("ok"):
        description = _sanitize(str(data.get("description", "Erro desconhecido")), token)
        logger.error(
            "Erro da API do Telegram (%s): HTTP %s - %s",
            method,
            response.status_code,
            description,
        )
        raise TelegramAPIError(
            f"Erro da API do Telegram em '{method}': {description}"
        )

    return data.get("result")


def get_me() -> dict:
    """Retorna os dados do bot autenticado (útil para validar o token)."""
    return call_api("getMe")


def get_updates(offset: int | None = None, timeout: int | None = None) -> list[dict]:
    """Busca novas atualizações do bot via long polling (`getUpdates`)."""
    polling_timeout = (
        getattr(settings, "TELEGRAM_POLLING_TIMEOUT", 30)
        if timeout is None
        else timeout
    )
    payload: dict = {"timeout": polling_timeout}
    if offset is not None:
        payload["offset"] = offset
    # Margem de 5s no timeout HTTP para aguardar o encerramento do long polling.
    return call_api("getUpdates", payload=payload, timeout=polling_timeout + 5)


def send_message(chat_id: int | str, text: str) -> dict:
    """Envia uma mensagem de texto para um chat do Telegram."""
    return call_api("sendMessage", payload={"chat_id": chat_id, "text": text})
