(() => {
  "use strict";
  document.querySelectorAll("form[data-emeca-envio-unico]").forEach(form => {
    form.addEventListener("submit", event => {
      if (form.getAttribute("aria-busy") === "true") {
        event.preventDefault();
      } else if (!event.defaultPrevented) {
        form.setAttribute("aria-busy", "true");
      }
    });
    window.addEventListener("pageshow", () => form.removeAttribute("aria-busy"));
  });

  const sidebar = document.querySelector(".sidebar");
  const toggle = sidebar?.querySelector(".sidebar-toggle");
  const nav = sidebar?.querySelector(".sidebar-nav");
  if (!sidebar || !toggle || !nav) return;
  const preference = "emeca.temaPainel";
  const themeButtons = document.querySelectorAll("button[data-tema]");
  function setTheme(dark) {
    document.documentElement.dataset.tema = dark ? "escuro" : "claro";
    themeButtons.forEach(button => button.setAttribute("aria-pressed", String(dark)));
  }
  function restoreTheme() {
    try { setTheme(localStorage.getItem(preference) === "escuro"); } catch {}
  }
  restoreTheme();
  themeButtons.forEach(button => button.addEventListener("click", () => {
    setTheme(document.documentElement.dataset.tema !== "escuro");
    try { localStorage.setItem(preference, document.documentElement.dataset.tema); } catch {}
  }));
  window.addEventListener("storage", event => {
    if (event.key === preference || event.key === null) restoreTheme();
  });
  window.addEventListener("pageshow", event => { if (event.persisted) restoreTheme(); });

  const mobile = matchMedia("(max-width:1100px)");
  const key = "emeca.sidebar.collapsed";
  const logout = sidebar.querySelector(".sidebar-logout-form");
  if (logout) nav.append(logout);
  let desktopCollapsed = false;
  try { desktopCollapsed = localStorage.getItem(key) === "1"; } catch (_) {}
  let collapsed = mobile.matches || desktopCollapsed;
  sidebar.querySelectorAll(".nav-item,.sidebar-subitem").forEach(item => {
    const label = item.querySelector("span")?.textContent.trim();
    if (label) { item.setAttribute("aria-label", label); item.title = label; }
    if (item.classList.contains("active") && item.tagName === "A") {
      item.setAttribute("aria-current", new URL(item.href).pathname === location.pathname ? "page" : "location");
    }
  });
  function apply() {
    sidebar.classList.toggle("is-collapsed", collapsed);
    toggle.setAttribute("aria-expanded", String(!collapsed));
    toggle.setAttribute("aria-label", collapsed ? "Expandir menu" : "Recolher menu");
    toggle.title = collapsed ? "Expandir menu" : "Recolher menu";
  }
  sidebar.classList.add("emeca-menu-ready");
  apply();
  toggle.addEventListener("click", () => {
    collapsed = !collapsed;
    if (!mobile.matches) {
      desktopCollapsed = collapsed;
      try { localStorage.setItem(key, collapsed ? "1" : "0"); } catch (_) {}
    }
    apply();
  });
  mobile.addEventListener("change", () => {
    collapsed = mobile.matches || desktopCollapsed;
    apply();
  });
  document.addEventListener("keydown", e => {
    if (e.key === "Escape" && mobile.matches && !collapsed) {
      collapsed = true; apply(); toggle.focus();
    }
  });
  document.addEventListener("click", e => {
    if (mobile.matches && !collapsed && !sidebar.contains(e.target)) {
      collapsed = true; apply();
    }
  });
})();
