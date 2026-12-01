"""Modelos do app monitoring (logs, métricas e monitoramento).

``GuardrailEvent`` guarda as tentativas bloqueadas e as informações
sensíveis removidas das respostas (issue #21 — US18, RN08, RN10), para o
administrador consultar (auditoria ligada a RN09 e US24).
"""

from django.db import models


class GuardrailEvent(models.Model):
    """Evento de segurança registrado por ``apps.rag.guardrails``."""

    class Kind(models.TextChoices):
        PROMPT_INJECTION = "prompt_injection", "Prompt injection"
        OUT_OF_SCOPE = "out_of_scope", "Fora do escopo"
        SENSITIVE_OUTPUT = "sensitive_output", "Informação sensível na saída"

    kind = models.CharField("tipo", max_length=30, choices=Kind.choices)
    detail = models.CharField(
        "detalhe",
        max_length=255,
        blank=True,
        help_text="Padrão ou termo que disparou o guardrail.",
    )
    question = models.TextField(
        "pergunta",
        blank=True,
        help_text="Trecho da pergunta do cliente (limitado a 2000 caracteres).",
    )
    conversation = models.ForeignKey(
        "conversations.Conversation",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="guardrail_events",
        verbose_name="conversa",
    )
    created_at = models.DateTimeField("criado em", auto_now_add=True)

    class Meta:
        verbose_name = "evento de guardrail"
        verbose_name_plural = "eventos de guardrail"
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.get_kind_display()} #{self.pk}"
