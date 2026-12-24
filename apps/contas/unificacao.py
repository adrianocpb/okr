"""Apoio às migrações que uniram o cadastro de Pessoas ao de Usuários.

Usado só pelas migrações contas.0003, okrs.0005 e acompanhamento.0004.
"""


def login_da_pessoa(pessoa) -> str:
    """Pessoa sem e-mail ganha um login provisório, sem senha, até o Administrador
    informar o e-mail."""
    return (pessoa.email or "").strip().lower() or f"sem-email-{pessoa.pk}"


def usuario_da_pessoa(Usuario, pessoa):
    login = login_da_pessoa(pessoa)
    return (
        Usuario.objects.filter(username__iexact=login).first()
        or Usuario.objects.filter(email__iexact=login).order_by("pk").first()
    )


def trocar_pessoas_por_usuarios(apps, modelo, campos) -> None:
    """Substitui, em cada registro, o id da pessoa pelo id do usuário correspondente.

    Roda antes de o campo passar a apontar para Usuario. Lê todos os ids antes de
    gravar, porque os números de pessoas e de usuários podem se repetir.
    """
    Usuario = apps.get_model("contas", "Usuario")
    Pessoa = apps.get_model("cadastros", "Pessoa")
    de_para = {p.pk: usuario_da_pessoa(Usuario, p).pk for p in Pessoa.objects.all()}
    colunas = [f"{campo}_id" for campo in campos]
    for registro in list(modelo.objects.values("pk", *colunas)):
        modelo.objects.filter(pk=registro["pk"]).update(
            **{coluna: de_para[registro[coluna]] for coluna in colunas}
        )
