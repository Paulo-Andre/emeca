(() => {
  const panel = document.querySelector("main.guard");
  if (!panel) return;
  let timer;
  let busy = false;
  function schedule() {
    clearTimeout(timer);
    if (document.hidden) return;
    const interval = Number(panel.querySelector("[data-interval]")?.dataset.interval);
    timer = setTimeout(update, interval === 90 ? 90000 : 30000);
  }
  async function update() {
    if (busy || document.hidden) return;
    busy = true;
    const controller = new AbortController();
    const deadline = setTimeout(() => controller.abort(), 8000);
    try {
      const res = await fetch(location.pathname, {
        cache: "no-store", redirect: "error", signal: controller.signal
      });
      if (!res.ok) throw new Error();
      const doc = new DOMParser().parseFromString(await res.text(), "text/html");
      const next = doc.querySelector("main.guard");
      if (!next) throw new Error();
      const details = panel.querySelector("details");
      const focus = panel.contains(document.activeElement) ? document.activeElement.tagName : "";
      if (details?.open && next.querySelector("details")) next.querySelector("details").open = true;
      panel.replaceChildren(...next.children);
      if (focus === "SUMMARY" || focus === "A") panel.querySelector(focus)?.focus({preventScroll:true});
    } catch {
      panel.querySelector("#guardian-stale").hidden = false;
      panel.querySelectorAll("section, .meters, .details").forEach(el => el.remove());
    } finally {
      clearTimeout(deadline);
      busy = false;
      schedule();
    }
  }
  document.addEventListener("visibilitychange", () => document.hidden ? clearTimeout(timer) : update());
  schedule();
})();
