(() => {
  "use strict";

  const preview = document.querySelector("[data-highlight-preview]");
  if (!preview) return;

  const title = document.getElementById("id_titulo");
  const description = document.getElementById("id_descricao");
  const category = document.getElementById("id_categoria");
  const imageField = document.getElementById("id_imagem");
  const mode = document.getElementById("id_modo_exibicao");
  const currentImage = preview.dataset.currentImage || "";

  function setImage(url) {
    preview.querySelectorAll("[data-preview-slide]").forEach((slide) => {
      const image = slide.querySelector("[data-preview-image]");
      const placeholder = slide.querySelector("[data-preview-placeholder]");
      if (url) {
        image.src = url;
        image.hidden = false;
        placeholder.hidden = true;
      } else {
        image.removeAttribute("src");
        image.hidden = true;
        placeholder.hidden = false;
      }
    });
  }

  function update() {
    const modoCompleto = mode?.value === "BANNER_COMPLETO";
    const titulo = title?.value.trim() || "Seu título aparecerá aqui";
    const resumo = description?.value.trim() || "";
    const rotulo = category?.selectedOptions[0]?.textContent.trim() || "Categoria";

    preview.querySelectorAll("[data-preview-slide]").forEach((slide) => {
      slide.classList.toggle("is-banner", modoCompleto);
      slide.querySelector("[data-preview-title]").textContent = titulo;
      slide.querySelector("[data-preview-description]").textContent = resumo;
      slide.querySelector("[data-preview-description]").hidden = !resumo;
      slide.querySelector("[data-preview-category]").textContent = rotulo;
    });
  }

  imageField?.addEventListener("change", () => {
    const file = imageField.files?.[0];
    if (!file) {
      setImage(currentImage);
      return;
    }
    const reader = new FileReader();
    reader.addEventListener("load", () => setImage(String(reader.result || "")), { once: true });
    reader.addEventListener("error", () => setImage(currentImage), { once: true });
    reader.readAsDataURL(file);
  });
  [title, description, category, mode].forEach((field) => {
    field?.addEventListener("input", update);
    field?.addEventListener("change", update);
  });

  setImage(currentImage);
  update();
})();
