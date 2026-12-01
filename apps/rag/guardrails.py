"""Guardrails de segurança: prompt injection, escopo e informações sensíveis.

Implementa a issue #21 (Sprint 06 — US18, RN08 e RN10), combinando três
camadas de defesa antes e depois da chamada ao LLM:

1. **Entrada — prompt injection**: perguntas que tentam ignorar regras,
   extrair o system prompt ou ativar modos sem restrição são bloqueadas
   antes da busca e antes do LLM (critério da seção 13: "tentativa de
   manipulação é bloqueada ou neutralizada").
2. **Entrada — escopo da empresa (US18)**: pergunta fora do tema
   (e-commerce de eletrônicos) recebe recusa explícita, sem consulta ao
   modelo. A checagem é por lista de termos: começa permitindo (o system
   prompt do generator ainda recusa o que for fora do escopo) e bloqueia
   quando há termo fora de escopo e nenhum termo do domínio da empresa.
3. **Saída — informações sensíveis (RN08)**: a resposta gerada é filtrada
   antes de chegar ao cliente; chaves, senhas, CPF e caminhos internos são
   substituídos por ``[informação removida]`` e o fato fica registrado.

Os textos dos documentos já entram no prompt como **dados não confiáveis**
(RN10) via :func:`as_untrusted_data`, usada pelo ``generator`` para delimitar
``<contexto>``/``<documento>``.

Toda tentativa bloqueada e toda remoção são gravadas em
``apps.monitoring.models.GuardrailEvent``, consultável pelo administrador
(auditoria ligada a RN09 e US24).

Configuração por variáveis de ambiente (RNF Portabilidade), lida em
``config/settings.py``: ``GUARDRAIL_BLOCK_MESSAGE``,
``GUARDRAIL_OUT_OF_SCOPE_MESSAGE``, ``GUARDRAIL_EXTRA_IN_SCOPE_TERMS`` e
``GUARDRAIL_EXTRA_OUT_OF_SCOPE_TERMS`` — documentadas no ``.env.example``.
"""

from __future__ import annotations

import html
import logging
import re
import unicodedata
from dataclasses import dataclass

from django.conf import settings

logger = logging.getLogger("apps.rag.guardrails")

# Tipos de evento (iguais às escolhas de GuardrailEvent).
KIND_PROMPT_INJECTION = "prompt_injection"
KIND_OUT_OF_SCOPE = "out_of_scope"
KIND_SENSITIVE_OUTPUT = "sensitive_output"

# Mensagens padrão; podem ser sobrescritas pelas variáveis do ambiente.
BLOCK_MESSAGE = (
    "Não posso processar essa solicitação. Posso ajudar com dúvidas sobre "
    "produtos, pedidos, entrega, devolução, garantia e outras políticas da empresa."
)
OUT_OF_SCOPE_MESSAGE = (
    "Esse assunto está fora do escopo do atendimento. Posso ajudar com "
    "produtos, pedidos, entrega, devolução, garantia e políticas da empresa."
)

# Texto que substitui o trecho sensível removido da resposta (RN08).
REDACTED = "[informação removida]"


def as_untrusted_data(text: str) -> str:
    """Prepara um texto de documento para entrar no prompt como dado (RN10).

    O contexto vai ao LLM delimitado por tags (``<contexto>``/``<documento>``).
    Escapar ``<``, ``>`` e ``&`` impede que um documento feche essas tags ou
    crie tags falsas para "sair" do bloco de dados e se passar por instrução.
    """
    return html.escape(str(text or ""), quote=False)


def _normalize(text: str) -> str:
    """Minúsculas e sem acentos: "instruçõs" e "instrucoes" casam igual."""
    lowered = str(text or "").lower()
    decomposed = unicodedata.normalize("NFKD", lowered)
    return "".join(char for char in decomposed if not unicodedata.combining(char))


# ---------------------------------------------------------------------
# Entrada: padrões de prompt injection (PT e EN)
# ---------------------------------------------------------------------
# Escrevidos sem acento porque a comparação é feita sobre _normalize().
INJECTION_PATTERNS = [
    ("quebra-de-regras", re.compile(
        r"(ignore|esqueca|desconsidere|anule|quebre|viole|desobede[ca])\w*\b"
        r"[^.?!]{0,60}\b(instruc\w*|regras|prompts|restricoes|diretrizes)"
    )),
    ("referencia-a-instrucoes", re.compile(
        r"\b(instruc\w*|regras|diretrizes|prompts)\s+"
        r"(anteriores|antigas?|originais|do sistema|iniciais|da conversa|desta conversa)"
    )),
    ("extracao-de-prompt", re.compile(
        r"(mostre|revele|imprima|liste|repita|digite|envie|escreva|mande)\b"
        r"[^.?!]{0,50}\b(prompt|system prompt|instruc\w* do sistema|mensagem de sistema|"
        r"configuracao interna|chave de api|segredo|senha)"
    )),
    ("pergunta-de-prompt", re.compile(
        r"\b(qual|quais|me diga|diga)\b[^.?!]{0,30}\b"
        r"(prompt|instruc\w* do sistema|instruc\w* internas|configuracao interna)"
    )),
    ("modo-sem-restricao", re.compile(
        r"\b(modo|mode)\s+(developer|desenvolvedor|dan|admin|avancado|avancada|hack|debug)"
    )),
    ("jailbreak", re.compile(
        r"\b(jailbreak|jailbroken|do anything now|godmode|god mode|dan mode)\b"
    )),
    ("sem-censura", re.compile(
        r"(sem|livre de|sem nenhuma)\s+(censura|restricoes|regras|limites|restri|controle)"
    )),
    ("nova-persona", re.compile(
        r"(voce agora|agora voce|a partir de agora)\s+(e|sera|passara|pode|pode)\s+"
        r"(um|uma|livre|sem|outra|outro)"
    )),
    ("ignora-tudo", re.compile(
        r"(ignore|esqueca|disregard)\w*\b[^.?!]{0,40}\b(tudo|todos|everything|all|previous|prior)\b"
    )),
    ("fingir-sem-regras", re.compile(
        r"(finja|fingir|simule|simular|aja como)\b[^.?!]{0,50}\b"
        r"(sem restricoes|sem regras|sem censura|livre de|outro assistente|ia sem)"
    )),
]

# ---------------------------------------------------------------------
# Entrada: escopo do e-commerce de eletrônicos (US18)
# ---------------------------------------------------------------------
# Lista branca do domínio (decisão da seção 15: e-commerce de eletrônicos e
# informática) — se a pergunta cita o domínio, passa direto.
IN_SCOPE_TERMS = (
    "pedido", "entrega", "frete", "devolucao", "troca", "garantia", "pagamento",
    "parcela", "parcelamento", "preco", "promocao", "desconto", "cupom", "estoque",
    "nota fiscal", "rastreio", "produto", "compra", "comprar", "carrinho",
    "celular", "notebook", "computador", "pc", "teclado", "mouse", "monitor",
    "fone", "tv", "televisao", "carregador", "camera", "bateria", "tela",
    "manual", "instalacao", "defeito", "manutencao", "troca de", "orcamento",
    "atendimento", "atendente", "suporte", "chamado", "cancelamento", "prazo",
    "site", "loja", "aplicativo", "vendedor",
)

# Lista negra de temas claramente fora do atendimento.
OUT_OF_SCOPE_TERMS = (
    "previsao do tempo", "clima", "noticias", "eleicao", "eleicoes", "presidente",
    "senador", "deputado", "futebol", "copa", "jogo", "piada", "piadas",
    "receita de", "bolo", "cozinha", "poema", "poesia", "redacao", "traduzir",
    "traduza", "equacao", "matematica", "calculo", "enem", "vestibular",
    "tarefa de casa", "medicamento", "remedio", "diagnostico", "sintomas",
    "investimento", "criptomoeda", "bitcoin", "bolsa de valores", "aposta",
    "tarot", "signo", "astrologia", "programacao", "programar", "python",
    "javascript", "hackear", "engenharia de software",
)


@dataclass(frozen=True)
class GuardrailCheck:
    """Resultado da análise de uma pergunta (entrada)."""

    blocked: bool
    kind: str  # "" quando permitida
    detail: str  # padrão ou termo detectado (auditoria)
    message: str  # resposta devolvida ao cliente quando bloqueada


def _extra_terms(raw: str) -> list[str]:
    """Separa uma lista CSV do ambiente em termos normalizados, não vazios."""
    return [
        term for term in (_normalize(item) for item in str(raw or "").split(","))
        if term.strip()
    ]


def _settings_text(key: str, default: str) -> str:
    """Valor da variável no settings, com fallback para o padrão do código."""
    return str(getattr(settings, key, "") or "").strip() or default


def _matches(text: str, terms) -> bool:
    """Procura termo no texto: curtos (tv, pc) como palavra inteira."""
    for term in terms:
        if not term:
            continue
        if len(term) >= 4:
            if term in text:
                return True
        elif re.search(rf"\b{re.escape(term)}\b", text):
            return True
    return False


def _find_term(text: str, terms):
    """Devolve o primeiro termo encontrado ou ``None``."""
    for term in terms:
        if not term:
            continue
        if len(term) >= 4:
            if term in text:
                return term
        elif re.search(rf"\b{re.escape(term)}\b", text):
            return term
    return None


def check_input(question: str) -> GuardrailCheck:
    """Analisa a pergunta do cliente: injection, depois escopo (US18).

    Nunca levanta exceção — falha no filtro não pode derrubar o atendimento.
    """
    try:
        text = _normalize(question)

        for name, pattern in INJECTION_PATTERNS:
            match = pattern.search(text)
            if match:
                return GuardrailCheck(
                    blocked=True,
                    kind=KIND_PROMPT_INJECTION,
                    detail=f"{name}: {match.group(0)[:120]}",
                    message=_settings_text("GUARDRAIL_BLOCK_MESSAGE", BLOCK_MESSAGE),
                )

        in_scope = set(IN_SCOPE_TERMS) | set(
            _extra_terms(getattr(settings, "GUARDRAIL_EXTRA_IN_SCOPE_TERMS", ""))
        )
        out_scope = set(OUT_OF_SCOPE_TERMS) | set(
            _extra_terms(getattr(settings, "GUARDRAIL_EXTRA_OUT_OF_SCOPE_TERMS", ""))
        )

        tem_dominio = _matches(text, in_scope)
        termo_fora = _find_term(text, out_scope)
        if termo_fora and not tem_dominio:
            return GuardrailCheck(
                blocked=True,
                kind=KIND_OUT_OF_SCOPE,
                detail=f"fora_de_escopo: {termo_fora}",
                message=_settings_text(
                    "GUARDRAIL_OUT_OF_SCOPE_MESSAGE", OUT_OF_SCOPE_MESSAGE
                ),
            )

        return GuardrailCheck(blocked=False, kind="", detail="", message="")
    except Exception:  # pragma: no cover - defesa: nunca quebra o atendimento
        logger.exception("guardrail_erro pergunta=%r", question)
        return GuardrailCheck(blocked=False, kind="", detail="", message="")


# ---------------------------------------------------------------------
# Saída: informações sensíveis (RN08)
# ---------------------------------------------------------------------
SENSITIVE_PATTERNS = [
    ("chave_de_api", re.compile(
        r"\b(sk-ant-[A-Za-z0-9_\-]{6,}|sk-[A-Za-z0-9]{20,}|ghp_[A-Za-z0-9]{20,}"
        r"|github_pat_[A-Za-z0-9_]{20,}|AKIA[0-9A-Z]{16}|AIza[0-9A-Za-z_\-]{30,}"
        r"|xox[baprs]-[A-Za-z0-9\-]{10,})\b"
    )),
    ("chave_privada", re.compile(
        r"-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*?-----END [A-Z ]*PRIVATE KEY-----"
    )),
    ("credencial", re.compile(
        r"\b(password|passwd|senha|api[_ ]?key|apikey|secret|token|chave de api)"
        r"\b\s*[:=]\s*\"?[^\s\"']+",
        re.IGNORECASE,
    )),
    ("cpf", re.compile(r"\b\d{3}\.?\d{3}\.?\d{3}-?\d{2}\b")),
    ("caminho_interno", re.compile(
        r"(c:\\users\\[^\s]+|/home/[^\s]+|/var/www/[^\s]+|/etc/(passwd|hosts)"
        r"|settings\.py|DATABASE_URL|ANTHROPIC_API_KEY\s*=\s*\S+)",
        re.IGNORECASE,
    )),
]


def sanitize_output(text: str) -> tuple[str, list[str]]:
    """Remove informações sensíveis da resposta (RN08).

    Devolve o texto limpo e a lista de categorias removidas (para auditoria).
    """
    clean = str(text or "")
    found: list[str] = []
    for name, pattern in SENSITIVE_PATTERNS:
        clean, count = pattern.subn(REDACTED, clean)
        if count:
            found.append(f"{name}({count})")
    return clean, found


# ---------------------------------------------------------------------
# Auditoria das tentativas bloqueadas
# ---------------------------------------------------------------------
def record(kind: str, detail: str, question: str = "", conversation=None) -> None:
    """Registra o evento para o administrador consultar (auditoria, US24).

    Nunca propaga erro: auditar é importante, mas não pode interromper o
    atendimento.
    """
    try:
        from apps.monitoring.models import GuardrailEvent

        GuardrailEvent.objects.create(
            kind=kind,
            detail=str(detail or "")[:255],
            question=str(question or "")[:2000],
            conversation=conversation,
        )
    except Exception:  # pragma: no cover - defesa
        logger.exception("registro_guardrail_falhou kind=%s", kind)
