"""Registros de modelos no Django Admin do app telegram."""

from django.contrib import admin

from apps.accounts.admin_site import nexus_admin_site

from .models import TelegramSession


@admin.register(TelegramSession, site=nexus_admin_site)
class TelegramSessionAdmin(admin.ModelAdmin):
    """Sessões de atendimento via Telegram (US08, US09, RN05)."""

    list_display = (
        "id",
        "chat_id",
        "user",
        "conversation",
        "is_active",
        "last_activity_at",
        "closed_at",
    )
    list_filter = ("is_active", "created_at", "last_activity_at")
    search_fields = ("chat_id", "telegram_user_id", "user__name", "user__username")
    readonly_fields = ("created_at", "closed_at")
    date_hierarchy = "created_at"
