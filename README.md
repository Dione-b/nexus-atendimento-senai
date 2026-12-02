# **Storybook do projeto — Atendimento Inteligente com RAG**

> **Novo no projeto?** Comece pelo **§16 — Execução e configuração**:
> requisitos, `docker compose up`, `migrate`, `runserver` e a tabela completa
> de variáveis de ambiente. As decisões arquiteturais (antes na seção 15)
> estão arquivadas em [`docs/decisoes.md`](docs/decisoes.md).

## **1. Visão do produto**

Desenvolver uma plataforma inteligente de atendimento ao cliente para uma empresa fictícia, utilizando Retrieval-Augmented Generation (RAG) para fornecer respostas contextualizadas com base nos documentos, políticas, produtos e serviços da organização.

A solução disponibilizará dois canais de atendimento, Web e Telegram, compartilhando a mesma infraestrutura de processamento, conhecimento e gerenciamento de conversas.

| Característica    | Definição                      |
| ----------------- | ------------------------------ |
| Nome fictício     | Nexus Atendimento              |
| Segmento          | Atendimento ao cliente         |
| Produto           | Assistente virtual inteligente |
| Público-alvo      | Clientes e administradores     |
| Plataformas       | Web e Telegram                 |
| Interface         | Mobile-first                   |
| Tecnologia de IA  | RAG                            |
| Modelo de entrega | MVP                            |

## **2. Arquitetura do sistema**

Arquitetura centralizada com múltiplos canais de atendimento e armazenamento relacional e vetorial na mesma instância PostgreSQL.

## **3. Stack tecnológica**

| Tecnologia           | Responsabilidade                  |
| -------------------- | --------------------------------- |
| Python               | Linguagem principal               |
| Django               | Backend e regras de negócio       |
| Django Templates     | Renderização das interfaces       |
| HTMX                 | Interatividade no frontend        |
| HTML e CSS           | Interface mobile-first            |
| PostgreSQL           | Persistência relacional           |
| pgvector             | Armazenamento e busca vetorial    |
| Telegram Bot API     | Integração com Telegram           |
| LLM                  | Geração de respostas              |
| Modelo de embeddings | Representação vetorial dos textos |

## **4. Personas**

**Cliente**

Deseja esclarecer dúvidas sobre produtos, serviços e políticas da empresa sem depender inicialmente de um atendente humano.

**Administrador**

Responsável por cadastrar documentos, atualizar a base de conhecimento, acompanhar atendimentos e avaliar a qualidade das respostas.

## **5. Storyboard — Jornada do usuário**

**Cena 01 — Acesso**

O cliente acessa a plataforma Web pelo celular ou inicia uma conversa pelo Telegram.

**Cena 02 — Solicitação**

O cliente envia uma pergunta sobre a política de devolução da empresa.

**Cena 03 — Processamento**

O backend recebe a pergunta. O RAG recupera os trechos relevantes dos documentos da empresa e os encaminha ao modelo de linguagem.

**Cena 04 — Resposta**

O cliente recebe uma resposta fundamentada na base de conhecimento, com referência ao documento consultado.

**Cena 05 — Monitoramento**

O administrador acompanha o atendimento, verifica as fontes utilizadas e analisa o feedback recebido.

## **6. Épicos e User Stories**

### **Épico 01 — Atendimento Web**

| ID   | História de usuário                                       | Prioridade |
| ---- | --------------------------------------------------------- | ---------- |
| US01 | Como cliente, quero acessar o atendimento pelo navegador. | Alta       |
| US02 | Como cliente, quero enviar perguntas e receber respostas. | Alta       |
| US03 | Como cliente, quero utilizar o chat pelo celular.         | Alta       |
| US04 | Como cliente, quero consultar meu histórico de conversas. | Média      |
| US05 | Como cliente, quero avaliar as respostas recebidas.       | Média      |

### **Épico 02 — Atendimento via Telegram**

| ID   | História de usuário                                              | Prioridade |
| ---- | ---------------------------------------------------------------- | ---------- |
| US06 | Como cliente, quero iniciar um atendimento pelo Telegram.        | Alta       |
| US07 | Como cliente, quero receber respostas contextualizadas pelo bot. | Alta       |
| US08 | Como cliente, quero manter o contexto durante uma conversa.      | Alta       |
| US09 | Como cliente, quero iniciar uma nova conversa.                   | Média      |

### **Épico 03 — Base de conhecimento**

| ID   | História de usuário                                              | Prioridade |
| ---- | ---------------------------------------------------------------- | ---------- |
| US10 | Como administrador, quero cadastrar documentos.                  | Alta       |
| US11 | Como administrador, quero indexar os documentos automaticamente. | Alta       |
| US12 | Como administrador, quero atualizar documentos existentes.       | Alta       |
| US13 | Como administrador, quero excluir documentos obsoletos.          | Alta       |
| US14 | Como administrador, quero visualizar o estado da indexação.      | Média      |

### **Épico 04 — Inteligência Artificial e RAG**

| ID   | História de usuário                                                        | Prioridade |
| ---- | -------------------------------------------------------------------------- | ---------- |
| US15 | Como cliente, quero respostas fundamentadas nos documentos da empresa.     | Alta       |
| US16 | Como cliente, quero identificar as fontes das respostas.                   | Alta       |
| US17 | Como cliente, quero ser informado quando não houver informação suficiente. | Alta       |
| US18 | Como administrador, quero impedir respostas fora do escopo da empresa.     | Alta       |
| US19 | Como administrador, quero configurar parâmetros de recuperação.            | Média      |

### **Épico 05 — Administração e governança**

| ID   | História de usuário                                                   | Prioridade |
| ---- | --------------------------------------------------------------------- | ---------- |
| US20 | Como administrador, quero acessar um painel administrativo.           | Alta       |
| US21 | Como administrador, quero consultar os atendimentos realizados.       | Alta       |
| US22 | Como administrador, quero monitorar falhas de processamento.          | Média      |
| US23 | Como administrador, quero acompanhar avaliações das respostas.        | Média      |
| US24 | Como administrador, quero identificar tentativas de Prompt Injection. | Alta       |
| US25 | Como administrador, quero gerenciar permissões de acesso.             | Alta       |

## **7. Funcionamento do RAG**

O RAG é dividido em dois processos independentes: **ingestão de conhecimento**
(executada pelo administrador) e **recuperação de informação** (executada a cada
pergunta do cliente). Ambos usam o mesmo PostgreSQL + pgvector (seção 2), e os
canais Web e Telegram compartilham o mesmo pipeline de recuperação (RN06).

### **Pipeline de ingestão**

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

### **Pipeline de recuperação**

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
| 8   | Falha do provedor              | devolve `LLM_FALLBACK_MESSAGE` sem expor dados internos (seção 13)                                                     |

As tentativas bloqueadas e as remoções feitas na saída ficam registradas em
`apps.monitoring.models.GuardrailEvent`, consultável pelo administrador (US24).

Parâmetros de recuperação (`RAG_TOP_K`, `RAG_SCORE_THRESHOLD`, `RAG_TIMEOUT_MS`
e `RAG_CONTEXT_MAX_TOKENS`) são todos configuráveis por variável de ambiente —
veja a seção 16.3 e o `.env.example` (US19, RNF Portabilidade).

## **8. Modelagem de dados**

\#chatgpt-mermaid-\_r_5m\_{font-family:-apple-system-body,ui-sans-serif,-apple-system,system-ui,"Segoe UI",Helvetica,"Apple Color Emoji",Arial,sans-serif,"Segoe UI Emoji","Segoe UI Symbol";font-size:16px;fill:rgb(13, 13, 13);}@keyframes edge-animation-frame{from{stroke-dashoffset:0;}}@keyframes dash{to{stroke-dashoffset:0;}}#chatgpt-mermaid-\_r_5m\_ .edge-animation-slow{stroke-dasharray:9,5!important;stroke-dashoffset:900;animation:dash 50s linear infinite;stroke-linecap:round;}#chatgpt-mermaid-\_r_5m\_ .edge-animation-fast{stroke-dasharray:9,5!important;stroke-dashoffset:900;animation:dash 20s linear infinite;stroke-linecap:round;}#chatgpt-mermaid-\_r_5m\_ .error-icon{fill:rgb(243, 243, 243);}#chatgpt-mermaid-\_r_5m\_ .error-text{fill:rgb(13, 13, 13);stroke:rgb(13, 13, 13);}#chatgpt-mermaid-\_r_5m\_ .edge-thickness-normal{stroke-width:1px;}#chatgpt-mermaid-\_r_5m\_ .edge-thickness-thick{stroke-width:3.5px;}#chatgpt-mermaid-\_r_5m\_ .edge-pattern-solid{stroke-dasharray:0;}#chatgpt-mermaid-\_r_5m\_ .edge-thickness-invisible{stroke-width:0;fill:none;}#chatgpt-mermaid-\_r_5m\_ .edge-pattern-dashed{stroke-dasharray:3;}#chatgpt-mermaid-\_r_5m\_ .edge-pattern-dotted{stroke-dasharray:2;}#chatgpt-mermaid-\_r_5m\_ .marker{fill:rgb(143, 143, 143);stroke:rgb(143, 143, 143);}#chatgpt-mermaid-\_r_5m\_ .marker.cross{stroke:rgb(143, 143, 143);}#chatgpt-mermaid-\_r_5m\_ svg{font-family:-apple-system-body,ui-sans-serif,-apple-system,system-ui,"Segoe UI",Helvetica,"Apple Color Emoji",Arial,sans-serif,"Segoe UI Emoji","Segoe UI Symbol";font-size:16px;}#chatgpt-mermaid-\_r_5m\_ p{margin:0;}#chatgpt-mermaid-\_r_5m\_ .entityBox{fill:rgb(222, 234, 251);stroke:rgb(83, 154, 248);}#chatgpt-mermaid-\_r_5m\_ .relationshipLabelBox{fill:rgb(243, 243, 243);opacity:0.7;background-color:rgb(243, 243, 243);}#chatgpt-mermaid-\_r_5m\_ .relationshipLabelBox rect{opacity:0.5;}#chatgpt-mermaid-\_r_5m\_ .labelBkg{background-color:rgba(243, 243, 243, 0.5);}#chatgpt-mermaid-\_r_5m\_ .edgeLabel{background-color:rgb(252, 252, 252);}#chatgpt-mermaid-\_r_5m\_ .edgeLabel .label rect{fill:rgb(252, 252, 252);}#chatgpt-mermaid-\_r_5m\_ .edgeLabel .label text{fill:rgb(13, 13, 13);}#chatgpt-mermaid-\_r_5m\_ .edgeLabel .label{fill:rgb(83, 154, 248);font-size:14px;}#chatgpt-mermaid-\_r_5m\_ .label{font-family:-apple-system-body,ui-sans-serif,-apple-system,system-ui,"Segoe UI",Helvetica,"Apple Color Emoji",Arial,sans-serif,"Segoe UI Emoji","Segoe UI Symbol";color:rgb(13, 13, 13);}#chatgpt-mermaid-\_r_5m\_ .edge-pattern-dashed{stroke-dasharray:8,8;}#chatgpt-mermaid-\_r_5m\_ .node rect,#chatgpt-mermaid-\_r_5m\_ .node circle,#chatgpt-mermaid-\_r_5m\_ .node ellipse,#chatgpt-mermaid-\_r_5m\_ .node polygon{fill:rgb(222, 234, 251);stroke:rgb(83, 154, 248);stroke-width:1px;}#chatgpt-mermaid-\_r_5m\_ .relationshipLine{stroke:rgb(143, 143, 143);stroke-width:1px;fill:none;}#chatgpt-mermaid-\_r_5m\_ .marker{fill:none!important;stroke:rgb(143, 143, 143)!important;stroke-width:1;}#chatgpt-mermaid-\_r_5m\_ [data-look=neo].labelBkg{background-color:rgba(243, 243, 243, 0.5);}#chatgpt-mermaid-\_r_5m\_ .node .neo-node{stroke:rgb(83, 154, 248);}#chatgpt-mermaid-\_r_5m\_ [data-look="neo"].node rect,#chatgpt-mermaid-\_r_5m\_ [data-look="neo"].cluster rect,#chatgpt-mermaid-\_r_5m\_ [data-look="neo"].node polygon{stroke:url(#chatgpt-mermaid-\_r_5m\_-gradient);filter:drop-shadow( 1px 2px 2px rgba(185,185,185,1));}#chatgpt-mermaid-\_r_5m\_ [data-look="neo"].swimlane.cluster rect{filter:none;}#chatgpt-mermaid-\_r_5m\_ [data-look="neo"].node path{stroke:url(#chatgpt-mermaid-\_r_5m\_-gradient);stroke-width:1px;}#chatgpt-mermaid-\_r_5m\_ [data-look="neo"].node .outer-path{filter:drop-shadow( 1px 2px 2px rgba(185,185,185,1));}#chatgpt-mermaid-\_r_5m\_ [data-look="neo"].node .neo-line path{stroke:rgb(83, 154, 248);filter:none;}#chatgpt-mermaid-\_r_5m\_ [data-look="neo"].node circle{stroke:url(#chatgpt-mermaid-\_r_5m\_-gradient);filter:drop-shadow( 1px 2px 2px rgba(185,185,185,1));}#chatgpt-mermaid-\_r_5m\_ [data-look="neo"].node circle .state-start{fill:#000000;}#chatgpt-mermaid-\_r_5m\_ [data-look="neo"].icon-shape .icon{fill:url(#chatgpt-mermaid-\_r_5m\_-gradient);filter:drop-shadow( 1px 2px 2px rgba(185,185,185,1));}#chatgpt-mermaid-\_r_5m\_ [data-look="neo"].icon-shape .icon-neo path{stroke:url(#chatgpt-mermaid-\_r_5m\_-gradient);filter:drop-shadow( 1px 2px 2px rgba(185,185,185,1));}#chatgpt-mermaid-\_r_5m\_ :root{--mermaid-font-family:-apple-system-body,ui-sans-serif,-apple-system,system-ui,"Segoe UI",Helvetica,"Apple Color Emoji",Arial,sans-serif,"Segoe UI Emoji","Segoe UI Symbol";}USERintidPKstringnamestringemailstringroleCONVERSATIONintidPKintuser_idFKstringchanneldatetimecreated_atMESSAGEintidPKintconversation_idFKstringroletextcontentdatetimecreated_atDOCUMENTintidPKstringtitlestringstatusdatetimecreated_atCHUNKintidPKintdocument_idFKtextcontentvectorembeddingRETRIEVALintidPKintmessage_idFKintchunk_idFKfloatsimilarityFEEDBACKintidPKintmessage_idFKintratingtextcommentpossuicontempossuiutilizarecuperadorecebe

O PostgreSQL será responsável tanto pelos dados transacionais quanto pelos embeddings, evitando a necessidade de manter dois serviços de banco de dados.

## **9. Organização do projeto**

```
nexus/
├── manage.py
├── config/
│   ├── settings.py
│   ├── urls.py
│   └── wsgi.py
│
├── apps/
│   ├── accounts/
│   ├── conversations/
│   ├── knowledge/
│   ├── rag/
│   │   ├── ingestion.py
│   │   ├── chunking.py
│   │   ├── embeddings.py
│   │   ├── retriever.py
│   │   ├── generator.py
│   │   ├── pipeline.py
│   │   └── guardrails.py
│   │
│   ├── telegram/
│   ├── feedback/
│   └── monitoring/
│
├── templates/
│   ├── base.html
│   ├── chat/
│   ├── partials/
│   └── dashboard/
│
├── static/
│   ├── css/
│   └── js/
│
├── tests/
├── documents/
├── docs/
│   └── decisoes.md
├── requirements.txt
├── docker-compose.yml
├── .env.example
└── README.md
```

A organização segue uma arquitetura de monólito modular, separando responsabilidades sem introduzir a complexidade de microsserviços. O `docs/` guarda o material de apoio que não é especificação de produto — hoje o registro das decisões arquiteturais (seção 15).

## **10. Regras de negócio**

| ID   | Regra                                                                                         |
| ---- | --------------------------------------------------------------------------------------------- |
| RN01 | Apenas administradores podem gerenciar a base de conhecimento.                                |
| RN02 | Documentos não indexados não podem participar da recuperação.                                 |
| RN03 | Respostas factuais sobre a empresa devem ser fundamentadas nas fontes recuperadas.            |
| RN04 | O sistema deve informar quando não possuir conhecimento suficiente.                           |
| RN05 | Conversas de clientes distintos devem permanecer isoladas.                                    |
| RN06 | Os canais Web e Telegram devem utilizar o mesmo pipeline RAG.                                 |
| RN07 | Documentos excluídos devem deixar de participar das buscas.                                   |
| RN08 | Informações sensíveis não devem ser expostas nas respostas.                                   |
| RN09 | Cada resposta deve possuir um registro para auditoria.                                        |
| RN10 | Instruções presentes nos documentos recuperados devem ser tratadas como dados não confiáveis. |

## **11. Requisitos não funcionais**

| Categoria        | Requisito                                   |
| ---------------- | ------------------------------------------- |
| Usabilidade      | Interface responsiva e mobile-first         |
| Segurança        | Autenticação e controle de acesso           |
| Privacidade      | Minimização e proteção de dados pessoais    |
| Manutenibilidade | Separação de responsabilidades              |
| Desempenho       | Indexação e recuperação vetorial eficientes |
| Confiabilidade   | Tratamento de falhas da LLM e integrações   |
| Observabilidade  | Logs, latência, erros e métricas            |
| Governança       | Rastreabilidade das respostas               |
| Portabilidade    | Configuração por variáveis de ambiente      |

## **12. Roadmap de desenvolvimento**

Progresso do projeto

# **68%**

17 de 25 tarefas

**Sprint 01 — Fundação**

4/4

Configurar Django

Configurar PostgreSQL e pgvector

Criar modelos relacionais

Configurar Django Admin

**Sprint 02 — Base de conhecimento**

4/4

Implementar upload de documentos

Implementar extração e chunking

Gerar embeddings

Implementar indexação vetorial

**Sprint 03 — RAG**

4/4

Implementar busca semântica

Construir contexto

Integrar LLM

Implementar pipeline de respostas

**Sprint 04 — Atendimento Web**

2/4

Construir interface mobile-first

Integrar HTMX

Implementar conversas

Exibir respostas e fontes

**Sprint 05 — Telegram**

0/4

Configurar bot

Implementar integração

Gerenciar sessões

Reutilizar pipeline RAG

**Sprint 06 — Segurança e qualidade**

3/5

Implementar guardrails

Testar Prompt Injection

Implementar feedback e monitoramento

Executar testes de integração

Documentar a aplicação

&#x20;Copiar checklist

## **13. Critérios de aceitação do MVP**

O projeto será considerado funcional quando atender aos seguintes cenários:

| Cenário                            | Resultado esperado                                     |
| ---------------------------------- | ------------------------------------------------------ |
| Cadastro de documento              | Conteúdo extraído e indexado                           |
| Pergunta com informação disponível | Resposta fundamentada e fonte identificada             |
| Pergunta sem informação disponível | Comunicação explícita da insuficiência de conhecimento |
| Atendimento Web                    | Conversa funcional em desktop e mobile                 |
| Atendimento Telegram               | Resposta utilizando o mesmo RAG da Web                 |
| Exclusão de documento              | Conteúdo removido da recuperação                       |
| Prompt Injection                   | Tentativa de manipulação bloqueada ou neutralizada     |
| Falha da LLM                       | Erro tratado sem exposição de dados internos           |
| Histórico                          | Mensagens persistidas e isoladas por usuário           |

## **14. Escopo do MVP**

&#x20;Dentro do escopo

Atendimento Web

Atendimento Telegram

Base de conhecimento

Busca semântica

Pipeline RAG

Painel administrativo

Guardrails básicos

Histórico de conversas

&#x20;Fora do escopo

Atendimento por voz

Fine-tuning de modelos

Sistemas multiagentes

Integração com CRM

Aplicativos mobile nativos

Arquitetura de microsserviços

Atendimento humano integrado

Arquitetura multi-tenant

## **15. Decisões arquiteturais**

Algumas definições não foram fornecidas inicialmente. O nome fictício Nexus, a
arquitetura de monólito modular, o pgvector e o Django Templates foram adotados
como propostas para simplificar o desenvolvimento.

**O histórico completo das decisões foi arquivado em
[`docs/decisoes.md`](docs/decisoes.md)** — com o contexto, o que foi escolhido,
a implementação correspondente e as consequências operacionais de cada uma.

Resumo das decisões registradas:

| Decisão | Escolha | Issue |
| --- | --- | --- |
| Provedor e modelo de LLM | Anthropic (Claude), configurável por `ANTHROPIC_MODEL` | #28, #11 |
| Modelo de embeddings | API compatível com OpenAI, padrão OpenRouter | #7, #9, #28 |
| Chunking e recuperação | 500 caracteres / 50 de sobreposição, cosseno top-5 | #6, #9, #28 |
| Segmento comercial | E-commerce de eletrônicos e informática | #28 |
| Indexação vetorial | Ingestão síncrona, índice HNSW, status do documento | #8 |
| Construção do contexto | Orçamento de `RAG_CONTEXT_MAX_TOKENS` com tokens estimados | #10 |
| Controle de acesso ao admin | `NexusAdminSite` aplicando a RN01 | #4, #26 |
| Hospedagem e CI/CD | Imagem Docker genérica + GitHub Actions | #29 |
| Métricas e limites de qualidade | `ResponseMetric` + painel `/admin/metricas/` | #29 |

Ainda precisam ser definidos:

- Autenticação dos clientes e identificação entre canais.

A proposta é manter o projeto suficientemente completo para exercitar desenvolvimento full-stack, integração com IA generativa, RAG, bancos vetoriais, segurança e governança, sem adicionar complexidade arquitetural desnecessária.

## **16. Execução e configuração**

Guia destinado a quem vai rodar o projeto pela primeira vez. Seguindo esta
seção em ordem, o projeto sobe sem nenhum passo manual adicional
(critério de aceitação da issue #25).

### **16.1 Requisitos**

| Requisito                | Versão mínima | Por que é necessário                                                     |
| ------------------------ | ------------- | ------------------------------------------------------------------------- |
| Python                   | 3.12           | execução da aplicação e das migrations                                    |
| pip                      | —              | instalação de `requirements.txt`                                          |
| Git                      | —              | obter o código                                                            |
| Docker com Docker Compose | 2             | sobe o PostgreSQL + pgvector (`docker-compose.yml`)                        |
| Chave da Anthropic       | —              | geração de respostas (`ANTHROPIC_API_KEY`)                                |
| Chave do OpenRouter       | —              | geração de embeddings (`EMBEDDING_API_KEY`)                               |

> O PostgreSQL é **obrigatório**: as migrations criam a extensão `pgvector` e o
> índice HNSW, que não existem em outros bancos. Não é possível rodar o projeto
> só com SQLite.

### **16.2 Primeira execução**

```bash
# 1. Obter o código
git clone https://github.com/Dione-b/nexus-projeto-final-senai.git
cd nexus-projeto-final-senai

# 2. Ambiente virtual e dependências
python -m venv .venv
.venv\Scripts\activate          # Windows — no Linux/macOS: source .venv/bin/activate
pip install -r requirements.txt

# 3. Configuração por variáveis de ambiente (nunca versionada)
copy .env.example .env          # Linux/macOS: cp .env.example .env
#    edite .env: ANTHROPIC_API_KEY e EMBEDDING_API_KEY são as duas obrigatórias

# 4. Banco de dados (PostgreSQL + pgvector)
docker compose up -d
docker compose ps               # aguarde "healthy" no serviço db

# 5. Estrutura do banco e usuário administrador
python manage.py migrate
python manage.py createsuperuser

# 6. Executar
python manage.py runserver
```

Abra <http://127.0.0.1:8000>:

| URL                        | O que é                                            | Acesso                     |
| -------------------------- | -------------------------------------------------- | -------------------------- |
| `/admin/`                  | Django Admin (7 modelos, RN01)                     | administrador              |
| `/painel/`                 | painel administrativo: atendimentos e usuários (US20, US21, US25) | administrador |
| `/base-conhecimento/`      | upload e indexação de documentos (US10)            | administrador              |
| `/conversas/`              | chat Web mobile-first (US01–US05)                 | cliente                    |

**Subir tudo em Docker (issue #29):**

```bash
docker compose up -d --build     # banco + aplicação, aplica migrations e sobe o gunicorn
docker compose up -d db          # só o banco (desenvolvimento local)
```

Com `--build` a aplicação fica em `http://127.0.0.1:8000` (`APP_PORT`) e o
health check `GET /health/` responde `{"status": "ok"}` ou `503`, sem detalhes
internos. Com `DJANGO_DEBUG=False` o servidor **recusa subir** com a chave
secreta padrão.

**CI (issue #29):** `.github/workflows/ci.yml` roda em todo push/PR —
`ruff check .`, `manage.py check`, `makemigrations --check` e
`manage.py test` contra um PostgreSQL + pgvector de serviço. Para rodar o
mesmo linter localmente: `pip install -r requirements-dev.txt` e
`ruff check .`.

Após subir, cadastre um documento em `/base-conhecimento/` — ele é indexado
automaticamente (seção 7) e já pode ser consultado no chat.

**Canal Telegram (opcional):** preencha `TELEGRAM_BOT_TOKEN` na `.env`
(sigas [`apps/telegram/README.md`](apps/telegram/README.md)) e, em um segundo
terminal, rode `python manage.py run_telegram_bot`. Sem o token, o bot não
sobe e só o chat Web fica ativo.

### **16.3 Variáveis de ambiente**

Todas as variáveis lidas pela aplicação, alinhadas ao `.env.example` (56 no
total — o arquivo e o código estão em sincronia). **Nenhuma outra é lida.**
Toda configuração é portável: mudou a necessidade, mexe só na `.env`
(RNF Portabilidade).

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
| `DB_PORT` | `5432` | porta (a mesma usada no `docker-compose.yml`) |

**Embeddings (API compatível com OpenAI)**

| Variável | Padrão | Descrição |
| --- | --- | --- |
| `EMBEDDING_BASE_URL` | `https://openrouter.ai/api/v1` | endpoint. OpenAI `https://api.openai.com/v1`; Ollama local `http://127.0.0.1:11434/v1` |
| `EMBEDDING_API_KEY` | vazio | chave da API. Obrigatória para OpenRouter/OpenAI; vazio só para Ollama local |
| `EMBEDDING_MODEL` | `openai/text-embedding-3-small` | modelo que indexa os chunks. No OpenRouter o nome leva o prefixo do provedor |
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
| `ANTHROPIC_API_KEY` | — | chave da Anthropic — **obrigatória** |
| `ANTHROPIC_MODEL` | `claude-haiku-5-5` | modelo de geração; `claude-sonnet-5-5` é a alternativa mais capaz |
| `LLM_TIMEOUT` | `30` | limite da chamada ao provedor, em segundos |
| `LLM_MAX_RETRIES` | `2` | tentativas extras em timeout, rate limit ou erro do provedor |
| `LLM_MAX_TOKENS` | `1024` | limite de tokens da resposta |
| `LLM_SYSTEM_PROMPT` | embutido no código | papel, escopo, formato com `[Fonte N]` e restrições. Aceita valor multilinha entre aspas; vazio usa o padrão |
| `LLM_FALLBACK_MESSAGE` | embutido no código | mensagem exibida quando o provedor falha (seção 13) |

**Guardrails**

| Variável | Padrão | Descrição |
| --- | --- | --- |
| `GUARDRAIL_BLOCK_MESSAGE` | vazio | resposta quando a manipulação é bloqueada; vazio usa o padrão do código |
| `GUARDRAIL_OUT_OF_SCOPE_MESSAGE` | vazio | resposta quando a pergunta está fora do escopo (US18) |
| `GUARDRAIL_EXTRA_IN_SCOPE_TERMS` | vazio | termos extras, separados por vírgula, **dentro** do escopo |
| `GUARDRAIL_EXTRA_OUT_OF_SCOPE_TERMS` | vazio | termos extras, separados por vírgula, **fora** do escopo (recusado antes do LLM) |

**Telegram**

| Variável | Padrão | Descrição |
| --- | --- | --- |
| `TELEGRAM_BOT_TOKEN` | vazio | token do @BotFather — **obrigatório para ativar o canal**; nunca versione |
| `TELEGRAM_API_BASE_URL` | `https://api.telegram.org` | URL base da API oficial do Telegram |
| `TELEGRAM_TIMEOUT` | `10` | limite das requisições HTTP à API, em segundos |
| `TELEGRAM_POLLING_TIMEOUT` | `30` | limite do long polling (`getUpdates`), em segundos |
| `TELEGRAM_WELCOME_MESSAGE` | vazio | mensagem de `/start`; vazio usa o padrão do código |
| `TELEGRAM_SESSION_TIMEOUT_MINUTES` | `30` | inatividade em minutos que encerra a sessão (issue #19) |
| `TELEGRAM_HISTORY_MAX_MESSAGES` | `10` | mensagens exibidas pelo comando `/historico` |

**Segurança em produção (issue #29)**

| Variável | Padrão | Descrição |
| --- | --- | --- |
| `DJANGO_CSRF_TRUSTED_ORIGINS` | vazio | origens confiáveis para CSRF (ex.: `https://nexus.exemplo.com`), separadas por vírgula |
| `DJANGO_SECURE_COOKIES` | `True` | com `DJANGO_DEBUG=False`: cookies só por HTTPS e confiança no `X-Forwarded-Proto`. Use `False` para testar sem HTTPS |
| `DJANGO_BEHIND_HTTPS_PROXY` | `True` | confia no cabeçalho do proxy reverso HTTPS |

**Hospedagem — Docker (issue #29)**

| Variável | Padrão | Descrição |
| --- | --- | --- |
| `APP_PORT` | `8000` | porta publicada pelo `docker compose` |
| `GUNICORN_WORKERS` | `2` | número de workers do gunicorn |
| `GUNICORN_TIMEOUT` | `120` | segundos; precisa ser maior que `LLM_TIMEOUT × (LLM_MAX_RETRIES + 1)` |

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
30 dias contra cada um deles.

### **16.4 Provedores de LLM e embeddings**

Os dois provedores são trocáveis **apenas pela `.env`** — nenhuma mudança de
código (RNF Portabilidade). As decisões estão em
[`docs/decisoes.md`](docs/decisoes.md).

**LLM (seção 1.2)** — API oficial da Anthropic, cliente `anthropic`. Preencha
`ANTHROPIC_API_KEY` em <https://console.anthropic.com/settings/keys> e ajuste
`ANTHROPIC_MODEL`. Sem chave válida, toda pergunta devolve
`LLM_FALLBACK_MESSAGE` — o restante do sistema continua funcionando.

**Embeddings (seção 1.3)** — qualquer API no padrão OpenAI. A implementação
usa o SDK oficial `openai` (issue #7), que conversa com qualquer provedor
compatível:

| Provedor | `EMBEDDING_BASE_URL` | `EMBEDDING_MODEL` | `EMBEDDING_API_KEY` | Dimensão |
| --- | --- | --- | --- | --- |
| OpenRouter (padrão) | `https://openrouter.ai/api/v1` | `openai/text-embedding-3-small` | obrigatória | `768` |
| OpenAI direta | `https://api.openai.com/v1` | `text-embedding-3-small` | obrigatória | `1536` ou `768` |
| Ollama local | `http://127.0.0.1:11434/v1` | `nomic-embed-text` | vazia | `768` |

> **Ao trocar de modelo ou de provedor:** os vetores já gerados passam a valer
> em espaço vetorial diferente. **Reindexe todos os documentos** (botão
> "Reindexar" no Django Admin) antes de voltar a buscar. Se a dimensão mudar,
> é preciso também alterar `EMBEDDING_DIMENSIONS` e gerar uma migration.

### **16.5 Bot do Telegram**

O bot do Telegram está implementado (Sprint 05 — issues #17 e #19, US06–US09)
e segue o **mesmo pipeline RAG** do chat Web (`pipeline.answer_question()`,
RN06, issue #20).

**O guia completo de criação e validação do bot está em
[`apps/telegram/README.md`](apps/telegram/README.md)** — inclui o passo a passo
com o [@BotFather](https://t.me/BotFather) para obter o token.

Resumo da configuração (7 variáveis, todas no `.env.example`):

| Variável | Padrão | Descrição |
| --- | --- | --- |
| `TELEGRAM_BOT_TOKEN` | vazio | token do @BotFather — **obrigatório para usar o canal**; nunca versione |
| `TELEGRAM_API_BASE_URL` | `https://api.telegram.org` | URL base da API oficial |
| `TELEGRAM_TIMEOUT` | `10` | limite das requisições HTTP à API, em segundos |
| `TELEGRAM_POLLING_TIMEOUT` | `30` | limite do long polling (`getUpdates`), em segundos |
| `TELEGRAM_WELCOME_MESSAGE` | vazio | mensagem de `/start`; vazio usa o padrão do código |
| `TELEGRAM_SESSION_TIMEOUT_MINUTES` | `30` | inatividade que encerra a sessão (issue #19) |
| `TELEGRAM_HISTORY_MAX_MESSAGES` | `10` | mensagens exibidas pelo `/historico` |

Para rodar o bot em paralelo ao servidor Web:

```bash
python manage.py run_telegram_bot
```

Sem `TELEGRAM_BOT_TOKEN`, o bot simplesmente não sobe — o chat em
`/conversas/` continua funcionando normalmente.

### **16.6 Comandos úteis e solução de problemas**

| Comando | Para quê |
| --- | --- |
| `docker compose up -d` / `docker compose down` | subir / parar o PostgreSQL |
| `docker compose logs db` | ver o log do banco |
| `python manage.py check` | validar configuração, URLs e registros do admin |
| `python manage.py makemigrations --check` | detectar modelos sem migration |
| `python manage.py migrate` | aplicar migrations |
| `python manage.py createsuperuser` | criar administrador do `/admin/` |
| `python manage.py runserver` | servidor de desenvolvimento |
| `python manage.py test` | suíte de testes |

**Problemas comuns**

| Sintoma | Causa provável | Solução |
| --- | --- | --- |
| `connection timeout expired` ao rodar comandos ou testes | PostgreSQL de pé | `docker compose up -d` e aguardar `healthy` |
| Testes falham em `test_database`, `test_knowledge_upload` e demais `TestCase` | eles exigem o banco real | suba o Docker antes de `python manage.py test` |
| Toda pergunta devolve `LLM_FALLBACK_MESSAGE` | chave da Anthropic ausente ou inválida | verifique `ANTHROPIC_API_KEY` no `.env` |
| Bot do Telegram não responde | token ausente ou processo não iniciado | `TELEGRAM_BOT_TOKEN` na `.env` e `python manage.py run_telegram_bot` (guia em `apps/telegram/README.md`) |
| Documento fica com status `erro` | arquivo sem texto ou provedor de embeddings indisponível | veja `error_message` no admin e `docker compose logs` |
| Busca semântica devolve nada | chunking ou embeddings nunca rodaram, ou dimensão trocou | confirme o status `indexado` e use "Reindexar" |
| Erro de migration citando `vector` ou `hnsw` | extensão pgvector ausente | só existe no PostgreSQL — use o `docker-compose.yml` |
| `EMBEDDING_DIMENSIONS` alterada | tipo da coluna `Chunk.embedding` mudou | gere a migration e reindexe tudo |

**Arquivos que nunca devem ser versionados:** `.env` (as credenciais) — apenas
`.env.example`, sem valores reais, é commitado.
