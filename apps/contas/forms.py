from django import forms
from django.contrib.auth.forms import AuthenticationForm, SetPasswordForm
from django.db.models import Q

from apps.cadastros.models import Empresa
from apps.contas.models import Usuario
from apps.contas.services import normalizar_email
from apps.core.formularios import CampoVersao


class EntrarForm(AuthenticationForm):
    """Login pelo e-mail (guardado em `username`, em minúsculas)."""

    error_messages = {
        "invalid_login": "E-mail ou senha incorretos.",
        "inactive": "Esta conta está desativada. Fale com o administrador.",
    }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["username"].label = "E-mail"
        self.fields["username"].widget.attrs.update({"autocomplete": "email", "inputmode": "email"})

    def clean_username(self):
        return normalizar_email(self.cleaned_data.get("username"))


class TrocarSenhaForm(SetPasswordForm):
    """Nova senha (duas vezes); a senha atual não é pedida porque a sessão já é do usuário."""


class CampoEmpresas(forms.ModelMultipleChoiceField):
    def label_from_instance(self, empresa):
        rotulo = f"{empresa.sigla} — {empresa.nome}"
        return f"{rotulo} (arquivada)" if empresa.arquivado else rotulo


class UsuarioForm(forms.Form):
    nome = forms.CharField(label="Nome", max_length=150)
    email = forms.EmailField(label="E-mail", max_length=254, help_text="Usado para entrar.")
    empresas = CampoEmpresas(
        label="Empresas",
        queryset=Empresa.objects.none(),
        required=False,  # obrigatória só para quem não é administrador (ver services)
        widget=forms.CheckboxSelectMultiple,
        help_text="O usuário só vê os ciclos e OKRs das empresas marcadas, "
        "e só nelas pode ser Owner, Sponsor ou responsável.",
    )
    administrador = forms.BooleanField(
        label="Administrador",
        required=False,
        help_text="Vê todas as empresas e cadastra empresas e usuários.",
    )
    versao = CampoVersao(required=False)

    def __init__(self, *args, usuario: Usuario | None = None, **kwargs):
        super().__init__(*args, **kwargs)
        opcoes = Q(arquivado_em__isnull=True)
        if usuario is not None:
            # Mantém visíveis (e marcadas) empresas já vinculadas, mesmo que arquivadas.
            opcoes |= Q(pk__in=usuario.vinculos.values("empresa_id"))
        self.fields["empresas"].queryset = Empresa.objects.filter(opcoes).order_by("sigla")

    def dados(self) -> dict:
        dados = {campo: self.cleaned_data[campo] for campo in ("nome", "email", "administrador")}
        return {**dados, "empresas_ids": [e.pk for e in self.cleaned_data["empresas"]]}
