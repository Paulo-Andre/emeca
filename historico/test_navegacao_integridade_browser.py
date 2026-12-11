import unittest
from pathlib import Path

from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.staticfiles.testing import StaticLiveServerTestCase
from django.urls import reverse

from .models import Aluno, ConfiguracaoAno, MatrizCurricularVersao, RegistroAcademico

try:
    from playwright.sync_api import sync_playwright
except ImportError:
    sync_playwright = None


@unittest.skipUnless(sync_playwright, "Requer Playwright com Chromium")
class QANavegacaoIntegridadeTests(StaticLiveServerTestCase):
    def test_submenu_auditoria_e_formulario_anual_no_desktop_e_celular(self):
        self.client.force_login(get_user_model().objects.create_superuser("qa-historico-fixture"))
        grade = MatrizCurricularVersao.objects.create(
            codigo="QA-AI", nome="Grade de exemplo", vigente_de=2029,
        )
        config = ConfiguracaoAno.objects.create(
            ano=2031, ch_anual="800", dias_letivos="200", matriz_curricular=grade,
        )
        ConfiguracaoAno.objects.create(ano=2029, ch_anual="760")
        for codigo, nome in ((194, "Ana de Exemplo"), (195, "Ana de Exemplo"), (196, "20/01/2016")):
            aluno = Aluno.objects.create(codigo=codigo, nome=nome)
            RegistroAcademico.objects.create(aluno=aluno, ano=2031, serie=2)
        capturas = Path("qa_screens")
        capturas.mkdir(exist_ok=True)
        with sync_playwright() as p:
            navegador = p.chromium.launch(args=["--no-sandbox"])
            for largura, altura in ((1440, 1000), (390, 844)):
                with self.subTest(largura=largura):
                    contexto = navegador.new_context(viewport={"width": largura, "height": altura})
                    contexto.route("https://**/*", lambda rota: rota.abort())
                    contexto.add_cookies([{
                        "name": settings.SESSION_COOKIE_NAME,
                        "value": self.client.cookies[settings.SESSION_COOKIE_NAME].value,
                        "url": self.live_server_url,
                    }])
                    contexto.set_default_timeout(8000)
                    tela = contexto.new_page()
                    try:
                        tela.goto(self.live_server_url + reverse("dashboard"))
                        submenu = tela.locator(".declarations-nav")
                        toggle = tela.locator(".sidebar-toggle")
                        if largura == 390:
                            toggle.click()
                        else:
                            toggle.click()
                            self.assertEqual(toggle.get_attribute("aria-expanded"), "false")
                        submenu.locator("summary").click()
                        self.assertIsNotNone(submenu.get_attribute("open"))
                        submenu.get_by_role("link", name="Importar declarações").click()
                        tela.wait_for_url("**/importar/")
                        if largura == 390:
                            toggle.click()
                        self.assertIsNotNone(submenu.get_attribute("open"))
                        self.assertEqual(submenu.get_by_role("link", name="Importar declarações").get_attribute("aria-current"), "page")
                        tela.screenshot(path=str(capturas / f"historico-menu-{largura}.png"))
                        if largura > 390:
                            toggle.click()
                            submenu.locator("summary > span").wait_for()
                            tela.screenshot(path=str(capturas / "historico-menu-desktop-aberto.png"), animations="disabled")
                        submenu.get_by_role("link", name="Emitir declaração").click()
                        tela.get_by_role("heading", name="Selecione o aluno para emitir a declaração").wait_for()

                        tela.goto(self.live_server_url + reverse("historico:integridade_dados"))
                        tela.get_by_role("link", name="Nomes duplicados").click()
                        tela.get_by_text("2 ocorrências", exact=True).wait_for()
                        tela.get_by_label("Nome ou código do aluno").fill("194")
                        tela.get_by_label("Ano letivo").fill("2031")
                        tela.get_by_label("Série", exact=True).select_option("2")
                        tela.get_by_role("button", name="Aplicar filtros").click()
                        tela.get_by_text("1 ocorrência", exact=True).wait_for()
                        tela.locator(".sidebar.emeca-menu-ready").wait_for()
                        self.assertLessEqual(tela.evaluate("document.documentElement.scrollWidth"), largura)
                        tela.screenshot(path=str(capturas / f"historico-auditoria-{largura}.png"), full_page=True)
                        tela.get_by_role("link", name="Corrigir", exact=True).click()
                        tela.get_by_role("link", name="Voltar à auditoria").click()
                        self.assertEqual(tela.get_by_label("Nome ou código do aluno").input_value(), "194")

                        tela.goto(self.live_server_url + reverse("historico:dados_extras_anuais"))
                        existente = tela.locator(f"#ano-{config.pk}")
                        existente.locator("summary").click()
                        carga_horaria = existente.get_by_label("Carga horária anual")
                        self.assertEqual(carga_horaria.input_value(), "800")
                        self.assertGreater(carga_horaria.bounding_box()["width"], 180)
                        self.assertIsNotNone(existente.get_attribute("open"))
                        tela.evaluate("window.scrollTo(0, 0)")
                        tela.screenshot(path=str(capturas / f"historico-ano-editavel-{largura}.png"), full_page=True)
                        existente.locator("summary").click()
                        tela.get_by_role("link", name="Novo ano letivo").click()
                        tela.get_by_label("Copiar parâmetros de um ano").select_option(str(config.pk))
                        tela.get_by_role("button", name="Copiar parâmetros").click()
                        novo = tela.locator("#novo-ano")
                        self.assertEqual(novo.get_by_label("Carga horária anual").input_value(), "800")
                        self.assertEqual(novo.get_by_label("Matriz curricular").input_value(), str(grade.pk))
                        ano = "2032" if largura == 1440 else "2033"
                        novo.get_by_label("Ano letivo").fill(ano)
                        tela.locator(".sidebar.emeca-menu-ready").wait_for()
                        tela.evaluate("window.scrollTo(0, 0)")
                        tela.screenshot(path=str(capturas / f"historico-novo-ano-{largura}.png"), full_page=True)
                        excesso = tela.evaluate("""() => [...document.querySelectorAll('main *')]
                            .filter(el => el.getBoundingClientRect().right > innerWidth + 1)
                            .slice(0, 6).map(el => [el.tagName, el.id, el.className])""")
                        self.assertLessEqual(tela.evaluate("document.documentElement.scrollWidth"), largura, excesso)
                        novo.get_by_role("button", name="Cadastrar ano", exact=True).click()
                        tela.get_by_text(f"Parâmetros de {ano} salvos.").wait_for()
                    finally:
                        contexto.close()
            navegador.close()
        self.assertEqual(
            list(ConfiguracaoAno.objects.filter(ano__in=[2032, 2033]).values_list("matriz_curricular_id", flat=True)),
            [grade.pk, grade.pk],
        )
