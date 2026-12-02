"""Views do app telegram (canal de atendimento via Telegram).

A issue #53 entrega o endpoint mínimo do webhook: ele valida o segredo
compartilhado com o Telegram (cabeçalho ``X-Telegram-Bot-Api-Secret-Token``)
e confirma o recebimento da atualização. O processamento das mensagens —
mapeamento do ``chat.id`` para o usuário local, pipeline RAG e resposta via
``sendMessage`` — é escopo da issue #18, que estenderá esta view.
"""

import hmac
import json
import logging

from django.conf import settings
from django.http import JsonResponse
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_http_methods

logger = logging.getLogger(__name__)

# Cabeçalho enviado pelo Telegram quando o webhook é registrado com secret_token.
SECRET_HEADER = "HTTP_X_TELEGRAM_BOT_API_SECRET_TOKEN"


@csrf_exempt
@require_http_methods(["POST"])
def webhook(request):
    """Recebe atualizações do Telegram e confirma o recebimento com 200."""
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
    logger.info(
        "Atualização recebida do Telegram (update_id=%s, tipo=%s).",
        update.get("update_id") if isinstance(update, dict) else None,
        tipo,
    )
    return JsonResponse({"ok": True})
