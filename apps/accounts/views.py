"""Views do app accounts (gestão de usuários e permissões — US25, RN01).

Todas as views exigem o papel ``administrador`` (RN01).
"""

import logging

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from . import vinculo
from .forms import UserRoleForm
from .models import User
from .permissions import administrador_required

logger = logging.getLogger(__name__)


def _filtrar_usuarios(busca: str, papel: str):
    """Retorna o queryset de usuários filtrado por busca textual e papel."""
    usuarios = User.objects.order_by("name", "username")
    if busca:
        usuarios = usuarios.filter(
            Q(name__icontains=busca)
            | Q(username__icontains=busca)
            | Q(email__icontains=busca)
        )
    if papel in User.Role.values:
        usuarios = usuarios.filter(role=papel)
    return usuarios


@administrador_required
def user_list(request):
    """Lista usuários cadastrados e permite filtrar por busca e papel (US25)."""
    busca = request.GET.get("q", "").strip()
    papel = request.GET.get("papel", "").strip()
    usuarios = _filtrar_usuarios(busca, papel)

    contexto = {
        "usuarios": usuarios,
        "papeis": User.Role.choices,
        "busca": busca,
        "papel_selecionado": papel,
        "total_usuarios": User.objects.count(),
        "total_admins": User.objects.filter(role=User.Role.ADMINISTRADOR).count(),
        "total_clientes": User.objects.filter(role=User.Role.CLIENTE).count(),
    }

    if request.headers.get("HX-Request"):
        return render(request, "dashboard/partials/user_table.html", contexto)

    return render(request, "dashboard/user_list.html", contexto)


@administrador_required
@require_POST
def user_change_role(request, pk):
    """Altera o papel (administrador x cliente) de um usuário (US25, RN01)."""
    alvo = get_object_or_404(User, pk=pk)
    papel_anterior = alvo.role
    form = UserRoleForm(request.POST, instance=alvo)

    erro = None
    if not form.is_valid():
        erro = "Papel inválido. Selecione Administrador ou Cliente."
    else:
        novo_papel = form.cleaned_data["role"]
        # Proteção contra bloqueio acidental: administrador não pode remover
        # o próprio papel de administrador.
        if alvo.pk == request.user.pk and novo_papel != User.Role.ADMINISTRADOR:
            erro = "Você não pode remover o próprio papel de administrador."

    if erro:
        if request.headers.get("HX-Request"):
            return render(
                request,
                "dashboard/partials/user_row.html",
                {
                    "usuario": alvo,
                    "papeis": User.Role.choices,
                    "erro_linha": erro,
                },
                status=400,
            )
        messages.error(request, erro)
        return redirect("accounts:user_list")

    novo_papel = form.cleaned_data["role"]
    if novo_papel != papel_anterior:
        alvo.role = novo_papel
        # Ao rebaixar para cliente (não superusuário), remove acesso staff.
        if novo_papel == User.Role.CLIENTE and not alvo.is_superuser:
            alvo.is_staff = False
        alvo.save()
        logger.info(
            "Papel alterado: admin=%s alvo=%s (%s -> %s)",
            request.user.pk,
            alvo.pk,
            papel_anterior,
            novo_papel,
        )
        aviso = (
            f'Papel de "{alvo}" atualizado para {alvo.get_role_display()}.'
        )
    else:
        aviso = f'"{alvo}" já possui o papel {alvo.get_role_display()}.'

    if request.headers.get("HX-Request"):
        return render(
            request,
            "dashboard/partials/user_row.html",
            {
                "usuario": alvo,
                "papeis": User.Role.choices,
                "sucesso_linha": aviso,
            },
        )

    messages.success(request, aviso)
    return redirect("accounts:user_list")


@login_required
def conta(request):
    """Área mínima do cliente: conta e código de vínculo (issue #27, US01).

    Mostra o código que o cliente envia no Telegram (`/vincular <código>`)
    e se o vínculo já está feito. Não expõe o chat ID (RNF Privacidade).
    """
    contexto = {
        "codigo": vinculo.obter_codigo(request.user),
        "vinculado": request.user.telegram_chat_id is not None,
    }
    return render(request, "accounts/conta.html", contexto)


@login_required
@require_POST
def conta_novo_codigo(request):
    """Gera um novo código de vínculo, invalidando o anterior (issue #27)."""
    vinculo.regenerar_codigo(request.user)
    messages.success(request, "Novo código gerado. O anterior deixou de valer.")
    return redirect("cliente:conta")
