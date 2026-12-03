# Configuração do Bot do Telegram — Nexus Atendimento

Guia passo a passo para criar, configurar e validar o bot do Telegram (Sprint 05 — issue #17, US06).

## 1. Criar o bot com o BotFather

1. Abra o Telegram e procure por **@BotFather** (conta oficial verificada).
2. Envie o comando `/newbot`.
3. Informe o **nome de exibição** do bot (ex.: `Nexus Atendimento`).
4. Informe um **username** único terminado em `bot` (ex.: `nexus_atendimento_bot`).
5. O `@BotFather` retornará uma mensagem contendo o **token de acesso HTTP API** no formato `123456789:ABCdef...`.

> **Segurança (RNF Privacidade / RN08):** o token funciona como a senha do bot. Nunca versione o token no Git, não o cole em issues ou PRs públicos e, caso seja exposto acidentalmente, gere um novo imediatamente enviando `/revoke` ao `@BotFather`.

## 2. Configurar a variável de ambiente

1. Se ainda não existir, copie o arquivo de exemplo na raiz do projeto:
   ```bash
   cp .env.example .env
   ```
2. Edite o arquivo `.env` (que está listado no `.gitignore` e nunca é versionado) e preencha o token obtido no BotFather:
   ```env
   TELEGRAM_BOT_TOKEN=seu_token_aqui
   ```
3. Variáveis opcionais disponíveis em `.env.example`:
   - `TELEGRAM_API_BASE_URL` — URL base da Telegram Bot API (padrão: `https://api.telegram.org`).
   - `TELEGRAM_TIMEOUT` — tempo limite das requisições HTTP em segundos (padrão: `10`).
   - `TELEGRAM_POLLING_TIMEOUT` — tempo limite do long polling em segundos (padrão: `30`).
   - `TELEGRAM_WELCOME_MESSAGE` — mensagem personalizada para `/start` (deixe vazio para usar o padrão embutido em `apps/telegram/handlers.py`).
   - `TELEGRAM_SESSION_TIMEOUT_MINUTES` — tempo limite de inatividade em minutos para encerrar automaticamente a sessão do chat (padrão: `30`).
   - `TELEGRAM_HISTORY_MAX_MESSAGES` — quantidade máxima de mensagens recentes exibidas no comando `/historico` (padrão: `10`).

## 3. Validar a conexão do bot

Com o ambiente virtual ativo, execute:

```bash
python manage.py run_telegram_bot --check
```

Se o token estiver válido, o comando exibirá o nome e o `@username` do bot conectado.

## 4. Testar o comando `/start`

1. Inicie o bot em modo long polling:
   ```bash
   python manage.py run_telegram_bot
   ```
2. Abra o bot no Telegram (buscando pelo `@username` criado) e clique em **Iniciar** ou envie `/start`.
3. O bot deve responder imediatamente com a mensagem de boas-vindas da Nexus Atendimento.
4. Para encerrar o processo local, pressione `Ctrl+C`.

## 5. Estrutura do módulo `apps/telegram`

- `client.py` — cliente HTTP enxuto para a Telegram Bot API (`getMe`, `getUpdates`, `sendMessage`), sanitizando o token de logs e erros.
- `models.py` — modelo `TelegramSession`, que vincula cada `chat_id` à `Conversation` ativa, controla inatividade e garante isolamento por usuário (RN05).
- `sessions.py` — gerenciamento de sessões ativas, criação de usuário local do Telegram, encerramento por inatividade e recuperação do histórico recente.
- `handlers.py` — tratamento de comandos (`/start`, `/novo`, `/historico`) e encaminhamento das perguntas ao pipeline RAG compartilhado (RN06).
- `views.py` — endpoint `POST /telegram/webhook/`, que valida o cabeçalho `X-Telegram-Bot-Api-Secret-Token` (issue #53) e encaminha a atualização aceita para `handlers.handle_update` (issue #18).
- `management/commands/run_telegram_bot.py` — comando Django para validar (`--check`), executar um lote (`--once`) ou rodar o polling contínuo.
- `management/commands/telegram_webhook.py` — comando Django para registrar (`set`), consultar (`info`) e remover (`delete`) o webhook na API do Telegram (issue #53).

## 6. Webhook em desenvolvimento (issue #53)

Além do polling (`run_telegram_bot`), o bot pode receber mensagens por webhook: o túnel ngrok do `docker-compose.yml` (perfil `tooling`) expõe a porta 8000 local para o `api.telegram.org`. O fluxo completo — variáveis no `.env`, subida do túnel, registro com `python manage.py telegram_webhook set` e validação do secret no endpoint — está documentado na seção **7.5 Bot do Telegram** do README raiz.
