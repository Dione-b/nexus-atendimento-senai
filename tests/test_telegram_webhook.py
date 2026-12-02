"""Testes do endpoint do webhook e do comando de gestão (issue #53).

Sem banco de dados (``SimpleTestCase``): o endpoint apenas valida o segredo e
o comando conversa com a API do Telegram por meio de mocks.
"""

import io
from unittest.mock import MagicMock, patch

import requests
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import SimpleTestCase, override_settings
from django.urls import reverse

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
