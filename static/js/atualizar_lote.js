// Tela Atualizar (KRs e iniciativas): destaca e conta as linhas preenchidas e avisa antes de sair da
// página com algo por salvar. Sem JavaScript, o formulário funciona normalmente.
(function () {
  "use strict";

  const form = document.querySelector("[data-lote]");
  if (!form) return;
  const contagem = form.querySelector("[data-lote-contagem]");
  const linhas = Array.from(form.querySelectorAll("[data-linha]"));
  let enviando = false;

  function alterada(linha) {
    return Array.from(linha.querySelectorAll("input:not([type=hidden]), select")).some(function (campo) {
      if (campo.type === "checkbox") return campo.checked !== campo.defaultChecked;
      return campo.value.trim() !== "";
    });
  }

  function atualizar() {
    let total = 0;
    linhas.forEach(function (linha) {
      const mudou = alterada(linha);
      linha.classList.toggle("lote__linha--preenchida", mudou);
      if (mudou) total += 1;
    });
    contagem.textContent = total === 0 ? "" : total + " " + (total === 1 ? form.dataset.um : form.dataset.varios);
    return total;
  }

  form.addEventListener("input", atualizar);
  form.addEventListener("submit", function () {
    enviando = true;
    form.querySelector("button[type=submit]").disabled = true;
  });
  window.addEventListener("pageshow", function () {
    enviando = false;
    form.querySelector("button[type=submit]").disabled = false;
    atualizar();
  });
  window.addEventListener("beforeunload", function (evento) {
    if (!enviando && atualizar() > 0) evento.preventDefault();
  });
  atualizar();
})();
