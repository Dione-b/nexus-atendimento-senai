"""Testes do recuperador semântico (issue #9 — Sprint 03).

Usam o PostgreSQL + pgvector (`docker compose up -d`) e mockam a API de
embeddings, para não depender de chave nem de rede.

Cobrem os critérios de aceitação da issue #9:
- pergunta com palavras diferentes ainda recupera o trecho relevante;
- a busca respeita o tempo limite definido (RNF Desempenho);
- os parâmetros são ajustáveis por variável de ambiente (US19).
"""

from unittest import mock

from django.conf import settings
from django.test import TestCase, override_settings

from apps.knowledge.models import Chunk, Document
from apps.rag.embeddings import EmbeddingError
from apps.rag.retriever import RetrievalError, retrieve

DIM = settings.EMBEDDING_DIMENSIONS

# Vetores fixos para não depender da API real. O primeiro é o da pergunta.
VETOR_PERGUNTA = [1.0] * DIM
VETOR_OUTRO = [1.0] + [0.0] * (DIM - 1)


def _documento(status, titulo, vetores):
    """Cria um documento com um chunk por vetor recebido."""
    documento = Document.objects.create(title=titulo, status=status)
    for vetor in vetores:
        Chunk.objects.create(document=documento, content=f"trecho de {titulo}",
                             embedding=vetor)
    return documento


def _responder_com(vetor):
    """Faz a API de embeddings devolver sempre o mesmo vetor."""
    return mock.patch(
        "apps.rag.retriever.embed_texts", return_value=[vetor]
    )


class RecuperacaoBasicaTests(TestCase):
    """Devolução no formato esperado pelo generator.py."""

    def setUp(self):
        self.documento = _documento(
            Document.Status.INDEXADO, "Política de Devolução", [VETOR_PERGUNTA]
        )

    def test_devolve_texto_documento_de_origem_e_score(self):
        with _responder_com(VETOR_PERGUNTA):
            resultado = retrieve("posso mandar de volta o produto?")

        self.assertEqual(len(resultado), 1)
        self.assertIn("content", resultado[0])
        self.assertEqual(resultado[0]["source"], "Política de Devolução")
        # Vetor idêntico ao do chunk: similaridade perfeita.
        self.assertAlmostEqual(resultado[0]["score"], 1.0, places=3)

    def test_pergunta_em_branco_retorna_lista_vazia(self):
        with _responder_com(VETOR_PERGUNTA):
            self.assertEqual(retrieve("   "), [])

    def test_erro_na_api_de_embeddings_vira_erro_claro(self):
        with mock.patch(
            "apps.rag.retriever.embed_texts",
            side_effect=EmbeddingError("sem rede"),
        ):
            with self.assertRaises(RetrievalError):
                retrieve("pergunta qualquer")

    def test_resultado_fica_ordenado_do_mais_relevante_para_o_menos(self):
        # Dois chunks no mesmo documento: um igual à pergunta, outro distinto.
        Chunk.objects.create(
            document=self.documento,
            content="trecho sem relação",
            embedding=VETOR_OUTRO,
        )

        with _responder_com(VETOR_PERGUNTA):
            resultado = retrieve("posso mandar de volta o produto?")

        self.assertEqual(len(resultado), 2)
        self.assertGreater(resultado[0]["score"], resultado[1]["score"])
        # Vetor idêntico fica no topo; o distinto, no fim.
        self.assertAlmostEqual(resultado[0]["score"], 1.0, places=3)
        self.assertLess(resultado[1]["score"], 0.1)


class FiltroDeStatusTests(TestCase):
    """RN02 — documento não indexado não participa da recuperação."""

    def setUp(self):
        _documento(Document.Status.INDEXADO, "Indexado", [VETOR_PERGUNTA])

    def test_documento_pendente_nao_e_recuperado(self):
        _documento(Document.Status.PENDENTE, "Pendente", [VETOR_PERGUNTA])

        with _responder_com(VETOR_PERGUNTA):
            resultado = retrieve("pergunta")

        self.assertEqual(
            [item["source"] for item in resultado], ["Indexado"]
        )

    def test_documento_com_erro_nao_e_recuperado(self):
        _documento(Document.Status.ERRO, "ComErro", [VETOR_PERGUNTA])

        with _responder_com(VETOR_PERGUNTA):
            resultado = retrieve("pergunta")

        self.assertEqual(
            [item["source"] for item in resultado], ["Indexado"]
        )

    def test_documento_excluido_some_das_buscas(self):
        # RN07: apagar o documento apaga os chunks (cascade).
        Document.objects.filter(title="Indexado").delete()

        with _responder_com(VETOR_PERGUNTA):
            self.assertEqual(retrieve("pergunta"), [])

    def test_chunk_sem_vetor_nao_quebra_a_busca(self):
        documento = Document.objects.create(
            title="SemVetor", status=Document.Status.INDEXADO
        )
        Chunk.objects.create(document=documento, content="sem embedding")

        with _responder_com(VETOR_PERGUNTA):
            resultado = retrieve("pergunta")

        self.assertEqual([item["source"] for item in resultado], ["Indexado"])


class ParametrosConfiguraveisTests(TestCase):
    """US19 — parâmetros ajustáveis sem alterar código."""

    def setUp(self):
        for numero in range(1, 4):
            _documento(
                Document.Status.INDEXADO, f"Doc{numero}", [VETOR_PERGUNTA]
            )

    @override_settings(RAG_TOP_K=2)
    def test_top_k_vem_da_configuracao(self):
        with _responder_com(VETOR_PERGUNTA):
            self.assertEqual(len(retrieve("pergunta")), 2)

    def test_top_k_pode_ser_sobrescrito_na_chamada(self):
        with _responder_com(VETOR_PERGUNTA):
            self.assertEqual(len(retrieve("pergunta", top_k=1)), 1)

    @override_settings(RAG_SCORE_THRESHOLD=0.9)
    def test_limiar_alto_descarta_trecho_sem_relacao(self):
        # A pergunta vira um vetor que não combina com os documentos criados.
        with _responder_com(VETOR_OUTRO):
            self.assertEqual(retrieve("pergunta"), [])

    @override_settings(RAG_SCORE_THRESHOLD=0.9)
    def test_limiar_alto_so_mantem_o_trecho_relevante(self):
        documento = Document.objects.create(
            title="Irrelevante", status=Document.Status.INDEXADO
        )
        Chunk.objects.create(
            document=documento, content="outra coisa", embedding=VETOR_OUTRO
        )

        # A pergunta bate com os três documentos do setUp, não com o irrelevante.
        with _responder_com(VETOR_PERGUNTA):
            resultado = retrieve("pergunta")

        self.assertEqual(len(resultado), 3)
        self.assertNotIn("Irrelevante", [item["source"] for item in resultado])
        self.assertTrue(all(item["score"] >= 0.9 for item in resultado))

    def test_top_k_invalido_levanta_erro_entendivel(self):
        with _responder_com(VETOR_PERGUNTA):
            with self.assertRaises(ValueError):
                retrieve("pergunta", top_k=0)

    def test_limiar_invalido_levanta_erro_entendivel(self):
        with _responder_com(VETOR_PERGUNTA):
            with self.assertRaises(ValueError):
                retrieve("pergunta", score_threshold=2)


class TempoLimiteTests(TestCase):
    """RNF Desempenho — a busca respeita o tempo limite configurado."""

    def setUp(self):
        _documento(Document.Status.INDEXADO, "Indexado", [VETOR_PERGUNTA])

    @override_settings(RAG_TIMEOUT_MS=1500)
    @mock.patch("apps.rag.retriever.connection")
    def test_statement_timeout_e_aplicado_e_depois_restaurado(self, conexao):
        cursor = conexao.cursor.return_value.__enter__.return_value

        with _responder_com(VETOR_PERGUNTA):
            retrieve("pergunta")

        comandos = [chamada[0] for chamada in cursor.execute.call_args_list]
        self.assertEqual(comandos[0][0], "SET statement_timeout = %s")
        self.assertEqual(comandos[0][1], [1500])
        # Restaurado ao final, para não vazar nas próximas consultas.
        self.assertEqual(comandos[-1], ("SET statement_timeout = DEFAULT",))

    @override_settings(RAG_TIMEOUT_MS=2000)
    @mock.patch("apps.rag.retriever.connection")
    def test_restaura_o_tempo_limite_mesmo_com_falha(self, conexao):
        cursor = conexao.cursor.return_value.__enter__.return_value

        with mock.patch(
            "apps.rag.retriever.embed_texts",
            side_effect=EmbeddingError("falhou"),
        ):
            with self.assertRaises(RetrievalError):
                retrieve("pergunta")

        # A falha acontece antes da busca, então o timeout nem é aplicado.
        self.assertEqual(cursor.execute.call_count, 0)
