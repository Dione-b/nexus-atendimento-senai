"""Testes da issue #13 — interface de atendimento mobile-first.

Cobrem o CSS do layout (Tailwind, issue #70), a entrada do chat (lista
de conversas) e o estado visual de resposta
sem conhecimento suficiente (RN04/US17).
"""
from pathlib import Path

from django.contrib.auth.models import AnonymousUser
from django.template.loader import render_to_string
from django.test import RequestFactory, SimpleTestCase, TestCase
from django.urls import reverse

from apps.accounts.models import User
from apps.conversations.models import Conversation, Message
from apps.conversations.templatetags.conversation_tags import (
    mensagem_sem_conhecimento,
)

BASE_DIR = Path(__file__).resolve().parent.parent


class TailwindCssTests(SimpleTestCase):
    """Issues #67 e #70 — layout em Tailwind com o visual do shadcn/ui."""

    def _css(self) -> str:
        return (BASE_DIR / "static" / "css" / "tailwind.css").read_text(
            encoding="utf-8"
        )

    def test_base_html_carrega_apenas_o_tailwind(self):
        html = (BASE_DIR / "templates" / "base.html").read_text(
            encoding="utf-8"
        )
        self.assertIn("css/tailwind.css", html)
        self.assertNotIn("css/base.css", html)

    def test_componentes_do_design_system_estao_no_css(self):
        css = self._css()
        for classe in (".btn", ".btn-outline", ".card", ".badge", ".alert", ".list"):
            self.assertIn(classe, css, f"classe {classe} ausente do tailwind.css")

    def test_classes_usadas_nos_templates_foram_geradas(self):
        # O CSS versionado precisa estar em dia com os templates (CI #67).
        css = self._css()
        for classe in ("max-w-5xl", "text-muted-foreground", "sm\\:grid-cols-2"):
            self.assertIn(classe, css, f"utility {classe} ausente do tailwind.css")


class EntradaDoChatTests(TestCase):
    """A lista de conversas é a entrada do chat no navegador (US01, US03)."""

    def setUp(self):
        self.cliente = User.objects.create_user(
            username="cliente",
            name="Cliente",
            email="cliente@nexus.test",
            password="senha-forte-123",
            role=User.Role.CLIENTE,
        )
        self.client.force_login(self.cliente)

    def test_lista_sem_conversas_mostra_estado_vazio(self):
        resp = self.client.get(reverse("conversations:conversation_list"))
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, "Nenhuma conversa ainda.")
        self.assertContains(resp, 'class="btn"')
        self.assertContains(resp, "Nova conversa")

    def test_lista_renderiza_conversas_como_itens_estilizados(self):
        conversa = Conversation.objects.create(user=self.cliente)
        resp = self.client.get(reverse("conversations:conversation_list"))
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, "conversa-item")
        self.assertContains(resp, f"Conversa #{conversa.pk}")

    def test_pagina_da_conversa_renderiza_area_do_chat(self):
        conversa = Conversation.objects.create(user=self.cliente)
        resp = self.client.get(
            reverse("conversations:conversation_detail", args=[conversa.pk])
        )
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, 'id="mensagens"')
        self.assertContains(resp, "chat-form")


class EstadoSemConhecimentoTests(TestCase):
    """Resposta sem conhecimento suficiente ganha estado visual distinto."""

    def setUp(self):
        self.factory = RequestFactory()
        self.cliente = User.objects.create_user(
            username="cliente",
            name="Cliente",
            email="cliente@nexus.test",
            password="senha-forte-123",
            role=User.Role.CLIENTE,
        )
        self.conversa = Conversation.objects.create(user=self.cliente)

    def _render(self, content: str) -> str:
        mensagem = Message.objects.create(
            conversation=self.conversa,
            role=Message.Role.ASSISTANT,
            content=content,
        )
        request = self.factory.get("/")
        request.user = AnonymousUser()
        return render_to_string(
            "partials/message.html", {"mensagem": mensagem}, request=request
        )

    def test_tag_devolve_texto_configurado_pelo_projeto(self):
        from django.conf import settings

        from apps.rag.pipeline import INSUFFICIENT_MESSAGE

        esperado = settings.RAG_INSUFFICIENT_MESSAGE.strip() or (
            INSUFFICIENT_MESSAGE
        )
        self.assertEqual(mensagem_sem_conhecimento(), esperado)

    def test_mensagem_sem_conhecimento_renderiza_com_classe(self):
        html = self._render(mensagem_sem_conhecimento())
        self.assertIn("chat-mensagem--sem-conhecimento", html)

    def test_resposta_comum_nao_ganha_o_estado(self):
        html = self._render("Resposta comum do assistente.")
        self.assertNotIn("chat-mensagem--sem-conhecimento", html)

    def test_mensagem_do_usuario_nao_ganha_o_estado(self):
        mensagem = Message.objects.create(
            conversation=self.conversa,
            role=Message.Role.USER,
            content=mensagem_sem_conhecimento(),
        )
        request = self.factory.get("/")
        request.user = AnonymousUser()
        html = render_to_string(
            "partials/message.html", {"mensagem": mensagem}, request=request
        )
        self.assertNotIn("chat-mensagem--sem-conhecimento", html)
