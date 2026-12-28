from datetime import date

from django import forms

from apps.acompanhamento.models import CheckIn
from apps.cadastros.models import Ciclo
from apps.core.formularios import CampoVersao
from apps.okrs import selectors as okrs
from apps.okrs.forms import CampoUsuario, CampoValor, _decimal_para_formulario
from apps.okrs.models import Iniciativa, Marco, ResultadoChave

Tipo = ResultadoChave.TipoMedicao


def _autor_inicial(registro: ResultadoChave | Iniciativa, usuario) -> int:
    """Quem está logado, se for da empresa; senão, o responsável pelo KR ou iniciativa."""
    empresa_id = registro.objetivo.empresa_id
    if usuario is not None and usuario.vinculos.filter(empresa_id=empresa_id).exists():
        return usuario.pk
    return registro.responsavel_id


class CheckInForm(forms.Form):
    data_referencia = forms.DateField(
        label="Data de referência",
        widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
        help_text="Data à qual o acompanhamento se refere (não pode ser futura).",
    )
    valor = CampoValor(label="Valor medido")
    concluido = forms.TypedChoiceField(
        label="Foi concluído?",
        choices=[("sim", "Sim"), ("nao", "Não")],
        coerce=lambda valor: valor == "sim",
        widget=forms.RadioSelect,
    )
    marcos = forms.ModelMultipleChoiceField(
        label="Marcos concluídos",
        queryset=Marco.objects.none(),
        required=False,
        widget=forms.CheckboxSelectMultiple,
        help_text="Marque todos os marcos concluídos até a data de referência.",
    )
    status_informado = forms.ChoiceField(
        label="Status", choices=CheckIn.Status.choices, widget=forms.RadioSelect
    )
    comentario = forms.CharField(
        label="Comentário de acompanhamento",
        required=False,
        widget=forms.Textarea(attrs={"rows": 3}),
    )
    dificuldades = forms.CharField(
        label="Dificuldades, riscos ou impedimentos",
        required=False,
        widget=forms.Textarea(attrs={"rows": 2}),
    )
    proximos_passos = forms.CharField(
        label="Próximos passos", required=False, widget=forms.Textarea(attrs={"rows": 2})
    )
    autor_informado = CampoUsuario(
        label="Quem está registrando",
        queryset=None,
        empty_label="Selecione…",
    )
    confirmar_ciclo_encerrado = forms.BooleanField(
        label="Confirmo o registro de um check-in após o fim do ciclo",
        required=False,
    )
    justificativa_retificacao = forms.CharField(
        label="Motivo da retificação",
        widget=forms.Textarea(attrs={"rows": 2}),
        help_text="O check-in original continua no histórico, marcado como retificado.",
    )

    def __init__(
        self,
        *args,
        kr: ResultadoChave,
        hoje: date,
        original: CheckIn | None = None,
        usuario=None,
        **kwargs,
    ):
        ciclo = kr.objetivo.ciclo
        inicial = kwargs.setdefault("initial", {})
        inicial.setdefault("data_referencia", min(hoje, ciclo.data_fim))
        inicial.setdefault("autor_informado", _autor_inicial(kr, usuario))
        if original is not None:
            inicial.update(self._inicial_da_retificacao(original))
        super().__init__(*args, **kwargs)

        self.fields["autor_informado"].queryset = okrs.usuarios_para_responsabilidade(
            kr.objetivo.empresa
        )
        if kr.unidade:
            self.fields["valor"].label = f"Valor medido ({kr.unidade})"
        self.fields["marcos"].queryset = kr.marcos.all()

        remover = {
            Tipo.NUMERICO: {"concluido", "marcos"},
            Tipo.MANUTENCAO: {"concluido", "marcos"},
            Tipo.BINARIO: {"valor", "marcos"},
            Tipo.MARCOS: {"valor", "concluido"},
        }[kr.tipo_medicao]
        if hoje <= ciclo.data_fim:
            remover.add("confirmar_ciclo_encerrado")
        if original is None:
            remover.add("justificativa_retificacao")
        else:
            remover.add("data_referencia")  # a retificação mantém a data do original
        for nome in remover:
            del self.fields[nome]

    @staticmethod
    def _inicial_da_retificacao(original: CheckIn) -> dict:
        return {
            "valor": _decimal_para_formulario(original.valor),
            "concluido": {True: "sim", False: "nao"}.get(original.concluido),
            "marcos": [m.pk for m in original.marcos_concluidos.all()],
            "status_informado": original.status_informado,
            "comentario": original.comentario,
            "dificuldades": original.dificuldades,
            "proximos_passos": original.proximos_passos,
            "autor_informado": original.autor_informado_id,
        }

    def dados(self) -> dict:
        dados = dict(self.cleaned_data)
        dados["marcos_ids"] = [m.pk for m in dados.pop("marcos", [])]
        return dados


class AtualizacaoIniciativaForm(forms.Form):
    data_referencia = forms.DateField(
        label="Data de referência",
        widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
    )
    status = forms.ChoiceField(
        label="Status da iniciativa",
        choices=Iniciativa.Status.choices,
        widget=forms.RadioSelect,
        help_text="Passa a ser o status atual da iniciativa.",
    )
    comentario = forms.CharField(
        label="Comentário", required=False, widget=forms.Textarea(attrs={"rows": 3})
    )
    dificuldades = forms.CharField(
        label="Dificuldades ou impedimentos",
        required=False,
        widget=forms.Textarea(attrs={"rows": 2}),
    )
    proximos_passos = forms.CharField(
        label="Próximos passos", required=False, widget=forms.Textarea(attrs={"rows": 2})
    )
    autor_informado = CampoUsuario(
        label="Quem está registrando",
        queryset=None,
        empty_label="Selecione…",
    )

    def __init__(self, *args, iniciativa: Iniciativa, hoje: date, usuario=None, **kwargs):
        inicial = kwargs.setdefault("initial", {})
        inicial.setdefault("data_referencia", hoje)
        inicial.setdefault("status", iniciativa.status)
        inicial.setdefault("autor_informado", _autor_inicial(iniciativa, usuario))
        super().__init__(*args, **kwargs)
        self.fields["autor_informado"].queryset = okrs.usuarios_para_responsabilidade(
            iniciativa.objetivo.empresa
        )


class DadosDoLoteForm(forms.Form):
    """Dados comuns a todas as linhas da tela Atualizar."""

    data_referencia = forms.DateField(
        label="Data de referência",
        widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
    )
    confirmar_ciclo_encerrado = forms.BooleanField(
        label="Confirmo o registro de check-ins após o fim do ciclo", required=False
    )

    def __init__(self, *args, com_ciclo_terminado: bool = False, **kwargs):
        super().__init__(*args, **kwargs)
        if not com_ciclo_terminado:
            del self.fields["confirmar_ciclo_encerrado"]


class LinhaCheckInForm(forms.Form):
    """Uma linha (um KR) da tela Atualizar. Espera `kr.situacao` preenchida.

    Linha em branco é ignorada. Numa linha preenchida, o que ficar em branco repete o
    último check-in (valor e status), para confirmar que nada mudou sem redigitar.
    """

    valor = CampoValor()
    concluido = forms.ChoiceField(
        choices=[("", "Sem mudança"), ("sim", "Sim"), ("nao", "Não")], required=False
    )
    marcos = forms.ModelMultipleChoiceField(
        queryset=Marco.objects.none(), required=False, widget=forms.CheckboxSelectMultiple
    )
    status_informado = forms.ChoiceField(required=False)
    comentario = forms.CharField(
        required=False,
        widget=forms.TextInput(attrs={"placeholder": "O que avançou ou travou (opcional)"}),
    )

    def __init__(self, *args, kr: ResultadoChave, **kwargs):
        self.kr = kr
        self.vigente = kr.situacao.vigente
        kwargs.setdefault("prefix", f"kr-{kr.pk}")
        self.marcos_atuais = set()
        if kr.tipo_medicao == Tipo.MARCOS and self.vigente:
            self.marcos_atuais = {m.pk for m in self.vigente.marcos_concluidos.all()}
            kwargs.setdefault("initial", {})["marcos"] = sorted(self.marcos_atuais)
        super().__init__(*args, **kwargs)

        usado = {
            Tipo.NUMERICO: "valor",
            Tipo.MANUTENCAO: "valor",
            Tipo.BINARIO: "concluido",
            Tipo.MARCOS: "marcos",
        }[kr.tipo_medicao]
        for nome in {"valor", "concluido", "marcos"} - {usado}:
            del self.fields[nome]
        self.campo_da_medida = usado
        if usado == "marcos":
            self.fields["marcos"].queryset = kr.marcos.all()
        elif usado == "valor" and self.vigente:
            self.fields["valor"].widget.attrs["placeholder"] = _decimal_para_formulario(
                self.vigente.valor
            )
        vazio = f"{kr.situacao.status_rotulo} (atual)" if self.vigente else "Escolha…"
        self.fields["status_informado"].choices = [("", vazio), *CheckIn.Status.choices]
        rotulos = {
            usado: "Novo valor",
            "status_informado": "Status",
            "comentario": "Comentário",
        }
        for nome, rotulo in rotulos.items():
            self.fields[nome].label = rotulo
            if nome != "marcos":
                self.fields[nome].widget.attrs["aria-label"] = f"{rotulo} — {kr.titulo}"

    @property
    def item(self):
        return self.kr

    @property
    def objetivo(self):
        return self.kr.objetivo

    @property
    def medida(self):
        return self[self.campo_da_medida]

    @property
    def preenchida(self) -> bool:
        dados = self.cleaned_data
        if self.campo_da_medida == "marcos":
            mudou = {m.pk for m in dados.get("marcos") or []} != self.marcos_atuais
        else:
            mudou = dados.get(self.campo_da_medida) not in (None, "")
        return bool(mudou or dados.get("status_informado") or dados.get("comentario"))

    def clean(self):
        dados = super().clean()
        if self.errors or not self.preenchida:
            return dados
        if not self.vigente:
            if not dados.get("status_informado"):
                self.add_error("status_informado", "Escolha o status.")
            if self.campo_da_medida != "marcos" and dados.get(self.campo_da_medida) in (None, ""):
                self.add_error(self.campo_da_medida, "Informe o valor do primeiro check-in.")
        return dados

    def validar_data(self, data_referencia: date) -> None:
        """Repetir o último valor numa data anterior a ele inventaria uma medição."""
        if not self.vigente or data_referencia >= self.vigente.data_referencia:
            return
        dados = self.cleaned_data
        repetiu = self.campo_da_medida != "marcos" and dados.get(self.campo_da_medida) in (None, "")
        if repetiu or not dados.get("status_informado"):
            self.add_error(
                None,
                f"O último check-in é de {self.vigente.data_referencia:%d/%m/%Y}. "
                "Para uma data anterior, informe o valor e o status.",
            )

    def dados(self) -> dict:
        dados = {
            "status_informado": self.cleaned_data.get("status_informado")
            or self.vigente.status_informado,
            "comentario": self.cleaned_data.get("comentario"),
            # O check-in fica em nome do responsável pelo KR; quem está logado
            # aparece como "registrado por".
            "autor_informado": self.kr.responsavel,
        }
        medida = self.cleaned_data.get(self.campo_da_medida)
        if self.campo_da_medida == "marcos":
            dados["marcos_ids"] = [m.pk for m in medida]
        elif self.campo_da_medida == "concluido":
            dados["concluido"] = medida == "sim" if medida else self.vigente.concluido
        else:
            dados["valor"] = medida if medida is not None else self.vigente.valor
        return dados


class LinhaIniciativaForm(forms.Form):
    """Uma linha (uma iniciativa) da tela Atualizar. Espera `ultima_atualizacao`.

    Linha em branco é ignorada; só com comentário, o status atual se repete. Cancelar
    fica de fora: é decisão tomada na página da iniciativa.
    """

    status = forms.ChoiceField(label="Novo status", required=False)
    comentario = forms.CharField(
        label="Comentário",
        required=False,
        widget=forms.TextInput(attrs={"placeholder": "O que avançou ou travou (opcional)"}),
    )

    def __init__(self, *args, iniciativa: Iniciativa, **kwargs):
        self.iniciativa = iniciativa
        kwargs.setdefault("prefix", f"iniciativa-{iniciativa.pk}")
        super().__init__(*args, **kwargs)
        self.fields["status"].choices = [
            ("", "Sem mudança"),
            *(
                opcao
                for opcao in Iniciativa.Status.choices
                if opcao[0] != Iniciativa.Status.CANCELADA
            ),
        ]
        for campo in self.fields.values():
            campo.widget.attrs["aria-label"] = f"{campo.label} — {iniciativa.titulo}"

    @property
    def item(self):
        return self.iniciativa

    @property
    def objetivo(self):
        return self.iniciativa.objetivo

    @property
    def preenchida(self) -> bool:
        return bool(self.cleaned_data.get("status") or self.cleaned_data.get("comentario"))

    def validar_data(self, data_referencia: date) -> None:
        """Repetir o status atual numa data anterior a ele inventaria um histórico."""
        ultima = self.iniciativa.ultima_atualizacao
        if ultima and data_referencia < ultima and not self.cleaned_data.get("status"):
            self.add_error(
                "status",
                f"A última atualização é de {ultima:%d/%m/%Y}. "
                "Para uma data anterior, informe o status.",
            )

    def dados(self) -> dict:
        return {
            "status": self.cleaned_data.get("status") or self.iniciativa.status,
            "comentario": self.cleaned_data.get("comentario"),
            # Em nome do responsável; quem está logado aparece como "registrado por".
            "autor_informado": self.iniciativa.responsavel,
        }


class EncerramentoForm(forms.Form):
    """Nota e aprendizado de cada objetivo, mais o aprendizado do ciclo."""

    aprendizados = forms.CharField(
        label="O que aprendemos neste ciclo",
        widget=forms.Textarea(attrs={"rows": 4}),
        help_text="O que funcionou, o que travou e por quê.",
    )
    proximo_ciclo = forms.CharField(
        label="O que muda no próximo ciclo",
        required=False,
        widget=forms.Textarea(attrs={"rows": 3}),
        help_text="Aparece na tela do ciclo seguinte.",
    )
    confirmar_antecipado = forms.BooleanField(
        label="Confirmo o encerramento antes do fim do ciclo", required=False
    )
    versao = CampoVersao()

    def __init__(self, *args, ciclo: Ciclo, objetivos: list, hoje: date, **kwargs):
        inicial = {
            "aprendizados": ciclo.aprendizados,
            "proximo_ciclo": ciclo.proximo_ciclo,
            "versao": ciclo.versao,
        }
        super().__init__(*args, initial=inicial, **kwargs)
        self.objetivos = objetivos
        if hoje > ciclo.data_fim:
            del self.fields["confirmar_antecipado"]
        for objetivo in objetivos:
            self.fields[f"nota_{objetivo.pk}"] = CampoValor(
                label="Nota",
                required=True,
                min_value=0,
                max_value=1,
                max_digits=2,
                decimal_places=1,
                initial=_decimal_para_formulario(objetivo.nota_sugerida),
                error_messages={
                    "min_value": "Use uma nota de 0,0 a 1,0.",
                    "max_value": "Use uma nota de 0,0 a 1,0.",
                    "max_digits": "Use uma nota de 0,0 a 1,0, com uma casa.",
                    "max_decimal_places": "Use uma nota com uma casa decimal, como 0,7.",
                    "max_whole_digits": "Use uma nota de 0,0 a 1,0.",
                },
            )
            self.fields[f"aprendizado_{objetivo.pk}"] = forms.CharField(
                label="Aprendizado deste objetivo",
                required=False,
                initial=objetivo.aprendizado,
                widget=forms.Textarea(attrs={"rows": 2}),
            )

    def linhas(self):
        """(objetivo, campo da nota, campo do aprendizado), para o template."""
        for objetivo in self.objetivos:
            yield objetivo, self[f"nota_{objetivo.pk}"], self[f"aprendizado_{objetivo.pk}"]

    def avaliacoes(self) -> dict[int, dict]:
        return {
            objetivo.pk: {
                "nota": self.cleaned_data[f"nota_{objetivo.pk}"],
                "aprendizado": self.cleaned_data[f"aprendizado_{objetivo.pk}"],
            }
            for objetivo in self.objetivos
        }


class ReabrirCicloForm(forms.Form):
    motivo = forms.CharField(
        label="Motivo da reabertura",
        widget=forms.Textarea(attrs={"rows": 3}),
        help_text="Fica registrado no histórico do ciclo.",
    )
    versao = CampoVersao()
