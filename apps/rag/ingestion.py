"""Ingestão de documentos na base de conhecimento (issue #8).

Orquestra o pipeline de ingestão (README, seção 4):
extração e chunking (`chunking.py`) → embeddings (`embeddings.py`).

Transições de status: pendente → indexando → indexado | erro.
A reindexação é idempotente: os chunks antigos são sempre substituídos.
"""

import logging

from apps.knowledge.models import Document

from .chunking import process_document
from .embeddings import embed_document

logger = logging.getLogger(__name__)


def ingest_document(document):
    """Indexa o documento de ponta a ponta. Retorna True se ficou "indexado"."""
    document.status = Document.Status.INDEXANDO
    document.error_message = ""
    document.save(update_fields=["status", "error_message"])
    logger.info("Indexando documento %s.", document.pk)

    try:
        chunks = process_document(document)
    except Exception:
        # Ex.: documento sem arquivo. O detalhe vai só para o log.
        logger.exception("Falha ao processar documento %s.", document.pk)
        document.chunks.all().delete()
        document.status = Document.Status.ERRO
        document.error_message = "Não foi possível ler o arquivo do documento."
        document.save(update_fields=["status", "error_message"])
        return False

    if not chunks:
        # process_document já marcou o documento como "erro".
        return False

    return embed_document(document)
