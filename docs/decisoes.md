# Decisões arquiteturais — Nexus Atendimento

Registro das decisões de arquitetura do projeto, com o contexto, o que foi
escolhido e onde isso foi implementado. Este documento é a versão arquivada e
organizada da antiga seção 15 do `README.md`.

- **RNF atendido:** Portabilidade e Manutenibilidade (`docs/especificacao.md`, seção 6).
- **Fonte:** antiga seção 15 do `README.md` e as issues indicadas em cada item.

> Quando uma decisão pendente for tomada, mova-a para "Decisões registradas"
> informando data, issue e o arquivo de código correspondente.

---

## 1. Decisões registradas

### 1.1 Nome, arquitetura e stack

Adotados para simplificar o desenvolvimento do MVP:

| Decisão | Escolha | Onde |
| --- | --- | --- |
| Nome fictício | Nexus Atendimento | `docs/especificacao.md`, seção 1 |
| Arquitetura | Monólito modular (`config/` + `apps/`) | `README.md`, seção 3 |
| Banco | PostgreSQL + pgvector num único serviço (relacional e vetorial) | `docker-compose.yml` |
| Interface | Django Templates + HTMX, mobile-first | `templates/`, `static/` |
| Estilos | Tailwind CSS com o visual do shadcn/ui (item 1.12) | `assets/tailwind.css` → `static/css/tailwind.css` |

### 1.2 Provedor e modelo de LLM — issue #28, PR #33

**Anthropic (família Claude)**, consumido pela API oficial com o cliente
`anthropic`.

| Variável | Padrão | Observação |
| --- | --- | --- |
| `ANTHROPIC_API_KEY` | — | chave em <https://console.anthropic.com/settings/keys> |
| `ANTHROPIC_MODEL` | `claude-haiku-5-5` | trocar para `claude-sonnet-5-5` muda só a `.env` |
| `LLM_TIMEOUT` / `LLM_MAX_RETRIES` / `LLM_MAX_TOKENS` | `30` / `2` / `1024` | retry com backoff e latência registradas em log |
| `LLM_SYSTEM_PROMPT` | embutido no código | papel, escopo, formato com `[Fonte N]` e restrições |
| `LLM_FALLBACK_MESSAGE` | embutido no código | usado quando o provedor falha (seção 13) |

Implementação: `apps/rag/generator.py` (issue #11).

### 1.3 Modelo de embeddings — issues #7, #9 e #28

API de embeddings **compatível com OpenAI** (`EMBEDDING_BASE_URL`), o que
permite trocar de provedor mexendo apenas na `.env` (RNF Portabilidade).

- **Provedor atual:** OpenRouter — `https://openrouter.ai/api/v1`,
  modelo `openai/text-embedding-3-small`, autenticação por `EMBEDDING_API_KEY`.
- **Provedor alternativo já contemplado:** Ollama local
  (`http://127.0.0.1:11434/v1`, `nomic-embed-text`, sem chave e sem custo).
- **Dimensão:** `EMBEDDING_DIMENSIONS=768`. O `text-embedding-3-small` tem
  1536 dimensões por padrão e aceita redução; a migration `knowledge.0005`
  ajustou a coluna `Chunk.embedding` para `vector(768)`. Como a dimensão
  continua 768, trocar de provedor **não exige nova migration**.
- **Padrão do código:** se `EMBEDDING_BASE_URL` e `EMBEDDING_MODEL` forem
  omitidas da `.env`, `config/settings.py` usa o Ollama local.

**Atenção ao trocar de modelo ou de provedor:** vetores já gerados passam a
viver em espaço vetorial diferente e precisam ser **reindexados** antes de a
busca semântica voltar a fazer sentido. Se a dimensão mudar, é preciso
gerar uma migration nova (a dimensão define o tipo da coluna).

Implementação: `apps/rag/embeddings.py`.

### 1.4 Estratégia de chunking e recuperação — issues #6, #9 e #28

**Chunking** (`apps/rag/chunking.py`): blocos de **500 caracteres**
(`CHUNK_SIZE`) com **50 de sobreposição** (`CHUNK_OVERLAP`), preservando
parágrafos e títulos para manter o contexto. Formatos aceitos: `.pdf`,
`.txt` e `.md`.

**Recuperação** (`apps/rag/retriever.py`): similaridade de **cosseno** sobre o
índice HNSW, com `RAG_TOP_K=5` trechos, limiar `RAG_SCORE_THRESHOLD=0` e
timeout `RAG_TIMEOUT_MS=2000`. Participam apenas documentos com status
`indexado` (RN02/RN07).

### 1.5 Segmento comercial da empresa fictícia — issue #28

**E-commerce de eletrônicos e informática** (computadores, celulares e
acessórios). As políticas da base de conhecimento — devolução em 30 dias,
garantia e garantia estendida, frete e prazo de entrega, parcelamento —
alimentam as respostas do RAG e **delimitam o escopo dos guardrails**
(issue #21; RN03, RN08).

### 1.6 Indexação vetorial — issue #8

- A ingestão (`apps/rag/ingestion.py`) roda **de forma síncrona** logo após o
  upload e pela ação "Reindexar" do Django Admin.
- A troca do arquivo no admin remove os chunks antigos e reindexa (RN07).
- Transições de status do documento: `pendente → indexando → indexado | erro`.
  O motivo da falha fica em `error_message` e no log.
- Só chunks de documentos `indexado` participam da busca
  (`searchable_chunks()` em `apps/rag/retriever.py`, RN02/RN07).
- Índice **HNSW** (cosseno, `m=16`, `ef_construction=64`): em 10.000 vetores
  de 1536 dimensões, a busca dos 5 mais próximos caiu de ~66 ms (varredura
  sequencial) para ~3 ms. A medição foi feita antes da redução para 768
  dimensões (item 1.3); com vetores menores o índice tende a ser ainda mais
  rápido, mas o número não foi medido de novo.

Implementação: `apps/knowledge/models.py` (`Chunk.Meta.indexes`).

### 1.7 Construção do contexto — issue #10

`build_context()` (`apps/rag/pipeline.py`) envia ao LLM apenas os trechos que
cabem em `RAG_CONTEXT_MAX_TOKENS` (padrão 1500), do mais para o menos similar.
Trechos entram inteiros; se nem o mais similar couber, ele entra sozinho e
cortado.

- Os tokens são **estimados localmente** (1 token ≈ 3 caracteres, conservador
  para português): sem dependência nova e sem chamada extra à API.
- Somente os trechos enviados viram fontes `[Fonte N]` e registros de
  `Retrieval` (RN09).
- O contexto vai dentro de `<contexto>`/`<documento>` com o texto escapado
  (`guardrails.as_untrusted_data`), impedindo que um documento feche o bloco
  de dados e se passe por instrução (RN10).
- A variável `LLM_CONTEXT_MAX_CHARS` foi substituída por
  `RAG_CONTEXT_MAX_TOKENS`.

### 1.8 Controle de acesso ao admin — issues #4 e #26

O `/admin/` é servido pelo `NexusAdminSite` (`apps/accounts/admin_site.py`),
que aplica a **RN01** em `has_permission`: só superusuário ou usuário com
papel `administrador` entra. O Django Admin padrão liberaria qualquer
`is_staff`, o que não atenderia ao critério de aceitação da issue #4.
`User.save()` mantém `is_staff=True` para administradores porque o
formulário de login do admin exige o campo.

### 1.9 Hospedagem e CI/CD — issue #29

A aplicação é distribuída como **imagem Docker genérica** (`Dockerfile`:
Python 3.11, usuário sem privilégios, gunicorn e estáticos servidos pelo
whitenoise), sem amarrar o projeto a um provedor: a mesma imagem roda em
qualquer VPS ou serviço de containers que ofereça PostgreSQL com pgvector.
Toda a configuração vem de variáveis de ambiente (RNF Portabilidade,
`.env.example`). Com `DJANGO_DEBUG=False` o servidor recusa subir com a
chave secreta padrão e usa cookies seguros atrás de proxy HTTPS.

O `docker-compose.yml` sobe o banco e a aplicação:

- só o banco (desenvolvimento local): `docker compose up -d db`;
- banco + aplicação: `docker compose up -d --build` (aplica as migrations e
  sobe o gunicorn em `http://127.0.0.1:8000`);
- health check: `GET /health/` responde `{"status": "ok"}` ou 503, sem
  detalhes internos.

A CI (`.github/workflows/ci.yml`, GitHub Actions) roda em todo push/PR:
`ruff check .`, `manage.py check`, `makemigrations --check` e
`manage.py test` com um PostgreSQL + pgvector de serviço. Em push na `master`,
o job de deploy publica a imagem no GitHub Container Registry
(`ghcr.io/<dono>/<repositório>:latest` e `:<sha>`). Localmente:
`pip install -r requirements-dev.txt`, `ruff check .` e
`python manage.py test` (com o banco no ar).

Passo a passo de execução na seção 7 do `README.md`.

### 1.10 Métricas e limites de qualidade, custo e latência — issue #29

Cada resposta do pipeline (Web e Telegram, RN06) grava uma `ResponseMetric`
(`apps/monitoring`) com resultado (respondida, conhecimento insuficiente,
falha da LLM, bloqueada, falha na busca), latência da busca vetorial, do LLM
e total, tokens e custo estimado (tokens × `LLM_PRICE_INPUT_PER_MTOK` /
`LLM_PRICE_OUTPUT_PER_MTOK`, padrão US$ 0,10/0,50 por milhão do
`claude-haiku-5-5`). O painel **`/admin/metricas/`** (somente administradores,
RN01) mostra os indicadores das últimas 24 horas, 7 ou 30 dias contra os
limites abaixo, configuráveis por variável de ambiente:

| Indicador                               | Limite aceitável | Variável                           |
| --------------------------------------- | ---------------- | ---------------------------------- |
| Latência total (p95)                    | ≤ 8 s            | `METRIC_LIMIT_TOTAL_P95_MS`        |
| Latência do LLM (p95)                   | ≤ 6 s            | `METRIC_LIMIT_LLM_P95_MS`          |
| Latência da busca vetorial (p95)        | ≤ 500 ms         | `METRIC_LIMIT_RETRIEVAL_P95_MS`    |
| Taxa de erro (falha da LLM ou da busca) | ≤ 5%             | `METRIC_LIMIT_ERROR_RATE`          |
| Custo médio por resposta                | ≤ US$ 0,005      | `METRIC_LIMIT_COST_PER_ANSWER_USD` |
| Avaliações positivas (nota ≥ 4)         | ≥ 70%            | `METRIC_LIMIT_POSITIVE_FEEDBACK`   |

### 1.11 Autenticação e identificação entre canais — issue #27

**Login no site (Django auth) + código de vínculo no Telegram**: o cliente
faz login em `/conta/entrar/`, vê um código aleatório em **Minha conta**
(`/conta/`) e envia `/vincular <código>` no bot. O chat grava o campo
`User.telegram_chat_id` (único) e a partir daí Web e Telegram resolvem
para a mesma conta (RN05), preservando o histórico já existente no
usuário placeholder `telegram_<id>`.

Alternativas descartadas: vínculo por e-mail no chat (expõe dado pessoal
e é adivinhável) e identidade só do Telegram (senha sintética no site,
UX estranha).

| Variável | Padrão | Observação |
| --- | --- | --- |
| `CHAT_RATE_LIMIT_PER_MINUTE` | `10` | mensagens por minuto por usuário no chat Web; `0` desativa (proteção contra abuso) |

Onde foi implementado: `apps/accounts/vinculo.py` (códigos),
`apps/accounts/views.py` + `templates/accounts/conta.html` (área do cliente),
`apps/telegram/sessions.py` (`vincular_por_codigo` e resolução por chat),
`apps/telegram/handlers.py` (`/vincular`), `apps/conversations/ratelimit.py`
(limite por cache).

Consequências operacionais: o código de vínculo é revogável (gerar novo em
Minha conta invalida o anterior) e não é senha — não dá acesso a nada; o
cache do limite é por processo, então em produção multi-processo use um
backend de cache compartilhado (ex.: Redis) sem mudar o código.

### 1.12 Tailwind CSS e layout no visual do shadcn/ui — issues #67 e #70

**CLI standalone do Tailwind v4 (`pytailwindcss`, sem Node/npm) com o CSS
gerado versionado**: `assets/tailwind.css` é a entrada e o build grava
`static/css/tailwind.css`, único CSS carregado no `base.html`.
Como o arquivo gerado é commitado, `runserver`, `collectstatic` e a imagem
Docker funcionam sem passo extra e sem Node em produção.

Alternativas descartadas: build com Node/npm (exigiria Node no ambiente de
dev, no `Dockerfile` e na CI) e Tailwind por CDN (dependência externa e CSS
gerado no navegador, não recomendado em produção).

**Layout no visual do shadcn/ui (issue #70).** O shadcn/ui é uma biblioteca
de componentes React; como a stack é Django Templates + HTMX, o projeto
reproduz o design system dele em CSS: os tokens (`--background`,
`--primary`, `--muted`, `--border`, `--radius`…) e os componentes `btn`
(variantes `btn-secondary`, `btn-outline`, `btn-ghost`, `btn-destructive`,
`btn-sm`), `card`, `badge`, `alert`, `field`, `list` e `empty`, em
`assets/tailwind.css`. A cor de `badge` e `alert` segue o atributo
`data-status` (status do documento, canal, papel ou tipo de aviso). Os
controles de formulário recebem o estilo do `input` do shadcn na camada
base, porque os widgets do Django saem sem classe.

O `base.css` foi removido e o Tailwind passou a usar o import completo
(com o preflight) e sem o prefixo `tw:` adotado na issue #67, que só
existia para não colidir com o CSS antigo. Alternativas descartadas: React
com o shadcn/ui original (muda a stack) e a biblioteca Basecoat UI
(dependência externa a mais para o mesmo resultado). O painel de métricas
(`/admin/metricas/`) estende o Django Admin e mantém o visual dele.

| Variável | Padrão | Observação |
| --- | --- | --- |
| `TAILWINDCSS_VERSION` | `v4.3.5` | lida só pelo CLI no build (não vai para a `.env`); fixada na CI |

Onde foi implementado: `assets/tailwind.css` (entrada), `templates/base.html`,
`requirements-dev.txt` (`pytailwindcss`), `.github/workflows/ci.yml` (passo
que falha se o CSS versionado estiver desatualizado) e
`tests/test_interface.py::TailwindCssTests`.

Consequências operacionais: ao mudar classes em um template,
rode o build (README, seção 6) e commite o `static/css/tailwind.css`; caso
contrário a CI falha. Atualizar o Tailwind = trocar a versão na CI e no
comando de build e regenerar o CSS.

---

## 2. Decisões pendentes

> **Não há decisões pendentes.** A última — autenticação e identificação
> entre canais — foi registrada na issue #27 e saiu desta lista (item 1.11).

> A infraestrutura de hospedagem e as métricas de qualidade, custo e latência
> **foram decididas na issue #29** e saíram desta lista (itens 1.9 e 1.10).

---

## 3. Padrões para registrar uma nova decisão

Ao fechar uma decisão pendente, adicione um item em **1. Decisões registradas**
com:

1. **Título** com a issue correspondente.
2. **O que foi escolhido** e as alternativas descartadas, em uma linha.
3. **Tabela de variáveis de ambiente** afetadas (se houver).
4. **Arquivo de código** onde a decisão foi implementada.
5. **Consequências operacionais** — ex.: reindexação ao trocar de embeddings,
   nova migration ao mudar a dimensão do vetor.

E remova o item de **2. Decisões pendentes**.
