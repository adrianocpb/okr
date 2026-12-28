// Filtros do Painel, de Objetivos e de KRs: aplicam ao escolher e acompanham a navegação.
// Sem JavaScript, o botão Filtrar aplica, e os cards e links do Painel já levam os filtros.
(function () {
  "use strict";

  const CHAVE = "rc-filtros";
  const CHAVE_FOCO = "rc-filtros-foco";
  const formulario = document.querySelector("form[data-filtros]");

  function guardar(chave, valor) {
    try {
      if (valor) sessionStorage.setItem(chave, valor);
      else sessionStorage.removeItem(chave);
    } catch (e) {
      /* armazenamento indisponível: os filtros ficam só na URL */
    }
  }
  function ler(chave) {
    try {
      return sessionStorage.getItem(chave) || "";
    } catch (e) {
      return "";
    }
  }

  if (formulario) {
    guardar(CHAVE, formulario.dataset.filtros);
    formulario.querySelectorAll("[data-sem-js]").forEach(function (el) { el.hidden = true; });
    formulario.addEventListener("change", function (evento) {
      if (evento.target.tagName !== "SELECT") return;
      guardar(CHAVE_FOCO, evento.target.name);
      formulario.requestSubmit();
    });
    // A página recarrega ao filtrar; o foco volta ao campo que a pessoa estava usando.
    const foco = ler(CHAVE_FOCO);
    guardar(CHAVE_FOCO, "");
    const campo = foco && formulario.elements.namedItem(foco);
    if (campo) campo.focus({ preventScroll: true });
  }

  const filtros = ler(CHAVE);
  if (filtros) {
    document.querySelectorAll("a[data-com-filtros]").forEach(function (link) {
      link.search = filtros;
    });
  }
})();
