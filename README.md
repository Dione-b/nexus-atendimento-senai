# Nexus Atendimento

Plataforma de atendimento ao cliente com **RAG** (Retrieval-Augmented
Generation): o cliente pergunta pelo **chat Web** ou pelo **Telegram** e recebe
respostas fundamentadas nos documentos da empresa, com as fontes citadas. O
administrador mantém a base de conhecimento, acompanha os atendimentos e
monitora falhas, avaliações e métricas.

Este README descreve a **codebase e como rodar o projeto**. A especificação do
produto (visão, user stories, regras de negócio RN01–RN10, escopo, critérios de
aceitação e roadmap) está em [`docs/especificacao.md`](docs/especificacao.md),
e as decisões arquiteturais, em [`docs/decisoes.md`](docs/decisoes.md).

> **Quer só rodar?** Vá direto para a [seção 7](#7-como-rodar).

## 1. Visão geral

- **Dois canais, um pipeline:** o chat Web e o bot do Telegram chamam a mesma
  função, `apps.rag.pipeline.answer_question()`.
- **Base de conhecimento:** o administrador envia PDF, TXT ou MD; o documento é
  dividido em trechos, vira embeddings e é indexado no pgvector.
- **Respostas auditáveis:** cada resposta guarda os trechos usados e a
  similaridade de cada um; guardrails bloqueiam prompt injection e perguntas
  fora do escopo e removem dados sensíveis da saída.
- **Administração:** painel com atendimentos, falhas, avaliações, usuários e
  papéis, além do Django Admin e de um painel de métricas.

## 2. Stack

| Tecnologia | Uso no projeto |
| --- | --- |
| Python 3.11 + Django 5 | backend, regras de negócio e Django Admin |
| Django Templates + HTMX | interface renderizada no servidor, com interações sem recarregar a página |
| Tailwind CSS v4 | estilos, com o visual do shadcn/ui (seção 6) |
| PostgreSQL + pgvector | dados relacionais e busca vetorial no mesmo banco (índice HNSW) |
| Anthropic Claude | geração das respostas (`anthropic`) |
| API de embeddings compatível com OpenAI | vetores dos trechos e das perguntas (`openai`; padrão OpenRouter) |
| Telegram Bot API | canal Telegram, por polling ou webhook (`requests`) |
| gunicorn + whitenoise | servidor e estáticos em produção (imagem Docker) |

## 3. Organização do código

Monólito modular: um projeto Django (`config/`) com um app por domínio.

```
nexus/
├── config/              # settings (tudo por variável de ambiente), urls, wsgi
├── apps/
│   ├── accounts/        # usuário customizado, papéis, login, Minha conta, vínculo com o Telegram
│   ├── conversations/   # conversas e mensagens, chat Web (views HTMX), limite de mensagens
│   ├── knowledge/       # documentos e chunks: upload, edição, exclusão e reindexação
│   ├── rag/             # ingestion, chunking, embeddings, retriever, generator, guardrails, pipeline
│   ├── telegram/        # bot: polling, webhook, handlers, sessões (guia em apps/telegram/README.md)
│   ├── feedback/        # avaliação das respostas (nota e comentário)
│   └── monitoring/      # painel administrativo, falhas, métricas e eventos de guardrail
├── templates/           # templates Django por app + partials usados pelo HTMX
├── static/
│   ├── css/tailwind.css # CSS gerado (versionado)
│   └── js/              # htmx.min.js (local, sem CDN) e chat.js
├── assets/tailwind.css  # entrada do Tailwind: tokens e componentes do design system
├── tests/               # testes de integração e por funcionalidade
├── documents/           # arquivos enviados para a base de conhecimento (não versionados)
├── docs/                # especificação do produto e decisões arquiteturais
├── Dockerfile
├── docker-compose.yml   # db (PostgreSQL + pgvector), web (gunicorn) e ngrok (perfil tooling)
├── requirements.txt     # dependências da aplicação
└── requirements-dev.txt # + ruff e o CLI do Tailwind
```

Alguns apps também têm testes próprios em `apps/<app>/tests/`.

## 4. Como o RAG funciona

O RAG é dividido em dois processos independentes: **ingestão de conhecimento**
(executada pelo administrador) e **recuperação de informação** (executada a cada
pergunta do cliente). Ambos usam o mesmo PostgreSQL + pgvector, e os
canais Web e Telegram compartilham o mesmo pipeline de recuperação (RN06).

### 4.1 Pipeline de ingestão

Disparado pelo upload em `/base-conhecimento/` (US10) e pela ação
"Reindexar" do Django Admin. Implementação: `apps/rag/ingestion.py`.

| #   | Etapa                                                                   | Módulo                          | Configuração envolvida     |
| --- | ----------------------------------------------------------------------- | ------------------------------- | -------------------------- |
| 1   | Upload do arquivo (`.pdf`, `.txt` ou `.md`) → status `pendente`         | `apps.knowledge`                | `KNOWLEDGE_MAX_UPLOAD_MB`  |
| 2   | Status → `indexando`                                                    | `ingestion.ingest_document`     | —                          |
| 3   | Extração do texto e divisão em trechos com sobreposição                 | `chunking.process_document`      | `CHUNK_SIZE`, `CHUNK_OVERLAP` |
| 4   | Geração dos vetores em lote na API compatível com OpenAI                | `embeddings.embed_document`     | `EMBEDDING_*`              |
| 5   | Gravação dos `Chunk` e status → `indexado`                              | `apps.knowledge`                | índice HNSW (cosseno)      |
| —   | Falha em qualquer etapa → status `erro` + `error_message` e log         | `ingestion`                     | —                          |

A reindexação é **idempotente**: os chunks antigos são sempre substituídos, e
excluir o documento apaga os chunks junto (cascade, RN07). Só documentos com
status `indexado` participam das buscas (RN02).

### 4.2 Pipeline de recuperação

Ponto único de entrada de uma pergunta: `pipeline.answer_question()`, em
`apps/rag/pipeline.py`. As views Web (issue #15) e o bot do Telegram
(issue #19) chamam esta mesma função — nenhum canal possui pipeline próprio
(RN06).

| #   | Etapa                          | O que acontece                                                                                                        |
| --- | ------------------------------ | --------------------------------------------------------------------------------------------------------------------- |
| 1   | Guardrails de entrada          | prompt injection é bloqueada e pergunta fora do escopo é recusada **antes** da busca e do LLM (issue #21, US18)        |
| 2   | Busca semântica                | a pergunta vira embedding e o pgvector devolve os `RAG_TOP_K` trechos mais similares do índice HNSW (issue #9)          |
| 3   | Conhecimento insuficiente      | se nenhum trecho passar de `RAG_SCORE_THRESHOLD`, responde a falta de informação **sem chamar o LLM** (US17, RN04)      |
| 4   | Construção do contexto         | seleciona os trechos que cabem em `RAG_CONTEXT_MAX_TOKENS`, do mais para o menos similar (issue #10)                    |
| 5   | Geração                        | o LLM recebe o contexto em `<contexto>` com o texto escapado (RN10) e a exigência de citar `[Fonte N]` (RN03, issue #11) |
| 6   | Guardrails de saída            | chaves, senhas, CPF e caminhos internos são removidos antes de chegar ao cliente (RN08)                                |
| 7   | Auditoria                      | grava a `Message` e um `Retrieval` por trecho enviado, com a similaridade (RN09)                                       |
| 8   | Falha do provedor              | devolve a mensagem de falha sem expor dados internos: `LLM_FALLBACK_MESSAGE` quando o LLM falha e a mensagem padrão do código quando a busca/embeddings falham |

As tentativas bloqueadas e as remoções feitas na saída ficam registradas em
`apps.monitoring.models.GuardrailEvent`, consultável pelo administrador (US24).

Parâmetros de recuperação (`RAG_TOP_K`, `RAG_SCORE_THRESHOLD`, `RAG_TIMEOUT_MS`
e `RAG_CONTEXT_MAX_TOKENS`) são todos configuráveis por variável de ambiente —
veja a seção 7.3 e o `.env.example` (US19, RNF Portabilidade).

## 5. Modelo de dados

```mermaid
erDiagram
    USER ||--o{ CONVERSATION : possui
    CONVERSATION ||--o{ MESSAGE : contem
    DOCUMENT ||--o{ CHUNK : possui
    MESSAGE ||--o{ RETRIEVAL : utiliza
    CHUNK ||--o{ RETRIEVAL : "é recuperado"
    MESSAGE ||--o{ FEEDBACK : recebe

    USER {
        int id PK
        string username
        string email
        bool is_staff
    }
    CONVERSATION {
        int id PK
        int user_id FK
        string channel "web | telegram"
        datetime created_at
    }
    MESSAGE {
        int id PK
        int conversation_id FK
        string role "user | assistant"
        text content
        datetime created_at
    }
    DOCUMENT {
        int id PK
        string title
        string status "pendente | indexando | indexado | erro"
        text error_message
        datetime created_at
    }
    CHUNK {
        int id PK
        int document_id FK
        text content
        vector embedding "EMBEDDING_DIMENSIONS"
    }
    RETRIEVAL {
        int id PK
        int message_id FK
        int chunk_id FK
        float similarity
    }
    FEEDBACK {
        int id PK
        int message_id FK
        int rating "1 a 5"
        text comment
    }
```

Além das entidades acima, há modelos de apoio: `TelegramSession`
(`apps.telegram`, sessões do bot) e `GuardrailEvent`, `ProcessingEvent` e
`ResponseMetric` (`apps.monitoring`, auditoria, falhas e métricas).

O PostgreSQL guarda tanto os dados transacionais quanto os embeddings, sem um segundo serviço de banco de dados.

## 6. Interface

Os templates usam **Tailwind CSS v4** com o **visual do shadcn/ui**, sem React
e sem Node. Os tokens de cor e de raio e os componentes base ficam em
[`assets/tailwind.css`](assets/tailwind.css):

| Componente | Uso |
| --- | --- |
| `btn` + `btn-secondary`, `btn-outline`, `btn-ghost`, `btn-destructive`, `btn-sm` | botões e links com cara de botão |
| `card`, `card-title`, `card-description` | blocos de conteúdo e formulários |
| `badge`, `alert` | status, canal e papel; avisos. A cor segue o atributo `data-status` |
| `field`, `field-help`, `field-error` | rótulo, controle, ajuda e erro de um campo |
| `list`, `list-row`, `empty` | listas em card e estado vazio |

Inputs, selects e textareas recebem o estilo automaticamente, porque os
widgets do Django saem sem classe. O resto do layout usa as utilities do
Tailwind direto nos templates.

O CSS gerado, `static/css/tailwind.css`, é **versionado**: rodar o projeto ou a
imagem Docker não exige build. Ao **adicionar ou remover classes** em
`templates/`, `apps/` ou `static/js/`, regenere o CSS e commite o resultado — a
CI falha se o arquivo estiver desatualizado:

```bash
pip install -r requirements-dev.txt
TAILWINDCSS_VERSION=v4.3.5 tailwindcss -i assets/tailwind.css -o static/css/tailwind.css --minify
```

O CLI standalone do Tailwind é baixado na primeira execução (pacote
`pytailwindcss`, sem Node/npm).

## 7. Como rodar

Seguindo esta seção em ordem, o projeto sobe sem nenhum passo manual além de
preencher as chaves de API na `.env`.

### 7.1 Requisitos

| Requisito                 | Versão mínima | Por que é necessário                                                    |
| ------------------------- | ------------- | ----------------------------------------------------------------------- |
| Python                    | 3.11          | execução da aplicação (mesma versão do `Dockerfile` e da CI)            |
| pip                       | —             | instalação de `requirements.txt`                                        |
| Git                       | —             | obter o código                                                          |
| Docker com Docker Compose | 2             | sobe o PostgreSQL + pgvector (`docker-compose.yml`)                     |
| Node/npm                  | —             | **não é necessário** — o Tailwind usa o CLI standalone e o CSS gerado é versionado (issue #67) |
| Chave da Anthropic        | —             | geração de respostas (`ANTHROPIC_API_KEY`)                              |
| Chave do OpenRouter       | —             | geração de embeddings (`EMBEDDING_API_KEY`)                             |
| Conta ngrok               | —             | opcional — apenas para o webhook do Telegram em desenvolvimento (7.5) |

> O PostgreSQL é **obrigatório**: as migrations criam a extensão `pgvector` e o
> índice HNSW, que não existem em outros bancos. Não é possível rodar o projeto
> só com SQLite.

### 7.2 Primeira execução

```bash
# 1. Obter o código
git clone https://github.com/Dione-b/nexus-projeto-final-senai.git
cd nexus-projeto-final-senai

# 2. Ambiente virtual e dependências
python -m venv .venv
source .venv/bin/activate       # Windows: .venv\Scripts\activate
pip install -r requirements.txt

# 3. Configuração por variáveis de ambiente (nunca versionada)
cp .env.example .env            # Windows: copy .env.example .env
#    edite .env: preencha ANTHROPIC_API_KEY e EMBEDDING_API_KEY

# 4. Banco de dados (somente o serviço db — PostgreSQL + pgvector)
docker compose up -d db
docker compose ps               # aguarde "healthy" no serviço db

# 5. Estrutura do banco e usuário administrador
python manage.py migrate
python manage.py createsuperuser

# 6. Executar
python manage.py runserver
```

> Use `docker compose up -d db`, e não `docker compose up -d`: sem o nome do
> serviço o compose também sobe o container `web` (gunicorn na porta 8000) e o
> `runserver` do passo 6 falha com a porta ocupada.

Sem as chaves de API o sistema sobe, mas as perguntas devolvem a mensagem de
falha (`LLM_FALLBACK_MESSAGE`) e os uploads terminam com status `erro`.

Abra <http://127.0.0.1:8000>:

| URL                    | O que é                                                    | Acesso        |
| ---------------------- | ---------------------------------------------------------- | ------------- |
| `/`                    | página inicial: apresentação e CTA de entrada (issue #52)   | visitante     |
| `/accounts/login/`     | login do cliente, fora do Django Admin (issue #52)          | visitante     |
| `/accounts/logout/`    | encerra a sessão do cliente (POST) (issue #52)              | cliente       |
| `/admin/`              | Django Admin (10 modelos, RN01)                            | administrador |
| `/admin/metricas/`     | painel de métricas de qualidade, custo e latência          | administrador |
| `/painel/`             | painel administrativo: atendimentos (US20, US21)           | administrador |
| `/painel/usuarios/`    | gestão de usuários e permissões (US25)                     | administrador |
| `/base-conhecimento/`  | upload, edição e exclusão de documentos (US10, US12, US13) | administrador |
| `/conversas/`          | chat Web mobile-first (US01–US04)                          | cliente       |
| `/feedback/`           | avaliação das respostas (US05)                             | cliente       |
| `/health/`             | health check: `{"status": "ok"}` ou `503`, sem detalhes    | público       |
| `/telegram/webhook/`   | entrada do webhook do Telegram (7.5)                       | api.telegram.org, com `secret_token` |

**Subir tudo em Docker (issue #29):**

```bash
docker compose up -d --build     # banco + aplicação, aplica migrations e sobe o gunicorn
docker compose up -d db          # só o banco (desenvolvimento local)
```

Com `--build` a aplicação fica em `http://127.0.0.1:8000` (`APP_PORT`) e o
health check `GET /health/` responde `{"status": "ok"}` ou `503`, sem detalhes
internos. Nesse modo não use `runserver` — o container `web` já ocupa a porta
8000. Com `DJANGO_DEBUG=False` o servidor **recusa subir** com a chave secreta
padrão.

Após subir, cadastre um documento em `/base-conhecimento/` — ele é indexado
automaticamente (seção 4) e já pode ser consultado no chat.

**Canal Telegram (opcional):** veja a seção 7.5. Sem `TELEGRAM_BOT_TOKEN`, o
bot não sobe e só o chat Web fica ativo.

### 7.3 Variáveis de ambiente

Todas as variáveis do `.env.example` estão nas tabelas abaixo — o teste
`tests/test_documentacao.py` falha se alguma ficar de fora. Toda configuração
é portável: mudou a necessidade, mexe só na `.env` (RNF Portabilidade).

A coluna **Padrão** traz o valor do `.env.example`. Quando o valor do código
(usado se a variável for omitida da `.env`) é diferente, isso está indicado na
descrição.

**Segurança e rede**

| Variável | Padrão | Descrição |
| --- | --- | --- |
| `DJANGO_SECRET_KEY` | insegura (dev) | chave secreta. **Obrigatória em produção** — gere com `python -c "from django.core.management.utils import get_random_secret_key; print(get_random_secret_key())"` |
| `DJANGO_DEBUG` | `True` | modo depuração. Use `False` em produção |
| `DJANGO_ALLOWED_HOSTS` | `localhost,127.0.0.1` | hosts permitidos, separados por vírgula |

**Banco de dados (PostgreSQL + pgvector)**

| Variável | Padrão | Descrição |
| --- | --- | --- |
| `DB_NAME` | `nexus` | nome do banco |
| `DB_USER` | `nexus` | usuário |
| `DB_PASSWORD` | `nexus` | senha — **troque fora de desenvolvimento** |
| `DB_HOST` | `127.0.0.1` | host |
| `DB_PORT` | `5432` | porta (publicada só em `127.0.0.1` pelo `docker-compose.yml`) |

**Embeddings (API compatível com OpenAI)**

| Variável | Padrão | Descrição |
| --- | --- | --- |
| `EMBEDDING_BASE_URL` | `https://openrouter.ai/api/v1` | endpoint. OpenAI `https://api.openai.com/v1`; Ollama local `http://127.0.0.1:11434/v1`. **Se omitida, o código usa o Ollama local** |
| `EMBEDDING_API_KEY` | vazio | chave da API. Necessária para OpenRouter/OpenAI; vazio só para Ollama local |
| `EMBEDDING_MODEL` | `openai/text-embedding-3-small` | modelo que indexa os chunks. No OpenRouter o nome leva o prefixo do provedor. **Se omitida, o código usa `nomic-embed-text`** |
| `EMBEDDING_DIMENSIONS` | `768` | dimensão do vetor — define o tipo da coluna `Chunk.embedding`. **Mudou => gere uma migration e reindexe** |
| `EMBEDDING_BATCH_SIZE` | `100` | textos enviados por requisição |
| `EMBEDDING_TIMEOUT` | `30` | limite de cada requisição, em segundos |
| `EMBEDDING_MAX_RETRIES` | `3` | tentativas extras em falha transitória (rede, 429, 5xx) |
| `EMBEDDING_BACKOFF` | `1` | espera inicial do backoff exponencial, em segundos |

**Chunking**

| Variável | Padrão | Descrição |
| --- | --- | --- |
| `CHUNK_SIZE` | `500` | tamanho do trecho, em caracteres |
| `CHUNK_OVERLAP` | `50` | sobreposição entre trechos, em caracteres |

**Recuperação e pipeline**

| Variável | Padrão | Descrição |
| --- | --- | --- |
| `RAG_TOP_K` | `5` | quantidade máxima de trechos por busca |
| `RAG_SCORE_THRESHOLD` | `0` | similaridade mínima (0 a 1) para o trecho entrar no contexto |
| `RAG_TIMEOUT_MS` | `2000` | limite da busca no PostgreSQL, em milissegundos |
| `RAG_INSUFFICIENT_MESSAGE` | vazio | mensagem quando não há conhecimento suficiente; vazio usa o padrão do código |
| `RAG_CONTEXT_MAX_TOKENS` | `1500` | orçamento de tokens do contexto enviado ao LLM (1 token ≈ 3 caracteres) |

**Base de conhecimento**

| Variável | Padrão | Descrição |
| --- | --- | --- |
| `KNOWLEDGE_MAX_UPLOAD_MB` | `10` | tamanho máximo do arquivo no upload |

**LLM (Anthropic Claude)**

| Variável | Padrão | Descrição |
| --- | --- | --- |
| `ANTHROPIC_API_KEY` | — | chave da Anthropic — necessária para gerar respostas; sem ela toda pergunta devolve `LLM_FALLBACK_MESSAGE` |
| `ANTHROPIC_MODEL` | `claude-haiku-5-5` | modelo de geração; `claude-sonnet-5-5` é a alternativa mais capaz |
| `LLM_TIMEOUT` | `30` | limite da chamada ao provedor, em segundos |
| `LLM_MAX_RETRIES` | `2` | tentativas extras em timeout, rate limit ou erro do provedor |
| `LLM_MAX_TOKENS` | `1024` | limite de tokens da resposta |
| `LLM_SYSTEM_PROMPT` | embutido no código | papel, escopo, formato com `[Fonte N]` e restrições. Aceita valor multilinha entre aspas; vazio usa o padrão |
| `LLM_FALLBACK_MESSAGE` | embutido no código | mensagem exibida quando o provedor do LLM falha |

**Guardrails**

| Variável | Padrão | Descrição |
| --- | --- | --- |
| `GUARDRAIL_BLOCK_MESSAGE` | vazio | resposta quando a manipulação é bloqueada; vazio usa o padrão do código |
| `GUARDRAIL_OUT_OF_SCOPE_MESSAGE` | vazio | resposta quando a pergunta está fora do escopo (US18) |
| `GUARDRAIL_EXTRA_IN_SCOPE_TERMS` | vazio | termos extras, separados por vírgula, **dentro** do escopo |
| `GUARDRAIL_EXTRA_OUT_OF_SCOPE_TERMS` | vazio | termos extras, separados por vírgula, **fora** do escopo (recusado antes do LLM) |

**Chat Web**

| Variável | Padrão | Descrição |
| --- | --- | --- |
| `CHAT_MAX_MESSAGE_CHARS` | `2000` | limite de caracteres da pergunta no chat Web; mensagens maiores são recusadas antes do pipeline (issue #49) |
| `CHAT_RATE_LIMIT_PER_MINUTE` | `10` | mensagens por minuto aceitas por usuário no chat Web; `0` desativa o limite (issue #27) |

**Telegram**

| Variável | Padrão | Descrição |
| --- | --- | --- |
| `TELEGRAM_BOT_TOKEN` | vazio | token do @BotFather — **obrigatório para ativar o canal**; nunca versione |
| `TELEGRAM_API_BASE_URL` | `https://api.telegram.org` | URL base da API oficial do Telegram |
| `TELEGRAM_TIMEOUT` | `10` | limite das requisições HTTP à API, em segundos |
| `TELEGRAM_POLLING_TIMEOUT` | `30` | limite do long polling (`getUpdates`), em segundos |
| `TELEGRAM_WELCOME_MESSAGE` | vazio | mensagem de `/start`; vazio usa o padrão do código |
| `TELEGRAM_WEBHOOK_SECRET` | vazio | `secret_token` do webhook, validado no cabeçalho `X-Telegram-Bot-Api-Secret-Token` (issue #53); nunca versione |
| `TELEGRAM_WEBHOOK_URL` | vazio | URL pública do webhook; vazio descobre a URL do túnel ngrok |
| `TELEGRAM_SESSION_TIMEOUT_MINUTES` | `30` | inatividade, em minutos, que encerra a sessão (issue #19) |
| `TELEGRAM_HISTORY_MAX_MESSAGES` | `10` | mensagens exibidas pelo comando `/historico` |

**Túnel ngrok — só desenvolvimento (issue #53)**

Lidas apenas pelo serviço `ngrok` do `docker-compose.yml` (perfil `tooling`),
não pela aplicação.

| Variável | Padrão | Descrição |
| --- | --- | --- |
| `NGROK_AUTHTOKEN` | vazio | token da conta ngrok; nunca versione |
| `NGROK_DOMAIN` | vazio | domínio estático gratuito do ngrok; inclua-o em `DJANGO_ALLOWED_HOSTS`. Vazio gera uma URL efêmera a cada subida |

**Segurança em produção (issue #29)**

| Variável | Padrão | Descrição |
| --- | --- | --- |
| `DJANGO_CSRF_TRUSTED_ORIGINS` | vazio | origens confiáveis para CSRF (ex.: `https://nexus.exemplo.com`), separadas por vírgula |
| `DJANGO_SECURE_COOKIES` | `True` | com `DJANGO_DEBUG=False`: cookies só por HTTPS. Use `False` para testar sem HTTPS |
| `DJANGO_BEHIND_HTTPS_PROXY` | `True` | confia no cabeçalho `X-Forwarded-Proto` do proxy reverso HTTPS. Use `False` se a aplicação não estiver atrás de um proxy que reescreve esse cabeçalho |

**Hospedagem — Docker (issue #29)**

| Variável | Padrão | Descrição |
| --- | --- | --- |
| `APP_PORT` | `8000` | porta publicada pelo `docker compose` |
| `GUNICORN_WORKERS` | `2` | número de workers do gunicorn |
| `GUNICORN_TIMEOUT` | `120` | segundos por requisição. Uma pergunta soma a busca (até `EMBEDDING_TIMEOUT × (EMBEDDING_MAX_RETRIES + 1)`) e o LLM (até `LLM_TIMEOUT × (LLM_MAX_RETRIES + 1)`), e o upload indexa o documento na própria requisição. Aumente se o log mostrar `WORKER TIMEOUT` |

**Métricas de qualidade, custo e latência (issue #29)**

| Variável | Padrão | Descrição |
| --- | --- | --- |
| `LLM_PRICE_INPUT_PER_MTOK` | `0.10` | custo do LLM em US$ por milhão de tokens de entrada; ajuste ao trocar `ANTHROPIC_MODEL` |
| `LLM_PRICE_OUTPUT_PER_MTOK` | `0.50` | idem, para tokens de saída |
| `METRIC_LIMIT_TOTAL_P95_MS` | `8000` | limite de latência total (p95) |
| `METRIC_LIMIT_LLM_P95_MS` | `6000` | limite de latência do LLM (p95) |
| `METRIC_LIMIT_RETRIEVAL_P95_MS` | `500` | limite de latência da busca vetorial (p95) |
| `METRIC_LIMIT_ERROR_RATE` | `0.05` | taxa de erro aceitável (fração: `0.05` = 5%) |
| `METRIC_LIMIT_POSITIVE_FEEDBACK` | `0.70` | fração mínima de avaliações positivas (nota ≥ 4) |
| `METRIC_LIMIT_COST_PER_ANSWER_USD` | `0.005` | custo máximo por resposta, em dólares |

Esses limites aparecem no painel **`/admin/metricas/`** (somente
administradores, RN01), que compara os indicadores das últimas 24 horas, 7 ou
30 dias contra cada um deles. A justificativa de cada limite está em
[`docs/decisoes.md`](docs/decisoes.md) (item 1.10).

### 7.4 Provedores de LLM e embeddings

Os dois provedores são trocáveis **apenas pela `.env`** — nenhuma mudança de
código (RNF Portabilidade). As decisões estão em
[`docs/decisoes.md`](docs/decisoes.md).

**LLM (item 1.2 de `docs/decisoes.md`)** — API oficial da Anthropic, cliente
`anthropic`. Preencha `ANTHROPIC_API_KEY` em
<https://console.anthropic.com/settings/keys> e ajuste `ANTHROPIC_MODEL`. Sem
chave válida, toda pergunta devolve `LLM_FALLBACK_MESSAGE` — o restante do
sistema continua funcionando.

**Embeddings (item 1.3 de `docs/decisoes.md`)** — qualquer API no padrão
OpenAI. A implementação usa o SDK oficial `openai` (issue #7), que conversa
com qualquer provedor compatível:

| Provedor | `EMBEDDING_BASE_URL` | `EMBEDDING_MODEL` | `EMBEDDING_API_KEY` | Dimensão |
| --- | --- | --- | --- | --- |
| OpenRouter (padrão do `.env.example`) | `https://openrouter.ai/api/v1` | `openai/text-embedding-3-small` | necessária | `768` |
| OpenAI direta | `https://api.openai.com/v1` | `text-embedding-3-small` | necessária | `768` (usar `1536` exige migration) |
| Ollama local (padrão do código) | `http://127.0.0.1:11434/v1` | `nomic-embed-text` | vazia | `768` |

> **Ao trocar de modelo ou de provedor:** os vetores já gerados passam a valer
> em espaço vetorial diferente. **Reindexe todos os documentos** (botão
> "Reindexar" no Django Admin) antes de voltar a buscar. Se a dimensão mudar,
> é preciso também alterar `EMBEDDING_DIMENSIONS` e gerar uma migration.

### 7.5 Bot do Telegram

O bot mantém sessões e o contexto da conversa e responde pelo **mesmo pipeline
RAG** do chat Web (`pipeline.answer_question()`, RN06), tanto em modo polling
quanto por webhook. A equivalência entre os dois canais é coberta por
`tests/test_mvp.py::EquivalenciaCanaisTests`.

**O guia completo de criação e validação do bot está em
[`apps/telegram/README.md`](apps/telegram/README.md)** — inclui o passo a passo
com o [@BotFather](https://t.me/BotFather) para obter o token. As variáveis
estão na tabela **Telegram** da seção 7.3.

**Modo polling** — mais simples para desenvolvimento, sem URL pública:

```bash
python manage.py run_telegram_bot    # em um segundo terminal, junto do runserver
```

**Modo webhook em desenvolvimento (issue #53)**

O `api.telegram.org` precisa de uma URL pública para entregar as mensagens. Em desenvolvimento isso é resolvido pelo serviço `ngrok` do `docker-compose.yml` (perfil `tooling`), que encaminha o tráfego do túnel para a porta 8000 da máquina local (`runserver` ou container `web`). Em produção o webhook aponta para um domínio próprio (issue #29) — o ngrok é ferramenta de desenvolvimento apenas.

1. Crie o bot com o @BotFather (guia em `apps/telegram/README.md`) e preencha no `.env`: `TELEGRAM_BOT_TOKEN`, `TELEGRAM_WEBHOOK_SECRET` e `NGROK_AUTHTOKEN`.
2. (Recomendado) Defina `NGROK_DOMAIN` com o domínio estático gratuito do ngrok e inclua esse domínio em `DJANGO_ALLOWED_HOSTS` — sem domínio estático a URL efêmera muda a cada subida.
3. `docker compose --profile tooling up -d db ngrok` — sobe banco + túnel ngrok. O perfil padrão (`docker compose up -d`) não inclui o ngrok: CI e produção não são afetados. (Para subir tudo de uma vez: `docker compose --profile tooling up -d --build` e pule o passo 4 — nesse caso não use `runserver`, pois o container `web` já ocupa a porta 8000.)
4. `python manage.py runserver` — o túnel encaminha para a porta 8000 da máquina local.
5. `python manage.py telegram_webhook set` — registra o webhook (`setWebhook`) com a URL do túnel (ou `TELEGRAM_WEBHOOK_URL`) e o `secret_token`.
6. Envie uma mensagem ao bot: ela chega em `POST /telegram/webhook/`, que valida o cabeçalho `X-Telegram-Bot-Api-Secret-Token`, encaminha a atualização para os handlers (issue #18) e responde 200 — a pergunta processada pelo RAG volta ao chat via `sendMessage`.
7. `python manage.py telegram_webhook info` mostra o status (`getWebhookInfo`); `python manage.py telegram_webhook delete` remove o webhook.

A API local do agente ngrok fica em http://127.0.0.1:4040 (somente na máquina local), usada pelo comando para descobrir a URL efêmera do túnel. `TELEGRAM_BOT_TOKEN`, `TELEGRAM_WEBHOOK_SECRET` e `NGROK_AUTHTOKEN` vivem apenas no `.env` (RNF Portabilidade e Privacidade).

> **Os dois modos são exclusivos.** Com um webhook registrado, o Telegram
> recusa o `getUpdates` do polling (erro `409 Conflict`). Para voltar ao
> polling, rode antes `python manage.py telegram_webhook delete`.

## 8. Testes e CI

```bash
pip install -r requirements-dev.txt   # inclui ruff e o CLI do Tailwind
docker compose up -d db               # os testes usam o PostgreSQL + pgvector real

python manage.py test                 # suíte completa
python manage.py test tests.test_mvp  # só os testes de integração do MVP
ruff check .                          # lint usado na CI
```

As APIs externas (embeddings e LLM) são mockadas: a suíte roda sem chave e
sem rede. A cobertura de cada critério de aceitação está em
[`docs/especificacao.md`](docs/especificacao.md) (seção 8.1).

A CI ([`.github/workflows/ci.yml`](.github/workflows/ci.yml)) roda em todo
push e PR: `ruff check .`, verificação do CSS do Tailwind, `manage.py check`,
`makemigrations --check` e `manage.py test` contra um PostgreSQL + pgvector de
serviço. Em push na `master`, publica a imagem Docker no GitHub Container
Registry.

## 9. Comandos úteis e solução de problemas

| Comando | Para quê |
| --- | --- |
| `docker compose up -d db` / `docker compose stop db` | subir / parar só o PostgreSQL |
| `docker compose logs db` | ver o log do banco |
| `python manage.py check` | validar configuração, URLs e registros do admin |
| `python manage.py makemigrations --check` | detectar modelos sem migration |
| `python manage.py migrate` | aplicar migrations |
| `python manage.py createsuperuser` | criar administrador do `/admin/` |
| `python manage.py runserver` | servidor de desenvolvimento |
| `python manage.py run_telegram_bot` | bot do Telegram em modo polling |
| `python manage.py telegram_webhook set\|info\|delete` | registrar, consultar ou remover o webhook |
| `python manage.py test` | suíte de testes (exige o banco rodando, inclusive para os testes sem banco) |
| `TAILWINDCSS_VERSION=v4.3.5 tailwindcss -i assets/tailwind.css -o static/css/tailwind.css --minify` | regenerar o CSS do Tailwind após mudar classes nos templates (seção 6) |

**Problemas comuns**

| Sintoma | Causa provável | Solução |
| --- | --- | --- |
| `connection timeout expired` ao rodar comandos ou testes | PostgreSQL fora do ar | `docker compose up -d db` e aguardar `healthy` |
| `runserver` falha com a porta 8000 em uso | o container `web` está rodando | `docker compose stop web` ou use só o container |
| Testes falham em `test_database`, `test_knowledge_upload` e demais `TestCase` | eles exigem o banco real | suba o banco antes de `python manage.py test` |
| Toda pergunta devolve a mensagem de falha | chave da Anthropic **ou** do provedor de embeddings ausente/inválida (a busca também falha sem embeddings) | verifique `ANTHROPIC_API_KEY` e `EMBEDDING_API_KEY` no `.env` e o log da aplicação |
| Bot do Telegram não responde | token ausente, processo não iniciado ou webhook registrado junto do polling | `TELEGRAM_BOT_TOKEN` na `.env`, `python manage.py run_telegram_bot` e, se usou webhook, `python manage.py telegram_webhook delete` (guia em `apps/telegram/README.md`) |
| Documento fica com status `erro` | arquivo sem texto ou provedor de embeddings indisponível | veja `error_message` no admin e o log da aplicação |
| Busca semântica devolve nada | chunking ou embeddings nunca rodaram, ou dimensão trocou | confirme o status `indexado` e use "Reindexar" |
| Erro de migration citando `vector` ou `hnsw` | extensão pgvector ausente | só existe no PostgreSQL — use o `docker-compose.yml` |
| `EMBEDDING_DIMENSIONS` alterada | tipo da coluna `Chunk.embedding` mudou | gere a migration e reindexe tudo |

**Arquivos que nunca devem ser versionados:** `.env` (as credenciais) — apenas
`.env.example`, sem valores reais, é commitado.
