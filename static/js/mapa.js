// Mapa dos OKRs: abre e fecha os ramos e escolhe até que nível mostrar.
// Sem JavaScript, o mapa inteiro fica aberto.
(function () {
  "use strict";

  const mapa = document.querySelector("[data-mapa]");
  if (!mapa) return;
  const NIVEIS = { empresa: 0, objetivo: 1, kr: 2, iniciativa: 3 };
  const controles = document.querySelector("[data-niveis]");
  const botoes = Array.from(controles.querySelectorAll("[data-nivel]"));
  const itens = Array.from(mapa.querySelectorAll("li[data-tipo]"));

  let nivelAtual = 2;

  function filhos(item) {
    const lista = item.querySelector(":scope > ul");
    return lista ? Array.from(lista.children) : [];
  }

  // O que o botão do nó mostra: os filhos até o nível escolhido ou, se todos estão
  // além dele, os do nível seguinte (ex.: as iniciativas de um KR).
  function aoAbrir(item) {
    const lista = filhos(item);
    const niveis = lista.map(function (filho) { return NIVEIS[filho.dataset.tipo]; });
    const limite = Math.max(nivelAtual, Math.min.apply(null, niveis));
    return lista.filter(function (filho, i) { return niveis[i] <= limite; });
  }

  function sincronizar() {
    itens.forEach(function (item) {
      const lista = item.querySelector(":scope > ul");
      if (!lista) return;
      const aberto = filhos(item).some(function (filho) { return !filho.hidden; });
      lista.hidden = !aberto;
      const botao = item.querySelector(":scope > .mapa__no > [data-alternar]");
      botao.setAttribute("aria-expanded", aberto);
      botao.textContent = aoAbrir(item).length;
    });
  }

  function mostrarAte(nivel) {
    nivelAtual = nivel;
    itens.forEach(function (item) { item.hidden = NIVEIS[item.dataset.tipo] > nivel; });
    botoes.forEach(function (botao) {
      botao.setAttribute("aria-pressed", Number(botao.dataset.nivel) === nivel);
    });
    sincronizar();
  }

  mapa.addEventListener("click", function (evento) {
    const botao = evento.target.closest("[data-alternar]");
    if (!botao) return;
    const abrir = botao.getAttribute("aria-expanded") !== "true";
    const item = botao.closest("li");
    filhos(item).forEach(function (filho) { filho.hidden = true; });
    if (abrir) aoAbrir(item).forEach(function (filho) { filho.hidden = false; });
    // Depois de mexer em um ramo, nenhum nível descreve mais o mapa inteiro.
    botoes.forEach(function (b) { b.setAttribute("aria-pressed", "false"); });
    sincronizar();
  });
  botoes.forEach(function (botao) {
    botao.addEventListener("click", function () { mostrarAte(Number(botao.dataset.nivel)); });
  });

  mapa.querySelectorAll("[data-alternar]").forEach(function (botao) { botao.hidden = false; });
  controles.hidden = false;
  mostrarAte(2);
})();
