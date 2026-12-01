"""Decoradores de permissão do app accounts."""

from functools import wraps

from django.core.exceptions import PermissionDenied


def administrador_required(view_func):
    """Restringe a view a administradores ativos autenticados (RN01).

    Quem não está autenticado, está inativo ou não possui o papel
    ``administrador`` (nem é superusuário) recebe HTTP 403. O login não é
    redirecionado para evitar revelar que a área existe.
    """

    @wraps(view_func)
    def _wrapped(request, *args, **kwargs):
        usuario = request.user
        autorizado = (
            usuario.is_authenticated
            and usuario.is_active
            and (usuario.is_administrator or usuario.is_superuser)
        )
        if not autorizado:
            raise PermissionDenied("Acesso restrito a administradores.")
        return view_func(request, *args, **kwargs)

    return _wrapped
