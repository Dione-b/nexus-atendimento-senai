"""Registros de modelos no Django Admin do app monitoring."""

from django.contrib import admin

from apps.accounts.admin_site import nexus_admin_site

from .models import GuardrailEvent


@admin.register(GuardrailEvent, site=nexus_admin_site)
class GuardrailEventAdmin(admin.ModelAdmin):
    """Consulta das tentativas bloqueadas pelo administrador (US24)."""

    list_display = ("id", "kind", "detail", "conversation", "created_at")
    list_filter = ("kind", "created_at")
    search_fields = ("detail", "question")
    readonly_fields = ("kind", "detail", "question", "conversation", "created_at")

    def has_add_permission(self, request):
        # Eventos são gerados apenas pelo pipeline, nunca manualmente.
        return False
