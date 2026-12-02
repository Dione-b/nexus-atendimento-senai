"""Views do app knowledge (base de conhecimento) — US10, US12 e US13.

Todas as views exigem o papel ``administrador`` (RN01).
"""

import logging

from django.contrib import messages
from django.core.files.utils import SuspiciousFileOperation
from django.db import IntegrityError
from django.db.models import Count
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST

from apps.accounts.permissions import administrador_required
from apps.rag.ingestion import ingest_document

from .forms import DocumentUploadForm
from .models import Document

logger = logging.getLogger(__name__)


@administrador_required
def document_list(request):
    """Lista os documentos com o estado da indexação (US14) e o formulário."""
    documentos = Document.objects.select_related("enviado_por").annotate(
        total_chunks=Count("chunks")
    )
    contexto = {
        "documentos": documentos,
        "form": DocumentUploadForm(),
    }
    return render(request, "knowledge/document_list.html", contexto)


@administrador_required
@require_POST
def document_upload(request):
    """Recebe o upload (HTMX ou POST tradicional) e cria o documento."""
    form = DocumentUploadForm(request.POST, request.FILES)

    if not form.is_valid():
        # Resposta parcial para o HTMX: apenas a mensagem de erro, sem trace.
        return render(
            request,
            "knowledge/partials/document_form.html",
            {"form": form},
        )

    try:
        documento = form.save(commit=False)
        documento.enviado_por = request.user
        documento.save()
    except (IntegrityError, OSError):
        # Falha de armazenamento/gravação: mensagem segura, sem expor detalhes.
        form.add_error(None, "Não foi possível gravar o arquivo. Tente novamente.")
        return render(
            request,
            "knowledge/partials/document_form.html",
            {"form": form},
        )

    # Indexação síncrona logo após o upload (issue #8).
    if ingest_document(documento):
        messages.success(request, f'Documento "{documento.title}" enviado e indexado.')
    else:
        messages.error(
            request,
            f'Documento "{documento.title}" enviado, mas a indexação falhou. '
            "Veja o status na lista.",
        )

    if request.headers.get("HX-Request"):
        # HTMX: instrui o navegador a recarregar a página com o novo documento.
        resposta = HttpResponse(status=200)
        resposta["HX-Redirect"] = reverse("knowledge:document_list")
        return resposta

    return redirect("knowledge:document_list")


@administrador_required
def document_edit(request, pk):
    """Edita o título e/ou troca o arquivo do documento (US12, RN07).

    GET exibe o formulário; POST valida com as mesmas regras do upload.
    A troca de arquivo dispara a reindexação, que substitui os chunks
    antigos pelos novos (RN07); alterar só o título não reindexa.
    """
    documento = get_object_or_404(Document, pk=pk)

    if request.method == "POST":
        form = DocumentUploadForm(request.POST, request.FILES, instance=documento)
        if not form.is_valid():
            # Resposta parcial para o HTMX: apenas o formulário com os erros.
            return render(
                request,
                "knowledge/partials/document_edit_form.html",
                {"form": form, "documento": documento},
            )

        arquivo_mudou = "arquivo" in form.changed_data
        try:
            documento = form.save()
        except (IntegrityError, OSError):
            # Falha de armazenamento/gravação: mensagem segura, sem trace.
            form.add_error(None, "Não foi possível gravar o arquivo. Tente novamente.")
            return render(
                request,
                "knowledge/partials/document_edit_form.html",
                {"form": form, "documento": documento},
            )

        if arquivo_mudou:
            # Reindexa ao trocar o arquivo (RN07): o pipeline de ingestão
            # remove os chunks antigos e grava os novos.
            if ingest_document(documento):
                messages.success(
                    request,
                    f'Documento "{documento.title}" atualizado e reindexado.',
                )
            else:
                messages.error(
                    request,
                    f'Documento "{documento.title}" atualizado, mas a indexação falhou. '
                    "Veja o status na lista.",
                )
        else:
            messages.success(request, f'Documento "{documento.title}" atualizado.')

        if request.headers.get("HX-Request"):
            # HTMX: recarrega a listagem com o documento já atualizado.
            resposta = HttpResponse(status=200)
            resposta["HX-Redirect"] = reverse("knowledge:document_list")
            return resposta

        return redirect("knowledge:document_list")

    form = DocumentUploadForm(instance=documento)
    return render(
        request,
        "knowledge/document_edit.html",
        {"form": form, "documento": documento},
    )


@administrador_required
@require_POST
def document_delete(request, pk):
    """Exclui o documento, seus chunks e o arquivo físico (US13, RN07).

    A confirmação acontece no cliente (``hx-confirm``); o POST é obrigatório
    para que um GET nunca exclua nada.
    """
    documento = get_object_or_404(Document, pk=pk)
    titulo = documento.title
    storage = documento.arquivo.storage
    nome_arquivo = documento.arquivo.name

    # O cascade do FK remove os chunks junto com o documento (RN07).
    documento.delete()

    # Remove o arquivo de MEDIA_ROOT; uma falha aqui não desfaz a exclusão.
    if nome_arquivo:
        try:
            storage.delete(nome_arquivo)
        except (OSError, SuspiciousFileOperation) as exc:
            logger.warning("Arquivo %s não pôde ser removido: %s", nome_arquivo, exc)

    messages.success(request, f'Documento "{titulo}" excluído da base.')

    if request.headers.get("HX-Request"):
        # HTMX: instrui o navegador a recarregar a listagem sem o documento.
        resposta = HttpResponse(status=200)
        resposta["HX-Redirect"] = reverse("knowledge:document_list")
        return resposta

    return redirect("knowledge:document_list")
