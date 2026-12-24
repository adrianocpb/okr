// Formulário de KR: mostra apenas os campos usados pelo tipo de medição escolhido e,
// na manutenção, apenas os limites usados pela regra.
// Sem JavaScript, todos os campos aparecem e o servidor descarta os que não se aplicam.
(function () {
  "use strict";

  const formulario = document.querySelector("[data-formulario-kr]");
  if (!formulario) return;

  const LIMITES_DA_REGRA = {
    limite_inferior: ["manter_acima", "manter_entre"],
    limite_superior: ["manter_abaixo", "manter_entre"],
  };
  const opcoes = formulario.querySelectorAll('input[name="tipo_medicao"], input[name="regra_manutencao"]');
  const blocos = formulario.querySelectorAll(".campo[data-tipos]");

  function marcado(nome) {
    const opcao = formulario.querySelector('input[name="' + nome + '"]:checked');
    return opcao ? opcao.value : null;
  }

  function atualizar() {
    const tipo = marcado("tipo_medicao");
    const regra = marcado("regra_manutencao");
    blocos.forEach(function (bloco) {
      const tipos = bloco.dataset.tipos.split(" ");
      const entrada = bloco.querySelector("input");
      const regras = entrada && LIMITES_DA_REGRA[entrada.name];
      bloco.hidden = !tipo || !tipos.includes(tipo) || Boolean(regras && !regras.includes(regra));
    });
  }

  opcoes.forEach(function (opcao) {
    opcao.addEventListener("change", atualizar);
  });
  atualizar();
})();
