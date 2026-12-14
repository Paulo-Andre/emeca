(() => {
  const panel = document.querySelector("#wa-progresso");
  const meter = panel.querySelector("progress");
  const status = panel.querySelector("[data-status]");
  const controls = panel.querySelector("[data-controle]");
  const start = document.querySelector("#wa-enfileirar");
  const url = new URL(panel.dataset.url, location.origin);
  url.searchParams.set("wa_session_id", panel.dataset.sessao);

  async function refresh() {
    try {
      const response = await fetch(url, { cache: "no-store" });
      if (!response.ok) throw new Error();
      const data = await response.json();
      if (start) start.hidden = data.estado !== "aguardando";
      controls.hidden = data.estado === "aguardando" || data.estado === "concluída";
      controls.querySelector('[value="pausar"]').hidden = data.estado === "pausada";
      controls.querySelector('[value="retomar"]').hidden = data.estado !== "pausada";
      meter.max = data.total || 1;
      if (data.total || data.estado === "concluída") meter.value = data.total ? data.removidos : 1;
      status.textContent = data.estado === "aguardando" ? "Aguardando confirmação." :
        `Limpeza ${data.estado}. Mensagens e contatos: ${data.removidos} de ${data.total}. Registros locais removidos: ${data.locais}. ${data.aviso}`;
      if (data.estado === "concluída") return;
    } catch {
      status.textContent = "Sem atualização de progresso. Tentando novamente…";
    }
    setTimeout(refresh, 2000);
  }
  refresh();
})();
