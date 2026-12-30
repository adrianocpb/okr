from django import forms

from apps.cadastros import selectors
from apps.cadastros.models import Ciclo, Empresa
from apps.core.acesso import EscopoAcesso
from apps.core.formularios import CampoVersao


class EmpresaForm(forms.Form):
    nome = forms.CharField(label="Nome", max_length=150)
    sigla = forms.CharField(
        label="Sigla",
        max_length=20,
        help_text="Identificação curta, por exemplo ABC. É gravada em maiúsculas.",
    )
    versao = CampoVersao(required=False)


class AreaForm(forms.Form):
    nome = forms.CharField(label="Nome da área", max_length=60)
    versao = CampoVersao(required=False)


class DimensaoForm(forms.Form):
    nome = forms.CharField(label="Nome da dimensão", max_length=40)
    versao = CampoVersao(required=False)


class CampoData(forms.DateField):
    """Data com seletor nativo do navegador (envia AAAA-MM-DD, aceito pelo Django)."""

    def __init__(self, **kwargs):
        kwargs.setdefault("widget", forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"))
        super().__init__(**kwargs)


class CicloAnualForm(forms.Form):
    empresa = forms.ModelChoiceField(
        label="Empresa", queryset=Empresa.objects.none(), empty_label="Selecione…"
    )
    ano = forms.IntegerField(label="Ano", min_value=2000, max_value=2100)
    data_inicio = CampoData(
        label="Data de início",
        required=False,
        help_text="Deixe as datas em branco para usar o ano civil (01/01 a 31/12).",
    )
    data_fim = CampoData(label="Data de término", required=False)
    dividir_trimestres = forms.BooleanField(
        label="Dividir em ciclos trimestrais",
        required=False,
        help_text="Cria T1, T2, T3 e T4, de 3 meses cada.",
    )
    dividir_bimestres = forms.BooleanField(
        label="Dividir em ciclos bimestrais",
        required=False,
        help_text="Cria B1 a B6, de 2 meses cada.",
    )

    def __init__(self, *args, escopo: EscopoAcesso, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["empresa"].queryset = selectors.empresas_para_ciclo(escopo).order_by("sigla")


class TrimestreForm(forms.Form):
    trimestre = forms.TypedChoiceField(label="Trimestre", choices=Ciclo.TRIMESTRES, coerce=int)
    data_inicio = CampoData(
        label="Data de início",
        required=False,
        help_text="Deixe as datas em branco para usar o período padrão do trimestre.",
    )
    data_fim = CampoData(label="Data de término", required=False)


class CicloEdicaoForm(forms.Form):
    ano = forms.IntegerField(label="Ano", min_value=2000, max_value=2100)
    trimestre = forms.TypedChoiceField(label="Trimestre", choices=Ciclo.TRIMESTRES, coerce=int)
    bimestre = forms.TypedChoiceField(label="Bimestre", choices=Ciclo.BIMESTRES, coerce=int)
    data_inicio = CampoData(label="Data de início")
    data_fim = CampoData(label="Data de término")
    versao = CampoVersao(required=False)

    def __init__(self, *args, ciclo: Ciclo, **kwargs):
        super().__init__(*args, **kwargs)
        # Empresa, tipo e ciclo anual não mudam; trimestre e bimestre herdam o ano do
        # ciclo anual. Fica só o campo de número do próprio tipo.
        manter = "ano" if ciclo.tipo == Ciclo.Tipo.ANUAL else Ciclo.SUBCICLOS[ciclo.tipo][0]
        for campo in ("ano", "trimestre", "bimestre"):
            if campo != manter:
                del self.fields[campo]
