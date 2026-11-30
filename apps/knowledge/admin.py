"""Registros de modelos no Django Admin do app knowledge."""

from django.contrib import admin, messages

from apps.accounts.admin_site import nexus_admin_site
from apps.rag.ingestion import ingest_document

from .forms import DocumentUploadForm
from .models import Chunk, Document


class ChunkInline(admin.TabularInline):
    """Trechos do documento; o embedding vetorial fica oculto."""

    model = Chunk
    extra = 0
    exclude = ("embedding",)
    ordering = ("id",)


@admin.register(Document, site=nexus_admin_site)
class DocumentAdmin(admin.ModelAdmin):
    """Documentos da base de conhecimento (RN01 — só administradores).

    Mostra o estado da indexação (US14) e reindexa ao cadastrar, ao trocar
    o arquivo (RN07) ou pela ação "Reindexar" (issue #8).
    """

    list_display = (
        "title", "status", "enviado_por", "chunk_count", "short_error", "created_at",
    )
    # Mesmas validações de tamanho, tipo e conteúdo da tela de upload.
    form = DocumentUploadForm
    list_filter = ("status", "created_at")
    search_fields = ("title",)
    readonly_fields = (
        "status", "error_message", "created_at", "atualizado_em", "enviado_por",
    )
    date_hierarchy = "created_at"
    inlines = (ChunkInline,)
    actions = ("reindexar",)

    @admin.display(description="chunks")
    def chunk_count(self, obj):
        return obj.chunks.count()

    @admin.display(description="erro")
    def short_error(self, obj):
        return obj.error_message[:80]

    def save_related(self, request, form, formsets, change):
        """Indexa depois de salvar tudo: novo documento ou arquivo trocado."""
        super().save_related(request, form, formsets, change)
        if not change or "arquivo" in form.changed_data:
            self._indexar(request, [form.instance])

    @admin.action(description="Reindexar documentos selecionados")
    def reindexar(self, request, queryset):
        self._indexar(request, queryset)

    def _indexar(self, request, documentos):
        falhas = [doc.title for doc in documentos if not ingest_document(doc)]
        if falhas:
            self.message_user(
                request,
                "Falha na indexação: " + ", ".join(falhas) + ". Veja o status.",
                messages.ERROR,
            )
        else:
            self.message_user(request, "Indexação concluída.", messages.SUCCESS)


@admin.register(Chunk, site=nexus_admin_site)
class ChunkAdmin(admin.ModelAdmin):
    """Trechos indexados; o embedding cru nunca aparece na tela."""

    list_display = ("id", "document", "short_content")
    list_filter = ("document__status",)
    search_fields = ("content", "document__title")
    exclude = ("embedding",)

    @admin.display(description="conteúdo")
    def short_content(self, obj):
        return obj.content[:80]
