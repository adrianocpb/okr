"""Erros de negócio com mensagens destinadas ao usuário (em português)."""


class ErroDeNegocio(Exception):
    """Regra de negócio violada. A mensagem é exibida ao usuário."""

    status_http = 400

    def __init__(self, mensagem: str):
        super().__init__(mensagem)
        self.mensagem = mensagem


class ConflitoDeVersao(ErroDeNegocio):
    status_http = 409

    def __init__(self, mensagem: str | None = None):
        super().__init__(
            mensagem
            or "Este registro foi alterado por outra pessoa enquanto você editava. "
            "Recarregue a página para ver a versão atual e refaça a alteração."
        )


class PermissaoNegada(ErroDeNegocio):
    status_http = 403

    def __init__(self, mensagem: str = "Você não tem permissão para realizar esta operação."):
        super().__init__(mensagem)


class AcessoNegado(Exception):
    """Registro inexistente ou de empresa fora do escopo do usuário.

    Não é um ErroDeNegocio de propósito: as telas que mostram erros de negócio como
    mensagem não a capturam, e a resposta é sempre "não encontrado".
    """

    status_http = 404  # não revela a existência de registros de outras empresas

    def __init__(self, mensagem: str = "Registro não encontrado."):
        super().__init__(mensagem)
        self.mensagem = mensagem
