"""Pipeline RAG único compartilhado pelos canais Web e Telegram (RN06).

Este módulo é o ponto único de entrada de uma pergunta até a resposta:

1. recupera os trechos mais parecidos com a pergunta (retriever);
2. se nenhum trecho ultrapassar o limiar, responde explicitamente a falta
   de conhecimento (US17, RN04), sem chamar o LLM;
3. caso contrário, monta o contexto com as fontes e gera a resposta (generator)
   — o system prompt exige a citação [Fonte N] em perguntas factuais (RN03);
4. audita a interação completa: mensagens da conversa e cada trecho
   recuperado com a similaridade (RN09).

As views Web (issue #15) e o bot do Telegram (issue #19) chamam esta mesma
função — nenhum canal possui pipeline próprio (RN06).
"""

from __future__ import annotations

import logging
from dataclasses import dataclass

from django.conf import settings

from apps.conversations.models import Conversation, Message
from apps.rag.models import Retrieval

from . import generator, retriever
from .retriever import RetrievalError

logger = logging.getLogger("apps.rag.pipeline")

# Aviso padrão de insuficiência de conhecimento (US17, RN04). Pode ser
# sobrescrito pela variável RAG_INSUFFICIENT_MESSAGE (veja .env.example).
INSUFFICIENT_MESSAGE = (
    "Não encontrei essa informação na base de conhecimento da empresa. "
    "Posso encaminhar você a um atendente humano ou você pode perguntar de outra forma."
)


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


def answer_question(question: str, conversation: Conversation) -> PipelineResult:
    """Processa a pergunta do cliente e devolve a resposta com as fontes.

    `conversation` já existe (criada pela view Web ou pelo Telegram) e
    determina apenas onde as mensagens são auditadas — o processamento é o
    mesmo para todos os canais (RN06).
    """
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

    try:
        chunks = retriever.retrieve(question)
    except RetrievalError:
        # Busca indisponível (embeddings/banco): mensagem amigável,
        # sem expor dados internos (seção 13 do README).
        logger.exception("recuperacao_falhou pergunta=%r", question)
        return _reply(conversation, generator.FALLBACK_MESSAGE, [], fallback=True)

    if not chunks:
        # Nenhum trecho acima do limiar (US17, RN04): aviso explícito,
        # sem chamar o LLM — o sistema admite que não sabe a resposta.
        return _reply(conversation, _insufficient_message(), [], insufficient=True)

    context = [
        {"content": chunk["content"], "source": chunk["source"]}
        for chunk in chunks
    ]
    result = generator.generate_answer(question, context, history)
    return _reply(conversation, result.text, chunks, fallback=result.fallback)


def _reply(
    conversation: Conversation,
    text: str,
    chunks: list[dict],
    *,
    insufficient: bool = False,
    fallback: bool = False,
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
    )


def _insufficient_message() -> str:
    """Mensagem de falta de conhecimento (configurável por variável)."""
    return settings.RAG_INSUFFICIENT_MESSAGE.strip() or INSUFFICIENT_MESSAGE
