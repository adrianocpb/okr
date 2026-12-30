// Cadastro de usuário: marcar uma área (ou todas) já marca a empresa dela, que fica presa
// enquanto houver área marcada. Com "Todas as áreas", as áreas não precisam ser escolhidas.
// Sem JavaScript, o servidor inclui a empresa das áreas marcadas.
(function () {
  "use strict";

  const formulario = document.querySelector("[data-formulario-usuario]");
  if (!formulario) return;

  formulario.querySelectorAll("[data-empresa]").forEach(function (bloco) {
    const empresa = bloco.querySelector("[data-marca-empresa]");
    const todas = bloco.querySelector("[data-todas-areas]");
    const areas = Array.from(bloco.querySelectorAll("[data-area]"));

    function atualizar() {
      areas.forEach(function (area) {
        area.disabled = todas.checked;
      });
      const temArea = todas.checked || areas.some(function (area) { return area.checked; });
      if (temArea) empresa.checked = true;
      empresa.disabled = temArea;
      empresa.title = temArea ? "Incluída porque há áreas marcadas" : "";
    }

    bloco.addEventListener("change", atualizar);
    atualizar();
  });
})();
