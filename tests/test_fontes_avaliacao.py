"""Testes da issue #50 — fontes e avaliação na conversa do cliente.

A página da conversa deve exibir as fontes de cada resposta (US16), o
formulário de avaliação apenas para o dono (RN05) e manter a avaliação
persistida após recarregar (US05) — tudo sem N+1 de consultas.
"""
from django.contrib.auth import get_user_model
from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from apps.conversations.models import Conversation, Message
from apps.feedback.models import Feedback
from apps.knowledge.models import Chunk, Document
from apps.rag.models import Retrieval

User = get_user_model()


class BaseConversaComFontes(TestCase):
    """Conversa do cliente com uma resposta do assistente e uma fonte."""

    def setUp(self):
        self.cliente = User.objects.create_user(
            username="cliente",
            name="Cliente",
            email="cliente@nexus.test",
            password="senha-forte-123",
            role=User.Role.CLIENTE,
        )
        self.outro = User.objects.create_user(
            username="outro",
            name="Outro Cliente",
            email="outro@nexus.test",
            password="senha-forte-123",
            role=User.Role.CLIENTE,
        )
        self.conversa = Conversation.objects.create(user=self.cliente)
        self.resposta = Message.objects.create(
            conversation=self.conversa,
            role=Message.Role.ASSISTANT,
            content="Você pode devolver em até 30 dias.",
        )
        documento = Document.objects.create(title="Política de devolução")
        trecho = Chunk.objects.create(
            document=documento,
            content="Devolução permitida em até 30 dias.",
        )
        Retrieval.objects.create(
            message=self.resposta, chunk=trecho, similarity=0.43
        )
        self.url = reverse(
            "conversations:conversation_detail", args=[self.conversa.pk]
        )
        self.client.force_login(self.cliente)


class ExibicaoDaConversaTests(BaseConversaComFontes):
    """A página da conversa ligada aos componentes da issue #16."""

    def test_fontes_da_resposta_sao_exibidas(self):
        resp = self.client.get(self.url)
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, "Fontes da resposta (1)")
        self.assertContains(resp, "Política de devolução")
        self.assertContains(resp, "similaridade")

    def test_formulario_de_avaliacao_aparece_para_o_dono(self):
        resp = self.client.get(self.url)
        self.assertContains(resp, "Avalie esta resposta")

    def test_conversa_de_outro_cliente_responde_404(self):
        """RN05 — o visitante nem acessa a página, logo não vê o form."""
        self.client.force_login(self.outro)
        resp = self.client.get(self.url)
        self.assertEqual(resp.status_code, 404)


class AvaliacaoPersistenteTests(BaseConversaComFontes):
    """US05 — a avaliação fica vinculada e reaparece após recarregar."""

    def test_avaliacao_persiste_apos_recarregar_a_pagina(self):
        resp = self.client.post(
            reverse("feedback:avaliar", args=[self.resposta.pk]),
            {"rating": 5, "comment": "Muito útil"},
        )
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(Feedback.objects.count(), 1)

        pagina = self.client.get(self.url)
        self.assertContains(
            pagina, "Você avaliou esta resposta com nota 5/5."
        )

    def test_sem_avaliacao_nao_mostra_estado(self):
        resp = self.client.get(self.url)
        self.assertNotContains(resp, "Você avaliou esta resposta")


class SemN1Tests(BaseConversaComFontes):
    """O prefetch garante consultas constantes, independentes do tamanho."""

    def _consultas_da_pagina(self, conversa) -> int:
        url = reverse("conversations:conversation_detail", args=[conversa.pk])
        with CaptureQueriesContext(connection) as contexto:
            resp = self.client.get(url)
        self.assertEqual(resp.status_code, 200)
        return len(contexto.captured_queries)

    def test_quantidade_de_consultas_nao_cresce_com_as_mensagens(self):
        # Conversa com uma única resposta (herda a do setUp).
        com_uma = self._consultas_da_pagina(self.conversa)

        # Outra conversa com cinco respostas, cada uma com fonte.
        outra = Conversation.objects.create(user=self.cliente)
        documento = Document.objects.create(title="Manual do cliente")
        for indice in range(5):
            mensagem = Message.objects.create(
                conversation=outra,
                role=Message.Role.ASSISTANT,
                content=f"Resposta {indice}.",
            )
            trecho = Chunk.objects.create(
                document=documento, content=f"Trecho {indice}."
            )
            Retrieval.objects.create(
                message=mensagem, chunk=trecho, similarity=0.5
            )

        com_cinco = self._consultas_da_pagina(outra)
        self.assertEqual(
            com_uma,
            com_cinco,
            "Número de consultas cresceu com a quantidade de mensagens "
            "(N+1 na renderização da conversa).",
        )
