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
5. registra latência, tokens e custo estimado da resposta (issue #29).

As views Web (issue #15) e o bot do Telegram (issue #19) chamam esta mesma
função — nenhum canal possui pipeline próprio (RN06).
"""

from __future__ import annotations

import logging
import math
import time
from dataclasses import dataclass

from django.conf import settings
from django.db import transaction

from apps.conversations.models import Conversation, Message
from apps.monitoring.metrics import estimate_cost
from apps.monitoring.models import ResponseMetric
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

# Estimativa local de tokens (decisão registrada no README, seção 15):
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


def answer_question(question: str, conversation: Conversation) -> PipelineResult:
    """Processa a pergunta do cliente e devolve a resposta com as fontes.

    `conversation` já existe (criada pela view Web ou pelo Telegram) e
    determina apenas onde as mensagens são auditadas — o processamento é o
    mesmo para todos os canais (RN06).
    """
    inicio = time.monotonic()
    Outcome = ResponseMetric.Outcome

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
        return _reply(
            conversation, veredito.message, [],
            blocked=True, outcome=Outcome.BLOCKED, started=inicio,
        )

    inicio_busca = time.monotonic()
    try:
        chunks = retriever.retrieve(question)
    except RetrievalError:
        # Busca indisponível (embeddings/banco): mensagem amigável,
        # sem expor dados internos (seção 13 do README).
        logger.exception("recuperacao_falhou pergunta=%r", question)
        return _reply(
            conversation, generator.FALLBACK_MESSAGE, [],
            fallback=True, outcome=Outcome.RETRIEVAL_ERROR, started=inicio,
            retrieval_ms=_elapsed_ms(inicio_busca),
        )
    retrieval_ms = _elapsed_ms(inicio_busca)

    if not chunks:
        # Nenhum trecho acima do limiar (US17, RN04): aviso explícito,
        # sem chamar o LLM — o sistema admite que não sabe a resposta.
        return _reply(
            conversation, _insufficient_message(), [],
            insufficient=True, outcome=Outcome.INSUFFICIENT, started=inicio,
            retrieval_ms=retrieval_ms,
        )

    # Só os trechos que cabem no limite seguem adiante: são eles que o LLM
    # recebe, que viram fontes [Fonte N] e que ficam auditados (RN09).
    chunks = build_context(chunks)
    context = [
        {"content": chunk["content"], "source": chunk["source"]}
        for chunk in chunks
    ]
    result = generator.generate_answer(question, context, history)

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

    return _reply(
        conversation, texto, chunks,
        fallback=result.fallback,
        outcome=Outcome.FALLBACK if result.fallback else Outcome.OK,
        started=inicio,
        retrieval_ms=retrieval_ms,
        generation=result,
    )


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
    outcome: str,
    started: float,
    retrieval_ms: int | None = None,
    generation: generator.GenerationResult | None = None,
) -> PipelineResult:
    """Registra a resposta, as fontes (RN09) e as métricas, e monta o resultado."""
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

    _record_metric(conversation, resposta, outcome, started, retrieval_ms, generation)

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
    )


def _elapsed_ms(started: float) -> int:
    """Milissegundos decorridos desde `started` (time.monotonic)."""
    return int((time.monotonic() - started) * 1000)


def _record_metric(conversation, message, outcome, started, retrieval_ms, generation):
    """Grava latência, tokens e custo da resposta (issue #29).

    Uma falha aqui nunca impede o cliente de receber a resposta: o erro
    fica no log e o atendimento segue.
    """
    input_tokens = generation.input_tokens if generation else None
    output_tokens = generation.output_tokens if generation else None
    try:
        # Savepoint: um erro de banco aqui não invalida a transação externa.
        with transaction.atomic():
            ResponseMetric.objects.create(
                message=message,
                conversation=conversation,
                outcome=outcome,
                retrieval_ms=retrieval_ms,
                llm_ms=generation.latency_ms if generation else None,
                total_ms=_elapsed_ms(started),
                input_tokens=input_tokens,
                output_tokens=output_tokens,
                cost_usd=estimate_cost(input_tokens, output_tokens),
            )
    except Exception:
        logger.exception("metrica_nao_registrada resultado=%s", outcome)


def _insufficient_message() -> str:
    """Mensagem de falta de conhecimento (configurável por variável)."""
    return settings.RAG_INSUFFICIENT_MESSAGE.strip() or INSUFFICIENT_MESSAGE
