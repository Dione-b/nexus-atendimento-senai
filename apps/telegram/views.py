"""Views do app telegram (canal de atendimento via Telegram).

A issue #53 entrega o endpoint do webhook: ele valida o segredo
compartilhado com o Telegram (cabeçalho ``X-Telegram-Bot-Api-Secret-Token``).
A issue #18 completa o fluxo: cada atualização aceita é encaminhada para
``handlers.handle_update``, que mapeia o ``chat.id`` para o usuário local
(RN05), processa a pergunta pelo pipeline RAG compartilhado com a Web
(RN06) e responde via ``sendMessage``.
"""

import hmac
import json
import logging

from django.conf import settings
from django.http import JsonResponse
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_http_methods

from apps.telegram import handlers

logger = logging.getLogger(__name__)

# Cabeçalho enviado pelo Telegram quando o webhook é registrado com secret_token.
SECRET_HEADER = "HTTP_X_TELEGRAM_BOT_API_SECRET_TOKEN"


@csrf_exempt
@require_http_methods(["POST"])
def webhook(request):
    """Recebe atualizações do Telegram, processa e confirma com 200.

    - Sem segredo configurado → 500 (falha fechada, RN08).
    - Segredo ausente/incorreto → 403 (anti-spoofing).
    - Corpo inválido → 200 sem processar, para o Telegram não reenviar em
      loop.
    - Falha no processamento → logada e respondida com 200: reprocessar o
      mesmo update duplicaria mensagens e auditoria (RN09), e o erro fica
      registrado para o RNF de Confiabilidade.
    """
    esperado = settings.TELEGRAM_WEBHOOK_SECRET
    if not esperado:
        # Falha fechada: sem segredo configurado, ninguém passa (RN08).
        logger.error("TELEGRAM_WEBHOOK_SECRET ausente; webhook do Telegram recusado.")
        return JsonResponse({"ok": False}, status=500)

    recebido = request.META.get(SECRET_HEADER, "")
    if not recebido or not hmac.compare_digest(recebido, esperado):
        logger.warning("Webhook do Telegram recusado: secret_token inválido.")
        return JsonResponse({"ok": False}, status=403)

    try:
        update = json.loads(request.body.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        # Responde 200 mesmo assim para o Telegram não reenviar em loop.
        logger.warning("Webhook do Telegram recebeu corpo inválido.")
        return JsonResponse({"ok": True})

    # Log mínimo: tipo da atualização, sem conteúdo da mensagem (Privacidade).
    tipo = next(iter(update), "?") if isinstance(update, dict) else "?"
    update_id = update.get("update_id") if isinstance(update, dict) else None
    logger.info(
        "Atualização recebida do Telegram (update_id=%s, tipo=%s).",
        update_id,
        tipo,
    )

    try:
        handlers.handle_update(update)
    except Exception:
        # Falha na API do Telegram, no banco ou no pipeline: detalhe no log
        # do servidor, 200 para o Telegram não entrar em loop de reenvio.
        logger.exception(
            "Falha ao processar atualização do Telegram (update_id=%s).", update_id
        )

    return JsonResponse({"ok": True})
