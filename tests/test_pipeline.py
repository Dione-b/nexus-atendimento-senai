"""Testes do pipeline de respostas (issue #12 — Sprint 03).

Cobre os critérios de aceitação:
- cenário "pergunta com informação disponível": resposta fundamentada + fonte;
- cenário "pergunta sem informação disponível": aviso explícito (RN04);
- Web e Telegram passam pelo mesmo pipeline (RN06);
- auditoria completa da interação (RN09).

Também testa o retriever mínimo usado pelo pipeline: busca apenas em
documentos indexados (RN02) e respeita limiar e top_k (US19).
"""

from unittest import mock

from django.conf import settings
from django.test import TestCase, override_settings

from apps.accounts.models import User
from apps.conversations.models import Conversation, Message
from apps.knowledge.models import Chunk, Document
from apps.rag import pipeline, retriever
from apps.rag.generator import GenerationResult
from apps.rag.models import Retrieval
from apps.rag.retriever import RetrievalError


# Vetores de teste (mesma dimensão do modelo real) para o pgvector.
def _vetor(posicao=0):
    """Vetor unitário: mesma posição do buscador = similaridade 1; outra = 0."""
    vetor = [0.0] * settings.EMBEDDING_DIMENSIONS
    vetor[posicao] = 1.0
    return vetor


class PipelineTestCase(TestCase):
    """Base com usuário, conversas dos dois canais e documento indexado."""

    def setUp(self):
        self.usuario = User.objects.create_user(
            username="cliente",
            name="Cliente",
            email="cliente@nexus.test",
            password="senha-forte-123",
        )
        self.conversa_web = Conversation.objects.create(
            user=self.usuario, channel=Conversation.Channel.WEB
        )
        self.conversa_telegram = Conversation.objects.create(
            user=self.usuario, channel=Conversation.Channel.TELEGRAM
        )

        self.documento = Document.objects.create(
            title="Política de devolução",
            status=Document.Status.INDEXADO,
        )
        self.chunk = self.chunk_do_documento(
            self.documento, "O prazo de devolução é de 30 dias."
        )

    @staticmethod
    def chunk_do_documento(documento, conteudo, posicao=0):
        return Chunk.objects.create(
            document=documento,
            content=conteudo,
            embedding=_vetor(posicao),
        )


class RespostaComInformacaoTests(PipelineTestCase):
    """Cenário do MVP: pergunta com informação disponível."""

    @mock.patch.object(pipeline.generator, "generate_answer")
    @mock.patch.object(pipeline.retriever, "retrieve")
    def test_resposta_fundamentada_com_fonte_identificada(self, retrieve, generate):
        retrieve.return_value = [
            {
                "chunk_id": self.chunk.pk,
                "content": "O prazo de devolução é de 30 dias.",
                "source": "Política de devolução",
                "score": 0.91,
            }
        ]
        generate.return_value = GenerationResult(
            text="O prazo é de 30 dias. [Fonte 1]",
            model="claude-teste",
            latency_ms=10,
        )

        resultado = pipeline.answer_question(
            "Qual o prazo de devolução?", self.conversa_web
        )

        # Resposta gerada com fundamento nas fontes (US16, RN03).
        self.assertIn("[Fonte 1]", resultado.text)
        self.assertFalse(resultado.insufficient)
        self.assertFalse(resultado.fallback)

        # Fonte identificada: documento, trecho e similaridade (US16).
        self.assertEqual(len(resultado.sources), 1)
        fonte = resultado.sources[0]
        self.assertEqual(fonte.document, "Política de devolução")
        self.assertEqual(fonte.content, "O prazo de devolução é de 30 dias.")
        self.assertEqual(fonte.similarity, 0.91)

        # O contexto foi repassado ao LLM (RN03).
        contexto = generate.call_args.args[1]
        self.assertEqual(contexto[0]["source"], "Política de devolução")

    @mock.patch.object(pipeline.generator, "generate_answer")
    @mock.patch.object(pipeline.retriever, "retrieve")
    def test_interacao_e_auditada_por_completo(self, retrieve, generate):
        """RN09: pergunta, resposta e cada trecho recuperado ficam registrados."""
        retrieve.return_value = [
            {
                "chunk_id": self.chunk.pk,
                "content": "O prazo de devolução é de 30 dias.",
                "source": "Política de devolução",
                "score": 0.91,
            }
        ]
        generate.return_value = GenerationResult(
            text="30 dias. [Fonte 1]", model="claude-teste", latency_ms=10
        )

        pipeline.answer_question("Prazo de devolução?", self.conversa_web)

        mensagens = self.conversa_web.messages.all()
        self.assertEqual(mensagens.count(), 2)
        self.assertEqual(mensagens[0].role, Message.Role.USER)
        self.assertEqual(mensagens[1].role, Message.Role.ASSISTANT)

        auditoria = Retrieval.objects.get()
        self.assertEqual(auditoria.message, mensagens[1])
        self.assertEqual(auditoria.chunk, self.chunk)
        self.assertEqual(auditoria.similarity, 0.91)

    @mock.patch.object(pipeline.generator, "generate_answer")
    @mock.patch.object(pipeline.retriever, "retrieve")
    def test_historico_da_conversa_vai_para_o_llm(self, retrieve, generate):
        """As mensagens anteriores são repassadas ao LLM (contexto)."""
        retrieve.return_value = [
            {
                "chunk_id": self.chunk.pk,
                "content": "O prazo é 30 dias.",
                "source": "Política",
                "score": 0.9,
            }
        ]
        generate.return_value = GenerationResult(
            text="Ok. [Fonte 1]", model="claude-teste", latency_ms=10
        )

        pipeline.answer_question("Primeira pergunta", self.conversa_web)
        pipeline.answer_question("Segunda pergunta", self.conversa_web)

        # Na segunda chamada o histórico contém a primeira pergunta.
        historico = generate.call_args.args[2]
        self.assertEqual(len(historico), 2)
        self.assertEqual(historico[0]["content"], "Primeira pergunta")


class SemInformacaoTests(PipelineTestCase):
    """Cenário do MVP: pergunta sem informação disponível (US17, RN04)."""

    @mock.patch.object(pipeline.generator, "generate_answer")
    @mock.patch.object(pipeline.retriever, "retrieve")
    def test_aviso_explicito_quando_nenhum_trecho_passa_no_limiar(
        self, retrieve, generate
    ):
        retrieve.return_value = []  # busca não achou nada acima do limiar

        resultado = pipeline.answer_question(
            "Qual o horário do zoológico?", self.conversa_web
        )

        # Comunicação explícita da insuficiência (RN04).
        self.assertTrue(resultado.insufficient)
        self.assertIn("Não encontrei essa informação", resultado.text)
        self.assertEqual(resultado.sources, [])

        # Sem conhecimento não há resposta gerada: o LLM nem é chamado.
        generate.assert_not_called()

    @override_settings(RAG_INSUFFICIENT_MESSAGE="Sem dados sobre isso.")
    @mock.patch.object(pipeline.generator, "generate_answer")
    @mock.patch.object(pipeline.retriever, "retrieve")
    def test_aviso_configuravel_por_variavel(self, retrieve, generate):
        """RNF Portabilidade: o aviso muda sem alterar código."""
        retrieve.return_value = []

        resultado = pipeline.answer_question("Pergunta?", self.conversa_web)

        self.assertEqual(resultado.text, "Sem dados sobre isso.")
        generate.assert_not_called()

    @mock.patch.object(pipeline.generator, "generate_answer")
    @mock.patch.object(pipeline.retriever, "retrieve")
    def test_aviso_tambem_fica_auditado(self, retrieve, generate):
        """RN09: até a recusa fica registrada na conversa."""
        retrieve.return_value = []

        pipeline.answer_question("Pergunta?", self.conversa_web)

        mensagens = self.conversa_web.messages.all()
        self.assertEqual(mensagens.count(), 2)
        self.assertEqual(mensagens[1].role, Message.Role.ASSISTANT)
        # Sem trechos recuperados não há auditoria de recuperação.
        self.assertEqual(Retrieval.objects.count(), 0)


class MesmoPipelineTests(PipelineTestCase):
    """RN06: Web e Telegram passam pelo mesmo pipeline."""

    @mock.patch.object(pipeline.generator, "generate_answer")
    @mock.patch.object(pipeline.retriever, "retrieve")
    def test_canais_produzem_o_mesmo_fluxo(self, retrieve, generate):
        retrieve.return_value = [
            {
                "chunk_id": self.chunk.pk,
                "content": "O prazo de devolução é de 30 dias.",
                "source": "Política de devolução",
                "score": 0.91,
            }
        ]
        generate.return_value = GenerationResult(
            text="30 dias. [Fonte 1]", model="claude-teste", latency_ms=10
        )

        resultado_web = pipeline.answer_question(
            "Qual o prazo?", self.conversa_web
        )
        resultado_telegram = pipeline.answer_question(
            "Qual o prazo?", self.conversa_telegram
        )

        # Mesma função, mesma resposta, mesma estrutura de fontes.
        self.assertEqual(resultado_web.text, resultado_telegram.text)
        self.assertEqual(resultado_web.sources, resultado_telegram.sources)

        # Cada canal audita na própria conversa (mensagens isoladas por ela).
        self.assertEqual(self.conversa_web.messages.count(), 2)
        self.assertEqual(self.conversa_telegram.messages.count(), 2)
        self.assertEqual(Retrieval.objects.count(), 2)

    @mock.patch.object(pipeline.retriever, "retrieve")
    def test_falha_na_busca_de_embeddings_usa_fallback(self, retrieve):
        """Falha de infraestrutura vira mensagem amigável, sem dados internos."""
        retrieve.side_effect = RetrievalError("HTTP 500: erro")

        resultado = pipeline.answer_question(
            "Qual o prazo?", self.conversa_web
        )

        self.assertTrue(resultado.fallback)
        self.assertNotIn("HTTP 500", resultado.text)
        self.assertNotIn("RetrievalError", resultado.text)


class RetrieverTests(PipelineTestCase):
    """Busca semântica mínima: indexados, limiar e top_k (RN02, US19)."""

    @mock.patch.object(retriever, "embed_texts")
    def test_somente_documentos_indexados_participam(self, embed):
        """RN02: documentos pendentes ou com erro ficam fora da busca."""
        embed.return_value = [_vetor(0)]

        pendente = Document.objects.create(
            title="Rascunho", status=Document.Status.PENDENTE
        )
        self.chunk_do_documento(pendente, "Conteúdo de rascunho ainda não indexado.")

        resultados = retriever.retrieve("Qual o prazo?")

        self.assertEqual(len(resultados), 1)
        self.assertEqual(resultados[0]["source"], "Política de devolução")

    @mock.patch.object(retriever, "embed_texts")
    @override_settings(RAG_SCORE_THRESHOLD=0.5)
    def test_limiar_descarta_trechos_pouco_similares(self, embed):
        """US17/RN04: trecho abaixo de RAG_SCORE_THRESHOLD não é usado."""
        embed.return_value = [_vetor(0)]
        # Vetor em outra posição = ortogonal ao da pergunta = similaridade 0.
        self.chunk_do_documento(self.documento, "Texto sem relação.", posicao=1)
        self.chunk.delete()  # remove o vetor igual criado no setUp

        resultados = retriever.retrieve("Qual o prazo?")

        self.assertEqual(resultados, [])

    @mock.patch.object(retriever, "embed_texts")
    @override_settings(RAG_TOP_K=1)
    def test_top_k_limita_quantidade_de_trechos(self, embed):
        """US19: top_k é configurável por variável de ambiente."""
        embed.return_value = [_vetor(0)]
        for indice in range(3):
            self.chunk_do_documento(
                self.documento, f"Trecho igual {indice}", posicao=0
            )

        resultados = retriever.retrieve("Qual o prazo?")

        self.assertEqual(len(resultados), 1)

    @mock.patch.object(retriever, "embed_texts")
    def test_resultado_traz_documento_trecho_e_similaridade(self, embed):
        """US16: o pipeline precisa de documento, texto e score."""
        embed.return_value = [_vetor(0)]

        resultados = retriever.retrieve("Qual o prazo de devolução?")

        self.assertEqual(len(resultados), 1)
        item = resultados[0]
        self.assertEqual(item["source"], "Política de devolução")
        self.assertEqual(item["content"], "O prazo de devolução é de 30 dias.")
        self.assertEqual(item["chunk_id"], self.chunk.pk)
        self.assertAlmostEqual(item["score"], 1.0, places=3)


class ConstrucaoDeContextoTests(PipelineTestCase):
    """Issue #10: contexto limitado por tokens, priorizando a similaridade."""

    def _trecho(self, chunk, score, conteudo):
        return {
            "chunk_id": chunk.pk,
            "content": conteudo,
            "source": "Doc",
            "score": score,
        }

    @override_settings(RAG_CONTEXT_MAX_TOKENS=22)
    @mock.patch.object(pipeline.generator, "generate_answer")
    @mock.patch.object(pipeline.retriever, "retrieve")
    def test_limite_descarta_os_trechos_menos_similares(self, retrieve, generate):
        # Cada trecho = "Doc" (1 token) + 30 caracteres (10 tokens) = 11 tokens.
        baixo = self.chunk_do_documento(self.documento, "b" * 30)
        medio = self.chunk_do_documento(self.documento, "m" * 30)
        retrieve.return_value = [
            self._trecho(baixo, 0.5, "b" * 30),
            self._trecho(self.chunk, 0.9, "a" * 30),
            self._trecho(medio, 0.7, "m" * 30),
        ]
        generate.return_value = GenerationResult(
            text="Resposta. [Fonte 1]", model="claude-teste", latency_ms=10
        )

        resultado = pipeline.answer_question("Pergunta?", self.conversa_web)

        # Só os dois mais similares, em ordem: é a numeração [Fonte N].
        contexto = generate.call_args.args[1]
        self.assertEqual([item["content"] for item in contexto], ["a" * 30, "m" * 30])
        self.assertEqual([fonte.similarity for fonte in resultado.sources], [0.9, 0.7])

        # Auditoria (RN09) registra exatamente o que o LLM recebeu.
        auditados = set(Retrieval.objects.values_list("chunk_id", flat=True))
        self.assertEqual(auditados, {self.chunk.pk, medio.pk})

    @override_settings(RAG_CONTEXT_MAX_TOKENS=10)
    @mock.patch.object(pipeline.generator, "generate_answer")
    @mock.patch.object(pipeline.retriever, "retrieve")
    def test_trecho_maior_que_o_limite_e_cortado(self, retrieve, generate):
        retrieve.return_value = [self._trecho(self.chunk, 0.9, "x" * 300)]
        generate.return_value = GenerationResult(
            text="Resposta. [Fonte 1]", model="claude-teste", latency_ms=10
        )

        pipeline.answer_question("Pergunta?", self.conversa_web)

        contexto = generate.call_args.args[1]
        self.assertEqual(len(contexto), 1)
        total = pipeline.estimate_tokens(contexto[0]["source"]) + pipeline.estimate_tokens(
            contexto[0]["content"]
        )
        self.assertLessEqual(total, 10)
        self.assertEqual(Retrieval.objects.count(), 1)
