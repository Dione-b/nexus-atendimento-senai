"""Cálculo de custo e resumo das métricas (issue #29).

Tudo é calculado em Python sobre os registros do período: o volume de um
MVP é pequeno e o código fica simples de ler (sem funções específicas do
banco para percentis).
"""

from __future__ import annotations

import math
from datetime import timedelta
from decimal import Decimal

from django.conf import settings
from django.utils import timezone

from apps.feedback.models import Feedback

from .models import GuardrailEvent, ResponseMetric

# Falha do LLM ou da busca: o pipeline responde com a mensagem de fallback.
ERROR_OUTCOMES = (ResponseMetric.Outcome.FALLBACK,)

# Nota mínima (1 a 5) para uma avaliação contar como positiva.
POSITIVE_RATING = 4


def estimate_cost(input_tokens: int | None, output_tokens: int | None) -> Decimal:
    """Custo estimado em dólares a partir dos tokens e dos preços do .env."""
    custo = (
        (input_tokens or 0) * settings.LLM_PRICE_INPUT_PER_MTOK
        + (output_tokens or 0) * settings.LLM_PRICE_OUTPUT_PER_MTOK
    ) / 1_000_000
    return Decimal(str(round(custo, 6)))


def percentile(values: list[int], fraction: float) -> int | None:
    """Percentil pelo método do posto mais próximo (None sem valores)."""
    if not values:
        return None
    ordenados = sorted(values)
    posicao = max(1, math.ceil(fraction * len(ordenados)))
    return ordenados[posicao - 1]


def _average(values: list) -> float | None:
    return sum(values) / len(values) if values else None


def _format(value, unit: str) -> str:
    """Texto do valor para o painel (ms, % ou US$)."""
    if value is None:
        return "—"
    if unit == "%":
        return f"{value * 100:.1f}%"
    if unit == "US$":
        return f"US$ {value:.6f}"
    return f"{value:.0f} ms"


def _indicator(name, value, limit, *, lower_is_better=True, unit=""):
    """Linha do painel: valor medido, limite e se está dentro do limite."""
    if value is None:
        ok = None  # sem dados no período
    elif lower_is_better:
        ok = value <= limit
    else:
        ok = value >= limit
    prefixo = "≤" if lower_is_better else "≥"
    return {
        "name": name,
        "value": value,
        "limit": limit,
        "ok": ok,
        "value_display": _format(value, unit),
        "limit_display": f"{prefixo} {_format(limit, unit)}",
    }


def summarize(days: int) -> dict:
    """Resumo dos últimos `days` dias comparado com os limites do .env."""
    desde = timezone.now() - timedelta(days=days)
    metricas = list(
        ResponseMetric.objects.filter(created_at__gte=desde).values(
            "outcome", "retrieval_ms", "llm_ms", "latency_ms", "cost_usd"
        )
    )

    total = [m["latency_ms"] for m in metricas]
    llm = [m["llm_ms"] for m in metricas if m["llm_ms"] is not None]
    busca = [m["retrieval_ms"] for m in metricas if m["retrieval_ms"] is not None]
    erros = sum(1 for m in metricas if m["outcome"] in ERROR_OUTCOMES)
    custos = [float(m["cost_usd"]) for m in metricas]

    notas = list(
        Feedback.objects.filter(message__created_at__gte=desde).values_list(
            "rating", flat=True
        )
    )
    positivas = sum(1 for nota in notas if nota >= POSITIVE_RATING)

    taxa_erro = erros / len(metricas) if metricas else None
    taxa_positiva = positivas / len(notas) if notas else None

    indicadores = [
        _indicator("Latência total (p95)", percentile(total, 0.95),
                   settings.METRIC_LIMIT_TOTAL_P95_MS, unit="ms"),
        _indicator("Latência do LLM (p95)", percentile(llm, 0.95),
                   settings.METRIC_LIMIT_LLM_P95_MS, unit="ms"),
        _indicator("Latência da busca vetorial (p95)", percentile(busca, 0.95),
                   settings.METRIC_LIMIT_RETRIEVAL_P95_MS, unit="ms"),
        _indicator("Taxa de erro (falha do LLM ou da busca)", taxa_erro,
                   settings.METRIC_LIMIT_ERROR_RATE, unit="%"),
        _indicator("Custo médio por resposta", _average(custos),
                   settings.METRIC_LIMIT_COST_PER_ANSWER_USD, unit="US$"),
        _indicator("Avaliações positivas (nota ≥ 4)", taxa_positiva,
                   settings.METRIC_LIMIT_POSITIVE_FEEDBACK,
                   lower_is_better=False, unit="%"),
    ]

    contagem = {outcome: 0 for outcome in ResponseMetric.Outcome.values}
    for m in metricas:
        contagem[m["outcome"]] += 1

    return {
        "days": days,
        "responses": len(metricas),
        "indicators": indicadores,
        "averages": {
            "latency_ms": _average(total),
            "llm_ms": _average(llm),
            "retrieval_ms": _average(busca),
        },
        "total_cost": sum(custos),
        "outcomes": [
            (label, contagem[value]) for value, label in ResponseMetric.Outcome.choices
        ],
        "feedbacks": len(notas),
        "guardrail_events": GuardrailEvent.objects.filter(created_at__gte=desde).count(),
    }
