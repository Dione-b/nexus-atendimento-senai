"""Testes da configuração e resposta ao /start do bot do Telegram (issue #17).

Usam ``SimpleTestCase`` com mocks da Telegram Bot API para não depender de
rede nem de banco de dados.
"""

from io import StringIO
from pathlib import Path
from unittest.mock import MagicMock, patch

import requests
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import SimpleTestCase, override_settings

from apps.telegram import client, handlers

RAIZ_PROJETO = Path(__file__).resolve().parent.parent


class TelegramConfigFilesTestCase(SimpleTestCase):
    """Garante que o token é configurado apenas via ambiente e não versionado."""

    def test_env_example_declara_telegram_bot_token_vazio(self):
        conteudo = (RAIZ_PROJETO / ".env.example").read_text(encoding="utf-8")
        linhas = [linha.strip() for linha in conteudo.splitlines()]
        self.assertIn("TELEGRAM_BOT_TOKEN=", linhas)

    def test_gitignore_ignora_env(self):
        conteudo = (RAIZ_PROJETO / ".gitignore").read_text(encoding="utf-8")
        linhas = [linha.strip() for linha in conteudo.splitlines()]
        self.assertIn(".env", linhas)

    def test_documentacao_telegram_existe(self):
        doc = RAIZ_PROJETO / "apps" / "telegram" / "README.md"
        self.assertTrue(doc.is_file())
        conteudo = doc.read_text(encoding="utf-8")
        self.assertIn("BotFather", conteudo)
        self.assertIn("TELEGRAM_BOT_TOKEN", conteudo)
        self.assertIn("/start", conteudo)


class TelegramClientTestCase(SimpleTestCase):
    """Testes do cliente HTTP da Telegram Bot API."""

    @override_settings(TELEGRAM_BOT_TOKEN="")
    def test_get_token_vazio_levanta_config_error(self):
        with self.assertRaises(client.TelegramConfigError):
            client.get_token()

    @override_settings(TELEGRAM_BOT_TOKEN="  12345:segredo  ")
    def test_get_token_remove_espacos(self):
        self.assertEqual(client.get_token(), "12345:segredo")

    @override_settings(
        TELEGRAM_BOT_TOKEN="12345:token-super-secreto",
        TELEGRAM_API_BASE_URL="https://api.telegram.org",
        TELEGRAM_TIMEOUT=10,
    )
    @patch("apps.telegram.client.requests.post")
    def test_get_me_sucesso(self, mock_post):
        mock_response = MagicMock()
        mock_response.ok = True
        mock_response.json.return_value = {
            "ok": True,
            "result": {"id": 999, "is_bot": True, "username": "nexus_bot"},
        }
        mock_post.return_value = mock_response

        result = client.get_me()

        self.assertEqual(result["username"], "nexus_bot")
        mock_post.assert_called_once_with(
            "https://api.telegram.org/bot12345:token-super-secreto/getMe",
            json={},
            timeout=10,
        )

    @override_settings(TELEGRAM_BOT_TOKEN="12345:token-super-secreto")
    @patch("apps.telegram.client.requests.post")
    def test_erro_rede_nao_vaza_token_na_excecao_nem_no_log(self, mock_post):
        mock_post.side_effect = requests.ConnectionError(
            "Falha ao conectar em https://api.telegram.org/bot12345:token-super-secreto/getMe"
        )

        with self.assertLogs("apps.telegram.client", level="ERROR") as logs:
            with self.assertRaises(client.TelegramAPIError) as ctx:
                client.get_me()

        self.assertNotIn("token-super-secreto", str(ctx.exception))
        for linha in logs.output:
            self.assertNotIn("token-super-secreto", linha)

    @override_settings(TELEGRAM_BOT_TOKEN="12345:token-super-secreto")
    @patch("apps.telegram.client.requests.post")
    def test_resposta_ok_false_levanta_api_error(self, mock_post):
        mock_response = MagicMock()
        mock_response.ok = False
        mock_response.status_code = 401
        mock_response.json.return_value = {
            "ok": False,
            "description": "Unauthorized",
        }
        mock_post.return_value = mock_response

        with self.assertLogs("apps.telegram.client", level="ERROR"):
            with self.assertRaises(client.TelegramAPIError) as ctx:
                client.get_me()

        self.assertIn("Unauthorized", str(ctx.exception))


class TelegramStartHandlerTestCase(SimpleTestCase):
    """Testes do reconhecimento e resposta ao comando /start."""

    def test_is_start_command_reconhece_variacoes_validas(self):
        self.assertTrue(handlers.is_start_command("/start"))
        self.assertTrue(handlers.is_start_command("  /start  "))
        self.assertTrue(handlers.is_start_command("/START"))
        self.assertTrue(handlers.is_start_command("/start@nexus_bot"))
        self.assertTrue(handlers.is_start_command("/start origem_site"))

    def test_is_start_command_rejeita_outros_textos(self):
        self.assertFalse(handlers.is_start_command(""))
        self.assertFalse(handlers.is_start_command("olá"))
        self.assertFalse(handlers.is_start_command("/ajuda"))
        self.assertFalse(handlers.is_start_command("/starter"))

    @override_settings(TELEGRAM_WELCOME_MESSAGE="")
    @patch("apps.telegram.handlers.client.send_message")
    def test_handle_update_responde_start_com_mensagem_padrao(self, mock_send):
        update = {
            "update_id": 100,
            "message": {
                "message_id": 1,
                "chat": {"id": 4242, "type": "private"},
                "text": "/start",
            },
        }

        respondeu = handlers.handle_update(update)

        self.assertTrue(respondeu)
        mock_send.assert_called_once_with(
            chat_id=4242,
            text=handlers.DEFAULT_WELCOME_MESSAGE,
        )

    @override_settings(TELEGRAM_WELCOME_MESSAGE="Boas-vindas personalizadas!")
    @patch("apps.telegram.handlers.client.send_message")
    def test_handle_update_usa_mensagem_configurada_no_env(self, mock_send):
        update = {
            "update_id": 101,
            "message": {
                "chat": {"id": 555},
                "text": "/start@nexus_bot",
            },
        }

        respondeu = handlers.handle_update(update)

        self.assertTrue(respondeu)
        mock_send.assert_called_once_with(
            chat_id=555,
            text="Boas-vindas personalizadas!",
        )

    @patch("apps.telegram.handlers.client.send_message")
    def test_handle_update_ignora_update_invalido_ou_texto_vazio(self, mock_send):
        self.assertFalse(handlers.handle_update({"update_id": 1}))
        self.assertFalse(handlers.handle_update("invalido"))
        self.assertFalse(
            handlers.handle_update(
                {"update_id": 2, "message": {"chat": {"id": 10}, "text": "   "}}
            )
        )
        mock_send.assert_not_called()


class RunTelegramBotCommandTestCase(SimpleTestCase):
    """Testes do management command `run_telegram_bot`."""

    @patch("apps.telegram.management.commands.run_telegram_bot.client.get_me")
    def test_check_valida_bot_e_imprime_username(self, mock_get_me):
        mock_get_me.return_value = {
            "first_name": "Nexus Atendimento",
            "username": "nexus_atendimento_bot",
        }
        out = StringIO()

        call_command("run_telegram_bot", "--check", stdout=out)

        self.assertIn("@nexus_atendimento_bot", out.getvalue())

    @override_settings(TELEGRAM_BOT_TOKEN="")
    def test_check_sem_token_levanta_command_error(self):
        with self.assertRaises(CommandError):
            call_command("run_telegram_bot", "--check")

    @patch("apps.telegram.management.commands.run_telegram_bot.handlers.handle_update")
    @patch("apps.telegram.management.commands.run_telegram_bot.client.get_updates")
    @patch("apps.telegram.management.commands.run_telegram_bot.client.get_me")
    def test_once_processa_um_lote_e_encerra(
        self, mock_get_me, mock_get_updates, mock_handle
    ):
        mock_get_me.return_value = {"first_name": "Nexus", "username": "nexus_bot"}
        update = {
            "update_id": 77,
            "message": {"chat": {"id": 99}, "text": "/start"},
        }
        mock_get_updates.return_value = [update]
        out = StringIO()

        call_command("run_telegram_bot", "--once", stdout=out)

        mock_get_updates.assert_called_once_with(offset=None, timeout=0)
        mock_handle.assert_called_once_with(update)
