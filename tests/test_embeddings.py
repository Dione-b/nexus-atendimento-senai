"""Testes do serviço de embeddings (issue #7 — Sprint 02).

Usam o PostgreSQL + pgvector (docker compose up -d) e mockam o cliente do SDK
`openai` para não depender de chave nem de rede.
"""

from unittest import mock

import httpx2
from django.conf import settings
from django.test import TestCase, override_settings
from openai import (
    APIConnectionError,
    APIStatusError,
    AuthenticationError,
    RateLimitError,
)

from apps.knowledge.models import Document
from apps.rag import embeddings as modulo_embeddings
from apps.rag.embeddings import EmbeddingError, embed_document, embed_texts

REQUISICAO = httpx2.Request(
    "POST", settings.EMBEDDING_BASE_URL.rstrip("/") + "/embeddings"
)

# Exceção do SDK correspondente a cada status HTTP testado.
_EXCECOES = {
    401: AuthenticationError,
    429: RateLimitError,
}


def _fake_response(vectors):
    """Monta a resposta do SDK no formato devolvido por `embeddings.create`."""
    response = mock.Mock()
    response.model_dump.return_value = {
        "data": [
            {"index": index, "embedding": vector}
            for index, vector in enumerate(vectors)
        ]
    }
    return response


def _fake_error(status_code, text="erro"):
    """Exceção do SDK com o status HTTP informado (401, 429, 503...)."""
    response = httpx2.Response(status_code, request=REQUISICAO, text=text)
    classe = _EXCECOES.get(status_code, APIStatusError)
    return classe(text, response=response, body=None)


def _fake_client(vectors=None, status_code=200, text=""):
    """Cliente do SDK falso: devolve os vetores ou falha com o status dado."""
    client = mock.Mock()
    if status_code == 200:
        client.embeddings.create.return_value = _fake_response(vectors or [])
    else:
        client.embeddings.create.side_effect = _fake_error(status_code, text)
    return client


@override_settings(EMBEDDING_BACKOFF=0)
class EmbedTextsTestCase(TestCase):
    """Serviço em lote: envio, validação de dimensão e retry."""

    def _patch(self, client):
        return mock.patch("apps.rag.embeddings._get_client", return_value=client)

    def test_retorna_um_vetor_por_texto(self):
        dim = settings.EMBEDDING_DIMENSIONS
        client = _fake_client([[0.1] * dim, [0.2] * dim])

        with self._patch(client):
            vectors = embed_texts(["texto um", "texto dois"])

        self.assertEqual(len(vectors), 2)
        self.assertEqual(len(vectors[0]), dim)

    def test_envia_modelo_e_dimensao_configurados(self):
        """A requisição usa o modelo e a dimensão definidos no settings."""
        dim = settings.EMBEDDING_DIMENSIONS
        client = _fake_client([[0.1] * dim])

        with self._patch(client):
            embed_texts(["texto"])

        kwargs = client.embeddings.create.call_args.kwargs
        self.assertEqual(kwargs["model"], settings.EMBEDDING_MODEL)
        self.assertEqual(kwargs["dimensions"], dim)

    def test_erro_de_dimensao_e_invalido(self):
        client = _fake_client([[0.1, 0.2]])  # dimensão errada

        with self._patch(client):
            with self.assertRaises(EmbeddingError):
                embed_texts(["texto"])

    def test_erro_definitivo_nao_tenta_de_novo(self):
        # 401 = chave inválida: falha imediata, sem retry.
        client = _fake_client(status_code=401, text="unauthorized")

        with self._patch(client):
            with self.assertRaises(EmbeddingError):
                embed_texts(["texto"])

        self.assertEqual(client.embeddings.create.call_count, 1)

    def test_erro_transitorio_tenta_de_novo(self):
        dim = settings.EMBEDDING_DIMENSIONS
        # Primeira tentativa falha (503), segunda retorna os vetores.
        client = mock.Mock()
        client.embeddings.create.side_effect = [
            _fake_error(503, "unavailable"),
            _fake_response([[0.1] * dim]),
        ]

        with self._patch(client):
            vectors = embed_texts(["texto"])

        self.assertEqual(len(vectors), 1)
        self.assertEqual(client.embeddings.create.call_count, 2)

    def test_erro_de_rede_tenta_de_novo(self):
        """Falha de conexão/timeout é transitória e também é repetida."""
        dim = settings.EMBEDDING_DIMENSIONS
        client = mock.Mock()
        client.embeddings.create.side_effect = [
            APIConnectionError(request=REQUISICAO),
            _fake_response([[0.1] * dim]),
        ]

        with self._patch(client):
            vectors = embed_texts(["texto"])

        self.assertEqual(len(vectors), 1)
        self.assertEqual(client.embeddings.create.call_count, 2)

    def test_texto_vazio_e_invalido(self):
        """Texto em branco é rejeitado antes de chamar o provedor."""
        with self.assertRaises(EmbeddingError):
            embed_texts(["   ", ""])

    def test_chave_vazia_usa_placeholder(self):
        """Sem chave (ex.: Ollama local) o SDK ainda é construído."""
        with override_settings(EMBEDDING_API_KEY=""):
            with mock.patch("apps.rag.embeddings.OpenAI") as openai_cls:
                modulo_embeddings._client = None
                modulo_embeddings._client_key = None
                modulo_embeddings._get_client()

        self.assertEqual(
            openai_cls.call_args.kwargs["api_key"],
            modulo_embeddings.PLACEHOLDER_API_KEY,
        )
        # Limpa o cache para não vazar para os próximos testes.
        modulo_embeddings._client = None
        modulo_embeddings._client_key = None


@override_settings(EMBEDDING_BACKOFF=0)
class EmbedDocumentTestCase(TestCase):
    """Indexação de um documento: gravação dos vetores e estado."""

    def _criar_documento(self, titulos_chunks):
        document = Document.objects.create(title="Política de devolução")
        for content in titulos_chunks:
            document.chunks.create(content=content)
        return document

    def _patch(self, client):
        return mock.patch("apps.rag.embeddings._get_client", return_value=client)

    def test_documento_indexado_com_vetores_corretos(self):
        dim = settings.EMBEDDING_DIMENSIONS
        client = _fake_client([[0.1] * dim, [0.2] * dim])
        document = self._criar_documento(["trecho um", "trecho dois"])

        with self._patch(client):
            sucesso = embed_document(document)

        self.assertTrue(sucesso)
        document.refresh_from_db()
        self.assertEqual(document.status, Document.Status.INDEXADO)
        for chunk in document.chunks.all():
            self.assertIsNotNone(chunk.embedding)
            self.assertEqual(len(chunk.embedding), dim)

    def test_falha_na_api_marca_erro_e_nao_deixa_chunk_sem_vetor(self):
        # Erro definitivo (401): a API falhou antes de gerar qualquer vetor.
        client = _fake_client(status_code=401, text="unauthorized")
        document = self._criar_documento(["trecho um", "trecho dois"])

        with self._patch(client):
            sucesso = embed_document(document)

        self.assertFalse(sucesso)
        document.refresh_from_db()
        self.assertEqual(document.status, Document.Status.ERRO)
        self.assertNotEqual(document.error_message, "")
        # Critério: nenhum chunk fica registrado sem vetor.
        self.assertEqual(document.chunks.filter(embedding__isnull=True).count(), 0)

    def test_mensagem_de_erro_e_clara_para_o_administrador(self):
        """RN08: a mensagem não expõe a resposta crua da API."""
        client = _fake_client(status_code=401, text="unauthorized")
        document = self._criar_documento(["trecho um"])

        with self._patch(client):
            embed_document(document)

        document.refresh_from_db()
        self.assertIn("Chave da API de embeddings", document.error_message)
        self.assertNotIn("unauthorized", document.error_message)

    def test_reprocessamento_nao_duplica_chunks(self):
        dim = settings.EMBEDDING_DIMENSIONS
        client = _fake_client([[0.1] * dim, [0.2] * dim])
        document = self._criar_documento(["antigo"])

        with self._patch(client):
            embed_document(document, texts=["trecho um", "trecho dois"])
            embed_document(document, texts=["trecho um", "trecho dois"])

        self.assertEqual(document.chunks.count(), 2)

    def test_documento_sem_chunks_fica_com_erro(self):
        client = _fake_client()
        document = Document.objects.create(title="Vazio")

        with self._patch(client):
            sucesso = embed_document(document, texts=["   ", ""])

        self.assertFalse(sucesso)
        document.refresh_from_db()
        self.assertEqual(document.status, Document.Status.ERRO)
        client.embeddings.create.assert_not_called()
