// Ordena tabelas marcadas com data-ordenavel ao clicar no título da coluna.
// A célula pode trazer data-ordem (ex.: data ISO); sem ele, vale o texto. Valores
// vazios ficam sempre no fim. Sem JavaScript, a tabela segue na ordem do servidor.
(function () {
  "use strict";

  function chave(linha, coluna) {
    const celula = linha.cells[coluna];
    return (celula.dataset.ordem !== undefined ? celula.dataset.ordem : celula.textContent).trim();
  }

  function ordenar(tabela, titulo) {
    const coluna = titulo.cellIndex;
    const sentido = titulo.getAttribute("aria-sort") === "ascending" ? -1 : 1;
    const corpo = tabela.tBodies[0];
    const linhas = Array.from(corpo.rows).sort(function (a, b) {
      const x = chave(a, coluna);
      const y = chave(b, coluna);
      if (!x || !y) return (x ? 0 : 1) - (y ? 0 : 1);
      return sentido * x.localeCompare(y, "pt-BR", { numeric: true, sensitivity: "base" });
    });
    linhas.forEach(function (linha) {
      corpo.appendChild(linha);
    });
    tabela.querySelectorAll("th[aria-sort]").forEach(function (outro) {
      outro.removeAttribute("aria-sort");
    });
    titulo.setAttribute("aria-sort", sentido === 1 ? "ascending" : "descending");
  }

  document.querySelectorAll("table[data-ordenavel]").forEach(function (tabela) {
    if (tabela.tBodies[0].rows.length < 2) return;
    tabela.querySelectorAll("th[data-ordenar]").forEach(function (titulo) {
      const botao = document.createElement("button");
      botao.type = "button";
      botao.className = "ordenar";
      botao.title = "Ordenar por " + titulo.textContent.toLowerCase();
      botao.textContent = titulo.textContent;
      titulo.textContent = "";
      titulo.appendChild(botao);
      botao.addEventListener("click", function () {
        ordenar(tabela, titulo);
      });
    });
  });
})();
