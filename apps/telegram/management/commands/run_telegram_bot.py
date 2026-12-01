"""Comando Django para validar e executar o bot do Telegram via long polling.

Uso:
    python manage.py run_telegram_bot --check   # valida o token via getMe
    python manage.py run_telegram_bot           # inicia escuta de mensagens (/start)
    python manage.py run_telegram_bot --once    # processa um único lote e encerra
"""

import logging
import time

from django.core.management.base import BaseCommand, CommandError

from apps.telegram import client, handlers

logger = logging.getLogger(__name__)


class Command(BaseCommand):
    """Inicia o bot do Telegram (US06 — Sprint 05, issue #17)."""

    help = "Valida a configuração ou inicia o bot do Telegram em modo long polling."

    def add_arguments(self, parser):
        parser.add_argument(
            "--check",
            action="store_true",
            help="Apenas valida o TELEGRAM_BOT_TOKEN chamando getMe e encerra.",
        )
        parser.add_argument(
            "--once",
            action="store_true",
            help="Executa um único ciclo de getUpdates (sem loop contínuo) e encerra.",
        )

    def handle(self, *args, **options):
        try:
            bot_info = client.get_me()
        except (client.TelegramConfigError, client.TelegramAPIError) as exc:
            raise CommandError(str(exc)) from exc

        username = bot_info.get("username", "desconhecido")
        first_name = bot_info.get("first_name", "Bot")
        self.stdout.write(
            self.style.SUCCESS(
                f"Bot do Telegram conectado com sucesso: {first_name} (@{username})."
            )
        )

        if options["check"]:
            return

        self.stdout.write("Aguardando mensagens (pressione Ctrl+C para encerrar)...")
        offset = None
        polling_timeout = 0 if options["once"] else None

        try:
            while True:
                try:
                    updates = client.get_updates(offset=offset, timeout=polling_timeout)
                except client.TelegramAPIError as exc:
                    logger.warning("Erro ao consultar atualizações do Telegram: %s", exc)
                    if options["once"]:
                        raise CommandError(str(exc)) from exc
                    time.sleep(3)
                    continue

                for update in updates:
                    update_id = update.get("update_id")
                    if isinstance(update_id, int):
                        offset = update_id + 1
                    try:
                        handlers.handle_update(update)
                    except client.TelegramAPIError as exc:
                        logger.error(
                            "Falha ao processar update_id=%s: %s", update_id, exc
                        )

                if options["once"]:
                    break
        except KeyboardInterrupt:
            self.stdout.write("\nBot do Telegram encerrado.")
