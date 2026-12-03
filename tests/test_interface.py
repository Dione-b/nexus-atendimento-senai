"""Testes da issue #13 — interface de atendimento mobile-first.

Cobrem a integridade do CSS (regressão do dano de merge em base.css),
a entrada do chat (lista de conversas) e o estado visual de resposta
sem conhecimento suficiente (RN04/US17).
"""
import re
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


class BaseCssTests(SimpleTestCase):
    """O base.css deve estar sintaticamente íntegro.

    O dano de merge anterior deixou chaves de bloco e comentários
    desbalanceados, aninhando regras e quebrando bolhas de mensagem.
    """

    def _css_sem_comentarios(self) -> str:
        css = (BASE_DIR / "static" / "css" / "base.css").read_text(
            encoding="utf-8"
        )
        return re.sub(r"/\*.*?\*/", "", css, flags=re.S)

    def test_chaves_do_css_estao_balanceadas(self):
        css = self._css_sem_comentarios()
        self.assertEqual(
            css.count("{"),
            css.count("}"),
            "base.css tem chaves desbalanceadas (bloco aberto sem fechar)",
        )

    def test_nao_ha_chaves_de_comentario_orfas(self):
        css = (BASE_DIR / "static" / "css" / "base.css").read_text(
            encoding="utf-8"
        )
        # Um "*/" sem "/*" correspondente indica comentário corrompido.
        aberturas = len(re.findall(r"/\*", css))
        fechamentos = len(re.findall(r"\*/", css))
        self.assertEqual(aberturas, fechamentos)

    def test_classes_da_interface_estao_definidas(self):
        css = (BASE_DIR / "static" / "css" / "base.css").read_text(
            encoding="utf-8"
        )
        for classe in (
            ".container",
            ".conversas",
            ".conversa-item",
            ".chat-mensagem--sem-conhecimento",
        ):
            self.assertIn(classe, css, f"classe {classe} ausente do base.css")


class TailwindCssTests(SimpleTestCase):
    """Issue #67 — Tailwind CSS integrado sem regressão visual."""

    def test_base_html_carrega_tailwind_depois_do_base_css(self):
        html = (BASE_DIR / "templates" / "base.html").read_text(
            encoding="utf-8"
        )
        self.assertIn("css/tailwind.css", html)
        self.assertLess(html.index("css/base.css"), html.index("css/tailwind.css"))

    def test_tailwind_gera_apenas_classes_com_prefixo(self):
        # Sem prefixo, utilities como .container colidiriam com o base.css.
        css = (BASE_DIR / "static" / "css" / "tailwind.css").read_text(
            encoding="utf-8"
        )
        css = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
        classes = re.findall(r"(?<![\w-])\.(-?[A-Za-z_\\][\w\\:.-]*)", css)
        for classe in classes:
            self.assertTrue(
                classe.startswith("tw\\:"),
                f"classe .{classe} gerada sem o prefixo tw:",
            )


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
        self.assertContains(resp, 'class="botao"')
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
