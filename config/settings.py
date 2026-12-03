"""
Configurações do projeto Nexus Atendimento.

Toda a configuração portável é lida de variáveis de ambiente (arquivo `.env`),
conforme o RNF de Portabilidade do README. Os valores padrão atendem apenas ao
desenvolvimento local.
"""

import os
from pathlib import Path

from django.core.exceptions import ImproperlyConfigured
from dotenv import load_dotenv

# Carrega as variáveis de ambiente do arquivo .env (se existir).
load_dotenv()

# ---------------------------------------------------------------------
# Caminhos base
# ---------------------------------------------------------------------
BASE_DIR = Path(__file__).resolve().parent.parent


# ---------------------------------------------------------------------
# Helpers de leitura de variáveis de ambiente
# ---------------------------------------------------------------------
def env(key: str, default: str = "") -> str:
    """Lê uma variável de ambiente com valor padrão seguro para desenvolvimento."""
    return os.environ.get(key, default)


def env_bool(key: str, default: bool = False) -> bool:
    """Lê uma variável booleana (1/true/yes/on ativam; 0/false/no/off desativam)."""
    value = os.environ.get(key)
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def env_list(key: str, default: str = "") -> list[str]:
    """Lê uma variável separada por vírgulas e retorna uma lista sem espaços."""
    value = os.environ.get(key, default)
    return [item.strip() for item in value.split(",") if item.strip()]


# ---------------------------------------------------------------------
# Segurança
# ---------------------------------------------------------------------
# ATENÇÃO: a chave padrão é insegura e serve apenas para desenvolvimento local.
# Em produção, defina DJANGO_SECRET_KEY no ambiente.
SECRET_KEY = env(
    "DJANGO_SECRET_KEY",
    "django-insecure-dev-only-substitua-em-producao",
)

DEBUG = env_bool("DJANGO_DEBUG", True)

ALLOWED_HOSTS = env_list("DJANGO_ALLOWED_HOSTS", "localhost,127.0.0.1")

# Origens confiáveis para o CSRF quando o app roda atrás de HTTPS/proxy
# (ex.: https://nexus.exemplo.com). Separadas por vírgula.
CSRF_TRUSTED_ORIGINS = env_list("DJANGO_CSRF_TRUSTED_ORIGINS", "")

# Produção (issue #29): nunca sobe com a chave insegura e usa cookies
# seguros. Atrás de um proxy HTTPS, o cabeçalho X-Forwarded-Proto informa
# ao Django que a requisição original era segura.
if not DEBUG:
    if SECRET_KEY.startswith("django-insecure"):
        raise ImproperlyConfigured(
            "Defina DJANGO_SECRET_KEY com uma chave própria quando DJANGO_DEBUG=False."
        )
    SESSION_COOKIE_SECURE = env_bool("DJANGO_SECURE_COOKIES", True)
    CSRF_COOKIE_SECURE = env_bool("DJANGO_SECURE_COOKIES", True)
    if env_bool("DJANGO_BEHIND_HTTPS_PROXY", True):
        SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")

# ---------------------------------------------------------------------
# Aplicativos instalados (apps internos do monólito modular)
# ---------------------------------------------------------------------
INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    # Necessario para os indices vetoriais (HnswIndex) - issue #3
    "django.contrib.postgres",
    # Apps internos do Nexus Atendimento
    "apps.accounts.apps.AccountsConfig",
    "apps.conversations.apps.ConversationsConfig",
    "apps.knowledge.apps.KnowledgeConfig",
    "apps.rag.apps.RagConfig",
    "apps.telegram.apps.TelegramConfig",
    "apps.feedback.apps.FeedbackConfig",
    "apps.monitoring.apps.MonitoringConfig",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    # Serve os arquivos estáticos também com DEBUG=False (issue #29).
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "config.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    },
]

WSGI_APPLICATION = "config.wsgi.application"

# ---------------------------------------------------------------------
# Banco de dados (PostgreSQL + pgvector)
# ---------------------------------------------------------------------
# O PostgreSQL é obrigatório: as migrations criam a extensão pgvector e o
# índice HNSW (issue #3). Sobe com `docker compose up -d`.
DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": env("DB_NAME", "nexus"),
        "USER": env("DB_USER", "nexus"),
        "PASSWORD": env("DB_PASSWORD", "nexus"),
        "HOST": env("DB_HOST", "127.0.0.1"),
        "PORT": env("DB_PORT", "5432"),
    }
}

# ---------------------------------------------------------------------
# Embeddings (API compatível com OpenAI — decisão da seção 15 do README)
# ---------------------------------------------------------------------
# Endpoint da API (qualquer provedor compatível: Ollama local, OpenAI,
# Azure, Groq, LiteLLM etc.).
EMBEDDING_BASE_URL = env("EMBEDDING_BASE_URL", "http://127.0.0.1:11434/v1")

# Chave da API. Vazia no Ollama local (não exige autenticação).
EMBEDDING_API_KEY = env("EMBEDDING_API_KEY", "")

# Modelo de embeddings usado para indexar os chunks.
EMBEDDING_MODEL = env("EMBEDDING_MODEL", "nomic-embed-text")

# Dimensão dos vetores gerados. Deve ser igual à dimensão do modelo acima
# (nomic-embed-text = 768). Usada também no campo `Chunk.embedding`.
EMBEDDING_DIMENSIONS = int(env("EMBEDDING_DIMENSIONS", "768"))

# Parametros de chunking (issue #6). Tamanho e sobreposicao configuraveis
# por variaveis de ambiente (unidade: caracteres).
CHUNK_SIZE = int(env("CHUNK_SIZE", "500"))
CHUNK_OVERLAP = int(env("CHUNK_OVERLAP", "50"))

# Quantidade de textos enviados por requisição em lote.
EMBEDDING_BATCH_SIZE = int(env("EMBEDDING_BATCH_SIZE", "100"))

# Tempo limite de cada requisição, em segundos.
EMBEDDING_TIMEOUT = int(env("EMBEDDING_TIMEOUT", "30"))

# Tentativas extras em caso de falha transitória (rede, 429, 5xx).
EMBEDDING_MAX_RETRIES = int(env("EMBEDDING_MAX_RETRIES", "3"))

# Espera inicial do backoff exponencial, em segundos (1, 2, 4, 8...).
EMBEDDING_BACKOFF = float(env("EMBEDDING_BACKOFF", "1"))

# ---------------------------------------------------------------------
# Recuperação semântica e pipeline de respostas (issues #9 e #12, US19)
# ---------------------------------------------------------------------
# Quantidade máxima de trechos devolvidos por busca.
RAG_TOP_K = int(env("RAG_TOP_K", "5"))

# Nota mínima de similaridade (0 a 1) para o trecho entrar no contexto.
# Similaridade = 1 - distância de cosseno: 1 é igual em significado, 0 é
# indiferente. Com 0, todo trecho recuperado é aceito.
RAG_SCORE_THRESHOLD = float(env("RAG_SCORE_THRESHOLD", "0"))

# Tempo máximo da busca no PostgreSQL, em milissegundos (RNF Desempenho).
# Aplicado como statement_timeout: a query é cancelada se ultrapassar.
RAG_TIMEOUT_MS = int(env("RAG_TIMEOUT_MS", "2000"))

# Aviso exibido quando não há conhecimento suficiente (US17, RN04).
# Vazio = usar o padrão embutido no código (pipeline.INSUFFICIENT_MESSAGE).
RAG_INSUFFICIENT_MESSAGE = env("RAG_INSUFFICIENT_MESSAGE", "")

# Limite de tokens do contexto recuperado enviado ao LLM (issue #10).
# Estimativa local: 1 token ≈ 3 caracteres (conservador para português).
# Se os trechos não couberem, os de menor similaridade são descartados.
RAG_CONTEXT_MAX_TOKENS = int(env("RAG_CONTEXT_MAX_TOKENS", "1500"))

# --- Guardrails de seguranca (Sprint 06, issue #21 - US18, RN08, RN10) ---
# Mensagem quando a tentativa e bloqueada (vazio = padrao do codigo).
GUARDRAIL_BLOCK_MESSAGE = env("GUARDRAIL_BLOCK_MESSAGE", "")
# Mensagem quando a pergunta esta fora do escopo da empresa (US18).
GUARDRAIL_OUT_OF_SCOPE_MESSAGE = env("GUARDRAIL_OUT_OF_SCOPE_MESSAGE", "")
# Termos extras (separados por virgula) que ampliam as listas de escopo.
GUARDRAIL_EXTRA_IN_SCOPE_TERMS = env("GUARDRAIL_EXTRA_IN_SCOPE_TERMS", "")
GUARDRAIL_EXTRA_OUT_OF_SCOPE_TERMS = env("GUARDRAIL_EXTRA_OUT_OF_SCOPE_TERMS", "")

# Falha na subida do servidor, com mensagem clara, em vez de quebrar em
# produção: o RNF de Portabilidade só vale com valores válidos.
if RAG_TOP_K < 1:
    raise ImproperlyConfigured(
        f"RAG_TOP_K deve ser maior ou igual a 1 (valor lido: {RAG_TOP_K})."
    )
if not 0 <= RAG_SCORE_THRESHOLD <= 1:
    raise ImproperlyConfigured(
        "RAG_SCORE_THRESHOLD deve estar entre 0 e 1 "
        f"(valor lido: {RAG_SCORE_THRESHOLD})."
    )
if RAG_TIMEOUT_MS < 1:
    raise ImproperlyConfigured(
        f"RAG_TIMEOUT_MS deve ser maior ou igual a 1 (valor lido: {RAG_TIMEOUT_MS})."
    )
if RAG_CONTEXT_MAX_TOKENS < 1:
    raise ImproperlyConfigured(
        "RAG_CONTEXT_MAX_TOKENS deve ser maior ou igual a 1 "
        f"(valor lido: {RAG_CONTEXT_MAX_TOKENS})."
    )

# ---------------------------------------------------------------------
# Métricas de qualidade, custo e latência (issue #29 — RNF Observabilidade)
# ---------------------------------------------------------------------
# Preço do LLM em dólares por milhão de tokens, usado para estimar o custo
# de cada resposta. Padrão: claude-haiku-5-5 (US$ 0,10 entrada / 0,50 saída).
LLM_PRICE_INPUT_PER_MTOK = float(env("LLM_PRICE_INPUT_PER_MTOK", "0.10"))
LLM_PRICE_OUTPUT_PER_MTOK = float(env("LLM_PRICE_OUTPUT_PER_MTOK", "0.50"))

# Limites aceitáveis (decisão registrada no README, seção 15). O painel
# /admin/metricas/ compara os valores medidos com estes limites.
METRIC_LIMIT_TOTAL_P95_MS = int(env("METRIC_LIMIT_TOTAL_P95_MS", "8000"))
METRIC_LIMIT_LLM_P95_MS = int(env("METRIC_LIMIT_LLM_P95_MS", "6000"))
METRIC_LIMIT_RETRIEVAL_P95_MS = int(env("METRIC_LIMIT_RETRIEVAL_P95_MS", "500"))
METRIC_LIMIT_ERROR_RATE = float(env("METRIC_LIMIT_ERROR_RATE", "0.05"))
METRIC_LIMIT_COST_PER_ANSWER_USD = float(
    env("METRIC_LIMIT_COST_PER_ANSWER_USD", "0.005")
)
METRIC_LIMIT_POSITIVE_FEEDBACK = float(env("METRIC_LIMIT_POSITIVE_FEEDBACK", "0.70"))

if min(LLM_PRICE_INPUT_PER_MTOK, LLM_PRICE_OUTPUT_PER_MTOK) < 0:
    raise ImproperlyConfigured("Os preços do LLM não podem ser negativos.")
if min(
    METRIC_LIMIT_TOTAL_P95_MS,
    METRIC_LIMIT_LLM_P95_MS,
    METRIC_LIMIT_RETRIEVAL_P95_MS,
) < 1:
    raise ImproperlyConfigured("Os limites de latência devem ser maiores que 0 ms.")
for _nome, _valor in (
    ("METRIC_LIMIT_ERROR_RATE", METRIC_LIMIT_ERROR_RATE),
    ("METRIC_LIMIT_POSITIVE_FEEDBACK", METRIC_LIMIT_POSITIVE_FEEDBACK),
):
    if not 0 <= _valor <= 1:
        raise ImproperlyConfigured(f"{_nome} deve estar entre 0 e 1 (valor lido: {_valor}).")
if METRIC_LIMIT_COST_PER_ANSWER_USD < 0:
    raise ImproperlyConfigured("METRIC_LIMIT_COST_PER_ANSWER_USD não pode ser negativo.")

# ---------------------------------------------------------------------
# Validação de senha
# ---------------------------------------------------------------------
AUTH_PASSWORD_VALIDATORS = [
    {
        "NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator",
    },
    {
        "NAME": "django.contrib.auth.password_validation.MinimumLengthValidator",
    },
    {
        "NAME": "django.contrib.auth.password_validation.CommonPasswordValidator",
    },
    {
        "NAME": "django.contrib.auth.password_validation.NumericPasswordValidator",
    },
]

# ---------------------------------------------------------------------
# Internacionalização e fuso horário
# ---------------------------------------------------------------------
LANGUAGE_CODE = "pt-br"
TIME_ZONE = "America/Sao_Paulo"
USE_I18N = True
USE_TZ = True

# ---------------------------------------------------------------------
# Arquivos estáticos e mídia
# ---------------------------------------------------------------------
STATIC_URL = "static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
STATICFILES_DIRS = [BASE_DIR / "static"]

# Whitenoise comprime e versiona os estáticos no `collectstatic` (issue #29).
# Em desenvolvimento (DEBUG), o armazenamento simples dispensa o collectstatic.
STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {
        "BACKEND": (
            "django.contrib.staticfiles.storage.StaticFilesStorage"
            if DEBUG
            else "whitenoise.storage.CompressedManifestStaticFilesStorage"
        ),
    },
}

MEDIA_URL = "media/"
# A pasta `documents/` (seção 9 do README) é a MEDIA_ROOT: é nela que os
# arquivos enviados pela base de conhecimento são armazenados (issue #5).
MEDIA_ROOT = BASE_DIR / "documents"

# ---------------------------------------------------------------------
# Base de conhecimento (Sprint 02)
# ---------------------------------------------------------------------
# Tamanho máximo de upload configurável por variável de ambiente (RNF
# Portabilidade). Usado pela validação do formulário de documentos.
KNOWLEDGE_MAX_UPLOAD_MB = int(env("KNOWLEDGE_MAX_UPLOAD_MB", "10"))

# ---------------------------------------------------------------------
# Chat Web (Sprint 04, issue #49 — US02, RNF Portabilidade)
# ---------------------------------------------------------------------
# Limite de caracteres da pergunta enviada no chat. Mensagens maiores são
# recusadas na view antes de chegar ao pipeline RAG.
CHAT_MAX_MESSAGE_CHARS = int(env("CHAT_MAX_MESSAGE_CHARS", "2000"))

# ---------------------------------------------------------------------
# Identidade entre canais (issue #27 — RN05, RNF Segurança/Privacidade)
# ---------------------------------------------------------------------
# Mensagens por minuto aceitas por usuário no chat Web (0 = sem limite).
# Proteção contra abuso via cache do Django (issue #27).
CHAT_RATE_LIMIT_PER_MINUTE = int(env("CHAT_RATE_LIMIT_PER_MINUTE", "10"))

# ---------------------------------------------------------------------
# Telegram Bot API (Sprint 05, issue #17 — US06, RNF Portabilidade/Privacidade)
# ---------------------------------------------------------------------
# Token gerado pelo @BotFather. Deve ser definido apenas no .env local
# (nunca versionado no repositório).
TELEGRAM_BOT_TOKEN = env("TELEGRAM_BOT_TOKEN", "")
TELEGRAM_API_BASE_URL = env("TELEGRAM_API_BASE_URL", "https://api.telegram.org").rstrip("/")
TELEGRAM_TIMEOUT = int(env("TELEGRAM_TIMEOUT", "10"))
TELEGRAM_POLLING_TIMEOUT = int(env("TELEGRAM_POLLING_TIMEOUT", "30"))
# Mensagem de boas-vindas enviada no comando /start (vazio = padrão do código).
TELEGRAM_WELCOME_MESSAGE = env("TELEGRAM_WELCOME_MESSAGE", "")
# Tempo limite de inatividade (em minutos) para encerrar a sessão do Telegram (issue #19).
TELEGRAM_SESSION_TIMEOUT_MINUTES = int(env("TELEGRAM_SESSION_TIMEOUT_MINUTES", "30"))
# Quantidade máxima de mensagens recentes exibidas pelo comando /historico (issue #19).
TELEGRAM_HISTORY_MAX_MESSAGES = int(env("TELEGRAM_HISTORY_MAX_MESSAGES", "10"))
# Segredo compartilhado com o Telegram (secret_token do setWebhook). Validado
# no endpoint como cabeçalho X-Telegram-Bot-Api-Secret-Token (issue #53).
TELEGRAM_WEBHOOK_SECRET = env("TELEGRAM_WEBHOOK_SECRET", "")
# URL pública do webhook. Vazia = o comando telegram_webhook descobre a URL do
# túnel ngrok pela API local (porta 4040) — issue #53.
TELEGRAM_WEBHOOK_URL = env("TELEGRAM_WEBHOOK_URL", "")

if TELEGRAM_TIMEOUT < 1:
    raise ImproperlyConfigured(
        f"TELEGRAM_TIMEOUT deve ser maior ou igual a 1 (valor lido: {TELEGRAM_TIMEOUT})."
    )
if TELEGRAM_POLLING_TIMEOUT < 1:
    raise ImproperlyConfigured(
        "TELEGRAM_POLLING_TIMEOUT deve ser maior ou igual a 1 "
        f"(valor lido: {TELEGRAM_POLLING_TIMEOUT})."
    )
if TELEGRAM_SESSION_TIMEOUT_MINUTES < 1:
    raise ImproperlyConfigured(
        "TELEGRAM_SESSION_TIMEOUT_MINUTES deve ser maior ou igual a 1 "
        f"(valor lido: {TELEGRAM_SESSION_TIMEOUT_MINUTES})."
    )
if TELEGRAM_HISTORY_MAX_MESSAGES < 1:
    raise ImproperlyConfigured(
        "TELEGRAM_HISTORY_MAX_MESSAGES deve ser maior ou igual a 1 "
        f"(valor lido: {TELEGRAM_HISTORY_MAX_MESSAGES})."
    )
if CHAT_MAX_MESSAGE_CHARS < 1:
    raise ImproperlyConfigured(
        "CHAT_MAX_MESSAGE_CHARS deve ser maior ou igual a 1 "
        f"(valor lido: {CHAT_MAX_MESSAGE_CHARS})."
    )
if CHAT_RATE_LIMIT_PER_MINUTE < 0:
    raise ImproperlyConfigured(
        "CHAT_RATE_LIMIT_PER_MINUTE deve ser maior ou igual a 0 "
        f"(valor lido: {CHAT_RATE_LIMIT_PER_MINUTE})."
    )

# ---------------------------------------------------------------------
# Chave primária padrão
# ---------------------------------------------------------------------
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# ---------------------------------------------------------------------
# Autenticacao (issue #3 - modelos da secao 8)
# ---------------------------------------------------------------------
# Usuario proprio da plataforma (cliente/administrador).
AUTH_USER_MODEL = "accounts.User"

# Entrada do atendimento Web (issue #52 — US01, US03): login de cliente
# fora do Django Admin. @login_required redireciona para "login".
LOGIN_URL = "login"
LOGIN_REDIRECT_URL = "conversations:conversation_list"
LOGOUT_REDIRECT_URL = "home"

# ---------------------------------------------------------------------
# Logging (RNF — Observabilidade: logs, erros e métricas)
# ---------------------------------------------------------------------
LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {
        "simple": {
            "format": "[{asctime}] {levelname} {name} {message}",
            "style": "{",
        },
    },
    "handlers": {
        "console": {
            "class": "logging.StreamHandler",
            "formatter": "simple",
        },
    },
    "root": {
        "handlers": ["console"],
        "level": "DEBUG" if DEBUG else "INFO",
    },
    "loggers": {
        "django": {
            "handlers": ["console"],
            "level": "DEBUG" if DEBUG else "INFO",
            "propagate": False,
        },
        # Evita que URLs com segredos (ex.: /bot<token>/ na Telegram Bot API)
        # apareçam em logs DEBUG do urllib3 (RN08 / RNF Privacidade).
        "urllib3": {
            "handlers": ["console"],
            "level": "WARNING",
            "propagate": False,
        },
    },
}
