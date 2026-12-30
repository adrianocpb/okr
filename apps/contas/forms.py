from django import forms
from django.contrib.auth.forms import AuthenticationForm, SetPasswordForm
from django.db.models import Q

from apps.cadastros.models import Area, Empresa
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
    )
    # Dentro de cada empresa: todas as áreas (valor = empresa) ou as áreas escolhidas.
    todas_areas = forms.ModelMultipleChoiceField(queryset=Empresa.objects.none(), required=False)
    areas = forms.ModelMultipleChoiceField(queryset=Area.objects.none(), required=False)
    administrador = forms.BooleanField(
        label="Administrador",
        required=False,
        help_text="Vê todas as empresas e cadastra empresas, áreas, dimensões e usuários.",
    )
    ve_todas_empresas = forms.BooleanField(
        label="Ver todas as empresas",
        required=False,
        help_text="Vê e atualiza os OKRs de todas as áreas de todas as empresas, inclusive "
        "as que forem criadas depois, sem mexer nos cadastros.",
    )
    versao = CampoVersao(required=False)

    def __init__(self, *args, usuario: Usuario | None = None, **kwargs):
        super().__init__(*args, **kwargs)
        self.usuario = usuario
        ativas = ativos = Q(arquivado_em__isnull=True)
        if usuario is not None:
            # Mantém visíveis (e marcadas) as já vinculadas, mesmo que arquivadas.
            ativas |= Q(pk__in=usuario.vinculos.values("empresa_id"))
            ativos |= Q(pk__in=usuario.vinculos.values("areas"))
        empresas = Empresa.objects.filter(ativas).order_by("sigla")
        self.fields["empresas"].queryset = self.fields["todas_areas"].queryset = empresas
        self.fields["areas"].queryset = Area.objects.filter(ativos, empresa__in=empresas)

    def _marcados(self, campo: str) -> set[int]:
        return {int(pk) for pk in self[campo].value() or () if str(pk).isdigit()}

    def acesso_por_empresa(self) -> list[dict]:
        """Uma empresa por bloco, com as áreas dela, para o template."""
        empresas, todas = self._marcados("empresas"), self._marcados("todas_areas")
        areas = self._marcados("areas")
        por_empresa: dict[int, list] = {}
        for area in self.fields["areas"].queryset.order_by("chave_nome"):
            por_empresa.setdefault(area.empresa_id, []).append((area, area.pk in areas))
        blocos = []
        for empresa in self.fields["empresas"].queryset:
            opcoes = por_empresa.get(empresa.pk, [])
            tem_area = empresa.pk in todas or any(marcada for _, marcada in opcoes)
            blocos.append(
                {
                    "empresa": empresa,
                    "marcada": tem_area or empresa.pk in empresas,
                    "todas": empresa.pk in todas,
                    "areas": opcoes,
                }
            )
        return blocos

    def clean(self):
        """Marcar uma área (ou todas) já inclui a empresa dela."""
        dados = super().clean()
        areas = list(dados.get("areas") or ())
        todas = {empresa.pk for empresa in dados.get("todas_areas") or ()}
        empresas = {empresa.pk for empresa in dados.get("empresas") or ()}
        empresas |= todas | {area.empresa_id for area in areas}
        self.areas_por_empresa = {
            pk: None if pk in todas else {area.pk for area in areas if area.empresa_id == pk}
            for pk in empresas
        }
        return dados

    def so_empresa_a_confirmar(self, confirmadas: str = "") -> list[Empresa]:
        """Empresas que ficarão sem nenhuma área e ainda não foram confirmadas.

        Quem vê tudo não perde nada com isso, e o que já estava assim não volta a ser
        perguntado a cada edição.
        """
        if self.cleaned_data["administrador"] or self.cleaned_data["ve_todas_empresas"]:
            return []
        ja_sabidas = {int(pk) for pk in confirmadas.split(",") if pk.isdigit()}
        if self.usuario is not None and not self.usuario.ve_tudo:
            ja_sabidas |= set(
                self.usuario.vinculos.filter(todas_areas=False, areas=None).values_list(
                    "empresa_id", flat=True
                )
            )
        ids = {pk for pk, areas in self.areas_por_empresa.items() if areas == set()} - ja_sabidas
        return list(Empresa.objects.filter(pk__in=ids).order_by("sigla"))

    def dados(self) -> dict:
        campos = ("nome", "email", "administrador", "ve_todas_empresas")
        return {
            **{campo: self.cleaned_data[campo] for campo in campos},
            "empresas_ids": list(self.areas_por_empresa),
            "areas_por_empresa": self.areas_por_empresa,
        }
