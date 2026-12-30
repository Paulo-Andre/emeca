from datetime import timedelta
from io import BytesIO
from pathlib import Path
import unittest

from django.core.files.uploadedfile import SimpleUploadedFile
from django.contrib.staticfiles.testing import StaticLiveServerTestCase
from django.urls import reverse
from django.utils import timezone
from PIL import Image

from .models import AlbumGaleria, Evento, FotoGaleria, Noticia, PaginaPublica, Projeto

try:
    from playwright.sync_api import expect, sync_playwright
except ImportError:
    expect = None
    sync_playwright = None


@unittest.skipUnless(sync_playwright, "Requer Chromium instalado pelo workflow de navegador")
class PortalPublicoBrowserTests(StaticLiveServerTestCase):
    @staticmethod
    def imagem_sintetica(cor):
        buffer = BytesIO()
        Image.new("RGB", (640, 480), cor).save(buffer, format="JPEG")
        return SimpleUploadedFile("qa-foto.jpg", buffer.getvalue(), content_type="image/jpeg")

    def test_home_responsiva_menu_paginas_ativas_e_card_compacto(self):
        for chave, nome in PaginaPublica.CHAVES:
            PaginaPublica.objects.update_or_create(
                chave=chave,
                defaults={"nome": nome, "ativa": chave == "matricula"},
            )
        Path("qa_screens").mkdir(exist_ok=True)
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(headless=True, args=["--no-sandbox"])
            page = browser.new_page(viewport={"width": 1366, "height": 900})
            page.add_init_script("window.lucide = {createIcons: () => {}};")
            page.route("**/portal-modern.css**", lambda route: route.abort())
            page.goto(self.live_server_url + reverse("site_publico:home"))
            page.screenshot(path="qa_screens/portal-home-antes-1366.png", full_page=True)

            page.unroute("**/portal-modern.css**")
            page.reload()
            page.screenshot(path="qa_screens/portal-home-depois-1366.png", full_page=True)
            self.assertEqual(
                page.locator(".school-model__mark span").evaluate("element => getComputedStyle(element).color"),
                "rgb(22, 54, 83)",
                "O texto do destaque institucional deve manter contraste legível sobre o fundo claro.",
            )
            self.assertEqual(page.locator(".quick-card").count(), 1)
            card = page.locator(".quick-card")
            self.assertLessEqual(card.bounding_box()["width"], 300)
            self.assertEqual(page.locator('a[href="/contato/"]').count(), 0)
            self.assertEqual(page.locator('a[href="/boletim/"]').count(), 0)

            for width, height in ((360, 780), (390, 844), (430, 932), (768, 1024), (1280, 800), (1920, 1080)):
                page.set_viewport_size({"width": width, "height": height})
                self.assertLessEqual(
                    page.locator("html").evaluate("element => element.scrollWidth"),
                    width,
                    f"rolagem horizontal em {width}px",
                )
                if width <= 1020:
                    menu = page.get_by_role("button", name="Menu")
                    menu.click()
                    self.assertEqual(menu.get_attribute("aria-expanded"), "true")
                    self.assertTrue(page.locator("#menu-principal").is_visible())
                    menu.click()
                page.screenshot(path=f"qa_screens/portal-home-depois-{width}.png", full_page=True)
            browser.close()

    def test_galeria_abre_visualizador_acessivel_com_navegacao(self):
        album = AlbumGaleria.objects.create(titulo="Álbum fictício de teste")
        FotoGaleria.objects.create(album=album, imagem=self.imagem_sintetica("#163653"), legenda="Primeira foto fictícia")
        FotoGaleria.objects.create(album=album, imagem=self.imagem_sintetica("#278d85"), legenda="Segunda foto fictícia")
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(headless=True, args=["--no-sandbox"])
            page = browser.new_page(viewport={"width": 390, "height": 844})
            page.add_init_script("window.lucide = {createIcons: () => {}};")
            page.goto(self.live_server_url + reverse("site_publico:album", args=[album.slug]))
            triggers = page.locator("[data-photo-viewer]")
            self.assertEqual(triggers.count(), 2)
            self.assertEqual(triggers.first.locator("img").get_attribute("loading"), "lazy")
            triggers.first.click()
            dialog = page.get_by_role("dialog", name="Visualização de fotografias")
            expect(dialog).to_be_visible()
            self.assertEqual(dialog.locator("[data-photo-caption]").inner_text(), "Primeira foto fictícia")
            dialog.get_by_role("button", name="Próxima fotografia").click()
            self.assertEqual(dialog.locator("[data-photo-caption]").inner_text(), "Segunda foto fictícia")
            dialog.get_by_role("button", name="Fechar fotografia").click()
            expect(dialog).not_to_be_visible()
            browser.close()

    def test_home_tem_nome_acessivel_e_contraste_dos_accentos(self):
        Projeto.objects.create(
            titulo="Projeto sintético acessível",
            conteudo="Conteúdo de teste sem dados reais.",
            ativo=True,
            destaque=True,
        )
        Noticia.objects.create(
            titulo="Notícia sintética acessível",
            conteudo="Conteúdo de teste sem dados reais.",
            publicado_em=timezone.now(),
            ativo=True,
        )
        Evento.objects.create(titulo="Evento sintético acessível", inicio=timezone.now() + timedelta(days=1))
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(headless=True, args=["--no-sandbox"])
            page = browser.new_page(viewport={"width": 390, "height": 844})
            page.add_init_script("window.lucide = {createIcons: () => {}};")
            page.goto(self.live_server_url + reverse("site_publico:home"))
            expect(page.get_by_role("link", name="E. M. Egídio Cordeiro Aquino")).to_be_visible()
            self.assertEqual(
                page.locator(".school-model__intro .section-kicker").evaluate("element => getComputedStyle(element).color"),
                "rgb(23, 107, 101)",
            )
            self.assertEqual(
                page.locator(".event-row time span").first.evaluate("element => getComputedStyle(element).color"),
                "rgb(22, 54, 83)",
            )
            links = page.locator(".content-card__media")
            self.assertGreater(links.count(), 0)
            self.assertTrue(
                links.evaluate_all("elements => elements.every(element => Boolean(element.getAttribute('aria-label')))"),
            )
            data_visivel = page.locator(".content-card__date").first.inner_text().strip().lower()
            rotulo_noticia = page.locator(".content-card__date").first.locator("xpath=..").get_attribute("aria-label").lower()
            self.assertIn(data_visivel, rotulo_noticia)
            browser.close()

    def test_paginas_publicas_sao_responsivas_e_nao_expoem_links_inativos(self):
        rotas = (
            "site_publico:home",
            "site_publico:escola",
            "site_publico:vida_escolar",
            "site_publico:atividades",
            "site_publico:projetos",
            "site_publico:noticias",
            "site_publico:galeria",
            "site_publico:matricula_landing",
            "site_publico:boletim",
            "site_publico:documentos",
            "site_publico:faq",
            "site_publico:contato",
        )
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(headless=True, args=["--no-sandbox"])
            page = browser.new_page(viewport={"width": 1366, "height": 900})
            page.add_init_script("window.lucide = {createIcons: () => {}};")
            for nome in rotas:
                with self.subTest(pagina=nome):
                    resposta = page.goto(self.live_server_url + reverse(nome))
                    self.assertEqual(resposta.status, 200, nome)
                    self.assertLessEqual(
                        page.locator("html").evaluate("element => element.scrollWidth"),
                        1366,
                        f"rolagem horizontal em {nome} no desktop",
                    )
                    self.assertTrue(page.locator("main#conteudo").count(), nome)
                    self.assertTrue(
                        page.locator("img").evaluate_all("imgs => imgs.every(img => img.hasAttribute('alt'))"),
                        f"imagem sem atributo alt em {nome}",
                    )
                    page.set_viewport_size({"width": 390, "height": 844})
                    self.assertLessEqual(
                        page.locator("html").evaluate("element => element.scrollWidth"),
                        390,
                        f"rolagem horizontal em {nome} no celular",
                    )
                    page.set_viewport_size({"width": 1366, "height": 900})
            browser.close()

    def test_matricula_cpf_do_aluno_e_opcional_mas_validado_quando_informado(self):
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(headless=True, args=["--no-sandbox"])
            page = browser.new_page(viewport={"width": 390, "height": 844})
            page.goto(self.live_server_url + reverse("matricula_publica") + "#/Matricula")
            campo = page.get_by_label("CPF do aluno (opcional)")
            self.assertFalse(campo.get_attribute("required"))
            self.assertEqual(page.locator("html").get_attribute("lang"), "pt-BR")

            campo.fill("11111111111")
            self.assertEqual(campo.get_attribute("aria-invalid"), "true")
            expect(page.get_by_text("Informe um CPF completo e válido ou deixe o campo vazio.")).to_be_visible()

            campo.fill("")
            self.assertEqual(campo.get_attribute("aria-invalid"), "false")
            self.assertFalse(campo.evaluate("element => element.validity.customError"))

            campo.fill("52998224725")
            self.assertEqual(campo.input_value(), "529.982.247-25")
            self.assertEqual(campo.get_attribute("aria-invalid"), "false")
            browser.close()
