"""Recuperação semântica dos trechos mais relevantes (busca vetorial com pgvector).

Implementação mínima para destravar a issue #12 (pipeline de respostas); a
issue #9 pode evoluir este módulo sem mudar o contrato público.

Como funciona:
1. a pergunta do cliente é convertida em vetor pela mesma API de embeddings
   usada na indexação (`EMBEDDING_*` — decisão da seção 15 do README);
2. o pgvector ordena os chunks por similaridade de cosseno;
3. apenas documentos com status "indexado" participam (RN02) — documentos
   excluídos somem junto com seus chunks em cascata (RN07);
4. trechos com similaridade abaixo de `RAG_SCORE_THRESHOLD` são descartados
   (US17/RN04: sem trecho acima do limiar, o pipeline responde a falta de
   conhecimento);
5. no máximo `RAG_TOP_K` trechos são devolvidos (US19 — configurável por
   variável de ambiente, sem alterar código).
"""

from django.conf import settings
from pgvector.django import CosineDistance

from apps.knowledge.models import Chunk, Document

from .embeddings import embed_texts


def retrieve(question):
    """Devolve os trechos mais parecidos com a pergunta.

    Cada item é um dicionário com o conteúdo, o documento de origem e a
    similaridade (0 a 1):

        {"chunk": <Chunk>, "content": "...", "source": "Política.pdf",
         "similarity": 0.87}
    """
    top_k = settings.RAG_TOP_K
    threshold = settings.RAG_SCORE_THRESHOLD

    # A pergunta precisa virar vetor para ser comparada com os chunks.
    query_vector = embed_texts([question])[0]

    chunks = (
        Chunk.objects.filter(
            document__status=Document.Status.INDEXADO,
            embedding__isnull=False,
        )
        .annotate(distance=CosineDistance("embedding", query_vector))
        .filter(distance__lte=1 - threshold)  # distância baixa = similaridade alta
        .order_by("distance")[:top_k]
    )

    return [
        {
            "chunk": chunk,
            "content": chunk.content,
            "source": chunk.document.title,
            "similarity": round(1 - chunk.distance, 4),
        }
        for chunk in chunks
    ]
