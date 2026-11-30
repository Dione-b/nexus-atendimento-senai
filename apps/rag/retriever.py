"""Recuperação semântica dos trechos mais relevantes (busca vetorial com pgvector)."""

from apps.knowledge.models import Chunk, Document


def searchable_chunks():
    """Chunks que podem participar da busca (RN02, RN07).

    Apenas trechos com vetor de documentos "indexado". Documentos pendentes,
    em indexação, com erro ou excluídos ficam de fora. A busca semântica
    (issue #9) deve partir desta consulta.
    """
    return Chunk.objects.filter(
        document__status=Document.Status.INDEXADO,
        embedding__isnull=False,
    )
