"""Views genéricas de configuração (página inicial e páginas de erro)."""

from django.shortcuts import redirect, render


def home(request):
    """Página inicial: entrada do atendimento (issue #52 — US01, US03).

    Cliente autenticado segue direto para as conversas; o visitante vê
    a apresentação e o CTA que leva ao login.
    """
    if request.user.is_authenticated:
        return redirect("conversations:conversation_list")
    return render(request, "home.html")


def permission_denied(request, exception=None):
    """Página amigável para HTTP 403 (RN01 — acesso restrito)."""
    return render(request, "403.html", status=403)
