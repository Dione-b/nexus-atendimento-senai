# Imagem do Nexus Atendimento (issue #29 — hospedagem por container).
# Toda a configuração vem de variáveis de ambiente (RNF Portabilidade):
# a mesma imagem roda em qualquer VPS ou serviço de containers.

FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app

# Dependências primeiro, para aproveitar o cache de camadas do Docker.
COPY requirements.txt .
RUN pip install -r requirements.txt

COPY . .

# Estáticos coletados no build e servidos pelo whitenoise. A chave abaixo
# existe só para carregar as settings neste passo; nunca é usada em execução.
RUN DJANGO_DEBUG=False DJANGO_SECRET_KEY=build-only-collectstatic \
    python manage.py collectstatic --noinput

# Usuário sem privilégios; `documents/` guarda os arquivos enviados.
RUN useradd --create-home --uid 1000 nexus \
    && mkdir -p /app/documents \
    && chown -R nexus:nexus /app/documents
USER nexus

EXPOSE 8000

# Timeout maior que o do LLM (LLM_TIMEOUT x tentativas) para não cortar respostas.
CMD gunicorn config.wsgi:application \
    --bind 0.0.0.0:${PORT:-8000} \
    --workers ${GUNICORN_WORKERS:-2} \
    --timeout ${GUNICORN_TIMEOUT:-120} \
    --access-logfile -
