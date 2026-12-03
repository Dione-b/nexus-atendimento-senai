"""Pipeline RAG único compartilhado pelos canais Web e Telegram (RN06).

Este módulo é o ponto único de entrada de uma pergunta até a resposta:

1. recupera os trechos mais parecidos com a pergunta (retriever);
2. se nenhum trecho ultrapassar o limiar, responde explicitamente a falta
   de conhecimento (US17, RN04), sem chamar o LLM;
3. caso contrário, seleciona os trechos que cabem no limite de tokens do
   contexto, priorizando os de maior similaridade (issue #10), e gera a
   resposta (generator) — o system prompt exige a citação [Fonte N] em
   perguntas factuais (RN03);
4. audita a interação completa: mensagens da conversa e cada trecho
   enviado ao LLM com a similaridade (RN09);
5. registra latência total e por etapa, tokens e custo estimado da
   resposta (issues #23 e #29).

As views Web (issue #15) e o bot do Telegram (issue #19) chamam esta mesma
função — nenhum canal possui pipeline próprio (RN06).
"""

from __future__ import annotations

import logging
import math
import time
from dataclasses import dataclass, field

from django.conf import settings
from django.db import transaction

from apps.conversations.models import Conversation, Message
from apps.monitoring.metrics import estimate_cost
from apps.monitoring.models import ProcessingEvent, ResponseMetric
from apps.rag.models import Retrieval

from . import generator, guardrails, retriever
from .retriever import RetrievalError

logger = logging.getLogger("apps.rag.pipeline")

# Aviso padrão de insuficiência de conhecimento (US17, RN04). Pode ser
# sobrescrito pela variável RAG_INSUFFICIENT_MESSAGE (veja .env.example).
INSUFFICIENT_MESSAGE = (
    "Não encontrei essa informação na base de conhecimento da empresa. "
    "Posso encaminhar você a um atendente humano ou você pode perguntar de outra forma."
)

# Estimativa local de tokens (decisão registrada em docs/decisoes.md):
# 1 token ≈ 3 caracteres, conservador para português — sem dependência nem
# chamada de rede extra. O limite vem de RAG_CONTEXT_MAX_TOKENS.
CHARS_PER_TOKEN = 3


@dataclass(frozen=True)
class Source:
    """Fonte de uma resposta: documento, trecho e similaridade (US16)."""

    document: str
    chunk_id: int
    content: str
    similarity: float


@dataclass(frozen=True)
class PipelineResult:
    """Resposta do pipeline para uma pergunta."""

    text: str
    sources: list[Source]
    insufficient: bool  # True = aviso de conhecimento insuficiente (RN04)
    fallback: bool  # True = falha do LLM tratada sem dados internos (seção 13)
    blocked: bool = False  # True = guardrail bloqueou a pergunta (issue #21)
    # Resposta gravada na conversa, para ligar a métrica a ela (issue #29).
    message_id: int | None = field(default=None, compare=False)


def answer_question(question: str, conversation: Conversation) -> PipelineResult:
    """Processa a pergunta do cliente e devolve a resposta com as fontes.

    `conversation` já existe (criada pela view Web ou pelo Telegram) e
    determina apenas onde as mensagens são auditadas — o processamento é o
    mesmo para todos os canais (RN06). Cada passagem também persiste
    latência e resultado em ``ResponseMetric`` (issue #23 — métricas por
    canal e observabilidade), com as latências por etapa, os tokens e o
    custo estimado (issue #29).
    """
    started = time.monotonic()
    # Preenchido durante o processamento: tempo da busca e resultado do LLM.
    medidas = {"retrieval_ms": None, "generation": None}
    result = _process_question(question, conversation, medidas)
    _record_metric(conversation, result, started, medidas)
    return result


def _record_metric(conversation, result, started, medidas) -> None:
    """Grava a métrica da resposta (issues #23 e #29).

    Uma falha aqui nunca impede o cliente de receber a resposta: o erro
    fica no log e o atendimento segue.
    """
    generation = medidas["generation"]
    input_tokens = generation.input_tokens if generation else None
    output_tokens = generation.output_tokens if generation else None
    try:
        # Savepoint: um erro de banco aqui não invalida a transação externa.
        with transaction.atomic():
            ResponseMetric.objects.create(
                channel=conversation.channel,
                outcome=_metric_outcome(result),
                latency_ms=_elapsed_ms(started),
                message_id=result.message_id,
                conversation=conversation,
                retrieval_ms=medidas["retrieval_ms"],
                llm_ms=generation.latency_ms if generation else None,
                input_tokens=input_tokens,
                output_tokens=output_tokens,
                cost_usd=estimate_cost(input_tokens, output_tokens),
            )
    except Exception:
        logger.exception("metrica_nao_registrada")


def _elapsed_ms(started: float) -> int:
    """Milissegundos decorridos desde `started` (time.monotonic)."""
    return int((time.monotonic() - started) * 1000)


def _metric_outcome(result: PipelineResult) -> str:
    """Classifica o resultado do pipeline para a métrica (issue #23)."""
    if result.blocked:
        return ResponseMetric.Outcome.BLOCKED
    if result.insufficient:
        return ResponseMetric.Outcome.INSUFFICIENT
    if result.fallback:
        return ResponseMetric.Outcome.FALLBACK
    return ResponseMetric.Outcome.OK


def _process_question(
    question: str, conversation: Conversation, medidas: dict
) -> PipelineResult:
    """Núcleo do pipeline: guardrails, busca, contexto e geração (RN09)."""
    # Histórico anterior à pergunta atual: o LLM recebe as últimas mensagens
    # para manter o contexto da conversa (o generator limita a quantidade).
    history = [
        {"role": message.role, "content": message.content}
        for message in conversation.messages.all()
    ]

    # Toda pergunta fica registrada, mesmo que a busca falhe depois (RN09).
    Message.objects.create(
        conversation=conversation,
        role=Message.Role.USER,
        content=question,
    )

    # Guardrails de entrada (issue #21): prompt injection e escopo da empresa
    # são verificados antes da busca e antes do LLM (US18, RN10).
    veredito = guardrails.check_input(question)
    if veredito.blocked:
        logger.warning(
            "entrada_bloqueada kind=%s detalhe=%s pergunta=%r",
            veredito.kind,
            veredito.detail,
            question,
        )
        guardrails.record(
            veredito.kind, veredito.detail, question, conversation=conversation
        )
        return _reply(conversation, veredito.message, [], blocked=True)

    inicio_busca = time.monotonic()
    try:
        chunks = retriever.retrieve(question)
    except RetrievalError as exc:
        medidas["retrieval_ms"] = _elapsed_ms(inicio_busca)
        # Busca indisponível (embeddings/banco): mensagem amigável, sem
        # expor dados internos (docs/especificacao.md, seção 8). A falha fica
        # registrada para o painel de falhas (US22).
        logger.exception("recuperacao_falhou pergunta=%r", question)
        ProcessingEvent.objects.create(
            kind=ProcessingEvent.Kind.EMBEDDING_ERROR,
            detail=str(exc)[:2000],
            conversation=conversation,
        )
        return _reply(conversation, generator.FALLBACK_MESSAGE, [], fallback=True)
    medidas["retrieval_ms"] = _elapsed_ms(inicio_busca)

    if not chunks:
        # Nenhum trecho acima do limiar (US17, RN04): aviso explícito,
        # sem chamar o LLM — o sistema admite que não sabe a resposta.
        return _reply(conversation, _insufficient_message(), [], insufficient=True)

    # Só os trechos que cabem no limite seguem adiante: são eles que o LLM
    # recebe, que viram fontes [Fonte N] e que ficam auditados (RN09).
    chunks = build_context(chunks)
    context = [
        {"content": chunk["content"], "source": chunk["source"]}
        for chunk in chunks
    ]
    result = generator.generate_answer(question, context, history)
    medidas["generation"] = result
    if result.fallback:
        # LLM indisponível: registro para o painel de falhas (US22).
        ProcessingEvent.objects.create(
            kind=ProcessingEvent.Kind.LLM_ERROR,
            detail=(
                f"modelo={result.model} tentativas={result.attempts} "
                f"latencia_ms={result.latency_ms}"
            ),
            conversation=conversation,
        )

    # Filtro de saída (RN08): nenhuma informação sensível chega ao cliente.
    texto, sensiveis = guardrails.sanitize_output(result.text)
    if sensiveis:
        logger.warning("saida_sensivel removidos=%s", ",".join(sensiveis))
        guardrails.record(
            guardrails.KIND_SENSITIVE_OUTPUT,
            ", ".join(sensiveis),
            question,
            conversation=conversation,
        )

    return _reply(conversation, texto, chunks, fallback=result.fallback)


def estimate_tokens(text: str) -> int:
    """Estimativa conservadora de tokens de um texto."""
    return math.ceil(len(text or "") / CHARS_PER_TOKEN)


def build_context(chunks: list[dict]) -> list[dict]:
    """Seleciona os trechos que cabem em RAG_CONTEXT_MAX_TOKENS (issue #10).

    Os trechos entram inteiros, do mais para o menos similar, até o limite:
    os de menor similaridade são os primeiros a sair. Se nem o mais similar
    couber, ele entra sozinho, cortado no limite, para que a resposta não
    fique sem nenhum fundamento.
    """
    limite = settings.RAG_CONTEXT_MAX_TOKENS
    ordenados = sorted(chunks, key=lambda chunk: chunk["score"], reverse=True)

    selecionados = []
    total = 0
    cortado = False
    for chunk in ordenados:
        tokens = estimate_tokens(chunk["source"]) + estimate_tokens(chunk["content"])
        if total + tokens > limite:
            break
        selecionados.append(chunk)
        total += tokens

    if not selecionados and ordenados:
        melhor = ordenados[0]
        espaco = max(0, limite - estimate_tokens(melhor["source"])) * CHARS_PER_TOKEN
        selecionados = [{**melhor, "content": melhor["content"][:espaco]}]
        total = limite
        cortado = True

    descartados = len(ordenados) - len(selecionados)
    if descartados or cortado:
        logger.info(
            "contexto_truncado usados=%s descartados=%s tokens_estimados=%s limite=%s",
            len(selecionados),
            descartados,
            total,
            limite,
        )
    return selecionados


def _reply(
    conversation: Conversation,
    text: str,
    chunks: list[dict],
    *,
    insufficient: bool = False,
    fallback: bool = False,
    blocked: bool = False,
) -> PipelineResult:
    """Registra a resposta e as fontes recuperadas (RN09) e monta o resultado."""
    resposta = Message.objects.create(
        conversation=conversation,
        role=Message.Role.ASSISTANT,
        content=text,
    )

    # Auditoria: cada trecho usado na resposta, com a similaridade (RN09).
    Retrieval.objects.bulk_create(
        [
            Retrieval(
                message=resposta,
                chunk_id=chunk["chunk_id"],
                similarity=chunk["score"],
            )
            for chunk in chunks
        ]
    )

    sources = [
        Source(
            document=chunk["source"],
            chunk_id=chunk["chunk_id"],
            content=chunk["content"],
            similarity=chunk["score"],
        )
        for chunk in chunks
    ]
    return PipelineResult(
        text=text,
        sources=sources,
        insufficient=insufficient,
        fallback=fallback,
        blocked=blocked,
        message_id=resposta.pk,
    )


def _insufficient_message() -> str:
    """Mensagem de falta de conhecimento (configurável por variável)."""
    return settings.RAG_INSUFFICIENT_MESSAGE.strip() or INSUFFICIENT_MESSAGE
