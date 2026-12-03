"""Testes de identidade entre os canais Web e Telegram (issue #27).

Cobre os critérios de aceitação:
- o mesmo cliente é reconhecido nos dois canais sem expor dados sensíveis
  (código de vínculo aleatório, chat ID nunca exibido);
- conversas isoladas por usuário (RN05);
- limite de mensagens por minuto no chat (proteção contra abuso);
- área do cliente com login, código e regeneração (US01).
"""

from unittest.mock import patch

from django.core.cache import cache
from django.test import Client, TestCase, override_settings
from django.urls import reverse

from apps.accounts import vinculo
from apps.accounts.models import User
from apps.conversations.models import Conversation, Message
from apps.telegram import handlers, sessions
from apps.telegram.models import TelegramSession

CHAT_ID = 777


def _update(texto, chat_id=CHAT_ID, tipo="private"):
    """Update simulado do Telegram (mensagem de texto)."""
    return {
        "message": {
            "chat": {"id": chat_id, "type": tipo},
            "from": {"id": chat_id, "first_name": "Ana"},
            "text": texto,
        }
    }


def _criar_cliente(username="ana", email="ana@nexus.test", **kwargs):
    return User.objects.create_user(
        username=username, name="Ana", email=email,
        password="senha-forte-123", role=User.Role.CLIENTE, **kwargs,
    )


class ContaTests(TestCase):
    """Área do cliente: login, código de vínculo e regeneração (US01)."""

    def setUp(self):
        self.usuario = _criar_cliente()
        self.client = Client()
        self.client.force_login(self.usuario)

    def test_anonimo_e_redirecionado_para_o_login(self):
        resp = Client().get(reverse("cliente:conta"))
        self.assertRedirects(
            resp,
            f"{reverse('login')}?next={reverse('cliente:conta')}",
        )

    def test_conta_mostra_o_codigo_de_vinculo(self):
        resp = self.client.get(reverse("cliente:conta"))

        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, resp.context["codigo"])
        self.assertContains(resp, "/vincular")
        # Dado sensível nunca aparece: o chat ID não é exibido.
        self.assertIsNone(self.usuario.telegram_chat_id)

    def test_novo_codigo_invalida_o_anterior(self):
        codigo_antigo = vinculo.obter_codigo(self.usuario)

        self.client.post(reverse("cliente:conta_novo_codigo"))

        self.usuario.refresh_from_db()
        self.assertNotEqual(self.usuario.telegram_link_code, codigo_antigo)
        self.assertIsNone(vinculo.usuario_por_codigo(codigo_antigo))


class VinculoSessionsTests(TestCase):
    """Vínculo e resolução de identidade em apps/telegram/sessions.py."""

    def test_codigo_invalido_devolve_none(self):
        self.assertIsNone(sessions.vincular_por_codigo(CHAT_ID, "ZZZZFFFF", None))
        self.assertIsNone(sessions.vincular_por_codigo(CHAT_ID, "", None))

    def test_vincula_e_assume_historico_do_placeholder(self):
        """O histórico do placeholder passa para a conta real (RN05)."""
        codigo = vinculo.obter_codigo(_criar_cliente())

        placeholder = User.objects.create(
            username=f"telegram_{CHAT_ID}", name="Telegram 777",
            email=f"telegram_{CHAT_ID}@telegram.nexus.local",
            role=User.Role.CLIENTE,
        )
        conversa = Conversation.objects.create(
            user=placeholder, channel=Conversation.Channel.TELEGRAM
        )
        Message.objects.create(
            conversation=conversa, role=Message.Role.USER, content="oi"
        )
        sessao = TelegramSession.objects.create(
            chat_id=CHAT_ID, telegram_user_id=CHAT_ID,
            user=placeholder, conversation=conversa,
        )

        vinculado = sessions.vincular_por_codigo(
            CHAT_ID, codigo, {"id": CHAT_ID, "first_name": "Ana"}
        )

        self.assertIsNotNone(vinculado)
        self.assertEqual(vinculado.telegram_chat_id, CHAT_ID)
        conversa.refresh_from_db()
        sessao.refresh_from_db()
        placeholder.refresh_from_db()
        self.assertEqual(conversa.user_id, vinculado.pk)
        self.assertEqual(sessao.user_id, vinculado.pk)
        self.assertFalse(placeholder.is_active)

    def test_chat_vinculado_resolve_para_a_mesma_conta(self):
        """Mensagem do Telegram usa a conta Web — sem criar placeholder."""
        cliente = _criar_cliente(telegram_chat_id=CHAT_ID)

        user = sessions.get_or_create_telegram_user(CHAT_ID, {"id": CHAT_ID})

        self.assertEqual(user.pk, cliente.pk)
        self.assertFalse(
            User.objects.filter(username=f"telegram_{CHAT_ID}").exists()
        )

    def test_sem_vinculo_continua_criando_placeholder(self):
        """Comportamento anterior preservado para quem não vinculou."""
        user = sessions.get_or_create_telegram_user(CHAT_ID, {"id": CHAT_ID})

        self.assertEqual(user.username, f"telegram_{CHAT_ID}")
        self.assertIsNone(user.telegram_chat_id)

    def test_novo_vinculo_libera_o_chat_de_outro_usuario(self):
        """Um chat pertence a um só cliente (RN05)."""
        cliente_a = _criar_cliente(
            username="ana", email="ana@nexus.test", telegram_chat_id=CHAT_ID
        )
        cliente_b = _criar_cliente(username="bia", email="bia@nexus.test")
        codigo_b = vinculo.obter_codigo(cliente_b)

        vinculado = sessions.vincular_por_codigo(
            CHAT_ID, codigo_b, {"id": CHAT_ID}
        )

        self.assertEqual(vinculado.pk, cliente_b.pk)
        cliente_a.refresh_from_db()
        cliente_b.refresh_from_db()
        self.assertIsNone(cliente_a.telegram_chat_id)
        self.assertEqual(cliente_b.telegram_chat_id, CHAT_ID)


class ComandoVincularTests(TestCase):
    """Comando /vincular no bot (apps/telegram/handlers.py)."""

    def setUp(self):
        self.usuario = _criar_cliente()
        self.codigo = vinculo.obter_codigo(self.usuario)

        patcher = patch("apps.telegram.handlers.client.send_message")
        self.mock_send = patcher.start()
        self.addCleanup(patcher.stop)

    def _texto_enviado(self):
        return self.mock_send.call_args.kwargs["text"]

    def test_comando_valido_vincula_e_confirma(self):
        ok = handlers.handle_update(_update(f"/vincular {self.codigo}"))

        self.assertTrue(ok)
        self.usuario.refresh_from_db()
        self.assertEqual(self.usuario.telegram_chat_id, CHAT_ID)
        self.assertEqual(self._texto_enviado(), handlers.LINK_SUCCESS_MESSAGE)

    def test_comando_sem_argumento_mostra_a_ajuda(self):
        ok = handlers.handle_update(_update("/vincular"))

        self.assertTrue(ok)
        self.assertEqual(self._texto_enviado(), handlers.LINK_USAGE_MESSAGE)
        self.assertIsNone(self.usuario.telegram_chat_id)

    def test_codigo_invalido_responde_com_erro(self):
        ok = handlers.handle_update(_update("/vincular ABCD1234"))

        self.assertTrue(ok)
        self.assertEqual(self._texto_enviado(), handlers.LINK_INVALID_MESSAGE)
        self.assertIsNone(self.usuario.telegram_chat_id)

    def test_em_grupo_e_recusado(self):
        """Grupo não pode ser vinculado: seria a conta de todo mundo."""
        ok = handlers.handle_update(
            _update(f"/vincular {self.codigo}", chat_id=-100123, tipo="supergroup")
        )

        self.assertTrue(ok)
        self.assertEqual(self._texto_enviado(), handlers.LINK_PRIVATE_ONLY_MESSAGE)
        self.usuario.refresh_from_db()
        self.assertIsNone(self.usuario.telegram_chat_id)


class MesmoClienteNosDoisCanaisTests(TestCase):
    """Critério de aceite: o mesmo cliente é reconhecido nos dois canais."""

    @patch("apps.telegram.handlers.client.send_message")
    @patch("apps.rag.pipeline.retriever.retrieve", return_value=[])
    def test_web_e_telegram_usam_a_mesma_conta(self, _retrieve, _send):
        codigo = vinculo.obter_codigo(_criar_cliente())
        sessions.vincular_por_codigo(CHAT_ID, codigo, {"id": CHAT_ID})
        usuario = User.objects.get(telegram_chat_id=CHAT_ID)

        # Canal Web: conversa criada pela própria conta.
        conversa_web = Conversation.objects.create(
            user=usuario, channel=Conversation.Channel.WEB
        )

        # Canal Telegram: mensagem chega e o pipeline responde na MESMA conta.
        handlers.handle_update(_update("Qual o prazo de devolução?"))

        conversa_tg = Conversation.objects.get(channel=Conversation.Channel.TELEGRAM)
        self.assertEqual(conversa_tg.user_id, usuario.pk)
        self.assertEqual(conversa_web.user_id, usuario.pk)

        # Nenhum placeholder intermediário foi criado (RN05 + privacidade).
        self.assertFalse(User.objects.filter(username=f"telegram_{CHAT_ID}").exists())
        # Resposta do assistente gravada pelo mesmo pipeline (RN06/RN09).
        self.assertTrue(
            conversa_tg.messages.filter(role=Message.Role.ASSISTANT).exists()
        )


@override_settings(CHAT_RATE_LIMIT_PER_MINUTE=10)
class RateLimitTests(TestCase):
    """Limite de mensagens por minuto no chat Web (issue #27)."""

    def setUp(self):
        cache.clear()  # cache do Django é compartilhado entre testes
        self.usuario = _criar_cliente()
        self.client = Client()
        self.client.force_login(self.usuario)
        self.conversa = Conversation.objects.create(
            user=self.usuario, channel=Conversation.Channel.WEB
        )
        self.url = reverse("conversations:message_send", args=[self.conversa.pk])

    @override_settings(CHAT_RATE_LIMIT_PER_MINUTE=2)
    @patch("apps.conversations.views.answer_question")
    def test_acima_do_limite_recebe_aviso_sem_chamar_o_pipeline(self, responder):
        for _ in range(2):
            resp = self.client.post(
                self.url, {"content": "olá"}, HTTP_HX_REQUEST="true"
            )
            self.assertEqual(resp.status_code, 200)

        resp = self.client.post(self.url, {"content": "de novo"}, HTTP_HX_REQUEST="true")

        self.assertEqual(responder.call_count, 2)
        self.assertContains(resp, "muitas mensagens")
        self.assertEqual(self.conversa.messages.count(), 0)

    @override_settings(CHAT_RATE_LIMIT_PER_MINUTE=0)
    @patch("apps.conversations.views.answer_question")
    def test_limite_zerado_desativa_a_protecao(self, responder):
        for _ in range(5):
            self.client.post(self.url, {"content": "olá"})

        self.assertEqual(responder.call_count, 5)

    @override_settings(CHAT_RATE_LIMIT_PER_MINUTE=1)
    @patch("apps.conversations.views.answer_question")
    @patch("apps.conversations.ratelimit.time")
    def test_janela_de_um_minuto_zera_o_contador(self, mock_time, responder):
        mock_time.time.side_effect = [100.0, 160.0]  # janelas 1 e 2

        self.client.post(self.url, {"content": "primeira"})
        resp = self.client.post(self.url, {"content": "segunda"})

        self.assertEqual(responder.call_count, 2)
        self.assertEqual(resp.status_code, 302)  # passou: janela nova
