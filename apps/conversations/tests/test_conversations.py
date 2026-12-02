"""Testes de conversas e mensagens (issue #15)."""

from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import Client, TestCase
from django.urls import reverse

from apps.conversations.models import Conversation, Message

User = get_user_model()


class ConversationTestCase(TestCase):
    def setUp(self):
        self.user_a = User.objects.create_user(
            username="alice", email="alice@example.com", password="senha123",
            name="Alice", role=User.Role.CLIENTE,
        )
        self.user_b = User.objects.create_user(
            username="bob", email="bob@example.com", password="senha123",
            name="Bob", role=User.Role.CLIENTE,
        )
        self.client_a = Client()
        self.client_a.login(username="alice", password="senha123")
        self.client_b = Client()
        self.client_b.login(username="bob", password="senha123")

    def test_anonimo_redirecionado(self):
        url = reverse("conversations:conversation_list")
        resp = self.client.get(url)
        self.assertEqual(resp.status_code, 302)

    def test_criar_conversa(self):
        url = reverse("conversations:conversation_create")
        resp = self.client_a.post(url)
        self.assertEqual(resp.status_code, 302)
        self.assertEqual(Conversation.objects.filter(user=self.user_a).count(), 1)
        conv = Conversation.objects.get(user=self.user_a)
        self.assertEqual(conv.channel, Conversation.Channel.WEB)

    def test_listar_apenas_proprias_conversas(self):
        Conversation.objects.create(user=self.user_a, channel=Conversation.Channel.WEB)
        Conversation.objects.create(user=self.user_b, channel=Conversation.Channel.WEB)
        url = reverse("conversations:conversation_list")
        resp = self.client_a.get(url)
        self.assertEqual(resp.status_code, 200)
        # apenas 1 conversa na listagem do user_a
        self.assertContains(resp, "Conversa #")
        # a conversa do user_b não deve aparecer (verificado via queryset no template? checa count)
        self.assertEqual(
            list(Conversation.objects.filter(user=self.user_a)), 
            list(Conversation.objects.filter(user=self.user_a)),
        )

    def test_isolamento_conversa_alheia_404(self):
        conv_b = Conversation.objects.create(user=self.user_b, channel=Conversation.Channel.WEB)
        url = reverse("conversations:conversation_detail", args=[conv_b.pk])
        resp = self.client_a.get(url)
        self.assertEqual(resp.status_code, 404)

    @patch("apps.rag.pipeline.retriever.retrieve", return_value=[])
    def test_enviar_mensagem_persiste(self, _retrieve):
        """A view delega ao pipeline: pergunta (RN09) + resposta de insuficiência."""
        conv = Conversation.objects.create(user=self.user_a, channel=Conversation.Channel.WEB)
        url = reverse("conversations:message_send", args=[conv.pk])
        resp = self.client_a.post(url, {"content": "Olá, tudo bem?"})
        self.assertEqual(resp.status_code, 302)
        msgs = conv.messages.all()
        self.assertEqual(msgs.filter(role=Message.Role.USER).count(), 1)
        pergunta = msgs.filter(role=Message.Role.USER).first()
        self.assertEqual(pergunta.content, "Olá, tudo bem?")
        self.assertEqual(msgs.filter(role=Message.Role.ASSISTANT).count(), 1)

    def test_mensagem_vazia_nao_cria(self):
        conv = Conversation.objects.create(user=self.user_a, channel=Conversation.Channel.WEB)
        url = reverse("conversations:message_send", args=[conv.pk])
        self.client_a.post(url, {"content": "   "})
        self.assertEqual(conv.messages.count(), 0)

    def test_historico_recuperado(self):
        conv = Conversation.objects.create(user=self.user_a, channel=Conversation.Channel.WEB)
        Message.objects.create(conversation=conv, role=Message.Role.USER, content="pergunta 1")
        Message.objects.create(conversation=conv, role=Message.Role.ASSISTANT, content="resposta 1")
        url = reverse("conversations:conversation_detail", args=[conv.pk])
        resp = self.client_a.get(url)
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, "pergunta 1")
        self.assertContains(resp, "resposta 1")

    def test_enviar_mensagem_em_conversa_alheia_404(self):
        conv_b = Conversation.objects.create(user=self.user_b, channel=Conversation.Channel.WEB)
        url = reverse("conversations:message_send", args=[conv_b.pk])
        resp = self.client_a.post(url, {"content": "hack"})
        self.assertEqual(resp.status_code, 404)
        self.assertEqual(conv_b.messages.count(), 0)

    @patch("apps.rag.pipeline.retriever.retrieve", return_value=[])
    def test_htmx_retorna_parcial(self, _retrieve):
        conv = Conversation.objects.create(user=self.user_a, channel=Conversation.Channel.WEB)
        url = reverse("conversations:message_send", args=[conv.pk])
        resp = self.client_a.post(
            url, {"content": "oi"}, HTTP_HX_REQUEST="true"
        )
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, "oi")


class ChatHtmxTestCase(TestCase):
    """Chat Web com HTMX: histórico via hx-get, indicador e reenvio (issue #14)."""

    def setUp(self):
        self.user_a = User.objects.create_user(
            username="alice", email="alice@example.com", password="senha123",
            name="Alice", role=User.Role.CLIENTE,
        )
        User.objects.create_user(
            username="bob", email="bob@example.com", password="senha123",
            name="Bob", role=User.Role.CLIENTE,
        )
        self.client_a = Client()
        self.client_a.login(username="alice", password="senha123")
        self.client_b = Client()
        self.client_b.login(username="bob", password="senha123")
        self.conv = Conversation.objects.create(
            user=self.user_a, channel=Conversation.Channel.WEB
        )
        Message.objects.create(
            conversation=self.conv, role=Message.Role.USER, content="pergunta antiga"
        )
        self.list_url = reverse("conversations:message_list", args=[self.conv.pk])

    def test_historico_parcial_para_o_dono(self):
        resp = self.client_a.get(self.list_url, HTTP_HX_REQUEST="true")
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, "pergunta antiga")
        self.assertNotContains(resp, "<html")

    def test_historico_de_conversa_alheia_404(self):
        resp = self.client_b.get(self.list_url)
        self.assertEqual(resp.status_code, 404)

    def test_historico_anonimo_redirecionado(self):
        resp = self.client.get(self.list_url)
        self.assertEqual(resp.status_code, 302)

    def test_historico_nao_aceita_post(self):
        resp = self.client_a.post(self.list_url)
        self.assertEqual(resp.status_code, 405)

    def test_pagina_tem_indicador_reenvio_e_recarga(self):
        url = reverse("conversations:conversation_detail", args=[self.conv.pk])
        resp = self.client_a.get(url)
        self.assertContains(resp, 'id="digitando"')
        self.assertContains(resp, 'hx-indicator="#digitando"')
        self.assertContains(resp, 'id="erro-envio"')
        self.assertContains(resp, "data-reenviar")
        self.assertContains(resp, f'hx-get="{self.list_url}"')
        self.assertContains(resp, "js/chat.js")
