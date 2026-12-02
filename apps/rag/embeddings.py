"""Geração de embeddings dos trechos com o modelo de embeddings do projeto.

Decisão registrada no README (seção 15): a geração usa uma API compatível
com OpenAI — endpoint, modelo, dimensão e lotes são configurados pelas
variáveis de ambiente `EMBEDDING_*` (veja `.env.example`).

Usa o SDK oficial `openai`, que conversa com qualquer provedor compatível
(OpenRouter, OpenAI, Azure, Groq, LiteLLM e Ollama local).
"""

import logging
import time

import openai
from django.conf import settings
from django.db import transaction
from openai import OpenAI

from apps.knowledge.models import Chunk, Document

logger = logging.getLogger(__name__)

# Chave enviada quando EMBEDDING_API_KEY está vazia. O SDK exige um valor não
# nulo para ser construído; em provedores locais (Ollama) ele é ignorado.
# Em provedores remotos a chamada volta 401 e vira a mensagem clara do .env.
PLACEHOLDER_API_KEY = "sem-chave"


class EmbeddingError(Exception):
    """Erro ao gerar embeddings (API indisponível ou resposta inválida).

    `str(exc)` traz o detalhe técnico (vai para o log); `user_message` é o
    texto mostrado ao administrador no status do documento.
    """

    def __init__(self, message, user_message="Resposta inválida do serviço de embeddings."):
        super().__init__(message)
        self.user_message = user_message


def _user_message_for(status_code):
    """Mensagem clara para o administrador a partir do status HTTP."""
    if status_code in (401, 403):
        return "Chave da API de embeddings ausente ou inválida. Verifique o .env."
    if status_code == 429:
        return "Limite de uso da API de embeddings atingido. Tente reindexar mais tarde."
    return "Serviço de embeddings indisponível. Tente reindexar mais tarde."


def _status_of(error):
    """Status HTTP de uma exceção do SDK (None em falha de rede/timeout)."""
    return getattr(error, "status_code", None)


def _is_retryable(error):
    """Repete em falha de rede, 429 (rate limit) e 5xx. 4xx é definitivo."""
    if isinstance(error, openai.APIConnectionError):
        return True
    status = _status_of(error)
    return status == 429 or (status is not None and status >= 500)


# Cliente reutilizado entre chamadas (pools de conexão do httpx). A chave evita
# reconstruir quando o .env muda em runtime (ex.: testes com override_settings).
_client = None
_client_key = None


def _get_client():
    """Cliente do SDK para o endpoint/timeout configurados no settings."""
    global _client, _client_key

    key = (settings.EMBEDDING_BASE_URL, settings.EMBEDDING_API_KEY, settings.EMBEDDING_TIMEOUT)
    if _client_key != key:
        # max_retries=0: o retry é feito aqui, para registrar latência e erros.
        _client = OpenAI(
            api_key=settings.EMBEDDING_API_KEY or PLACEHOLDER_API_KEY,
            base_url=settings.EMBEDDING_BASE_URL,
            timeout=settings.EMBEDDING_TIMEOUT,
            max_retries=0,
        )
        _client_key = key
    return _client


def embed_texts(texts):
    """Retorna um vetor (lista de floats) para cada texto recebido.

    Os textos são enviados em lotes de `EMBEDDING_BATCH_SIZE`, com retry e
    backoff exponencial em falhas transitórias (rede, 429, 5xx).
    """
    if not texts:
        return []
    if any(not str(text).strip() for text in texts):
        # Rejeita antes de gastar uma chamada à API com entrada inválida.
        raise EmbeddingError("Não é possível vetorizar um texto vazio.")

    vectors = []
    batch_size = settings.EMBEDDING_BATCH_SIZE
    for start in range(0, len(texts), batch_size):
        batch = texts[start:start + batch_size]
        payload = _post_embeddings(batch)
        vectors.extend(_extract_vectors(payload, len(batch)))
    return vectors


def embed_document(document, texts=None):
    """Indexa um documento: grava os vetores dos chunks e atualiza o status.

    - `texts` (opcional): substitui os chunks do documento antes de gerar os
      vetores. Sempre apaga os antigos primeiro — o reprocessamento não
      duplica chunks.
    - Sucesso: todos os chunks recebem vetor e o documento fica "indexado".
    - Falha: o documento fica "erro" e nenhum chunk fica sem vetor.

    Retorna True em caso de sucesso e False em caso de falha.
    """
    if texts is not None:
        _replace_chunks(document, texts)

    chunks = list(document.chunks.all())
    if not chunks:
        _mark_error(document, "Nenhum chunk para indexar.")
        return False

    try:
        vectors = embed_texts([chunk.content for chunk in chunks])
    except EmbeddingError as exc:
        logger.error("Falha ao indexar documento %s: %s", document.pk, exc)
        with transaction.atomic():
            # Nenhum chunk pode ficar sem vetor: remove os que não receberam.
            document.chunks.filter(embedding__isnull=True).delete()
            _mark_error(document, exc.user_message)
        return False

    with transaction.atomic():
        for chunk, vector in zip(chunks, vectors):
            chunk.embedding = vector
            chunk.save(update_fields=["embedding"])
        document.status = Document.Status.INDEXADO
        document.error_message = ""
        document.save(update_fields=["status", "error_message"])

    logger.info("Documento %s indexado com %d chunks.", document.pk, len(chunks))
    return True


def _post_embeddings(batch):
    """Chama a API de embeddings uma vez por lote, com retry e backoff.

    Repete em falha de rede, 429 (rate limit) e 5xx. Erros 4xx (ex.: chave
    inválida) são definitivos e interrompem as tentativas.

    Devolve o payload no formato da API ({"data": [...]}) para que
    `_extract_vectors` valide a resposta igual para qualquer provedor.
    """
    attempts = settings.EMBEDDING_MAX_RETRIES + 1
    last_error = "erro desconhecido"
    last_status = None

    for attempt in range(attempts):
        try:
            response = _get_client().embeddings.create(
                model=settings.EMBEDDING_MODEL,
                input=batch,
                # A coluna do pgvector tem tipo fixo: sem este parâmetro o
                # modelo devolveria 1536 e o INSERT seria rejeitado.
                dimensions=settings.EMBEDDING_DIMENSIONS,
            )
        except Exception as exc:
            last_status = _status_of(exc)
            # Trunca para não logar resposta inteira (RN08).
            last_error = (str(exc) or type(exc).__name__)[:300]
            retryable = _is_retryable(exc)
        else:
            return response.model_dump()

        if not retryable:
            break
        if attempt < attempts - 1:
            time.sleep(settings.EMBEDDING_BACKOFF * (2 ** attempt))

    raise EmbeddingError(
        f"Falha ao chamar a API de embeddings: {last_error}",
        user_message=_user_message_for(last_status),
    )


def _extract_vectors(payload, expected_count):
    """Lê os vetores da resposta da API e valida a dimensão configurada."""
    data = payload.get("data") if isinstance(payload, dict) else None
    if not isinstance(data, list):
        raise EmbeddingError("Resposta da API de embeddings não contém 'data'.")

    # A API pode devolver os vetores fora de ordem; o campo "index" garante
    # que cada texto receba o seu próprio vetor.
    items = sorted(data, key=lambda item: item.get("index", 0))
    vectors = [item.get("embedding") for item in items]

    if len(vectors) != expected_count:
        raise EmbeddingError(
            f"API retornou {len(vectors)} vetores para {expected_count} textos."
        )

    dimensions = settings.EMBEDDING_DIMENSIONS
    for position, vector in enumerate(vectors):
        if not isinstance(vector, list) or len(vector) != dimensions:
            raise EmbeddingError(
                f"Vetor {position} com dimensão diferente de {dimensions}."
            )
    return vectors


def _replace_chunks(document, texts):
    """Recria os chunks do documento a partir dos textos recebidos.

    Apaga sempre os chunks antigos antes de criar os novos: o
    reprocessamento não duplica chunks.
    """
    with transaction.atomic():
        document.chunks.all().delete()
        Chunk.objects.bulk_create(
            [
                Chunk(document=document, content=text)
                for text in texts
                if text and text.strip()
            ]
        )


def _mark_error(document, message):
    """Marca o documento como erro e registra o motivo (observabilidade)."""
    document.status = Document.Status.ERRO
    document.error_message = message
    document.save(update_fields=["status", "error_message"])
