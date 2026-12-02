"""Registros de modelos no Django Admin do app monitoring."""

from django.contrib import admin

from apps.accounts.admin_site import nexus_admin_site

from .models import GuardrailEvent, ResponseMetric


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


@admin.register(ResponseMetric, site=nexus_admin_site)
class ResponseMetricAdmin(admin.ModelAdmin):
    """Consulta das métricas de cada resposta (US22 — issues #23 e #29)."""

    list_display = (
        "id",
        "channel",
        "outcome",
        "latency_ms",
        "retrieval_ms",
        "llm_ms",
        "input_tokens",
        "output_tokens",
        "cost_usd",
        "created_at",
    )
    list_filter = ("channel", "outcome", "created_at")
    readonly_fields = [field.name for field in ResponseMetric._meta.fields]

    def has_add_permission(self, request):
        # Métricas são geradas apenas pelo pipeline, nunca manualmente.
        return False

    def has_change_permission(self, request, obj=None):
        return False
