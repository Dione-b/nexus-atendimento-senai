from django.contrib.auth.models import AbstractUser
from django.db import models


class User(AbstractUser):
    """Usuário da plataforma (cliente ou administrador)."""

    class Role(models.TextChoices):
        CLIENTE = "cliente", "Cliente"
        ADMINISTRADOR = "administrador", "Administrador"

    name = models.CharField("nome", max_length=150)
    email = models.EmailField("e-mail", unique=True)
    role = models.CharField(
        max_length=20,
        choices=Role.choices,
        default=Role.CLIENTE,
    )

    # Identificação entre canais (issue #27): o chat privado do Telegram
    # vinculado a esta conta. Único — um chat pertence a um só cliente (RN05).
    telegram_chat_id = models.BigIntegerField(
        "chat do Telegram",
        unique=True,
        null=True,
        blank=True,
    )
    # Código aleatório mostrado na área do cliente e usado no /vincular.
    # Não é senha: só vincula, não dá acesso a nada (RNF Privacidade).
    telegram_link_code = models.CharField(
        "código de vínculo",
        max_length=12,
        unique=True,
        null=True,
        blank=True,
    )

    class Meta:
        verbose_name = "usuário"
        verbose_name_plural = "usuários"

    def __str__(self):
        return self.name or self.email

    @property
    def is_administrator(self):
        return self.role == self.Role.ADMINISTRADOR

    def save(self, *args, **kwargs):
        # Administradores sempre têm acesso ao painel (RN01).
        if self.is_administrator:
            self.is_staff = True
        super().save(*args, **kwargs)
