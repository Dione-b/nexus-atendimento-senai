"""Testes do endpoint do webhook e do comando de gestão (issue #53).

Sem banco de dados (``SimpleTestCase``): o endpoint apenas valida o segredo e
o comando conversa com a API do Telegram por meio de mocks.
"""

import io
import json
from unittest.mock import MagicMock, patch

import requests
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import SimpleTestCase, TestCase, override_settings
from django.urls import reverse

from apps.accounts.models import User
from apps.conversations.models import Conversation
from apps.rag.pipeline import PipelineResult
from apps.telegram import client

URL_WEBHOOK = reverse("telegram_webhook")
TOKEN = "123456:ABC-token-de-teste"
SEGREDO = "segredo-do-webhook"
URL_ESPERADA = "https://abc123.ngrok-free.app/telegram/webhook/"
HEADER = "HTTP_X_TELEGRAM_BOT_API_SECRET_TOKEN"


@override_settings(TELEGRAM_WEBHOOK_SECRET=SEGREDO)
class WebhookEndpointTests(SimpleTestCase):
    """Validação do cabeçalho X-Telegram-Bot-Api-Secret-Token no endpoint."""

    def _post(self, secret=None, body=b'{"update_id": 1}'):
        cabecalhos = {}
        if secret is not None:
            cabecalhos[HEADER] = secret
        return self.client.post(
            URL_WEBHOOK, data=body, content_type="application/json", **cabecalhos
        )

    def test_sem_cabecalho_retorna_403(self):
        self.assertEqual(self._post().status_code, 403)

    def test_secret_incorreto_retorna_403(self):
        self.assertEqual(self._post(secret="errado").status_code, 403)

    def test_secret_correto_retorna_200(self):
        resposta = self._post(secret=SEGREDO)
        self.assertEqual(resposta.status_code, 200)
        self.assertEqual(resposta.json(), {"ok": True})

    def test_get_retorna_405(self):
        self.assertEqual(self.client.get(URL_WEBHOOK).status_code, 405)

    def test_corpo_invalido_retorna_200_para_evitar_loop(self):
        resposta = self._post(secret=SEGREDO, body=b"nao-e-json")
        self.assertEqual(resposta.status_code, 200)

    @override_settings(TELEGRAM_WEBHOOK_SECRET="")
    def test_sem_segredo_configurado_falha_fechada(self):
        self.assertEqual(self._post(secret="").status_code, 500)


@override_settings(
    TELEGRAM_BOT_TOKEN=TOKEN,
    TELEGRAM_WEBHOOK_SECRET=SEGREDO,
    TELEGRAM_WEBHOOK_URL=URL_ESPERADA,
)
class TelegramWebhookCommandTests(SimpleTestCase):
    """Comando `telegram_webhook` (setWebhook, getWebhookInfo, deleteWebhook)."""

    COMANDO = "apps.telegram.management.commands.telegram_webhook"

    def _run(self, acao):
        saida = io.StringIO()
        call_command("telegram_webhook", acao, stdout=saida)
        return saida.getvalue()

    @patch(f"{COMANDO}.call_api")
    def test_set_registra_url_e_secret_token(self, api):
        saida = self._run("set")
        api.assert_called_once_with(
            "setWebhook",
            payload={"url": URL_ESPERADA, "secret_token": SEGREDO},
        )
        self.assertIn(URL_ESPERADA, saida)
        self.assertNotIn(TOKEN, saida)

    @patch(f"{COMANDO}.requests.get")
    @patch(f"{COMANDO}.call_api")
    def test_set_descobre_url_do_tunel_quando_vazia(self, api, get):
        get.return_value = MagicMock(
            json=MagicMock(
                return_value={
                    "tunnels": [
                        {"public_url": "http://abc123.ngrok-free.app"},
                        {"public_url": "https://abc123.ngrok-free.app"},
                    ]
                }
            )
        )
        with override_settings(TELEGRAM_WEBHOOK_URL=""):
            self._run("set")
        payload = api.call_args.kwargs["payload"]
        self.assertEqual(payload["url"], "https://abc123.ngrok-free.app" + URL_WEBHOOK)

    @patch(f"{COMANDO}.call_api")
    def test_set_sem_tunel_orienta_configurar_url(self, api):
        with override_settings(TELEGRAM_WEBHOOK_URL=""):
            with patch(
                f"{self.COMANDO}.requests.get",
                side_effect=requests.RequestException("sem conexão"),
            ):
                with self.assertRaises(CommandError) as contexto:
                    self._run("set")
        self.assertIn("TELEGRAM_WEBHOOK_URL", str(contexto.exception))
        api.assert_not_called()

    @override_settings(TELEGRAM_BOT_TOKEN="")
    def test_sem_token_erro_claro(self):
        with self.assertRaises(CommandError) as contexto:
            self._run("set")
        self.assertIn("TELEGRAM_BOT_TOKEN", str(contexto.exception))

    @override_settings(TELEGRAM_WEBHOOK_SECRET="")
    def test_sem_secret_erro_claro(self):
        with self.assertRaises(CommandError) as contexto:
            self._run("set")
        self.assertIn("TELEGRAM_WEBHOOK_SECRET", str(contexto.exception))

    @patch("apps.telegram.client.requests.post")
    def test_erro_de_rede_nao_expoe_token(self, post):
        # A exceção do requests costuma conter a URL com o token.
        post.side_effect = requests.ConnectionError(f"url /bot{TOKEN}/setWebhook")
        with self.assertRaises(CommandError) as contexto:
            self._run("set")
        self.assertNotIn(TOKEN, str(contexto.exception))

    @patch(f"{COMANDO}.call_api")
    def test_info_exibe_status(self, api):
        api.return_value = {"url": URL_ESPERADA, "pending_update_count": 3}
        saida = self._run("info")
        self.assertIn("pending_update_count", saida)
        self.assertIn(URL_ESPERADA, saida)

    @patch(f"{COMANDO}.call_api")
    def test_delete_remove_webhook(self, api):
        saida = self._run("delete")
        api.assert_called_once_with("deleteWebhook")
        self.assertIn("removido", saida)


@override_settings(TELEGRAM_WEBHOOK_SECRET=SEGREDO)
class WebhookProcessamentoTests(SimpleTestCase):
    """Issue #18: o webhook encaminha a atualização aceita para os handlers."""

    def _post(self, body, secret=SEGREDO):
        cabecalhos = {HEADER: secret} if secret is not None else {}
        return self.client.post(
            URL_WEBHOOK, data=body, content_type="application/json", **cabecalhos
        )

    @patch("apps.telegram.views.handlers.handle_update")
    def test_atualizacao_valida_e_encaminhada_para_os_handlers(self, handle):
        corpo = json.dumps(
            {
                "update_id": 42,
                "message": {
                    "message_id": 1,
                    "chat": {"id": 555, "type": "private"},
                    "from": {"id": 555, "first_name": "Maria"},
                    "text": "Qual o prazo de devolucao?",
                },
            }
        ).encode("utf-8")

        resposta = self._post(corpo)

        self.assertEqual(resposta.status_code, 200)
        self.assertEqual(resposta.json(), {"ok": True})
        handle.assert_called_once()
        update_encaminhado = handle.call_args.args[0]
        self.assertEqual(update_encaminhado["update_id"], 42)
        self.assertEqual(
            update_encaminhado["message"]["text"], "Qual o prazo de devolucao?"
        )

    @patch("apps.telegram.views.handlers.handle_update")
    def test_erro_no_processamento_e_logado_sem_quebrar_o_processo(self, handle):
        """RNF Confiabilidade: falha vira log e o Telegram recebe 200."""
        handle.side_effect = RuntimeError("falha interna")

        with self.assertLogs("apps.telegram.views", level="ERROR") as logs:
            resposta = self._post(b'{"update_id": 7}')

        self.assertEqual(resposta.status_code, 200)
        self.assertEqual(resposta.json(), {"ok": True})
        self.assertTrue(
            any("falha ao processar" in linha.lower() for linha in logs.output)
        )

    @patch("apps.telegram.views.handlers.handle_update")
    def test_handler_nao_e_chamado_quando_o_segredo_e_invalido(self, handle):
        resposta = self._post(b'{"update_id": 8}', secret="errado")

        self.assertEqual(resposta.status_code, 403)
        handle.assert_not_called()

    @patch("apps.telegram.views.handlers.handle_update")
    def test_handler_nao_e_chamado_sem_segredo_configurado(self, handle):
        with override_settings(TELEGRAM_WEBHOOK_SECRET=""):
            resposta = self._post(b'{"update_id": 9}')

        self.assertEqual(resposta.status_code, 500)
        handle.assert_not_called()


@override_settings(TELEGRAM_WEBHOOK_SECRET=SEGREDO, TELEGRAM_BOT_TOKEN=TOKEN)
class WebhookIntegracaoTests(TestCase):
    """RN06: a pergunta chega pelo webhook, passa pelo pipeline e volta ao chat."""

    def _post(self, payload):
        return self.client.post(
            URL_WEBHOOK,
            data=json.dumps(payload).encode("utf-8"),
            content_type="application/json",
            **{HEADER: SEGREDO},
        )

    @patch("apps.telegram.handlers.client.send_message")
    @patch("apps.telegram.handlers.pipeline.answer_question")
    def test_pergunta_processada_pelo_mesmo_pipeline_rag(self, answer, send):
        answer.return_value = PipelineResult(
            text="Voce pode devolver em ate 30 dias. [Fonte 1]",
            sources=[],
            insufficient=False,
            fallback=False,
        )
        payload = {
            "update_id": 99,
            "message": {
                "message_id": 5,
                "chat": {"id": 4321, "type": "private"},
                "from": {"id": 4321, "first_name": "Maria", "is_bot": False},
                "text": "Qual o prazo de devolucao?",
            },
        }

        resposta = self._post(payload)

        self.assertEqual(resposta.status_code, 200)
        # Mapeamento chat.id -> usuário sintético e conversa do canal (RN05).
        usuario = User.objects.get(username="telegram_4321")
        self.assertEqual(usuario.role, User.Role.CLIENTE)
        # Mesma função única do pipeline usada pela Web (RN06).
        answer.assert_called_once()
        pergunta, conversa = answer.call_args.args
        self.assertEqual(pergunta, "Qual o prazo de devolucao?")
        self.assertEqual(conversa.channel, Conversation.Channel.TELEGRAM)
        self.assertEqual(conversa.user, usuario)
        # Resposta devolvida ao chat do Telegram via sendMessage.
        send.assert_called_once_with(
            chat_id=4321,
            text="Voce pode devolver em ate 30 dias. [Fonte 1]",
        )

    @patch("apps.telegram.handlers.client.send_message")
    @patch("apps.telegram.handlers.pipeline.answer_question")
    def test_falha_na_api_do_telegram_nao_derruba_o_processo(self, answer, send):
        """RNF Confiabilidade: erro do sendMessage é logado e o Telegram recebe 200."""
        answer.return_value = PipelineResult(
            text="Resposta", sources=[], insufficient=False, fallback=False
        )
        send.side_effect = client.TelegramAPIError("Falha na API do Telegram")

        with self.assertLogs("apps.telegram.views", level="ERROR"):
            resposta = self._post(
                {
                    "update_id": 100,
                    "message": {
                        "chat": {"id": 4321, "type": "private"},
                        "from": {"id": 4321, "first_name": "Maria"},
                        "text": "Outra pergunta",
                    },
                }
            )

        self.assertEqual(resposta.status_code, 200)
        self.assertEqual(resposta.json(), {"ok": True})
