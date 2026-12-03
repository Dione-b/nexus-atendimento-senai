# Especificação do produto — Nexus Atendimento

Storybook do projeto **Atendimento Inteligente com RAG**: visão, personas,
jornada, user stories, regras de negócio, requisitos não funcionais, escopo,
critérios de aceitação e roadmap do MVP. Antes estava no `README.md`, que agora
descreve só a codebase e como rodar o projeto.

As decisões arquiteturais estão em [`decisoes.md`](decisoes.md).

## 1. Visão do produto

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

## 2. Personas

**Cliente**

Deseja esclarecer dúvidas sobre produtos, serviços e políticas da empresa sem depender inicialmente de um atendente humano.

**Administrador**

Responsável por cadastrar documentos, atualizar a base de conhecimento, acompanhar atendimentos e avaliar a qualidade das respostas.

## 3. Storyboard — Jornada do usuário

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

## 4. Épicos e User Stories

### Épico 01 — Atendimento Web

| ID   | História de usuário                                       | Prioridade |
| ---- | --------------------------------------------------------- | ---------- |
| US01 | Como cliente, quero acessar o atendimento pelo navegador. | Alta       |
| US02 | Como cliente, quero enviar perguntas e receber respostas. | Alta       |
| US03 | Como cliente, quero utilizar o chat pelo celular.         | Alta       |
| US04 | Como cliente, quero consultar meu histórico de conversas. | Média      |
| US05 | Como cliente, quero avaliar as respostas recebidas.       | Média      |

### Épico 02 — Atendimento via Telegram

| ID   | História de usuário                                              | Prioridade |
| ---- | ---------------------------------------------------------------- | ---------- |
| US06 | Como cliente, quero iniciar um atendimento pelo Telegram.        | Alta       |
| US07 | Como cliente, quero receber respostas contextualizadas pelo bot. | Alta       |
| US08 | Como cliente, quero manter o contexto durante uma conversa.      | Alta       |
| US09 | Como cliente, quero iniciar uma nova conversa.                   | Média      |

### Épico 03 — Base de conhecimento

| ID   | História de usuário                                              | Prioridade |
| ---- | ---------------------------------------------------------------- | ---------- |
| US10 | Como administrador, quero cadastrar documentos.                  | Alta       |
| US11 | Como administrador, quero indexar os documentos automaticamente. | Alta       |
| US12 | Como administrador, quero atualizar documentos existentes.       | Alta       |
| US13 | Como administrador, quero excluir documentos obsoletos.          | Alta       |
| US14 | Como administrador, quero visualizar o estado da indexação.      | Média      |

### Épico 04 — Inteligência Artificial e RAG

| ID   | História de usuário                                                        | Prioridade |
| ---- | -------------------------------------------------------------------------- | ---------- |
| US15 | Como cliente, quero respostas fundamentadas nos documentos da empresa.     | Alta       |
| US16 | Como cliente, quero identificar as fontes das respostas.                   | Alta       |
| US17 | Como cliente, quero ser informado quando não houver informação suficiente. | Alta       |
| US18 | Como administrador, quero impedir respostas fora do escopo da empresa.     | Alta       |
| US19 | Como administrador, quero configurar parâmetros de recuperação.            | Média      |

### Épico 05 — Administração e governança

| ID   | História de usuário                                                   | Prioridade |
| ---- | --------------------------------------------------------------------- | ---------- |
| US20 | Como administrador, quero acessar um painel administrativo.           | Alta       |
| US21 | Como administrador, quero consultar os atendimentos realizados.       | Alta       |
| US22 | Como administrador, quero monitorar falhas de processamento.          | Média      |
| US23 | Como administrador, quero acompanhar avaliações das respostas.        | Média      |
| US24 | Como administrador, quero identificar tentativas de Prompt Injection. | Alta       |
| US25 | Como administrador, quero gerenciar permissões de acesso.             | Alta       |

## 5. Regras de negócio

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

## 6. Requisitos não funcionais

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

## 7. Escopo do MVP

**Dentro do escopo**

- Atendimento Web
- Atendimento Telegram
- Base de conhecimento
- Busca semântica
- Pipeline RAG
- Painel administrativo
- Guardrails básicos
- Histórico de conversas

**Fora do escopo**

- Atendimento por voz
- Fine-tuning de modelos
- Sistemas multiagentes
- Integração com CRM
- Aplicativos mobile nativos
- Arquitetura de microsserviços
- Atendimento humano integrado
- Arquitetura multi-tenant

## 8. Critérios de aceitação do MVP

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

### 8.1 Cobertura dos cenários (issue #24)

| Cenário | Testes |
| --- | --- |
| Cadastro de documento | `tests/test_mvp.py::FluxoCompletoTests`, `tests/test_ingestion.py`, `tests/test_knowledge_upload.py` |
| Pergunta com informação disponível | `tests/test_mvp.py::FluxoCompletoTests`, `tests/test_pipeline.py::RespostaComInformacaoTests` |
| Pergunta sem informação disponível | `tests/test_mvp.py::FluxoCompletoTests`, `tests/test_pipeline.py::SemInformacaoTests` |
| Atendimento Web | `tests/test_mvp.py::EquivalenciaCanaisTests`, `apps/conversations/tests/test_conversations.py` |
| Atendimento Telegram | `tests/test_mvp.py::EquivalenciaCanaisTests`, `tests/test_telegram_bot.py`, `tests/test_telegram_sessions.py` |
| Exclusão de documento | `tests/test_ingestion.py::SearchableChunksTests::test_documento_excluido_sai_da_busca` |
| Prompt Injection | `tests/test_guardrails.py` |
| Falha da LLM | `tests/test_mvp.py::FalhaLLMTests`, `apps/rag/tests/test_generator.py` |
| Histórico | `apps/conversations/tests/test_conversations.py` (isolamento por usuário, RN05) |

## 9. Roadmap de desenvolvimento

**Progresso do projeto: 100% — 25 de 25 tarefas**

**Sprint 01 — Fundação (4/4)**

- [x] Configurar Django
- [x] Configurar PostgreSQL e pgvector
- [x] Criar modelos relacionais
- [x] Configurar Django Admin

**Sprint 02 — Base de conhecimento (4/4)**

- [x] Implementar upload de documentos
- [x] Implementar extração e chunking
- [x] Gerar embeddings
- [x] Implementar indexação vetorial

**Sprint 03 — RAG (4/4)**

- [x] Implementar busca semântica
- [x] Construir contexto
- [x] Integrar LLM
- [x] Implementar pipeline de respostas

**Sprint 04 — Atendimento Web (4/4)**

- [x] Construir interface mobile-first (issue #13)
- [x] Integrar HTMX (issue #14)
- [x] Implementar conversas (issue #15)
- [x] Exibir respostas e fontes (issue #16)

**Sprint 05 — Telegram (4/4)**

- [x] Configurar bot (issue #17)
- [x] Implementar integração (issue #18)
- [x] Gerenciar sessões (issue #19)
- [x] Reutilizar pipeline RAG (issue #20)

**Sprint 06 — Segurança e qualidade (5/5)**

- [x] Implementar guardrails (issue #21)
- [x] Testar Prompt Injection (issue #22)
- [x] Implementar feedback e monitoramento (issue #23)
- [x] Executar testes de integração (issue #24)
- [x] Documentar a aplicação (issue #25)
