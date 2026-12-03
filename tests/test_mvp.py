"""Testes de integração do MVP (issue #24 — Sprint 06).

Um teste por cenário central da seção 8 de docs/especificacao.md, ligando os componentes
reais: upload → ingestão → busca vetorial → pipeline → canais. Somente as
APIs externas (embeddings e LLM) são mockadas — nada chama a rede.

Execução (documentada no README):
    python manage.py test tests.test_mvp
"""

import os
import shutil
import tempfile
from unittest import mock

from django.conf import settings
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse

from apps.accounts.models import User
from apps.conversations.models import Conversation
from apps.knowledge.models import Document
from apps.rag import generator
from apps.rag.ingestion import ingest_document
from apps.rag.models import Retrieval
from apps.rag.pipeline import answer_question
from apps.telegram.handlers import handle_update

TEXTO = ("Política de devolução: o cliente pode devolver em até 30 dias. " * 20).encode()
PERGUNTA = "Qual o prazo de devolução?"


def _fake_create(**kwargs):
    """Devolve um vetor por texto enviado (formato do SDK da OpenAI)."""
    response = mock.Mock()
    response.model_dump.return_value = {
        "data": [
            {"index": i, "embedding": [0.1] * settings.EMBEDDING_DIMENSIONS}
            for i in range(len(kwargs["input"]))
        ]
    }
    return response


class BaseMVPTestCase(TestCase):
    """Mídia temporária, API de embeddings mockada e usuários de cada papel."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.media_root = tempfile.mkdtemp()
        cls._media = override_settings(
            MEDIA_ROOT=cls.media_root, EMBEDDING_MAX_RETRIES=0
        )
        cls._media.enable()
        cls.addClassCleanup(cls._media.disable)
        cls.addClassCleanup(shutil.rmtree, cls.media_root, ignore_errors=True)

    def setUp(self):
        # API de embeddings mockada: mesmos vetores para indexar e buscar,
        # o que dá similaridade 1.0 e mantém a busca real no pgvector.
        cliente = mock.Mock()
        cliente.embeddings.create.side_effect = _fake_create
        patcher = mock.patch("apps.rag.embeddings._get_client", return_value=cliente)
        patcher.start()
        self.addCleanup(patcher.stop)

        self.admin = User.objects.create_user(
            username="admin", name="Administrador", email="admin@nexus.test",
            password="senha-forte-123", role=User.Role.ADMINISTRADOR,
        )
        self.cliente = User.objects.create_user(
            username="cliente", name="Ana", email="ana@nexus.test",
            password="senha-forte-123", role=User.Role.CLIENTE,
        )

    def indexar_documento(self):
        """Faz o caminho real de cadastro: upload + ingestão + embeddings."""
        arquivo = SimpleUploadedFile("politica.txt", TEXTO, content_type="text/plain")
        documento = Document.objects.create(arquivo=arquivo)
        ingest_document(documento)
        documento.refresh_from_db()
        return documento

    @staticmethod
    def nova_conversa(usuario, canal=Conversation.Channel.WEB):
        return Conversation.objects.create(user=usuario, channel=canal)


class FluxoCompletoTests(BaseMVPTestCase):
    """Seção 13: cadastro → conteúdo extraído e indexado → resposta com fonte."""

    @mock.patch("apps.rag.generator.generate_answer")
    def test_upload_ate_a_resposta_com_fontes(self, gerar):
        gerar.return_value = generator.GenerationResult(
            text="O prazo é de 30 dias. [Fonte 1]", model="teste", latency_ms=5
        )

        # 1) Cadastro e indexação reais (US10, US11, RN02).
        documento = self.indexar_documento()
        self.assertEqual(documento.status, Document.Status.INDEXADO)
        self.assertTrue(documento.chunks.exists())
        for chunk in documento.chunks.all():
            self.assertIsNotNone(chunk.embedding)  # nenhum chunk sem vetor

        # 2) Pergunta pelo pipeline: busca real no pgvector (RN02 filtra
        #    documentos não indexados, então só o nosso documento aparece).
        conversa = self.nova_conversa(self.cliente)
        resultado = answer_question(PERGUNTA, conversa)

        # 3) Resposta fundamentada com a fonte identificada (US16, RN03).
        self.assertIn("[Fonte 1]", resultado.text)
        self.assertFalse(resultado.insufficient)
        self.assertFalse(resultado.fallback)
        self.assertEqual(resultado.sources[0].document, documento.title)

        # 4) Auditoria completa: mensagens + trechos usados (RN09).
        self.assertEqual(conversa.messages.count(), 2)
        self.assertEqual(Retrieval.objects.count(), len(resultado.sources))

    @mock.patch("apps.rag.generator.generate_answer")
    def test_pergunta_sem_informacao_avisa_sem_chamar_o_llm(self, gerar):
        """Seção 13: pergunta sem informação → aviso explícito (RN04)."""
        # Documento indexado existe, mas a pergunta não tem relação com ele:
        # o retriever mockado devolve nada acima do limiar.
        self.indexar_documento()
        conversa = self.nova_conversa(self.cliente)

        with mock.patch(
            "apps.rag.pipeline.retriever.retrieve", return_value=[]
        ):
            resultado = answer_question("Qual a cor do cavalo branco de Napoleão?", conversa)

        self.assertTrue(resultado.insufficient)
        self.assertIn("Não encontrei essa informação", resultado.text)
        gerar.assert_not_called()
        self.assertEqual(conversa.messages.count(), 2)  # recusa auditada (RN09)


class EquivalenciaCanaisTests(BaseMVPTestCase):
    """Seção 13 / RN06: Web e Telegram passam pelo mesmo pipeline RAG."""

    def setUp(self):
        super().setUp()
        self.documento = self.indexar_documento()

    @mock.patch("apps.telegram.client.send_message")
    @mock.patch("apps.rag.generator.generate_answer")
    def test_mesma_pergunta_nos_dois_canais(self, gerar, enviar):
        gerar.return_value = generator.GenerationResult(
            text="O prazo é de 30 dias. [Fonte 1]", model="teste", latency_ms=5
        )

        # Canal Web: cliente logado pergunta pela view do chat (US02).
        conversa_web = self.nova_conversa(self.cliente)
        self.client.force_login(self.cliente)
        resposta = self.client.post(
            reverse("conversations:message_send", args=[conversa_web.pk]),
            {"content": PERGUNTA},
        )
        self.assertEqual(resposta.status_code, 302)

        # Canal Telegram: a mesma pergunta chegando pelo bot (US07).
        recebido = handle_update(
            {
                "message": {
                    "chat": {"id": 4242},
                    "from": {"id": 7, "first_name": "Ana"},
                    "text": PERGUNTA,
                }
            }
        )
        self.assertTrue(recebido)

        # Mesmo pipeline: cada canal audita na própria conversa (RN05/RN09).
        self.assertEqual(conversa_web.messages.count(), 2)
        conversa_tg = Conversation.objects.get(channel=Conversation.Channel.TELEGRAM)
        self.assertEqual(conversa_tg.messages.count(), 2)
        # Cada canal auditou todos os trechos usados (RN09).
        por_canal = self.documento.chunks.count()
        self.assertEqual(Retrieval.objects.count(), 2 * por_canal)

        # O LLM recebeu a MESMA pergunta e as MESMAS fontes nos dois canais.
        self.assertEqual(gerar.call_count, 2)
        primeira, segunda = gerar.call_args_list
        self.assertEqual(primeira.args[0], PERGUNTA)
        self.assertEqual(segunda.args[0], PERGUNTA)
        self.assertEqual(primeira.args[1], segunda.args[1])

        # O Telegram recebe a resposta com as fontes identificadas (US16).
        enviado = enviar.call_args.kwargs["text"]
        self.assertIn("O prazo é de 30 dias", enviado)
        self.assertIn("Fonte", enviado)


class FalhaLLMTests(BaseMVPTestCase):
    """Seção 13: falha da LLM tratada sem exposição de dados internos."""

    def test_sem_chave_a_resposta_e_amigavel(self):
        documento = self.indexar_documento()
        conversa = self.nova_conversa(self.cliente)

        # Sem chave, o generator falha antes de chamar o provedor.
        with mock.patch.dict(os.environ, {"ANTHROPIC_API_KEY": ""}):
            resultado = answer_question(PERGUNTA, conversa)

        self.assertTrue(resultado.fallback)
        self.assertEqual(resultado.text, generator.FALLBACK_MESSAGE)
        # Nada interno pode aparecer na mensagem exibida ao cliente.
        for dado_interno in ("Traceback", "anthropic", "ANTHROPIC", "Exception"):
            self.assertNotIn(dado_interno, resultado.text)

        # A resposta amigável também fica auditada (RN09).
        self.assertEqual(conversa.messages.count(), 2)
        self.assertEqual(Retrieval.objects.count(), documento.chunks.count())
