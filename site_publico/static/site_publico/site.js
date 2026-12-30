(() => {
  "use strict";

  const menuButton = document.querySelector(".mobile-menu-button");
  const nav = document.getElementById("menu-principal");
  const more = document.querySelector(".site-nav-more");

  const closeMenu = () => {
    nav?.classList.remove("is-open");
    menuButton?.setAttribute("aria-expanded", "false");
  };

  menuButton?.addEventListener("click", () => {
    const aberto = menuButton.getAttribute("aria-expanded") === "true";
    menuButton.setAttribute("aria-expanded", String(!aberto));
    nav?.classList.toggle("is-open", !aberto);
  });

  nav?.querySelectorAll("a").forEach((link) => {
    link.addEventListener("click", closeMenu);
  });

  document.addEventListener("click", (event) => {
    if (more?.open && !more.contains(event.target)) {
      more.removeAttribute("open");
    }
  });

  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape") {
      if (more?.open) {
        more.open = false;
        more.querySelector("summary")?.focus();
      } else if (nav?.classList.contains("is-open")) {
        closeMenu();
        menuButton?.focus();
      }
    }
  });

  const carousel = document.querySelector("[data-carousel]");
  if (carousel) {
    const slides = [...carousel.querySelectorAll("[data-slide]")];
    const dots = [...carousel.querySelectorAll("[data-carousel-dot]")];
    const prev = carousel.querySelector("[data-carousel-prev]");
    const next = carousel.querySelector("[data-carousel-next]");
    const play = carousel.querySelector("[data-carousel-play]");
    const tools = carousel.querySelector(".carousel-tools");
    const intervalMs = Math.max(2000, Math.min(60000, Number(carousel.dataset.carouselIntervalMs) || 5000));
    let playing = slides.length > 1 && !window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    let hovered = false;
    let index = 0;
    let timer = null;
    let touchStartX = null;

    if (slides.length <= 1 && tools) tools.hidden = true;

    function show(target) {
      if (!slides.length) return;
      index = (target + slides.length) % slides.length;
      slides.forEach((slide, i) => {
        const active = i === index;
        slide.classList.toggle("is-active", active);
        slide.inert = !active;
        slide.setAttribute("aria-hidden", active ? "false" : "true");
      });
      dots.forEach((dot, i) => {
        dot.classList.toggle("active", i === index);
        dot.setAttribute("aria-current", i === index ? "true" : "false");
      });
    }

    function stop() {
      if (timer) window.clearInterval(timer);
      timer = null;
    }

    function start() {
      stop();
      if (playing && !hovered && slides.length > 1) {
        timer = window.setInterval(() => show(index + 1), intervalMs);
      }
    }

    function updatePlayButton() {
      if (!play) return;
      const label = playing ? "Pausar destaques" : "Reproduzir destaques";
      const assistiveLabel = play.querySelector(".sr-only");
      const icon = play.querySelector("[data-lucide]");
      if (assistiveLabel) assistiveLabel.textContent = label;
      if (icon) icon.setAttribute("data-lucide", playing ? "pause" : "play");
      play.setAttribute("aria-pressed", String(playing));
      play.setAttribute("aria-label", label);
      play.setAttribute("title", label);
      if (icon && window.lucide?.createIcons) window.lucide.createIcons();
    }

    prev?.addEventListener("click", () => { show(index - 1); start(); });
    next?.addEventListener("click", () => { show(index + 1); start(); });
    dots.forEach((dot, i) => dot.addEventListener("click", () => { show(i); start(); }));

    if (play) {
      if (slides.length < 2) play.hidden = true;
      play.addEventListener("click", () => {
        playing = !playing;
        updatePlayButton();
        start();
      });
    }
    carousel.addEventListener("mouseenter", () => { hovered = true; stop(); });
    carousel.addEventListener("mouseleave", () => { hovered = false; start(); });

    carousel.addEventListener("pointerdown", (event) => {
      if (event.pointerType !== "touch") return;
      touchStartX = event.clientX;
      stop();
    }, { passive: true });

    carousel.addEventListener("pointerup", (event) => {
      if (event.pointerType !== "touch" || touchStartX === null) return;
      const delta = event.clientX - touchStartX;
      touchStartX = null;
      if (Math.abs(delta) > 45) show(delta > 0 ? index - 1 : index + 1);
      start();
    }, { passive: true });

    carousel.addEventListener("pointercancel", (event) => {
      if (event.pointerType !== "touch") return;
      touchStartX = null;
      start();
    }, { passive: true });

    show(0);
    updatePlayButton();
    start();
  }


  const cpfInputs = document.querySelectorAll("[data-cpf-mask='true']");

  const formatCpf = (value) => {
    const digits = String(value || "").replace(/\D/g, "").slice(0, 11);
    if (digits.length <= 3) return digits;
    if (digits.length <= 6) return `${digits.slice(0, 3)}.${digits.slice(3)}`;
    if (digits.length <= 9) {
      return `${digits.slice(0, 3)}.${digits.slice(3, 6)}.${digits.slice(6)}`;
    }
    return `${digits.slice(0, 3)}.${digits.slice(3, 6)}.${digits.slice(6, 9)}-${digits.slice(9)}`;
  };

  cpfInputs.forEach((input) => {
    const applyMask = () => {
      input.value = formatCpf(input.value);
    };

    input.addEventListener("input", applyMask);
    input.addEventListener("blur", applyMask);
    applyMask();
  });

  const photoButtons = [...document.querySelectorAll("[data-photo-viewer]")];
  if (photoButtons.length) {
    const dialog = document.createElement("dialog");
    dialog.className = "photo-viewer-dialog";
    dialog.setAttribute("aria-label", "Visualização de fotografias");
    dialog.innerHTML = `
      <div class="photo-viewer__bar">
        <p class="photo-viewer__caption" data-photo-caption aria-live="polite"></p>
        <button class="photo-viewer__close" type="button" data-photo-close aria-label="Fechar fotografia">
          <i data-lucide="x" aria-hidden="true"></i>
        </button>
      </div>
      <div class="photo-viewer__stage">
        <button class="photo-viewer__step" type="button" data-photo-previous aria-label="Fotografia anterior">
          <i data-lucide="chevron-left" aria-hidden="true"></i>
        </button>
        <img class="photo-viewer__image" data-photo-image alt="">
        <button class="photo-viewer__step" type="button" data-photo-next aria-label="Próxima fotografia">
          <i data-lucide="chevron-right" aria-hidden="true"></i>
        </button>
      </div>
      <p class="photo-viewer__position" data-photo-position aria-live="polite"></p>`;
    document.body.append(dialog);

    let currentPhoto = 0;
    const image = dialog.querySelector("[data-photo-image]");
    const caption = dialog.querySelector("[data-photo-caption]");
    const position = dialog.querySelector("[data-photo-position]");
    const previous = dialog.querySelector("[data-photo-previous]");
    const next = dialog.querySelector("[data-photo-next]");

    function showPhoto(index) {
      currentPhoto = (index + photoButtons.length) % photoButtons.length;
      const button = photoButtons[currentPhoto];
      image.src = button.dataset.photoViewer || "";
      image.alt = button.dataset.photoCaption || "Fotografia da escola";
      caption.textContent = button.dataset.photoCaption || "";
      position.textContent = `${currentPhoto + 1} de ${photoButtons.length}`;
      previous.hidden = photoButtons.length < 2;
      next.hidden = photoButtons.length < 2;
    }

    photoButtons.forEach((button, index) => button.addEventListener("click", () => {
      showPhoto(index);
      dialog.showModal();
      dialog.querySelector("[data-photo-close]").focus();
    }));
    dialog.querySelector("[data-photo-close]").addEventListener("click", () => dialog.close());
    previous.addEventListener("click", () => showPhoto(currentPhoto - 1));
    next.addEventListener("click", () => showPhoto(currentPhoto + 1));
    dialog.addEventListener("click", (event) => {
      if (event.target === dialog) dialog.close();
    });
    dialog.addEventListener("keydown", (event) => {
      if (event.key === "ArrowLeft" && photoButtons.length > 1) showPhoto(currentPhoto - 1);
      if (event.key === "ArrowRight" && photoButtons.length > 1) showPhoto(currentPhoto + 1);
    });
    if (window.lucide) window.lucide.createIcons();
  }

  if (window.lucide) window.lucide.createIcons();
})();
