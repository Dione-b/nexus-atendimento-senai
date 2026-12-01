# Decisões arquiteturais — Nexus Atendimento

Registro das decisões de arquitetura do projeto, com o contexto, o que foi
escolhido e onde isso foi implementado. Este documento é a versão arquivada e
organizada da seção 15 do `README.md`, que agora aponta para cá.

- **RNF atendido:** Portabilidade e Manutenibilidade (README, seção 11).
- **Fonte:** seção 15 do `README.md` e as issues indicadas em cada item.

> Quando uma decisão pendente for tomada, mova-a para "Decisões registradas"
> informando data, issue e o arquivo de código correspondente.

---

## 1. Decisões registradas

### 1.1 Nome, arquitetura e stack

Adotados para simplificar o desenvolvimento do MVP:

| Decisão | Escolha | Onde |
| --- | --- | --- |
| Nome fictício | Nexus Atendimento | `README.md`, seção 1 |
| Arquitetura | Monólito modular (`config/` + `apps/`) | `README.md`, seção 9 |
| Banco | PostgreSQL + pgvector num único serviço (relacional e vetorial) | `docker-compose.yml` |
| Interface | Django Templates + HTMX, mobile-first | `templates/`, `static/` |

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

### 1.3 Modelo de embeddings — issues #7 e #9

API de embeddings **compatível com OpenAI** (`EMBEDDING_BASE_URL`), o que
permite trocar de provedor mexendo apenas na `.env` (RNF Portabilidade).

- **Provedor atual:** OpenRouter — `https://openrouter.ai/api/v1`,
  modelo `openai/text-embedding-3-small`, autenticação por `EMBEDDING_API_KEY`.
- **Provedor alternativo já contemplado:** Ollama local
  (`http://127.0.0.1:11434/v1`, `nomic-embed-text`, sem chave e sem custo).
- **Dimensão:** `EMBEDDING_DIMENSIONS=768`. A migration `knowledge.0005`
  ajustou a coluna `Chunk.embedding` para `vector(768)`.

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
- Índice **HNSW** (cosseno, `m=16`, `ef_construction=64`): em 10.000 vetores
  de 1536 dimensões, a busca dos 5 mais próximos caiu de ~66 ms (varredura
  sequencial) para ~3 ms.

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

### 1.8 Painel administrativo e controle de acesso — issues #4 e #26

O `/admin/` é servido pelo `NexusAdminSite` (`apps/accounts/admin_site.py`),
que aplica a **RN01** em `has_permission`: só superusuário ou usuário com
papel `administrador` entra. O Django Admin padrão liberaria qualquer
`is_staff`, o que não atenderia ao critério de aceitação da issue #4.
`User.save()` mantém `is_staff=True` para administradores porque o
formulário de login do admin exige o campo.

---

## 2. Decisões pendentes

| # | Decisão | O que falta definir | Issue |
| --- | --- | --- | --- |
| 1 | Autenticação dos clientes e identificação entre canais | como o mesmo cliente é reconhecido entre Web e Telegram (RN05) | #27 |
| 2 | Infraestrutura de hospedagem | ambiente de produção, CI/CD e variáveis de produção | #29 |
| 3 | Métricas e limites de qualidade, custo e latência | metas de SLA, custo por atendimento e critérios de aceitação do RAG | #29 |

Enquanto não forem decididas, o projeto roda em desenvolvimento local com os
padrões do `.env.example`.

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
