"""Recuperação semântica dos trechos mais relevantes (busca vetorial com pgvector).

Implementa a issue #9 (US15 e US19): recebe uma pergunta em texto, gera o
embedding correspondente e devolve os trechos mais parecidos do PostgreSQL,
usando a similaridade de cosseno sobre o índice HNSW criado na issue #3.

Contrato de saída (consumido por `apps/rag/pipeline.py`): lista de dicionários
{"content": ..., "source": ..., "score": ..., "chunk_id": ...} em ordem
decrescente de similaridade — a mais relevante primeiro. `chunk_id` permite ao
pipeline gravar a auditoria RN09 (Retrieval) sem refazer a busca.

Configuração por variáveis de ambiente (US19, RNF Portabilidade), lida em
`config/settings.py`: `RAG_TOP_K`, `RAG_SCORE_THRESHOLD` e `RAG_TIMEOUT_MS`,
documentadas no `.env.example`.

Regras de negócio atendidas:
- RN02: só participam documentos com status "indexado".
- RN07: documentos excluídos somem junto com os próprios chunks (cascade),
  então não há como recuperá-los.
- RN09: gravar em `Retrieval` exige a `Message`, que ainda não existe no
  momento da busca — isso é papel do `pipeline.py` (issue #12), não daqui.
"""

from __future__ import annotations

import logging
from contextlib import contextmanager
from dataclasses import dataclass

from django.conf import settings
from django.db import connection
from django.db.models import F
from pgvector.django import CosineDistance

from apps.knowledge.models import Chunk, Document
from apps.rag.embeddings import EmbeddingError, embed_texts

logger = logging.getLogger(__name__)


class RetrievalError(Exception):
    """Falha ao recuperar trechos (API de embeddings ou banco indisponível)."""


@dataclass(frozen=True)
class _Config:
    """Parâmetros de uma busca, resolvidos no momento da chamada."""

    top_k: int
    score_threshold: float
    timeout_ms: int


def retrieve(query: str, top_k: int | None = None, score_threshold: float | None = None):
    """Devolve os trechos mais parecidos com `query`, em ordem de relevância.

    Cada item é ``{"content": texto, "source": título do documento,
    "score": similaridade, "chunk_id": id do chunk}``, com `score` entre -1
    e 1 (1 = mesmo significado).

    - `top_k` e `score_threshold` sobrescrevem o configurado em ambiente.
    - Lista vazia quando nada passa no limiar ou a pergunta está em branco.
    - Levanta `RetrievalError` quando a recuperação não pode ser feita.
    """
    texto = (query or "").strip()
    if not texto:
        return []

    config = _configurar(top_k, score_threshold)

    try:
        vetor = embed_texts([texto])[0]
    except EmbeddingError as exc:
        logger.error("Falha ao embebedar a pergunta: %s", exc)
        raise RetrievalError(f"Não foi possível converter a pergunta: {exc}") from exc

    return _buscar(vetor, config)


def _configurar(top_k: int | None, score_threshold: float | None) -> _Config:
    """Resolve os parâmetros da busca, validando os valores informados na chamada."""
    resolved_top_k = settings.RAG_TOP_K if top_k is None else int(top_k)
    resolved_threshold = (
        settings.RAG_SCORE_THRESHOLD
        if score_threshold is None
        else float(score_threshold)
    )

    if resolved_top_k < 1:
        raise ValueError(
            f"top_k deve ser maior ou igual a 1 (recebido: {resolved_top_k})."
        )
    if not 0 <= resolved_threshold <= 1:
        raise ValueError(
            "score_threshold deve estar entre 0 e 1 "
            f"(recebido: {resolved_threshold})."
        )

    return _Config(
        top_k=resolved_top_k,
        score_threshold=resolved_threshold,
        timeout_ms=settings.RAG_TIMEOUT_MS,
    )


def searchable_chunks():
    """Chunks que podem participar da busca (RN02, RN07 — issue #8).

    Apenas trechos com vetor de documentos "indexado". Documentos pendentes,
    em indexação, com erro ou excluídos ficam de fora.
    """
    return Chunk.objects.filter(
        document__status=Document.Status.INDEXADO,
        # Chunk nunca indexado não tem vetor e quebraria a comparação.
        embedding__isnull=False,
    )


def _buscar(vetor, config: _Config) -> list[dict]:
    """Consulta o pgvector pela similaridade de cosseno e monta o resultado."""
    consulta = (
        searchable_chunks()
        .annotate(distancia=CosineDistance(F("embedding"), vetor))
        # O índice HNSW (vector_cosine_ops) atende a ordenação por <=>.
        .order_by("distancia")
        .select_related("document")
    )

    with _tempo_limite(config.timeout_ms):
        linhas = list(consulta[: config.top_k])

    return _montar(linhas, config.score_threshold)


def _montar(linhas, score_threshold: float) -> list[dict]:
    """Converte os chunks no formato consumido pelo pipeline, cortando pelo limiar.

    O corte vem depois do `top_k` e não muda o resultado: como a lista já vem
    ordenada por similaridade decrescente, filtrar por um limiar remove sempre
    um bloco do fim.
    """
    resultado = []
    for linha in linhas:
        score = 1 - linha.distancia  # distância de cosseno vira similaridade.
        if score < score_threshold:
            continue
        resultado.append(
            {
                "content": linha.content,
                "source": linha.document.title or "Documento",
                "score": round(score, 4),
                # Necessário ao pipeline gravar a auditoria RN09 (Retrieval).
                "chunk_id": linha.pk,
            }
        )
    return resultado


@contextmanager
def _tempo_limite(timeout_ms: int):
    """Aplica o tempo limite da busca ao connection atual (RNF Desempenho).

    `statement_timeout` é cancelado pelo PostgreSQL quando a query excede o
    limite. É restaurado em seguida para não vazar para as próximas consultas
    do mesmo processo.
    """
    with connection.cursor() as cursor:
        cursor.execute("SET statement_timeout = %s", [timeout_ms])
    try:
        yield
    finally:
        with connection.cursor() as cursor:
            cursor.execute("SET statement_timeout = DEFAULT")
