"""Estratégias de chunking: extração de texto e divisão dos documentos em trechos.

Este módulo é responsável pela etapa de *chunking* do pipeline de ingestão
(README, seção 7): extrair o texto bruto de arquivos PDF/TXT/MD e dividi-lo
em trechos (chunks) de tamanho configurável, com sobreposição, preservando
parágrafos e títulos para manter o contexto.

Os trechos são persistidos como ``Chunk`` vinculados a um ``Document``
(app ``knowledge``). A geração de embeddings e a transição final de status
para ``indexado`` ficam a cargo das issues #7 e #8.
"""

import io
import logging
import os
from pathlib import Path
from typing import Any

from pypdf import PdfReader

logger = logging.getLogger(__name__)

# Extensões de arquivo suportadas pelo MVP.
SUPPORTED_EXTENSIONS = {".pdf", ".txt", ".md"}


class UnsupportedFileTypeError(ValueError):
    """Levantada quando o tipo de arquivo não é suportado pelo extrator."""


class EmptyTextError(ValueError):
    """Levantada quando não foi possível extrair texto útil do documento."""


# ---------------------------------------------------------------------
# Configuração (tamanho e sobreposição)
# ---------------------------------------------------------------------
def _default_chunk_size() -> int:
    try:
        from django.conf import settings

        value = getattr(settings, "CHUNK_SIZE", None)
        if value is not None:
            return int(value)
    except Exception:  # pragma: no cover - fallback fora do Django
        pass
    return int(os.getenv("CHUNK_SIZE", "500"))


def _default_chunk_overlap() -> int:
    try:
        from django.conf import settings

        value = getattr(settings, "CHUNK_OVERLAP", None)
        if value is not None:
            return int(value)
    except Exception:  # pragma: no cover - fallback fora do Django
        pass
    return int(os.getenv("CHUNK_OVERLAP", "50"))


# ---------------------------------------------------------------------
# Detecção de tipo e leitura de bytes
# ---------------------------------------------------------------------
def _detect_extension(source: Any, filename: str = None) -> str:
    if filename:
        return Path(filename).suffix.lower()
    if isinstance(source, (str, Path)):
        return Path(source).suffix.lower()
    # Django FieldFile / UploadedFile
    name = getattr(source, "name", None)
    if name:
        return Path(name).suffix.lower()
    return ""


def _read_bytes(source: Any) -> bytes:
    """Lê os bytes de um caminho, bytes, FieldFile ou objeto file-like."""
    if isinstance(source, (str, Path)):
        with open(source, "rb") as fh:
            return fh.read()
    if isinstance(source, (bytes, bytearray)):
        return bytes(source)
    # Django FieldFile possui .open() e .path
    if hasattr(source, "open") and hasattr(source, "path"):
        try:
            with source.open("rb") as fh:
                return fh.read()
        except Exception:
            pass
    # file-like genérico
    data = source.read()
    if isinstance(data, str):
        data = data.encode("utf-8")
    try:
        source.seek(0)
    except Exception:
        pass
    return data


# ---------------------------------------------------------------------
# Extratores por tipo
# ---------------------------------------------------------------------
def extract_text_from_pdf(data: bytes) -> str:
    """Extrai texto de bytes de um PDF usando pypdf."""
    reader = PdfReader(io.BytesIO(data))
    parts: list[str] = []
    for page in reader.pages:
        try:
            parts.append(page.extract_text() or "")
        except Exception as exc:  # pragma: no cover - robustez
            logger.warning("Falha ao extrair página do PDF: %s", exc)
    return "\n\n".join(parts)


def extract_text_from_txt(data: bytes) -> str:
    """Extrai texto de um arquivo TXT."""
    return data.decode("utf-8", errors="replace")


def extract_text_from_md(data: bytes) -> str:
    """Extrai texto de um arquivo Markdown (tratado como texto puro)."""
    return data.decode("utf-8", errors="replace")


def extract_text(source: Any, filename: str = None) -> str:
    """Extrai texto de um arquivo PDF/TXT/MD.

    ``source`` pode ser um caminho (str/Path), bytes, um FieldFile/UploadedFile
    do Django ou um objeto file-like. ``filename`` é usado para detectar o tipo
    quando ``source`` não tiver nome.
    """
    ext = _detect_extension(source, filename)
    if ext not in SUPPORTED_EXTENSIONS:
        raise UnsupportedFileTypeError(
            f"Tipo de arquivo não suportado: {ext!r}. "
            f"Suportados: {sorted(SUPPORTED_EXTENSIONS)}"
        )

    data = _read_bytes(source)

    if ext == ".pdf":
        text = extract_text_from_pdf(data)
    elif ext == ".txt":
        text = extract_text_from_txt(data)
    else:  # .md
        text = extract_text_from_md(data)

    return text or ""


# ---------------------------------------------------------------------
# Chunking
# ---------------------------------------------------------------------
def chunk_text(
    text: str,
    chunk_size: int = None,
    chunk_overlap: int = None,
) -> list[str]:
    """Divide ``text`` em trechos de até ``chunk_size`` caracteres.

    A quebra prefere limites de parágrafo (``\\n\\n``), depois linha, frase e
    espaço, preservando o contexto. A sobreposição (``chunk_overlap``) é
    aplicada entre trechos consecutivos. Trechos vazios são descartados.
    """
    if chunk_size is None:
        chunk_size = _default_chunk_size()
    if chunk_overlap is None:
        chunk_overlap = _default_chunk_overlap()

    chunk_size = int(chunk_size)
    chunk_overlap = int(chunk_overlap)

    if chunk_size <= 0:
        raise ValueError("chunk_size deve ser maior que zero.")
    if chunk_overlap < 0 or chunk_overlap >= chunk_size:
        raise ValueError(
            "chunk_overlap deve ser >= 0 e menor que chunk_size."
        )

    text = (text or "").strip()
    if not text:
        return []

    chunks: list[str] = []
    start = 0
    n = len(text)
    separators = ("\n\n", "\n", ". ", " ")

    while start < n:
        end = min(start + chunk_size, n)

        if end < n:
            best = start
            for sep in separators:
                idx = text.rfind(sep, start, end)
                if idx != -1:
                    candidate = idx + len(sep)
                    if candidate > best:
                        best = candidate
            if best > start:
                end = best

        chunk = text[start:end].strip()
        if chunk:
            chunks.append(chunk)

        if end >= n:
            break
        # avança com sobreposição, garantindo progresso
        start = max(end - chunk_overlap, start + 1)

    # remove trechos vazios residuais
    return [c for c in chunks if c.strip()]


# ---------------------------------------------------------------------
# Persistência
# ---------------------------------------------------------------------
def process_document(
    document: Any,
    source: Any = None,
    filename: str = None,
    chunk_size: int = None,
    chunk_overlap: int = None,
) -> list:
    """Extrai, faz chunking e persiste os ``Chunk`` de um ``Document``.

    - Usa ``document.arquivo`` como fonte quando ``source`` não é informado.
    - Remove trechos antigos (idempotência para reprocessamento).
    - Marca o documento como ``erro`` (com ``error_message``) se não houver
      texto extraível ou se a extração/chunking falhar, sem propagar a
      exceção (não derruba o pipeline).
    - Não altera o status para ``indexado`` (responsabilidade da issue #8).

    Retorna a lista de ``Chunk`` criados.
    """
    from apps.knowledge.models import Chunk, Document

    if source is None:
        source = getattr(document, "arquivo", None)

    if not source:
        raise ValueError(
            "Nenhuma fonte de arquivo fornecida para o documento."
        )

    # idempotência: remove trechos anteriores
    try:
        document.chunks.all().delete()
    except Exception:
        pass

    # extração
    try:
        text = extract_text(source, filename=filename)
    except Exception as exc:
        logger.exception("Falha na extração do documento %s: %s", getattr(document, "pk", "?"), exc)
        document.status = Document.Status.ERRO
        document.error_message = (
            "Não foi possível ler o arquivo. Verifique se ele não está "
            "corrompido ou incompleto e envie novamente."
        )
        document.save(update_fields=["status", "error_message"])
        return []

    if not text or not text.strip():
        logger.warning("Documento %s sem texto extraível.", getattr(document, "pk", "?"))
        document.status = Document.Status.ERRO
        document.error_message = (
            "O arquivo não tem texto selecionável (ex.: PDF escaneado ou "
            "salvo como imagem). Envie uma versão com texto."
        )
        document.save(update_fields=["status", "error_message"])
        return []

    # chunking
    try:
        pieces = chunk_text(text, chunk_size=chunk_size, chunk_overlap=chunk_overlap)
    except Exception as exc:
        logger.exception("Falha no chunking do documento %s: %s", getattr(document, "pk", "?"), exc)
        document.status = Document.Status.ERRO
        document.error_message = "Não foi possível dividir o texto em trechos."
        document.save(update_fields=["status", "error_message"])
        return []

    if not pieces:
        document.status = Document.Status.ERRO
        document.error_message = "Chunking não gerou trechos."
        document.save(update_fields=["status", "error_message"])
        return []

    created: list = []
    for piece in pieces:
        if not piece.strip():
            continue
        created.append(Chunk.objects.create(document=document, content=piece))

    return created
