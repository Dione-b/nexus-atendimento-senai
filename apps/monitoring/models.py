"""Modelos do app monitoring (logs, métricas e monitoramento).

``GuardrailEvent`` guarda as tentativas bloqueadas e as informações
sensíveis removidas das respostas (issue #21 — US18, RN08, RN10), para o
administrador consultar (auditoria ligada a RN09 e US24).

``ProcessingEvent`` e ``ResponseMetric`` persistem falhas e métricas do
pipeline (issue #23 — US22, RNF Observabilidade). A issue #29 acrescentou
à ``ResponseMetric`` as latências por etapa (busca e LLM), os tokens e o
custo estimado de cada resposta (RNF Desempenho).
"""

from django.db import models

from apps.conversations.models import Conversation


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


class ProcessingEvent(models.Model):
    """Falha de processamento durante o atendimento (US22).

    Erros de LLM e de embeddings são registrados assim que acontecem, para
    o painel de falhas exibi-los em minutos (AC da issue #23).
    """

    class Kind(models.TextChoices):
        LLM_ERROR = "llm_error", "Erro da LLM"
        EMBEDDING_ERROR = "embedding_error", "Erro de embeddings"

    kind = models.CharField("tipo", max_length=30, choices=Kind.choices)
    detail = models.TextField(
        "detalhe",
        blank=True,
        help_text="Mensagem técnica — uso interno do administrador (RN08).",
    )
    conversation = models.ForeignKey(
        "conversations.Conversation",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="processing_events",
        verbose_name="conversa",
    )
    created_at = models.DateTimeField("criado em", auto_now_add=True)

    class Meta:
        verbose_name = "evento de processamento"
        verbose_name_plural = "eventos de processamento"
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.get_kind_display()} #{self.pk}"


class ResponseMetric(models.Model):
    """Métrica de uma resposta do pipeline, por canal (issue #23 — tarefa 4).

    Cada passagem pelo pipeline registra latência e resultado, permitindo
    agregar desempenho e falhas por canal no painel (RNF Observabilidade).
    """

    class Outcome(models.TextChoices):
        OK = "ok", "Resposta gerada"
        INSUFFICIENT = "insufficient", "Conhecimento insuficiente"
        BLOCKED = "blocked", "Bloqueado por guardrail"
        FALLBACK = "fallback", "Falha tratada"

    channel = models.CharField(
        "canal",
        max_length=20,
        choices=Conversation.Channel.choices,
    )
    outcome = models.CharField(
        "resultado",
        max_length=20,
        choices=Outcome.choices,
        default=Outcome.OK,
    )
    # Latência total da resposta (issue #23).
    latency_ms = models.PositiveIntegerField("latência (ms)", default=0)
    created_at = models.DateTimeField("criado em", auto_now_add=True, db_index=True)

    # --- Detalhes por resposta (issue #29) ---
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
    # Latências por etapa; vazias quando a etapa não aconteceu.
    retrieval_ms = models.PositiveIntegerField("busca (ms)", null=True, blank=True)
    llm_ms = models.PositiveIntegerField("LLM (ms)", null=True, blank=True)
    input_tokens = models.PositiveIntegerField("tokens de entrada", null=True, blank=True)
    output_tokens = models.PositiveIntegerField("tokens de saída", null=True, blank=True)
    cost_usd = models.DecimalField(
        "custo estimado (US$)", max_digits=10, decimal_places=6, default=0
    )

    class Meta:
        verbose_name = "métrica de resposta"
        verbose_name_plural = "métricas de resposta"
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.get_channel_display()} · {self.get_outcome_display()}"
