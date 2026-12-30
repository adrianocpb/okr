"""Consultas de objetivos, sempre limitadas pelo escopo de acesso."""

from datetime import date

from django.db.models import Case, F, IntegerField, Max, Q, QuerySet, Value, When
from django.utils import timezone

from apps.cadastros.models import Area, Ciclo, Dimensao, Empresa
from apps.contas.models import Usuario
from apps.core.acesso import EscopoAcesso
from apps.core.erros import AcessoNegado, PermissaoNegada
from apps.core.texto import chave_busca
from apps.okrs.models import Iniciativa, Objetivo, ResultadoChave, VinculoObjetivo


def _com_participacao(usuario_id: int | None) -> QuerySet:
    """Objetivos em que o usuário é Owner, Sponsor ou responsável por KR ou iniciativa."""
    if usuario_id is None:
        return Objetivo.objects.none()
    return Objetivo.objects.filter(
        Q(owner=usuario_id)
        | Q(sponsor=usuario_id)
        | Q(pk__in=ResultadoChave.objects.filter(responsavel=usuario_id).values("objetivo"))
        | Q(pk__in=Iniciativa.objects.filter(responsavel=usuario_id).values("objetivo"))
    )


def restringir(
    itens: QuerySet, escopo: EscopoAcesso, objetivo: str = "", *, alterar: bool = False
) -> QuerySet:
    """Só os itens cujo objetivo o escopo vê (ou, com `alterar`, pode alterar).

    `objetivo` é o caminho do item até o objetivo; vazio quando o item é o próprio.
    """
    caminho = f"{objetivo}__" if objetivo else ""
    itens = escopo.filtrar(itens, f"{caminho}empresa_id")
    if not escopo.parciais:
        return itens
    gerais = Q(**{f"{caminho}area__isnull": True})
    if alterar:
        gerais &= Q(**{f"{caminho}empresa__in": escopo.so_gerais})
    return itens.filter(
        ~Q(**{f"{caminho}empresa__in": escopo.parciais})
        | gerais
        | Q(**{f"{caminho}area__in": escopo.areas_ids})
        | Q(**{f"{objetivo or 'pk'}__in": _com_participacao(escopo.usuario_id).values("pk")})
    )


def _objetivos_visiveis(escopo: EscopoAcesso, *, alterar: bool = False) -> QuerySet:
    return restringir(
        Objetivo.objects.select_related("empresa", "ciclo", "area", "owner", "sponsor"),
        escopo,
        alterar=alterar,
    )


def alteraveis(escopo: EscopoAcesso, objetivos_ids) -> set[int]:
    """Dos objetivos informados, os que o escopo pode alterar, e não só consultar."""
    return set(
        restringir(Objetivo.objects.filter(pk__in=objetivos_ids), escopo, alterar=True).values_list(
            "pk", flat=True
        )
    )


def exigir_alteracao(escopo: EscopoAcesso, objetivo: Objetivo) -> None:
    if objetivo.pk not in alteraveis(escopo, [objetivo.pk]):
        raise PermissaoNegada(
            "Você pode consultar este objetivo da empresa, mas não alterá-lo. "
            "Seu acesso é às áreas marcadas no seu cadastro."
        )


AREA_GERAL = "geral"  # filtro: objetivos da empresa toda (sem área)
SEM_DIMENSAO = "sem"  # filtro: KRs sem dimensão


def _na_area(itens: QuerySet, area: int | str | None, campo: str) -> QuerySet:
    if area == AREA_GERAL:
        return itens.filter(**{f"{campo}__isnull": True})
    return itens.filter(**{campo: area}) if area else itens


def listar_objetivos(
    escopo: EscopoAcesso,
    *,
    empresa_id: int | None = None,
    ciclo_id: int | None = None,
    com_subciclos: bool = False,
    em_andamento_em: date | None = None,
    area: int | str | None = None,
    owner_id: int | None = None,
    status: str = "",
    busca: str = "",
) -> QuerySet:
    objetivos = _objetivos_visiveis(escopo)
    if empresa_id:
        objetivos = objetivos.filter(empresa_id=empresa_id)
    if ciclo_id and com_subciclos:
        objetivos = objetivos.filter(Q(ciclo_id=ciclo_id) | Q(ciclo__ciclo_anual_id=ciclo_id))
    elif ciclo_id:
        objetivos = objetivos.filter(ciclo_id=ciclo_id)
    if em_andamento_em:
        objetivos = objetivos.filter(
            ciclo__data_inicio__lte=em_andamento_em, ciclo__data_fim__gte=em_andamento_em
        )
    objetivos = _na_area(objetivos, area, "area")
    if owner_id:
        objetivos = objetivos.filter(owner_id=owner_id)
    if status in Objetivo.Status.values:
        objetivos = objetivos.filter(status=status)
    if busca.strip():
        objetivos = objetivos.filter(chave_titulo__contains=chave_busca(busca))
    return objetivos.order_by(
        "empresa__sigla",
        "-ciclo__ano",
        "ciclo__data_inicio",
        "ciclo__tipo",
        "chave_titulo",
        "id",
    )


def obter_objetivo(escopo: EscopoAcesso, objetivo_id: int) -> Objetivo:
    try:
        return _objetivos_visiveis(escopo).get(pk=objetivo_id)
    except Objetivo.DoesNotExist as exc:
        raise AcessoNegado() from exc


def objetivo_para_alterar(escopo: EscopoAcesso, objetivo_id: int) -> Objetivo:
    objetivo = obter_objetivo(escopo, objetivo_id)
    exigir_alteracao(escopo, objetivo)
    return objetivo


def ciclos_para_objetivo(empresa: Empresa, atual: Ciclo | None = None) -> QuerySet:
    """Ciclos abertos da empresa (mais o atual do objetivo, mesmo se arquivado)."""
    filtro = Q(empresa=empresa, arquivado_em__isnull=True, fechado_em__isnull=True)
    if atual is not None:
        filtro |= Q(pk=atual.pk)
    # Ano mais recente primeiro; dentro dele: ano inteiro, T1–T4, B1–B6.
    ordem_tipo = Case(
        When(tipo=Ciclo.Tipo.ANUAL, then=Value(0)),
        When(tipo=Ciclo.Tipo.TRIMESTRAL, then=Value(1)),
        default=Value(2),
        output_field=IntegerField(),
    )
    return Ciclo.objects.filter(filtro).order_by("-ano", ordem_tipo, "trimestre", "bimestre")


def areas_para_objetivo(
    escopo: EscopoAcesso, empresa: Empresa, atual: Area | None = None
) -> QuerySet:
    """Áreas ativas da empresa que o escopo vê (mais a atual do objetivo, sempre)."""
    filtro = Q(empresa=empresa, arquivado_em__isnull=True)
    if not escopo.ve_empresa_inteira(empresa.pk):
        filtro &= Q(pk__in=escopo.areas_ids)
    if atual is not None:
        filtro |= Q(pk=atual.pk)
    return Area.objects.filter(filtro).order_by("chave_nome")


def dimensoes_para_kr(atual: Dimensao | None = None) -> QuerySet:
    """Dimensões ativas (mais a atual do KR, mesmo se arquivada)."""
    filtro = Q(arquivado_em__isnull=True)
    if atual is not None:
        filtro |= Q(pk=atual.pk)
    return Dimensao.objects.filter(filtro).order_by("chave_nome")


def usuarios_para_responsabilidade(empresa: Empresa, *atuais: Usuario | None) -> QuerySet:
    """Usuários ativos vinculados à empresa (mais os já atribuídos, para não perdê-los)."""
    filtro = Q(vinculos__empresa=empresa, is_active=True)
    ids_atuais = [p.pk for p in atuais if p is not None]
    if ids_atuais:
        filtro |= Q(pk__in=ids_atuais)
    return Usuario.objects.filter(filtro).distinct().order_by("chave_nome", "id")


def _vinculos_visiveis(escopo: EscopoAcesso) -> QuerySet:
    """Vínculos em que o escopo vê os dois objetivos."""
    vinculos = VinculoObjetivo.objects.select_related(
        "objetivo_anual__ciclo", "objetivo_trimestral__ciclo", "objetivo_trimestral__owner"
    )
    return restringir(restringir(vinculos, escopo, "objetivo_anual"), escopo, "objetivo_trimestral")


def vinculos_do_objetivo(escopo: EscopoAcesso, objetivo: Objetivo) -> dict:
    vinculos = _vinculos_visiveis(escopo)
    return {
        "anuais": vinculos.filter(objetivo_trimestral=objetivo).order_by("objetivo_anual__titulo"),
        # "trimestrais": objetivos de qualquer ciclo menor (trimestre ou bimestre).
        "trimestrais": vinculos.filter(objetivo_anual=objetivo).order_by(
            "objetivo_trimestral__ciclo__data_inicio",
            "objetivo_trimestral__ciclo__tipo",
            "objetivo_trimestral__titulo",
        ),
    }


def anuais_vinculaveis(escopo: EscopoAcesso, objetivo: Objetivo) -> QuerySet:
    """Objetivos anuais aos quais um objetivo de trimestre ou bimestre ainda pode ser
    vinculado."""
    if not objetivo.ciclo.eh_subciclo:
        return Objetivo.objects.none()
    return (
        _objetivos_visiveis(escopo)
        .filter(
            empresa_id=objetivo.empresa_id,
            ciclo_id=objetivo.ciclo.ciclo_anual_id,
        )
        .exclude(vinculos_como_anual__objetivo_trimestral=objetivo)
        .exclude(status=Objetivo.Status.CANCELADO)
        .order_by("chave_titulo")
    )


def responsabilidades_do_usuario(escopo: EscopoAcesso, usuario: Usuario) -> dict:
    objetivos = _objetivos_visiveis(escopo).order_by("-ciclo__ano", "chave_titulo")
    return {
        "owner": objetivos.filter(owner=usuario),
        "sponsor": objetivos.filter(sponsor=usuario),
        "iniciativas": _marcar_atraso(
            _iniciativas_visiveis(escopo)
            .filter(responsavel=usuario)
            .order_by("-objetivo__ciclo__ano", "chave_titulo")
        ),
        "krs": _krs_visiveis(escopo)
        .filter(responsavel=usuario)
        .order_by("-objetivo__ciclo__ano", "chave_titulo"),
    }


# --------------------------------------------------------------------- KRs


def _krs_visiveis(escopo: EscopoAcesso) -> QuerySet:
    return restringir(
        ResultadoChave.objects.select_related(
            "objetivo__empresa", "objetivo__ciclo", "responsavel", "dimensao"
        ),
        escopo,
        "objetivo",
    )


def obter_kr(escopo: EscopoAcesso, kr_id: int) -> ResultadoChave:
    try:
        return _krs_visiveis(escopo).get(pk=kr_id)
    except ResultadoChave.DoesNotExist as exc:
        raise AcessoNegado() from exc


def kr_para_alterar(escopo: EscopoAcesso, kr_id: int) -> ResultadoChave:
    kr = obter_kr(escopo, kr_id)
    exigir_alteracao(escopo, kr.objetivo)
    return kr


def krs_do_objetivo(objetivo: Objetivo) -> list[ResultadoChave]:
    """KRs do objetivo, cada um com sua situação de progresso em `kr.situacao`.

    Cada KR é exibido individualmente; não há soma nem média entre KRs (Q-09).
    """
    krs = list(
        objetivo.krs.select_related("responsavel", "dimensao", "objetivo__ciclo")
        .prefetch_related("marcos")
        .order_by("id")
    )
    from apps.acompanhamento.selectors import situacoes_em_lote

    situacoes_em_lote(krs)
    return krs


def situacao_do_kr(kr: ResultadoChave):
    """Progresso atual do KR, a partir do check-in vigente (cinza se não houver)."""
    # Importação local: o módulo de acompanhamento depende dos modelos de OKRs.
    from apps.acompanhamento.selectors import situacao_do_kr as situacao

    return situacao(kr)


def _recorte_para_atualizar(
    itens: QuerySet,
    hoje: date,
    *,
    ids=None,
    empresa_id: int | None = None,
    area: int | str | None = None,
    owner_id: int | None = None,
    responsavel_id: int | None = None,
    ciclo_id: int | None = None,
    ciclos_futuros: bool = False,
) -> QuerySet:
    """KRs ou iniciativas da tela Atualizar: objetivo ativo, em ciclo aberto.

    Sem `ciclo_id` nem `ids`, só os ciclos em andamento hoje (ou, com `ciclos_futuros`,
    só os que ainda vão começar). Um ciclo escolhido vale sempre, mesmo antes do início.
    """
    itens = itens.select_related("objetivo__owner", "objetivo__area").filter(
        objetivo__status=Objetivo.Status.ATIVO,
        objetivo__ciclo__fechado_em__isnull=True,
        objetivo__ciclo__arquivado_em__isnull=True,
    )
    if ids is not None:
        itens = itens.filter(pk__in=ids)
    elif ciclo_id:
        itens = itens.filter(objetivo__ciclo_id=ciclo_id)
    elif ciclos_futuros:
        itens = itens.filter(objetivo__ciclo__data_inicio__gt=hoje)
    else:
        itens = itens.filter(
            objetivo__ciclo__data_inicio__lte=hoje, objetivo__ciclo__data_fim__gte=hoje
        )
    if empresa_id:
        itens = itens.filter(objetivo__empresa_id=empresa_id)
    itens = _na_area(itens, area, "objetivo__area")
    if owner_id:
        itens = itens.filter(objetivo__owner_id=owner_id)
    if responsavel_id:
        itens = itens.filter(responsavel_id=responsavel_id)
    return itens


ORDEM_POR_OBJETIVO = ("objetivo__empresa__sigla", "objetivo__chave_titulo", "objetivo_id")


def krs_para_checkin(
    escopo: EscopoAcesso, hoje: date, *, dimensao: int | str | None = None, **recorte
) -> QuerySet:
    """KRs ativos que podem receber check-in (ver `_recorte_para_atualizar`)."""
    krs = restringir(_krs_visiveis(escopo), escopo, "objetivo", alterar=True).filter(
        status=ResultadoChave.Status.ATIVO
    )
    if dimensao:
        krs = krs.filter(dimensao=None if dimensao == SEM_DIMENSAO else dimensao)
    return _recorte_para_atualizar(krs, hoje, **recorte).order_by(*ORDEM_POR_OBJETIVO, "id")


def owners_e_responsaveis(
    escopo: EscopoAcesso, empresa_id: int | None = None, *, de_iniciativas: bool = False
) -> dict:
    """Usuários que são Owner de objetivos ou responsáveis por KRs (ou, com
    `de_iniciativas`, por iniciativas), para os filtros."""
    objetivos = _objetivos_visiveis(escopo)
    if empresa_id:
        objetivos = objetivos.filter(empresa_id=empresa_id)
    ids = objetivos.values("pk")
    vinculo = "iniciativas_como_responsavel" if de_iniciativas else "krs_como_responsavel"
    return {
        "owners": Usuario.objects.filter(objetivos_como_owner__in=ids)
        .distinct()
        .order_by("chave_nome", "id"),
        "responsaveis": Usuario.objects.filter(**{f"{vinculo}__objetivo__in": ids})
        .distinct()
        .order_by("chave_nome", "id"),
    }


# ------------------------------------------------------------- iniciativas


def _iniciativas_visiveis(escopo: EscopoAcesso) -> QuerySet:
    return restringir(
        Iniciativa.objects.select_related("objetivo__empresa", "objetivo__ciclo", "responsavel"),
        escopo,
        "objetivo",
    )


def obter_iniciativa(escopo: EscopoAcesso, iniciativa_id: int) -> Iniciativa:
    try:
        return _iniciativas_visiveis(escopo).get(pk=iniciativa_id)
    except Iniciativa.DoesNotExist as exc:
        raise AcessoNegado() from exc


def iniciativa_para_alterar(escopo: EscopoAcesso, iniciativa_id: int) -> Iniciativa:
    iniciativa = obter_iniciativa(escopo, iniciativa_id)
    exigir_alteracao(escopo, iniciativa.objetivo)
    return iniciativa


# Abertas primeiro; depois prioridade e prazo (sem prazo por último).
ORDEM_INICIATIVAS = (
    Case(
        When(status__in=Iniciativa.STATUS_ENCERRADOS, then=Value(1)),
        default=Value(0),
        output_field=IntegerField(),
    ),
    "prioridade",
    F("prazo").asc(nulls_last=True),
    "id",
)


def _marcar_atraso(iniciativas, hoje: date | None = None) -> list[Iniciativa]:
    hoje = hoje or timezone.localdate()
    lista = list(iniciativas)
    for iniciativa in lista:
        iniciativa.atrasada = iniciativa.atrasada_em(hoje)
    return lista


def iniciativas_do_objetivo(objetivo: Objetivo, hoje: date | None = None) -> list[Iniciativa]:
    """Iniciativas do objetivo, com `iniciativa.atrasada` (prazo vencido e não encerrada)."""
    iniciativas = (
        objetivo.iniciativas.select_related("responsavel")
        .prefetch_related("krs")
        .order_by(*ORDEM_INICIATIVAS)
    )
    return _marcar_atraso(iniciativas, hoje)


def iniciativas_do_kr(kr: ResultadoChave, hoje: date | None = None) -> list[Iniciativa]:
    iniciativas = (
        kr.iniciativas.select_related("responsavel")
        .prefetch_related("krs")
        .order_by(*ORDEM_INICIATIVAS)
    )
    return _marcar_atraso(iniciativas, hoje)


def iniciativas_para_atualizar(
    escopo: EscopoAcesso, hoje: date, *, situacao: str = "", **recorte
) -> QuerySet:
    """Iniciativas não canceladas que podem ser atualizadas (ver `_recorte_para_atualizar`).

    `situacao`: "" (abertas), "atrasadas" ou "todas" (com as concluídas). Com `ids`, a
    situação não filtra. Traz `ultima_atualizacao` (data de referência mais recente).
    """
    iniciativas = restringir(
        _iniciativas_visiveis(escopo), escopo, "objetivo", alterar=True
    ).exclude(status=Iniciativa.Status.CANCELADA)
    if recorte.get("ids") is None and situacao != "todas":
        iniciativas = iniciativas.exclude(status__in=Iniciativa.STATUS_ENCERRADOS)
        if situacao == "atrasadas":
            iniciativas = iniciativas.filter(prazo__lt=hoje)
    return (
        _recorte_para_atualizar(iniciativas, hoje, **recorte)
        .annotate(ultima_atualizacao=Max("atualizacoes__data_referencia"))
        .prefetch_related("krs")
        .order_by(*ORDEM_POR_OBJETIVO, *ORDEM_INICIATIVAS)
    )


# ------------------------------------------------- comparação entre períodos


def desdobramento_trimestral(escopo: EscopoAcesso, objetivo: Objetivo) -> list[dict]:
    """Objetivos trimestrais vinculados a um objetivo anual, agrupados por trimestre.

    Cada KR aparece com o próprio progresso; não há valor combinado entre KRs nem
    entre trimestres (as medidas podem ter unidades e naturezas diferentes).
    """
    if objetivo.ciclo.tipo != Ciclo.Tipo.ANUAL:
        return []
    from apps.acompanhamento.selectors import situacoes_em_lote

    trimestrais = [
        vinculo.objetivo_trimestral
        for vinculo in _vinculos_visiveis(escopo).filter(objetivo_anual=objetivo)
    ]
    krs = list(
        ResultadoChave.objects.filter(objetivo__in=trimestrais)
        .exclude(status=ResultadoChave.Status.CANCELADO)
        .select_related("objetivo__ciclo")
        .order_by("id")
    )
    situacoes_em_lote(krs)
    for trimestral in trimestrais:
        trimestral.krs_lista = [kr for kr in krs if kr.objetivo_id == trimestral.pk]

    # Uma coluna por trimestre (sempre) e por bimestre (só se o ano tiver bimestres
    # ou houver objetivo bimestral vinculado).
    ativos = objetivo.ciclo.subciclos.filter(arquivado_em__isnull=True)
    tipos = [(Ciclo.Tipo.TRIMESTRAL, Ciclo.TRIMESTRES)]
    if ativos.filter(tipo=Ciclo.Tipo.BIMESTRAL).exists() or any(
        o.ciclo.tipo == Ciclo.Tipo.BIMESTRAL for o in trimestrais
    ):
        tipos.append((Ciclo.Tipo.BIMESTRAL, Ciclo.BIMESTRES))
    colunas = []
    for tipo, opcoes in tipos:
        ciclos = {c.numero: c for c in ativos.filter(tipo=tipo)}
        for numero, rotulo in opcoes:
            colunas.append(
                {
                    "rotulo": rotulo,
                    "ciclo": ciclos.get(numero),
                    "objetivos": sorted(
                        (
                            o
                            for o in trimestrais
                            if o.ciclo.tipo == tipo and o.ciclo.numero == numero
                        ),
                        key=lambda o: o.chave_titulo,
                    ),
                }
            )
    return colunas


# ------------------------------------------- lista de objetivos expansível


def detalhar_objetivos(objetivos, hoje: date | None = None) -> None:
    """Preenche, em lote, `objetivo.krs_lista` (com situação, série e mini gráfico) e
    `objetivo.iniciativas_lista` (com atraso) para os objetivos exibidos."""
    from apps.acompanhamento.grafico import desenhar, series_em_lote
    from apps.acompanhamento.selectors import situacoes_em_lote

    hoje = hoje or timezone.localdate()
    objetivos = list(objetivos)
    por_id = {objetivo.pk: objetivo for objetivo in objetivos}
    krs = list(
        ResultadoChave.objects.filter(objetivo_id__in=list(por_id))
        .select_related("responsavel", "dimensao")
        .order_by("id")
    )
    for kr in krs:
        kr.objetivo = por_id[kr.objetivo_id]
    situacoes_em_lote(krs, hoje)
    series = series_em_lote(krs)
    for kr in krs:
        kr.serie = series[kr.pk]
        kr.mini_grafico = desenhar(kr.serie, hoje, compacto=True) if kr.serie.pontos else None

    iniciativas = _marcar_atraso(
        Iniciativa.objects.filter(objetivo_id__in=list(por_id))
        .select_related("responsavel")
        .prefetch_related("krs")
        .order_by(*ORDEM_INICIATIVAS),
        hoje,
    )
    for objetivo in objetivos:
        objetivo.krs_lista = [kr for kr in krs if kr.objetivo_id == objetivo.pk]
        objetivo.iniciativas_lista = [i for i in iniciativas if i.objetivo_id == objetivo.pk]


# ------------------------------------------------ telas de ciclo (desdobramento)


def marcar_desdobramento(escopo: EscopoAcesso, objetivos_anuais) -> None:
    """Preenche `desdobra_lista` (objetivos dos ciclos menores vinculados) em lote."""
    objetivos_anuais = list(objetivos_anuais)
    por_id = {objetivo.pk: objetivo for objetivo in objetivos_anuais}
    for objetivo in objetivos_anuais:
        objetivo.mostrar_desdobramento = True
        objetivo.desdobra_lista = []
    vinculos = (
        _vinculos_visiveis(escopo)
        .filter(objetivo_anual_id__in=list(por_id))
        .order_by("objetivo_trimestral__ciclo__data_inicio", "objetivo_trimestral__ciclo__tipo")
    )
    for vinculo in vinculos:
        por_id[vinculo.objetivo_anual_id].desdobra_lista.append(vinculo.objetivo_trimestral)


def marcar_contribuicoes(escopo: EscopoAcesso, objetivos) -> None:
    """Preenche `contribui_lista` (objetivos anuais para os quais contribuem) em lote."""
    objetivos = list(objetivos)
    por_id = {objetivo.pk: objetivo for objetivo in objetivos}
    for objetivo in objetivos:
        objetivo.contribui_lista = []
    vinculos = (
        _vinculos_visiveis(escopo)
        .filter(objetivo_trimestral_id__in=list(por_id))
        .order_by("objetivo_anual__titulo")
    )
    for vinculo in vinculos:
        por_id[vinculo.objetivo_trimestral_id].contribui_lista.append(vinculo.objetivo_anual)
