"""Formulários do app accounts (gestão de usuários e papéis — US25)."""

from django import forms

from .models import User


class UserRoleForm(forms.ModelForm):
    """Valida a alteração de papel (administrador x cliente) de um usuário."""

    class Meta:
        model = User
        fields = ["role"]
        labels = {"role": "Papel"}
