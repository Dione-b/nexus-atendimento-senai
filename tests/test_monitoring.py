"""Testes de monitoramento e observabilidade — issue #23 (US21, US22, US23).

Cobre os critérios de aceitação:
- falha de processamento persistida na origem e visível no painel (US22);
- agregação de avaliações (US23) e métricas por canal (tarefa 4);
- RN01: apenas administradores acessam o painel de falhas;
- correção: GuardrailEvent registrado no admin do Nexus (US24).
"""

from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import Client, TestCase
from django.urls import reverse

from apps.accounts.admin_site import nexus_admin_site
from apps.conversations.models import Conversation, Message
from apps.feedback.models import Feedback
from apps.knowledge.models import Chunk, Document
from apps.monitoring.models import (
    GuardrailEvent,
    ProcessingEvent,
    ResponseMetric,
)
from apps.monitoring.views import _calcular_metricas_dashboard
from apps.rag.generator import GenerationResult
from apps.rag.retriever import RetrievalError

User = get_user_model()


class BaseMonitoramentoTestCase(TestCase):
    """Usuários de cada papel, conversa de teste e painel de falhas."""

    def setUp(self):
        self.admin = User.objects.create_user(
            username="admin",
            name="Administrador",
            email="admin@nexus.test",
            password="senha-forte-123",
            role=User.Role.ADMINISTRADOR,
        )
        self.cliente = User.objects.create_user(
            username="cliente",
            name="Cliente",
            email="cliente@nexus.test",
            password="senha-forte-123",
            role=User.Role.CLIENTE,
        )
        self.client_admin = Client()
        self.client_admin.login(username="admin", password="senha-forte-123")
        self.client_cliente = Client()
        self.client_cliente.login(username="cliente", password="senha-forte-123")

        self.conversa = Conversation.objects.create(
            user=self.cliente, channel=Conversation.Channel.WEB
        )
        self.url_falhas = reverse("monitoring:failures")
        self.url_enviar = reverse(
            "conversations:message_send", args=[self.conversa.pk]
        )

        self.documento = Document.objects.create(title="Política de devolução")
        self.trecho = Chunk.objects.create(
            document=self.documento,
            content="Devolução permitida em até 30 dias.",
        )


class FalhaDeEmbeddingsTests(BaseMonitoramentoTestCase):
    """US22 — erro de embeddings registrado e visível no painel."""

    @patch(
        "apps.rag.pipeline.retriever.retrieve",
        side_effect=RetrievalError("sem rede"),
    )
    def test_falha_e_registrada_e_visivel_no_painel(self, _retrieve):
        resposta = self.client_cliente.post(
            self.url_enviar, {"content": "olá"}, HTTP_HX_REQUEST="true"
        )
        # Resposta amigável sem 500 (RNF Confiabilidade) — issue #16.
        self.assertEqual(resposta.status_code, 200)

        evento = ProcessingEvent.objects.get()
        self.assertEqual(evento.kind, ProcessingEvent.Kind.EMBEDDING_ERROR)
        self.assertEqual(evento.conversation, self.conversa)
        self.assertIn("sem rede", evento.detail)

        # Métrica do canal marca a falha tratada.
        metrica = ResponseMetric.objects.get()
        self.assertEqual(metrica.channel, Conversation.Channel.WEB)
        self.assertEqual(metrica.outcome, ResponseMetric.Outcome.FALLBACK)

        # AC: a falha está visível no painel (persistida na origem).
        painel = self.client_admin.get(self.url_falhas)
        self.assertEqual(painel.status_code, 200)
        self.assertContains(painel, "Erro de embeddings")
        self.assertContains(painel, "sem rede")


class FalhaDeLlmTests(BaseMonitoramentoTestCase):
    """US22 — erro da LLM registrado e visível no painel."""

    @patch("apps.rag.pipeline.generator.generate_answer")
    @patch("apps.rag.pipeline.retriever.retrieve")
    def test_falha_de_llm_e_registrada(self, retrieve, generate):
        retrieve.return_value = [
            {
                "content": self.trecho.content,
                "source": self.documento.title,
                "score": 0.91,
                "chunk_id": self.trecho.pk,
            }
        ]
        generate.return_value = GenerationResult(
            text="Desculpe, não consegui processar sua pergunta.",
            model="modelo-teste",
            latency_ms=10,
            attempts=3,
            fallback=True,
        )

        resposta = self.client_cliente.post(
            self.url_enviar,
            {"content": "Qual é a política de devolução?"},
            HTTP_HX_REQUEST="true",
        )
        self.assertEqual(resposta.status_code, 200)

        evento = ProcessingEvent.objects.get()
        self.assertEqual(evento.kind, ProcessingEvent.Kind.LLM_ERROR)
        self.assertIn("modelo=modelo-teste", evento.detail)
        self.assertIn("tentativas=3", evento.detail)
        self.assertEqual(
            ResponseMetric.objects.get().outcome,
            ResponseMetric.Outcome.FALLBACK,
        )


class FluxoNormalSemFalhaTests(BaseMonitoramentoTestCase):
    """Fluxo sem erro não gera evento de falha (só métrica)."""

    @patch("apps.rag.pipeline.retriever.retrieve", return_value=[])
    def test_sem_evento_e_metrica_de_insuficiencia(self, _retrieve):
        self.client_cliente.post(
            self.url_enviar, {"content": "olá"}, HTTP_HX_REQUEST="true"
        )

        self.assertEqual(ProcessingEvent.objects.count(), 0)
        metrica = ResponseMetric.objects.get()
        self.assertEqual(
            metrica.outcome, ResponseMetric.Outcome.INSUFFICIENT
        )
        self.assertGreaterEqual(metrica.latency_ms, 0)


class PermissaoPainelFalhasTests(BaseMonitoramentoTestCase):
    """RN01 — o painel de falhas é restrito a administradores."""

    def test_nao_autenticado_recebe_403(self):
        resposta = Client().get(self.url_falhas)
        self.assertEqual(resposta.status_code, 403)

    def test_cliente_recebe_403(self):
        resposta = self.client_cliente.get(self.url_falhas)
        self.assertEqual(resposta.status_code, 403)

    def test_administrador_acessa(self):
        resposta = self.client_admin.get(self.url_falhas)
        self.assertEqual(resposta.status_code, 200)

    def test_filtro_por_tipo(self):
        ProcessingEvent.objects.create(
            kind=ProcessingEvent.Kind.LLM_ERROR,
            detail="falha-llm-x",
            conversation=self.conversa,
        )
        ProcessingEvent.objects.create(
            kind=ProcessingEvent.Kind.EMBEDDING_ERROR,
            detail="falha-embed-y",
        )

        resposta = self.client_admin.get(self.url_falhas, {"tipo": "llm_error"})
        self.assertEqual(resposta.status_code, 200)
        self.assertContains(resposta, "falha-llm-x")
        self.assertNotContains(resposta, "falha-embed-y")

    def test_tipo_invalido_e_ignorado(self):
        resposta = self.client_admin.get(self.url_falhas, {"tipo": "invasao"})
        self.assertEqual(resposta.status_code, 200)


class FalhaDeIndexacaoTests(BaseMonitoramentoTestCase):
    """US22 — documentos com erro de indexação aparecem no painel."""

    def test_documento_com_erro_e_listado(self):
        Document.objects.create(
            title="Documento quebrado",
            status=Document.Status.ERRO,
            error_message="PDF sem conteúdo extraível",
        )

        resposta = self.client_admin.get(self.url_falhas)
        self.assertContains(resposta, "Documento quebrado")
        self.assertContains(resposta, "PDF sem conteúdo extraível")


class AgregacoesPainelTests(BaseMonitoramentoTestCase):
    """US23 e tarefa 4 — agregações de avaliações e métricas por canal."""

    def test_distribuicao_de_notas_1_a_5(self):
        resposta = Message.objects.create(
            conversation=self.conversa,
            role=Message.Role.ASSISTANT,
            content="Resposta do assistente",
        )
        Feedback.objects.create(message=resposta, rating=5)
        Feedback.objects.create(message=resposta, rating=5)
        Feedback.objects.create(message=resposta, rating=3)

        metricas = _calcular_metricas_dashboard()
        self.assertEqual(
            metricas["feedback_por_nota"],
            {1: 0, 2: 0, 3: 1, 4: 0, 5: 2},
        )

    def test_metricas_basicas_por_canal(self):
        ResponseMetric.objects.create(
            channel="web", outcome=ResponseMetric.Outcome.OK, latency_ms=100
        )
        ResponseMetric.objects.create(
            channel="web",
            outcome=ResponseMetric.Outcome.FALLBACK,
            latency_ms=300,
        )
        ResponseMetric.objects.create(
            channel="telegram",
            outcome=ResponseMetric.Outcome.OK,
            latency_ms=50,
        )

        metricas = _calcular_metricas_dashboard()
        web = metricas["metricas_canal"]["web"]
        self.assertEqual(web["respostas"], 2)
        self.assertEqual(web["falhas"], 1)
        self.assertEqual(web["latencia_media"], 200)
        self.assertEqual(
            metricas["metricas_canal"]["telegram"]["respostas"], 1
        )

    def test_dashboard_exibe_novos_cartoes(self):
        resposta = self.client_admin.get(reverse("monitoring:dashboard"))
        self.assertEqual(resposta.status_code, 200)
        self.assertContains(resposta, "Avaliações por nota")
        self.assertContains(resposta, "Desempenho por canal")


class GuardrailEventAdminTests(TestCase):
    """Correção — eventos de guardrail precisam aparecer no admin do Nexus."""

    def test_registrado_no_nexus_admin(self):
        self.assertIn(GuardrailEvent, nexus_admin_site._registry)
