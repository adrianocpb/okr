"""Encerramento do ciclo com nota (0,0 a 1,0) e aprendizado.

A nota de cada objetivo é dada por uma pessoa; o sistema só sugere um valor a partir
dos KRs. A nota do ciclo é a média das notas dos objetivos. É a única exceção à regra
de não agregar KRs (Q-09), e vale apenas aqui: painel e telas de acompanhamento
continuam mostrando cada KR com a própria medida.

Depois de encerrado, o ciclo não aceita mudanças (`Ciclo.exigir_aberto`) até ser
reaberto. Notas anteriores ficam no histórico de alterações.
"""

from datetime import date
from decimal import ROUND_HALF_UP, Decimal

from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from apps.acompanhamento.selectors import SituacaoProgresso, situacoes_em_lote
from apps.cadastros import selectors as cadastros
from apps.cadastros.models import Ciclo
from apps.cadastros.services import exigir_empresa_inteira
from apps.core import services as core_services
from apps.core.acesso import Ator, EscopoAcesso
from apps.core.erros import ErroDeNegocio
from apps.okrs.models import Objetivo, ResultadoChave

ZERO, UM, CEM = Decimal(0), Decimal(1), Decimal(100)


def _uma_casa(numero: Decimal) -> Decimal:
    return numero.quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)


def _media(numeros: list[Decimal]) -> Decimal:
    return _uma_casa(sum(numeros, ZERO) / len(numeros))


def pontuacao_do_kr(situacao: SituacaoProgresso) -> Decimal:
    """Progresso do KR limitado a 0–1, para um KR muito acima ou abaixo da meta não
    distorcer a média. Manutenção: 1 dentro do limite, 0 fora. Sem check-in: 0."""
    progresso = situacao.progresso
    if progresso is None:
        return ZERO
    if progresso.percentual is None:
        return UM if progresso.atendido else ZERO
    return min(max(progresso.percentual / CEM, ZERO), UM)


def objetivos_a_avaliar(ciclo: Ciclo, hoje: date | None = None) -> list[Objetivo]:
    """Objetivos ativos ou concluídos do ciclo, com `krs_avaliados` (e `kr.situacao`) e
    `nota_sugerida` (None se não houver KR). Rascunhos e cancelados ficam de fora."""
    objetivos = list(
        ciclo.objetivos.filter(status__in=(Objetivo.Status.ATIVO, Objetivo.Status.CONCLUIDO))
        .select_related("owner", "empresa", "ciclo")
        .order_by("chave_titulo", "id")
    )
    krs = list(
        ResultadoChave.objects.filter(objetivo__in=objetivos)
        .exclude(status=ResultadoChave.Status.CANCELADO)
        .select_related("objetivo__ciclo", "responsavel")
        .order_by("id")
    )
    situacoes_em_lote(krs, hoje)
    for objetivo in objetivos:
        objetivo.krs_avaliados = [kr for kr in krs if kr.objetivo_id == objetivo.pk]
        objetivo.nota_sugerida = (
            _media([pontuacao_do_kr(kr.situacao) for kr in objetivo.krs_avaliados])
            if objetivo.krs_avaliados
            else None
        )
    return objetivos


def motivo_para_nao_encerrar(ciclo: Ciclo, hoje: date | None = None) -> str:
    """Vazio quando o ciclo pode ser encerrado; senão, o motivo em uma frase."""
    hoje = hoje or timezone.localdate()
    if ciclo.fechado:
        return "Este ciclo já foi encerrado com nota."
    if ciclo.arquivado:
        return "Reative o ciclo antes de encerrá-lo."
    if hoje < ciclo.data_inicio:
        return "Este ciclo ainda não começou."
    if not ciclo.objetivos.filter(
        status__in=(Objetivo.Status.ATIVO, Objetivo.Status.CONCLUIDO)
    ).exists():
        return "Este ciclo não tem objetivos ativos ou concluídos para avaliar."
    return ""


@transaction.atomic
def encerrar_ciclo(
    ciclo_id: int,
    *,
    avaliacoes: dict[int, dict],
    aprendizados: str,
    proximo_ciclo: str = "",
    confirmar_antecipado: bool = False,
    versao: int,
    ator: Ator,
    escopo: EscopoAcesso,
    hoje: date | None = None,
) -> Ciclo:
    """Encerra o ciclo. `avaliacoes`: id do objetivo → {"nota", "aprendizado"}."""
    hoje = hoje or timezone.localdate()
    ciclo = cadastros.obter_ciclo(escopo, ciclo_id)
    exigir_empresa_inteira(escopo, ciclo.empresa_id)
    motivo = motivo_para_nao_encerrar(ciclo, hoje)
    if motivo:
        raise ErroDeNegocio(motivo)
    if hoje <= ciclo.data_fim and not confirmar_antecipado:
        raise ValidationError(
            {
                "confirmar_antecipado": f"O ciclo vai até {ciclo.data_fim:%d/%m/%Y}. "
                "Confirme para encerrar antes do fim."
            }
        )
    if not (aprendizados or "").strip():
        raise ValidationError({"aprendizados": "Registre o que o time aprendeu neste ciclo."})

    objetivos = objetivos_a_avaliar(ciclo, hoje)
    if {objetivo.pk for objetivo in objetivos} != set(avaliacoes):
        raise ErroDeNegocio(
            "Os objetivos deste ciclo mudaram enquanto você avaliava. "
            "Recarregue a página e confira as notas."
        )
    notas = []
    for objetivo in objetivos:
        avaliacao = avaliacoes[objetivo.pk]
        if avaliacao.get("nota") is None:
            raise ValidationError(f"Informe a nota do objetivo “{objetivo.titulo}”.")
        core_services.atualizar(
            objetivo,
            {
                "nota": avaliacao["nota"],
                "aprendizado": (avaliacao.get("aprendizado") or "").strip(),
            },
            versao_esperada=objetivo.versao,
            ator=ator,
        )
        notas.append(avaliacao["nota"])
    return core_services.atualizar(
        ciclo,
        {
            "fechado_em": timezone.now(),
            "nota": _media(notas),
            "aprendizados": aprendizados.strip(),
            "proximo_ciclo": (proximo_ciclo or "").strip(),
            "motivo_reabertura": "",
        },
        versao_esperada=versao,
        ator=ator,
    )


def reabrir_ciclo(
    ciclo_id: int, *, motivo: str, versao: int, ator: Ator, escopo: EscopoAcesso
) -> Ciclo:
    """Volta a aceitar mudanças. Notas e aprendizados ficam como rascunho do próximo
    encerramento e só voltam a aparecer quando o ciclo for encerrado de novo."""
    ciclo = cadastros.obter_ciclo(escopo, ciclo_id)
    exigir_empresa_inteira(escopo, ciclo.empresa_id)
    if not ciclo.fechado:
        raise ErroDeNegocio("Este ciclo não está encerrado.")
    if not (motivo or "").strip():
        raise ValidationError({"motivo": "Informe o motivo da reabertura."})
    return core_services.atualizar(
        ciclo,
        {"fechado_em": None, "motivo_reabertura": motivo.strip()},
        versao_esperada=versao,
        ator=ator,
    )


def ciclo_anterior_encerrado(ciclo: Ciclo) -> Ciclo | None:
    """Último ciclo do mesmo tipo e empresa, antes deste, se foi encerrado com nota."""
    anterior = (
        Ciclo.objects.filter(
            empresa_id=ciclo.empresa_id,
            tipo=ciclo.tipo,
            arquivado_em__isnull=True,
            data_fim__lt=ciclo.data_inicio,
        )
        .select_related("empresa")
        .order_by("-data_fim")
        .first()
    )
    return anterior if anterior and anterior.fechado else None
