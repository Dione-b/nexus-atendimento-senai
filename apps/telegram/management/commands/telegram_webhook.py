"""Comando de gestão do webhook do Telegram (issue #53).

Registra, consulta e remove o webhook na API do Bot do Telegram:

    python manage.py telegram_webhook set      # setWebhook  (URL + secret_token)
    python manage.py telegram_webhook info     # getWebhookInfo
    python manage.py telegram_webhook delete   # deleteWebhook

A URL usada é a de ``TELEGRAM_WEBHOOK_URL`` (`.env`); se estiver vazia, o
comando descobre a URL do túnel ngrok pela API local do agente (porta 4040).
As chamadas à Bot API reutilizam ``apps.telegram.client`` (issue #17), que
lê a base URL das settings e remove o token das mensagens de erro (RN08).
"""

import json

import requests
from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.urls import reverse

from apps.telegram.client import (
    TelegramAPIError,
    TelegramConfigError,
    call_api,
    get_token,
)

# API local do agente ngrok (exposta apenas em 127.0.0.1 pelo docker-compose).
NGROK_API_URL = "http://127.0.0.1:4040/api/tunnels"

# Tempo máximo da consulta ao túnel, em segundos (RNF Confiabilidade).
TUNEL_TIMEOUT = 5


class Command(BaseCommand):
    help = "Registra, consulta ou remove o webhook do Telegram (API do Bot)."

    def add_arguments(self, parser):
        parser.add_argument(
            "acao",
            choices=("set", "info", "delete"),
            help="set = registrar, info = consultar status, delete = remover.",
        )

    def handle(self, *args, **options):
        try:
            get_token()  # Falha cedo e clara se TELEGRAM_BOT_TOKEN estiver vazio.
            acao = options["acao"]
            if acao == "set":
                self._set()
            elif acao == "info":
                self._info()
            else:
                self._delete()
        except (TelegramConfigError, TelegramAPIError) as exc:
            # As mensagens do client.py já chegam sem o token (RN08).
            raise CommandError(str(exc)) from None

    def _set(self):
        """Registra o webhook com a URL do túnel e o segredo compartilhado."""
        if not settings.TELEGRAM_WEBHOOK_SECRET:
            raise CommandError(
                "TELEGRAM_WEBHOOK_SECRET não configurado: o endpoint exige o "
                "cabeçalho X-Telegram-Bot-Api-Secret-Token."
            )
        url = settings.TELEGRAM_WEBHOOK_URL or (
            f"{self._tunel_url()}{reverse('telegram_webhook')}"
        )
        call_api(
            "setWebhook",
            payload={"url": url, "secret_token": settings.TELEGRAM_WEBHOOK_SECRET},
        )
        self.stdout.write(self.style.SUCCESS(f"Webhook registrado em {url}"))

    def _info(self):
        """Exibe o status do webhook registrado (getWebhookInfo)."""
        info = call_api("getWebhookInfo") or {}
        self.stdout.write(json.dumps(info, ensure_ascii=False, indent=2, default=str))

    def _delete(self):
        """Remove o registro do webhook (deleteWebhook)."""
        call_api("deleteWebhook")
        self.stdout.write(self.style.SUCCESS("Webhook removido."))

    def _tunel_url(self):
        """URL pública do túnel ngrok, descoberta pela API local (porta 4040)."""
        try:
            resposta = requests.get(NGROK_API_URL, timeout=TUNEL_TIMEOUT)
            tunel = resposta.json().get("tunnels", [])
        except (requests.RequestException, ValueError, AttributeError):
            raise CommandError(
                "Não foi possível consultar o túnel ngrok. Suba o túnel com "
                "`docker compose --profile tooling up -d` ou defina "
                "TELEGRAM_WEBHOOK_URL no .env."
            ) from None

        urls = [
            item.get("public_url", "")
            for item in tunel
            if isinstance(item, dict)
        ]
        https = [item for item in urls if item.startswith("https://")]
        if not https:
            raise CommandError(
                "Nenhum túnel https ativo no ngrok. Aguarde o túnel subir ou "
                "defina TELEGRAM_WEBHOOK_URL no .env."
            )
        return https[0]
