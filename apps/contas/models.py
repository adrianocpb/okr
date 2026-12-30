from django.contrib.auth.models import AbstractUser
from django.db import models

from apps.core.models import ModeloBase
from apps.core.texto import chave_busca, espacos_simples


class Usuario(ModeloBase, AbstractUser):
    """Cadastro único de quem usa o sistema e assume responsabilidades em OKRs.

    O login é feito pelo e-mail, guardado também em `username` (em minúsculas),
    para aproveitar a autenticação nativa do Django. Contas são criadas pelo
    Administrador (`is_staff`) com uma senha temporária, que deve ser trocada no
    primeiro acesso.

    Os vínculos com empresas definem o que o usuário vê (o Administrador e quem tem
    `ve_todas_empresas` veem tudo) e em quais empresas ele pode ser Owner, Sponsor ou
    responsável.
    """

    username = models.CharField(
        "login",
        max_length=254,
        unique=True,
        error_messages={"unique": "Já existe uma conta com este e-mail."},
    )
    # O nome fica em um único campo, e não em nome + sobrenome.
    first_name = None
    last_name = None
    nome = models.CharField("nome", max_length=150)
    chave_nome = models.CharField(max_length=150, editable=False, db_index=True, default="")
    deve_trocar_senha = models.BooleanField("deve trocar a senha no próximo acesso", default=False)
    ve_todas_empresas = models.BooleanField("vê todas as empresas", default=False)
    empresas = models.ManyToManyField(
        "cadastros.Empresa",
        through="VinculoUsuarioEmpresa",
        related_name="usuarios",
        verbose_name="empresas",
    )

    campos_nao_auditados = frozenset(
        {
            "username",
            "chave_nome",
            "password",
            "last_login",
            "date_joined",
            "is_superuser",
            "deve_trocar_senha",
        }
    )

    class Meta(AbstractUser.Meta):
        verbose_name = "usuário"
        verbose_name_plural = "usuários"

    def __str__(self):
        return self.nome_exibicao

    def clean(self):
        self.nome = espacos_simples(self.nome)
        self.email = (self.email or "").strip().lower()
        self.chave_nome = chave_busca(self.nome)

    def get_full_name(self) -> str:
        return self.nome

    def get_short_name(self) -> str:
        return self.nome.partition(" ")[0]

    @property
    def nome_exibicao(self) -> str:
        return self.nome or self.email or self.username

    @property
    def administrador(self) -> bool:
        return self.is_staff or self.is_superuser

    @property
    def ve_tudo(self) -> bool:
        return self.administrador or self.ve_todas_empresas

    @property
    def desativado(self) -> bool:
        return not self.is_active


class VinculoUsuarioEmpresa(models.Model):
    """Empresa do usuário e o que ele vê nela.

    Os objetivos da empresa toda são sempre visíveis. Com `todas_areas`, também os de
    todas as áreas, inclusive as criadas depois; sem isso, só os das `areas` escolhidas.
    """

    usuario = models.ForeignKey(Usuario, on_delete=models.PROTECT, related_name="vinculos")
    empresa = models.ForeignKey(
        "cadastros.Empresa", on_delete=models.PROTECT, related_name="vinculos"
    )
    todas_areas = models.BooleanField("todas as áreas", default=True)
    areas = models.ManyToManyField("cadastros.Area", related_name="vinculos", blank=True)
    criado_em = models.DateTimeField("vinculado em", auto_now_add=True)

    class Meta:
        verbose_name = "vínculo de usuário com empresa"
        verbose_name_plural = "vínculos de usuários com empresas"
        constraints = [
            models.UniqueConstraint(
                fields=["usuario", "empresa"], name="vinculo_usuario_empresa_unico"
            )
        ]

    def __str__(self):
        return f"{self.usuario} em {self.empresa.sigla}"

    @property
    def acesso(self) -> str:
        if self.todas_areas:
            return "Todas as áreas"
        nomes = sorted(area.nome for area in self.areas.all())
        return ", ".join(nomes) if nomes else "Só objetivos da empresa"
