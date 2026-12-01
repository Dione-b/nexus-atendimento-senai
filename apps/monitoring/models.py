"""Modelos do app monitoring (logs, métricas e monitoramento).

``GuardrailEvent`` guarda as tentativas bloqueadas e as informações
sensíveis removidas das respostas (issue #21 — US18, RN08, RN10), para o
administrador consultar (auditoria ligada a RN09 e US24).

``ResponseMetric`` guarda latência, tokens e custo estimado de cada
resposta do pipeline RAG (issue #29 — RNF Observabilidade e Desempenho).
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


class ResponseMetric(models.Model):
    """Métricas de uma resposta do pipeline RAG (Web ou Telegram — RN06)."""

    class Outcome(models.TextChoices):
        OK = "ok", "Respondida"
        INSUFFICIENT = "insufficient", "Conhecimento insuficiente"
        FALLBACK = "fallback", "Falha do LLM"
        BLOCKED = "blocked", "Bloqueada por guardrail"
        RETRIEVAL_ERROR = "retrieval_error", "Falha na busca"

    message = models.OneToOneField(
        "conversations.Message",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="metric",
        verbose_name="resposta",
    )
    conversation = models.ForeignKey(
        "conversations.Conversation",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="metrics",
        verbose_name="conversa",
    )
    outcome = models.CharField("resultado", max_length=20, choices=Outcome.choices)
    # Latências em milissegundos; vazias quando a etapa não aconteceu.
    retrieval_ms = models.PositiveIntegerField("busca (ms)", null=True, blank=True)
    llm_ms = models.PositiveIntegerField("LLM (ms)", null=True, blank=True)
    total_ms = models.PositiveIntegerField("total (ms)")
    input_tokens = models.PositiveIntegerField("tokens de entrada", null=True, blank=True)
    output_tokens = models.PositiveIntegerField("tokens de saída", null=True, blank=True)
    cost_usd = models.DecimalField(
        "custo estimado (US$)", max_digits=10, decimal_places=6, default=0
    )
    created_at = models.DateTimeField("criado em", auto_now_add=True, db_index=True)

    class Meta:
        verbose_name = "métrica de resposta"
        verbose_name_plural = "métricas de respostas"
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.get_outcome_display()} em {self.total_ms} ms #{self.pk}"
