(() => {
  const form = document.getElementById("ficha");
  const nav = form.querySelector(".ficha-nav");
  const steps = [...nav.querySelectorAll("[data-etapa]")];
  const sections = [...form.querySelectorAll("[data-grupo]")];
  const back = form.querySelector("#voltar-etapa");
  const next = form.querySelector("#proxima-etapa");
  const save = form.querySelector("[type=submit]");
  const review = form.querySelector("#revisar-ficha");
  const status = form.querySelector("#situacao-etapa");
  let active = 0;
  let all = !!form.querySelector('[role="alert"]');

  function show(index, focus = true) {
    active = index;
    sections.forEach(card => { card.hidden = !all && Number(card.dataset.grupo) !== index; });
    steps.forEach((step, i) => {
      if (i === index && !all) step.setAttribute("aria-current", "step");
      else step.removeAttribute("aria-current");
    });
    status.textContent = all ? "Ficha completa" : "Etapa " + (index + 1) + " de " + steps.length;
    review.textContent = all ? "Voltar às etapas" : "Ver ficha completa";
    back.hidden = all || !index;
    next.hidden = all || index === steps.length - 1;
    save.hidden = !next.hidden;
    if (focus) {
      status.focus({preventScroll: true});
      nav.scrollIntoView({block: "start"});
    }
  }
  steps.forEach((step, index) => step.addEventListener("click", () => {
    all = false;
    show(index);
  }));
  back.addEventListener("click", () => show(active - 1));
  next.addEventListener("click", () => {
    for (const field of form.querySelectorAll("section:not([hidden]) :is(input,select,textarea)")) {
      if (!field.reportValidity()) return;
    }
    show(active + 1);
  });
  review.addEventListener("click", () => { all = !all; show(active); });
  form.addEventListener("invalid", event => {
    const section = event.target.closest("[data-grupo]");
    if (section?.hidden) show(Number(section.dataset.grupo));
  }, true);
  form.addEventListener("submit", event => {
    if (!save.hidden) return;
    event.preventDefault();
    form.removeAttribute("aria-busy");
    next.click();
  });
  nav.hidden = false;
  show(0, false);
})();
