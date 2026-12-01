"""Modelos do app telegram (canal de atendimento via Telegram).

Define ``TelegramSession`` para manter a conversa ativa por ``chat_id``,
controlar o encerramento por inatividade e garantir isolamento entre usuários
(Sprint 05, issue #19 — US08, US09, RN05).
"""

from datetime import timedelta

from django.conf import settings
from django.db import models
from django.utils import timezone

from apps.conversations.models import Conversation


class TelegramSession(models.Model):
    """Sessão de conversa de um chat do Telegram (US08, US09, RN05)."""

    chat_id = models.BigIntegerField("chat ID", db_index=True)
    telegram_user_id = models.BigIntegerField(
        "ID do usuário no Telegram",
        null=True,
        blank=True,
        db_index=True,
    )
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="telegram_sessions",
        verbose_name="usuário",
    )
    conversation = models.OneToOneField(
        Conversation,
        on_delete=models.CASCADE,
        related_name="telegram_session",
        verbose_name="conversa",
    )
    is_active = models.BooleanField("ativa", default=True, db_index=True)
    last_activity_at = models.DateTimeField("última atividade", default=timezone.now)
    closed_at = models.DateTimeField("encerrada em", null=True, blank=True)
    created_at = models.DateTimeField("criada em", auto_now_add=True)

    class Meta:
        verbose_name = "sessão do Telegram"
        verbose_name_plural = "sessões do Telegram"
        ordering = ["-last_activity_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["chat_id"],
                condition=models.Q(is_active=True),
                name="unique_active_telegram_session_per_chat",
            )
        ]

    def __str__(self):
        status = "ativa" if self.is_active else "encerrada"
        return f"Sessão Telegram chat={self.chat_id} ({status})"

    def is_expired(self, timeout_minutes: int | None = None, now=None) -> bool:
        """Indica se a sessão ultrapassou o tempo limite de inatividade."""
        if not self.is_active:
            return True
        limit = (
            getattr(settings, "TELEGRAM_SESSION_TIMEOUT_MINUTES", 30)
            if timeout_minutes is None
            else timeout_minutes
        )
        reference = now or timezone.now()
        return (reference - self.last_activity_at) > timedelta(minutes=limit)

    def close(self, now=None) -> None:
        """Encerra a sessão preservando o histórico da conversa para auditoria."""
        if not self.is_active:
            return
        self.is_active = False
        self.closed_at = now or timezone.now()
        self.save(update_fields=["is_active", "closed_at"])

    def touch(self, now=None) -> None:
        """Atualiza o instante da última atividade da sessão."""
        self.last_activity_at = now or timezone.now()
        self.save(update_fields=["last_activity_at"])
