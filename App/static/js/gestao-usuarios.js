(() => {
  const dialog = document.getElementById("conta-dialog");
  if (!dialog) return;
  const form = document.getElementById("conta-form");
  const fields = form.elements;
  const profiles = JSON.parse(document.getElementById("perfis-usuarios").textContent);
  const permissions = [...form.querySelectorAll('[name="perfis"]')];
  const copy = document.getElementById("copiar-senha");
  const feedback = document.getElementById("senha-status");
  const eye = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true"><path d="M2 12s4-6 10-6 10 6 10 6-4 6-10 6-10-6-10-6Z"/><circle cx="12" cy="12" r="2.5"/></svg>';
  const eyeOff = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true"><path d="M3 3l18 18M9 6.5c1-.3 2-.5 3-.5 6 0 10 6 10 6a17 17 0 0 1-3 3.2M6 7.7A18 18 0 0 0 2 12s4 6 10 6c1.4 0 2.7-.3 3.8-.8"/></svg>';
  const actions = {
    novo: ["Novo usuário", ["identidade", "acessos", "senha"]],
    editar: ["Editar conta e acessos", ["identidade", "acessos"]],
    senha: ["Redefinir senha", ["senha"]],
    estado: ["Alterar situação", []],
    excluir: ["Excluir conta", ["excluir"]],
    perfil: ["Criar perfil reutilizável", ["perfil-personalizado", "acessos"]],
  };

  const confirmacao = form.querySelector(".users-confirm");
  const emailCompleto = document.getElementById("conta-email-completo");
  const privilegiados = new Set(["administracao", "usuarios"]);
  let modulosAtuais = [];
  let validadeTimer;

  function atualizarEmail() {
    emailCompleto.textContent = fields.email.value;
    emailCompleto.hidden = fields.email.value.length < 36;
  }

  function atualizarConfirmacao() {
    clearTimeout(validadeTimer);
    const acao = fields.acao.value;
    const aumento = permissions.some(input =>
      input.checked && privilegiados.has(input.value) && !modulosAtuais.includes(input.value)
    );
    const critica = ["novo", "senha", "estado", "excluir"].includes(acao) ||
      (["editar", "perfil"].includes(acao) && aumento);
    const falta = Number(dialog.dataset.reauthAte) * 1000 - Date.now();
    const solicitar = critica && falta <= 0;
    confirmacao.hidden = confirmacao.disabled = !solicitar;
    if (critica && falta > 0) validadeTimer = setTimeout(atualizarConfirmacao, falta + 100);
  }

  function markModules(modules) {
    permissions.forEach(input => { input.checked = modules.includes(input.value); });
    atualizarConfirmacao();
  }

  function setEye(button, visible) {
    document.getElementById(button.dataset.eye).type = visible ? "text" : "password";
    button.setAttribute("aria-pressed", String(visible));
    button.setAttribute("aria-label", visible ? "Ocultar senha" : button.dataset.label);
    button.innerHTML = visible ? eyeOff : eye;
  }

  function open(action, item = {}, active = "") {
    form.reset();
    feedback.textContent = "";
    copy.disabled = true;
    fields.acao.value = action;
    fields.usuario_id.value = item.id ?? "";
    fields.ativo.value = active;
    for (const name of ["username", "first_name", "last_name", "email", "perfil"]) {
      fields[name].value = item[name] ?? "";
    }
    atualizarEmail();
    modulosAtuais = item.modulos ?? [];
    markModules(modulosAtuais);
    const [label, sections] = actions[action];
    form.querySelectorAll("[data-fields]").forEach(section => {
      section.hidden = section.disabled = !sections.includes(section.dataset.fields);
    });
    document.getElementById("selecionar-perfil").hidden = action === "perfil";
    document.getElementById("conta-titulo").textContent =
      action === "estado" ? (active === "1" ? "Ativar conta" : "Desativar conta") : label;
    document.getElementById("conta-contexto").textContent = item.username ? "Conta: @" + item.username : "";
    document.getElementById("salvar-conta").textContent = action === "excluir" ? "Excluir conta" : action === "estado" ? "Confirmar" : "Salvar";
    dialog.showModal();
    form.querySelector(".users-scroll").scrollTop = 0;
  }

  for (const button of form.querySelectorAll("[data-eye]")) {
    button.dataset.label = button.getAttribute("aria-label");
    setEye(button, false);
    button.addEventListener("click", () => setEye(button, button.getAttribute("aria-pressed") !== "true"));
  }
  form.querySelectorAll("[data-close]").forEach(button => button.addEventListener("click", () => dialog.close()));
  dialog.addEventListener("close", () => {
    clearTimeout(validadeTimer);
    form.reset();
    form.querySelectorAll("[data-eye]").forEach(button => setEye(button, false));
  });
  document.getElementById("novo-usuario").addEventListener("click", () => open("novo"));
  document.getElementById("novo-perfil").addEventListener("click", () => open("perfil"));
  document.querySelectorAll("[data-action][data-user]").forEach(button => {
    button.addEventListener("click", () => {
      const item = JSON.parse(document.getElementById("conta-" + button.dataset.user).textContent);
      button.closest("details").open = false;
      open(button.dataset.action, item, button.dataset.ativo ?? "");
    });
  });
  const available = permissions.map(input => input.value);
  [...fields.perfil.options].forEach(option => {
    if (profiles[option.value]?.modulos.some(module => !available.includes(module))) option.disabled = true;
  });
  fields.perfil.addEventListener("change", () => markModules(profiles[fields.perfil.value]?.modulos ?? []));
  permissions.forEach(input => input.addEventListener("change", () => {
    fields.perfil.value = "";
    atualizarConfirmacao();
  }));
  fields.email.addEventListener("input", atualizarEmail);
  form.querySelectorAll("[data-modulos]").forEach(button => button.addEventListener("click", () => {
    markModules(button.dataset.modulos === "1" ? available : []);
    fields.perfil.value = "";
  }));

  document.getElementById("senha-temporaria").addEventListener("click", () => {
    const values = crypto.getRandomValues(new Uint8Array(18));
    const password = "Aa7!" + Array.from(values, value => value.toString(16).padStart(2, "0")).join("");
    fields.password1.value = password;
    fields.password2.value = password;
    fields.exigir_troca.checked = true;
    copy.disabled = false;
    feedback.textContent = "Senha temporária gerada. Copie antes de salvar.";
  });
  fields.password1.addEventListener("input", () => { copy.disabled = true; });
  copy.addEventListener("click", async () => {
    try {
      await navigator.clipboard.writeText(fields.password1.value);
      feedback.textContent = "Senha temporária copiada.";
    } catch {
      setEye(form.querySelector('[data-eye="conta-password1"]'), true);
      fields.password1.select();
      feedback.textContent = "Senha selecionada. Use o atalho de copiar.";
    }
  });
  if (document.querySelector("[data-open-new]")?.dataset.openNew === "1") open("novo");
})();
