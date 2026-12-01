"""Formulários do app feedback (avaliações das respostas — US05/US23)."""

from django import forms

from .models import Feedback

# Notas aceitas pelo modelo (validadores 1..5 do campo Feedback.rating).
NOTAS = [(nota, str(nota)) for nota in range(1, 6)]


class FeedbackForm(forms.ModelForm):
    """Avaliação de uma resposta: nota de 1 a 5 e comentário opcional.

    O campo ``message`` não entra no formulário: a view define a mensagem
    avaliada (RN05 — cada cliente só avalia as mensagens das próprias
    conversas).
    """

    rating = forms.TypedChoiceField(
        label="Nota",
        choices=NOTAS,
        coerce=int,
        widget=forms.RadioSelect,
        error_messages={"invalid_choice": "Escolha uma nota de 1 a 5."},
        help_text="1 = resposta não útil, 5 = resposta muito útil.",
    )

    class Meta:
        model = Feedback
        fields = ["rating", "comment"]
        widgets = {
            "comment": forms.Textarea(
                attrs={
                    "rows": 2,
                    "placeholder": "Comentário opcional sobre a resposta",
                }
            ),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # Comentário é opcional no modelo (blank=True).
        self.fields["comment"].required = False
