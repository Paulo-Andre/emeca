from io import BytesIO
from pathlib import Path
import re
import unittest

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.contrib.staticfiles.testing import StaticLiveServerTestCase
from django.urls import reverse
from PIL import Image

from .models import AlbumGaleria, ConfiguracaoSite, DestaqueHome, Noticia

try:
    from playwright.sync_api import expect, sync_playwright
except ImportError:
    expect = None
    sync_playwright = None


@unittest.skipUnless(sync_playwright, "Requer Playwright no workflow de navegador")
class DestaqueCarrosselBrowserTests(StaticLiveServerTestCase):
    def setUp(self):
        user = get_user_model().objects.create_superuser(
            username="qa_carrossel_destaque",
            password="SenhaSinteticaSegura!2026",
        )
        self.client.force_login(user)

    @staticmethod
    def imagem_sintetica():
        buffer = BytesIO()
        Image.new("RGB", (1200, 600), "#2d6388").save(buffer, format="JPEG")
        return buffer.getvalue()

    def test_previa_responsiva_modifica_modo_sem_cortar_banner(self):
        Path("qa_screens").mkdir(exist_ok=True)
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(headless=True, args=["--no-sandbox"])
            context = browser.new_context(viewport={"width": 1366, "height": 900})
            context.add_init_script("window.lucide = {createIcons: () => {}};")
            context.route("https://**/*", lambda route: route.abort())
            context.add_cookies([{
                "name": settings.SESSION_COOKIE_NAME,
                "value": self.client.cookies[settings.SESSION_COOKIE_NAME].value,
                "url": self.live_server_url,
            }])
            page = context.new_page()
            errors = []
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.goto(self.live_server_url + reverse("site_publico:gestao_conteudo_novo", args=["carrossel"]))

            self.assertTrue(page.get_by_label("Modo de exibição").is_visible())
            self.assertIn("1920", page.locator("#id_imagem").evaluate("e => e.parentElement.innerText"))
            page.locator("#id_titulo").fill("Destaque fictício")
            page.locator("#id_descricao").fill("Resumo para a prévia")
            page.locator("#id_categoria").select_option("COMUNICADO")
            page.locator("#id_imagem").set_input_files({
                "name": "banner-teste.jpg",
                "mimeType": "image/jpeg",
                "buffer": self.imagem_sintetica(),
            })
            expect(page.locator('[data-preview-slide="desktop"] img')).to_have_js_property(
                "naturalWidth", 1200
            )

            desktop = page.locator('[data-preview-slide="desktop"]')
            mobile = page.locator('[data-preview-slide="mobile"]')
            self.assertIn("Destaque fictício", desktop.inner_text())
            self.assertIn("Resumo para a prévia", mobile.inner_text())
            self.assertTrue(desktop.locator("img").is_visible())
            self.assertTrue(mobile.locator("img").is_visible())
            page.screenshot(path="qa_screens/destaque-admin-desktop.png", full_page=True)

            page.locator("#id_modo_exibicao").select_option("BANNER_COMPLETO")
            self.assertNotIn("Destaque fictício", desktop.inner_text())
            self.assertEqual(desktop.locator(".highlight-preview-copy").evaluate("e => getComputedStyle(e).display"), "none")
            self.assertEqual(desktop.locator("img").evaluate("e => getComputedStyle(e).objectFit"), "contain")
            box = desktop.locator("img").bounding_box()
            self.assertAlmostEqual(box["width"] / box["height"], 2, delta=0.03)
            page.screenshot(path="qa_screens/destaque-banner-admin-desktop.png", full_page=True)

            page.set_viewport_size({"width": 390, "height": 844})
            self.assertLessEqual(page.locator("body").evaluate("e => e.scrollWidth"), 390)
            self.assertEqual(mobile.locator("img").evaluate("e => getComputedStyle(e).objectFit"), "contain")
            page.screenshot(path="qa_screens/destaque-admin-celular.png", full_page=True)
            self.assertEqual(errors, [])
            browser.close()

    def test_banner_publico_oculta_sobreposicao_e_tem_transicao(self):
        Path("qa_screens").mkdir(exist_ok=True)
        DestaqueHome.objects.create(
            titulo="Banner fictício",
            descricao="Descrição duplicada não aparece",
            categoria="COMUNICADO",
            imagem=SimpleUploadedFile("banner.jpg", self.imagem_sintetica(), content_type="image/jpeg"),
            modo_exibicao="BANNER_COMPLETO",
        )
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(headless=True, args=["--no-sandbox"])
            page = browser.new_page(viewport={"width": 390, "height": 844})
            page.add_init_script("window.lucide = {createIcons: () => {}};")
            page.goto(self.live_server_url + reverse("site_publico:home"))
            banner = page.locator('[data-slide-mode="BANNER_COMPLETO"]')
            self.assertTrue(banner.is_visible())
            self.assertFalse(banner.locator(".hero-slide__content").count())
            self.assertEqual(banner.locator("img").evaluate("e => getComputedStyle(e).objectFit"), "contain")
            transition = banner.evaluate("e => getComputedStyle(e).transitionDuration")
            self.assertIn("0.42s", transition)
            page.screenshot(path="qa_screens/destaque-banner-celular.png", full_page=True)
            browser.close()

    def test_proximo_slide_fica_visivel_imediatamente_com_fade(self):
        for titulo in ("Primeiro destaque fictício", "Segundo destaque fictício"):
            DestaqueHome.objects.create(
                titulo=titulo,
                categoria="COMUNICADO",
                imagem=SimpleUploadedFile(
                    f"{titulo[:7]}.jpg",
                    self.imagem_sintetica(),
                    content_type="image/jpeg",
                ),
            )
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(headless=True, args=["--no-sandbox"])
            page = browser.new_page(viewport={"width": 1366, "height": 768})
            page.add_init_script("window.lucide = {createIcons: () => {}};")
            page.goto(self.live_server_url + reverse("site_publico:home"))
            slides = page.locator("[data-slide]")
            self.assertGreaterEqual(slides.count(), 2)
            page.locator("[data-carousel-next]").click()
            self.assertTrue(slides.nth(1).is_visible())
            self.assertIn("is-active", slides.nth(1).get_attribute("class"))
            browser.close()

    def _criar_dois_destaques(self, intervalo=2):
        config, _ = ConfiguracaoSite.objects.get_or_create(pk=1)
        config.intervalo_carrossel_segundos = intervalo
        config.save(update_fields=["intervalo_carrossel_segundos"])
        DestaqueHome.objects.update(ativo=False)
        Noticia.objects.update(ativo=False)
        AlbumGaleria.objects.update(ativo=False)
        DestaqueHome.objects.create(titulo="Destaque automático 1", categoria="COMUNICADO")
        DestaqueHome.objects.create(titulo="Destaque automático 2", categoria="EVENTO")

    def test_reproducao_automatica_pausa_mouse_e_controle_reproduzir(self):
        self._criar_dois_destaques()
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(headless=True, args=["--no-sandbox"])
            page = browser.new_page(viewport={"width": 1366, "height": 768})
            page.add_init_script("window.lucide = {createIcons: () => {}};")
            page.goto(self.live_server_url + reverse("site_publico:home"))
            slides = page.locator("[data-slide]")
            play = page.locator("[data-carousel-play]")
            self.assertEqual(page.locator("[data-carousel]").get_attribute("data-carousel-interval-ms"), "2000")
            self.assertEqual(play.get_attribute("aria-label"), "Pausar destaques")
            self.assertEqual(play.get_attribute("aria-pressed"), "true")

            expect(slides.nth(1)).to_have_class(re.compile("is-active"), timeout=3500)
            expect(slides.nth(0)).to_have_class(re.compile("is-active"), timeout=3500)
            play.click()
            self.assertEqual(play.get_attribute("aria-label"), "Reproduzir destaques")
            paused_index = 1 if "is-active" in slides.nth(1).get_attribute("class") else 0
            page.wait_for_timeout(2200)
            self.assertIn("is-active", slides.nth(paused_index).get_attribute("class"))

            page.locator("[data-carousel]").hover()
            play.click()
            self.assertEqual(play.get_attribute("aria-label"), "Pausar destaques")
            hovered_index = 1 if "is-active" in slides.nth(1).get_attribute("class") else 0
            page.wait_for_timeout(2200)
            self.assertIn("is-active", slides.nth(hovered_index).get_attribute("class"))
            page.mouse.move(0, 0)
            expect(slides.nth(1 - hovered_index)).to_have_class(re.compile("is-active"), timeout=3500)

            browser.close()

    def test_movimento_reduzido_desativa_auto_e_toque_permite_arrastar(self):
        self._criar_dois_destaques()
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(headless=True, args=["--no-sandbox"])
            context = browser.new_context(
                viewport={"width": 390, "height": 844},
                reduced_motion="reduce",
                has_touch=True,
            )
            context.add_init_script("window.lucide = {createIcons: () => {}};")
            page = context.new_page()
            page.goto(self.live_server_url + reverse("site_publico:home"))
            slides = page.locator("[data-slide]")
            play = page.locator("[data-carousel-play]")
            self.assertEqual(play.get_attribute("aria-label"), "Reproduzir destaques")
            page.wait_for_timeout(2200)
            self.assertIn("is-active", slides.nth(0).get_attribute("class"))

            page.locator('[data-carousel-dot="1"]').click()
            self.assertIn("is-active", slides.nth(1).get_attribute("class"))
            page.locator('[data-carousel-dot="0"]').click()
            self.assertIn("is-active", slides.nth(0).get_attribute("class"))

            page.locator("[data-carousel]").evaluate("""el => {
              el.dispatchEvent(new PointerEvent('pointerdown', {
                bubbles: true, pointerType: 'touch', pointerId: 1, clientX: 300
              }));
              el.dispatchEvent(new PointerEvent('pointerup', {
                bubbles: true, pointerType: 'touch', pointerId: 1, clientX: 180
              }));
            }""")
            self.assertIn("is-active", slides.nth(1).get_attribute("class"))
            duration = slides.nth(1).evaluate("e => getComputedStyle(e).transitionDuration")
            self.assertLessEqual(float(duration.removesuffix("s")), 0.001)
            browser.close()

    def test_intervalo_configuravel_aparece_no_painel_carrossel(self):
        browser = None
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(headless=True, args=["--no-sandbox"])
            context = browser.new_context(viewport={"width": 1366, "height": 900})
            context.add_cookies([{
                "name": settings.SESSION_COOKIE_NAME,
                "value": self.client.cookies[settings.SESSION_COOKIE_NAME].value,
                "url": self.live_server_url,
            }])
            page = context.new_page()
            page.add_init_script("window.lucide = {createIcons: () => {}};")
            page.goto(self.live_server_url + reverse("site_publico:gestao_inicio"))
            page.locator('[data-home-tab-target="topo"]').click()
            campo = page.get_by_label("Intervalo de reprodução do carrossel (segundos)")
            self.assertTrue(campo.is_visible())
            self.assertEqual(campo.input_value(), "5")
            self.assertIn("2 e 60 segundos", page.locator(".home-editor-panel.is-active").inner_text())
            Path("qa_screens").mkdir(exist_ok=True)
            page.screenshot(path="qa_screens/carrossel-configuracao-desktop.png", full_page=True)
            page.set_viewport_size({"width": 390, "height": 844})
            page.screenshot(path="qa_screens/carrossel-configuracao-celular.png", full_page=True)
            browser.close()

    def test_sem_destaques_exibe_uma_apresentacao_estatica_sem_controles(self):
        DestaqueHome.objects.update(ativo=False)
        Noticia.objects.update(ativo=False)
        AlbumGaleria.objects.update(ativo=False)
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(headless=True, args=["--no-sandbox"])
            page = browser.new_page(viewport={"width": 1366, "height": 768})
            page.add_init_script("window.lucide = {createIcons: () => {}};")
            page.goto(self.live_server_url + reverse("site_publico:home"))
            slides = page.locator("[data-slide]")
            self.assertEqual(slides.count(), 1)
            self.assertFalse(page.locator(".carousel-tools").is_visible())
            self.assertIn("is-active", slides.first.get_attribute("class"))
            browser.close()

