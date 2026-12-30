"""Testes de caixa preta/UX com navegador Chromium (Playwright).

A execução normal Django ignora este módulo quando Playwright não está
instalado. O workflow qa-navegador.yml o instala em ambiente isolado.
Nenhum WhatsApp é acessado; toda conversa é um fixture fictício.
"""
import json
import unittest
from pathlib import Path
from unittest.mock import patch

from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.staticfiles.testing import StaticLiveServerTestCase
from django.urls import reverse

try:
    from playwright.sync_api import sync_playwright
except ImportError:
    sync_playwright = None


@unittest.skipUnless(sync_playwright, "Requer Playwright no workflow de navegador")
class QANavegadorWhatsAppTests(StaticLiveServerTestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_superuser(
            username="qa_browser",
            password="SenhaSinteticaSegura!2026",
            email="qa@example.invalid",
        )
        self.client.force_login(self.user)

    def abrir(self, largura, altura):
        motor = sync_playwright().start()
        navegador = motor.chromium.launch(headless=True, args=["--no-sandbox"])
        contexto = navegador.new_context(
            viewport={"width": largura, "height": altura},
            device_scale_factor=1,
        )
        contexto.add_cookies([{
            "name": settings.SESSION_COOKIE_NAME,
            "value": self.client.cookies[settings.SESSION_COOKIE_NAME].value,
            "url": self.live_server_url,
        }])
        # Detecta falhas por script CDN, em vez de depender da rede externa.
        contexto.route("https://**/*", lambda route: route.abort())
        pagina = contexto.new_page()
        falhas_js = []
        pagina.on("pageerror", lambda erro: falhas_js.append(str(erro)))
        return motor, navegador, contexto, pagina, falhas_js

    @staticmethod
    def fixture_chats():
        jid = "5538999990000@s.whatsapp.net"
        return [{
            "jid": jid,
            "phoneJid": jid,
            "name": "RESPONSAVEL QA SINTETICO",
            "notify": "QA",
            "naoLidas": 2,
            "lastMessage": {"content": "Mensagem de teste"},
        }]

    def iniciar_fake_gateway(self):
        from contextlib import ExitStack
        stack = ExitStack()
        mod = "usuarioSec.whatsapp_views"
        falsos = {
            "gateway_configurado": lambda: True,
            "obter_sessao": lambda: {"data": {"status": "CONNECTED"}},
            "listar_chats": lambda: {"data": self.fixture_chats()},
            "_combinar_chats_e_grupos_wa": lambda c: c,
            "_enriquecer_chats": lambda c: c,
            "_filtrar_conversas_excluidas_wa": lambda u, c: c,
            "_sincronizar_nao_lidas": lambda u, c: c,
        }
        for nome, falso in falsos.items():
            stack.enter_context(patch(f"{mod}.{nome}", new=falso))
        return stack

    @staticmethod
    def fake_api(pagina):
        pagina.route(
            "**/whatsapp/chat-api/**",
            lambda route: route.fulfill(
                status=200, content_type="application/json",
                body=json.dumps({"ok": True, "messages": []}),
            ),
        )
        pagina.route(
            "**/whatsapp/chats-api/**",
            lambda route: route.fulfill(
                status=200, content_type="application/json",
                body=json.dumps({
                    "ok": True, "chats": QANavegadorWhatsAppTests.fixture_chats(),
                }),
            ),
        )

    @staticmethod
    def salvar_tela(pagina, nome):
        diretorio = Path("qa_screens")
        diretorio.mkdir(exist_ok=True)
        pagina.screenshot(path=str(diretorio / nome), full_page=False)

    def test_importador_com_correspondencia_manual(self):
        for largura, altura in [(1366, 768), (390, 844)]:
            motor, navegador, contexto, pagina, falhas = self.abrir(largura, altura)
            try:
                pagina.set_default_timeout(7000)
                pagina.goto(self.live_server_url + reverse("importar_alunos"))
                pagina.locator("#arquivo").set_input_files({
                    "name": "exemplo.csv", "mimeType": "text/csv",
                    "buffer": "Filiação 1;Nome;Nasc.;Turma\nAna;Lívia Teste;04/03/2017;Turma A".encode(),
                })
                pagina.locator("#botaoImportacao").click()
                pagina.locator('[name="col_0"]').select_option("mae")
                self.salvar_tela(pagina, f"colunas-{largura}.png")
                self.assertLessEqual(pagina.evaluate("document.documentElement.scrollWidth"), largura)
                pagina.locator('[value="mapear"]').click()
                pagina.locator('[value="confirmar"]').wait_for()
                self.assertIn("Ana", pagina.locator(".lote article.aplicar").inner_text())
                self.salvar_tela(pagina, f"previa-{largura}.png")
                self.assertLessEqual(pagina.evaluate("document.documentElement.scrollWidth"), largura)
                pagina.locator('[value="cancelar"]').click()
                pagina.locator("#arquivo").wait_for()
                self.assertFalse(falhas)
            finally:
                contexto.close()
                navegador.close()
                motor.stop()

    def test_modal_importacao_e_armazenamento_em_cinco_resolucoes(self):
        email = "endereco-longo-de-exemplo-para-conferencia@escola.example.invalid"
        get_user_model().objects.create_user("conta-visual", email=email)
        armazenamento = {
            "messages": 53489, "olderMessages": 53457,
            "media": {"files": 1, "bytes": 59211}, "descriptors": {"files": 2, "bytes": 1024},
            "cache": {"files": 0, "bytes": 0},
        }
        with (
            patch("usuarioSec.whatsapp_views.gateway_configurado", return_value=True),
            patch("usuarioSec.whatsapp_views.obter_sessao", return_value={"data": {"status": "CONNECTED"}}),
            patch("usuarioSec.whatsapp_views.armazenamento_whatsapp", return_value={"status": True, "data": armazenamento}),
            patch("usuarioSec.whatsapp_views.listar_contatos", return_value={"data": []}),
            sync_playwright() as playwright,
        ):
            navegador = playwright.chromium.launch(args=["--no-sandbox"])
            for largura, altura in ((1920, 1080), (1366, 768), (1024, 768), (768, 1024), (390, 844)):
                with self.subTest(largura=largura, altura=altura):
                    sufixo = f"{largura}x{altura}"
                    contexto = navegador.new_context(viewport={"width": largura, "height": altura})
                    contexto.add_cookies([{
                        "name": settings.SESSION_COOKIE_NAME,
                        "value": self.client.cookies[settings.SESSION_COOKIE_NAME].value,
                        "url": self.live_server_url,
                    }])
                    contexto.route("https://**/*", lambda route: route.abort())
                    pagina = contexto.new_page()
                    try:
                        pagina.goto(self.live_server_url + reverse("gerenciar_acessos"))
                        marca = pagina.locator(".sidebar .logo__copy strong")
                        self.assertEqual(marca.evaluate("(e) => getComputedStyle(e).color"), "rgb(233, 241, 250)")
                        linha = pagina.locator("tbody tr").filter(has_text=email)
                        linha.locator("summary").click()
                        linha.get_by_role("button", name="Editar conta e acessos").click()
                        modal = pagina.get_by_role("dialog", name="Editar conta e acessos")
                        caixa = modal.bounding_box()
                        self.assertAlmostEqual(caixa["x"] + caixa["width"] / 2, largura / 2, delta=3)
                        self.assertAlmostEqual(caixa["y"] + caixa["height"] / 2, altura / 2, delta=3)
                        self.assertLessEqual(modal.get_by_role("checkbox").first.bounding_box()["width"], 22)
                        self.assertFalse(modal.locator("#senha-admin").is_visible())
                        self.assertEqual(modal.locator("#conta-email-completo").is_visible(), largura == 390)
                        self.assertTrue(modal.get_by_role("button", name="Salvar").is_visible())
                        self.salvar_tela(pagina, f"prioridade-usuarios-{sufixo}.png")
                        pagina.keyboard.press("Escape")

                        pagina.goto(self.live_server_url + reverse("importar_alunos"))
                        radio = pagina.locator('[name="modo_importacao"]').nth(1)
                        radio.check()
                        self.assertLessEqual(radio.bounding_box()["width"], 22)
                        pagina.locator("#arquivo").set_input_files({
                            "name": "declaracoes-fixture.xlsx", "mimeType": "application/octet-stream", "buffer": b"qa",
                        })
                        pagina.get_by_text("Arquivo selecionado: declaracoes-fixture.xlsx").wait_for()
                        self.salvar_tela(pagina, f"prioridade-importacao-{sufixo}.png")

                        pagina.goto(self.live_server_url + reverse("whatsapp_gerenciamento"))
                        pagina.locator(".wa-revogar summary").click()
                        consentimento = pagina.locator("[name=limpeza_apos_revogacao]")
                        self.assertFalse(consentimento.is_checked())
                        self.assertFalse(consentimento.evaluate("c=>c.checkValidity()"))
                        self.assertLessEqual(consentimento.bounding_box()["width"], 22)
                        self.assertLessEqual(pagina.evaluate("document.documentElement.scrollWidth"), largura)
                        self.salvar_tela(pagina, f"desvincular-{sufixo}.png")
                        pagina.locator(".wa-revogar summary").click()
                        card = pagina.locator(".wa-metric").filter(has_text="Mensagens das últimas 24 horas")
                        self.assertEqual(card.locator("dd").inner_text(), "32")
                        self.assertLessEqual(pagina.evaluate("document.documentElement.scrollWidth"), largura)
                        card.scroll_into_view_if_needed()
                        self.salvar_tela(pagina, f"prioridade-whatsapp-{sufixo}.png")
                    finally:
                        contexto.close()
            navegador.close()

    def test_usuarios_mobile_preserva_email_e_modais_de_senha(self):
        email = "conta-sintetica-com-email-longo-para-teste@example.invalid"
        get_user_model().objects.create_user(username="conta-sintetica", email=email)
        motor, navegador, contexto, pagina, erros = self.abrir(390, 844)
        try:
            do_post = pagina.goto(self.live_server_url + "/usuarios/acessos/", wait_until="domcontentloaded")
            self.assertEqual(do_post.status, 200)
            self.assertTrue(pagina.get_by_text(email, exact=True).is_visible())
            self.assertLessEqual(pagina.evaluate("document.documentElement.scrollWidth"), 390)
            pagina.get_by_role("button", name="Novo usuário").click()
            modal = pagina.get_by_role("dialog", name="Novo usuário")
            modal.get_by_role("button", name="Gerar senha temporária").click()
            self.assertTrue(modal.get_by_role("button", name="Copiar senha temporária").is_enabled())
            campo = modal.get_by_label("Nova senha", exact=True)
            self.assertGreater(len(campo.input_value()), 24)
            modal.get_by_role("button", name="Mostrar nova senha", exact=True).click()
            self.assertEqual(campo.get_attribute("type"), "text")
            modal.get_by_role("button", name="Ocultar senha", exact=True).click()
            self.assertEqual(campo.get_attribute("type"), "password")
            modal.get_by_role("button", name="Cancelar").click()
            self.assertTrue(pagina.get_by_text(email, exact=True).is_visible())
            self.assertEqual(erros, [])
        finally:
            contexto.close()
            navegador.close()
            motor.stop()

    def test_historico_tem_prazo_fixo_e_midia_permite_nova_tentativa(self):
        motor, navegador, contexto, pagina, erros = self.abrir(1366, 768)
        pedidos, downloads = [], []

        def responder(route):
            indice = len(pedidos)
            pedidos.append(route.request.url)
            chave = f"msg{indice}"
            linha = {"id": chave, "keyId": chave, "fromMe": True,
                     "timestamp": f"2026-01-01T12:0{5-indice}:00Z",
                     "type": "TEXT" if indice else "IMAGE", "content": chave}
            route.fulfill(json={"ok": True, "mensagens": [linha, linha],
                                "storage": {"before": linha["timestamp"],
                                            "beforeId": chave, "hasMore": True}})

        def falhar(route):
            downloads.append(route.request.url)
            route.fulfill(status=404)

        try:
            self.fake_api(pagina)
            pagina.route("**/whatsapp/chat-api/**", responder)
            pagina.route("**/whatsapp/midia/**", falhar)
            with self.iniciar_fake_gateway():
                pagina.goto(self.live_server_url + reverse("whatsapp_mensagens"))
                pagina.locator("#chatList .wa-chat-item").first.click()
                carregar = pagina.get_by_role("button", name="Carregar mídia")
                carregar.wait_for(timeout=4000)
                self.assertEqual((len(pedidos), len(downloads)), (1, 0))
                pagina.locator("#olderMessages").click()
                pagina.locator('[data-message-id="msg1"]').first.wait_for(timeout=4000)
                prazo = pagina.evaluate("historyExpires")
                self.assertEqual(pagina.evaluate("olderRows.length"), 1)
                pagina.locator("#olderMessages").click()
                pagina.locator('[data-message-id="msg2"]').first.wait_for(timeout=4000)
                self.assertEqual(pagina.evaluate("historyExpires"), prazo)
                pagina.evaluate("historyExpires = Date.now()-1; document.dispatchEvent(new Event('visibilitychange'))")
                self.assertEqual(pagina.evaluate("olderRows.length"), 0)
                self.assertEqual(len(downloads), 0)
                carregar.click(timeout=3000)
                retry = pagina.get_by_role("button", name="Tentar carregar mídia novamente")
                retry.click(timeout=3000)
                retry.wait_for(timeout=3000)
                self.assertEqual(len(downloads), 2)
                self.assertEqual(erros, [])
        finally:
            contexto.close()
            navegador.close()
            motor.stop()

    def test_desktop_conversas_filtros_e_anexos_sem_erro_js(self):
        motor, navegador, contexto, pagina, erros = self.abrir(1440, 900)
        try:
            self.fake_api(pagina)
            with self.iniciar_fake_gateway():
                resposta = pagina.goto(
                    self.live_server_url + "/whatsapp/mensagens/",
                    wait_until="domcontentloaded",
                )
                self.assertEqual(resposta.status, 200)
                pagina.locator("#chatList .wa-chat-item").first.wait_for(timeout=10000)
                self.assertTrue(pagina.locator(".wa-chat-list-panel").is_visible())
                self.assertTrue(pagina.locator(".wa-conversation-panel").is_visible())
                pagina.locator("#filterUnreadChats").click()
                self.assertEqual(
                    pagina.locator("#filterUnreadChats").get_attribute("aria-pressed"),
                    "true",
                )
                pagina.locator("#filterAllChats").click()
                pagina.locator("#chatList .wa-chat-item").first.click()
                pagina.locator("#replyMessage").wait_for(state="visible", timeout=10000)
                self.assertTrue(pagina.locator("#attachButton").is_visible())
                pagina.locator("#chatMoreMenu summary").click()
                self.assertTrue(
                    pagina.locator("#chatMoreMenu .wa-chat-more-panel").is_visible()
                )
                self.salvar_tela(pagina, "whatsapp_desktop_sintetico.png")
                self.assertEqual(erros, [], f"Erros JavaScript: {erros}")
        finally:
            contexto.close()
            navegador.close()
            motor.stop()

    def test_alias_novo_substitui_lid_e_leitura_requer_abertura(self):
        motor, navegador, contexto, pagina, erros = self.abrir(1440, 900)
        try:
            canonico = self.fixture_chats()[0]
            lid = "123456789012345@lid"
            inicial = {**canonico, "jid": lid, "phoneJid": "", "aliases": [lid]}
            confirmado = {**canonico, "aliases": [canonico["jid"], lid]}
            consultas = []
            acks = []

            def chats(route):
                lista = [confirmado] if consultas else [inicial]
                consultas.append(True)
                route.fulfill(json={"ok": True, "chats": lista})

            def confirmar(route):
                acks.append(route.request.method)
                route.fulfill(json={"ok": True, "naoLidas": 0})

            pagina.route("**/whatsapp/chats-api/**", chats)
            pagina.route("**/whatsapp/chat-api/**", lambda route: route.fulfill(json={
                "ok": True, "mensagens": [], "reciboLeitura": "recibo-sintetico",
            }))
            pagina.route("**/whatsapp/gerenciar-chat/**", confirmar)
            with self.iniciar_fake_gateway():
                pagina.goto(self.live_server_url + "/whatsapp/mensagens/", wait_until="domcontentloaded")
                pagina.locator(f'[data-jid="{lid}"] .wa-unread-badge').wait_for()
                pagina.locator("#refreshChats").click()
                item = pagina.locator(f'[data-jid="{canonico["jid"]}"]')
                item.locator(".wa-unread-badge").wait_for()
                self.assertEqual(pagina.locator("#chatList .wa-chat-item").count(), 1)
                self.assertEqual(acks, [])
                item.click()
                item.locator(".wa-unread-badge").wait_for(state="detached")
                self.assertEqual(acks, ["POST"])
                self.assertEqual(pagina.locator("#unreadChatsCount").inner_text(), "0")
                self.assertEqual(erros, [])
        finally:
            contexto.close()
            navegador.close()
            motor.stop()

    def test_mobile_abre_conversa_e_retorna_a_lista(self):
        motor, navegador, contexto, pagina, erros = self.abrir(390, 844)
        try:
            self.fake_api(pagina)
            with self.iniciar_fake_gateway():
                resposta = pagina.goto(
                    self.live_server_url + "/whatsapp/mensagens/",
                    wait_until="domcontentloaded",
                )
                self.assertEqual(resposta.status, 200)
                pagina.locator("#chatList .wa-chat-item").first.wait_for(timeout=10000)
                self.assertTrue(pagina.locator(".wa-chat-list-panel").is_visible())
                self.assertFalse(pagina.locator(".wa-conversation-panel").is_visible())
                pagina.locator("#chatList .wa-chat-item").first.click()
                pagina.locator("#replyMessage").wait_for(state="visible", timeout=10000)
                self.assertTrue(pagina.locator(".wa-conversation-panel").is_visible())
                self.assertFalse(pagina.locator(".wa-chat-list-panel").is_visible())
                self.assertTrue(pagina.locator("#backToChats").is_visible())
                for seletor in ("#backToChats", "#messageSearchButton", "#labelsButton"):
                    self.assertTrue(pagina.locator(f"{seletor} svg").is_visible(), seletor)
                self.salvar_tela(pagina, "whatsapp_mobile_sintetico.png")
                pagina.locator("#backToChats").click()
                self.assertTrue(pagina.locator(".wa-chat-list-panel").is_visible())
                self.assertFalse(pagina.locator(".wa-conversation-panel").is_visible())
                self.assertEqual(erros, [], f"Erros JavaScript: {erros}")
        finally:
            contexto.close()
            navegador.close()
            motor.stop()


@unittest.skipUnless(sync_playwright, "Requer Playwright no workflow de navegador")
class QANavegadorLayoutTests(StaticLiveServerTestCase):
    """O mesmo menu deve sobreviver à navegação e desaparecer na impressão."""
    def setUp(self):
        from historico.models import Aluno, RegistroAcademico
        self.user = get_user_model().objects.create_superuser(
            username="qa_layout", password="SenhaSinteticaLayout!2026",
            email="layout@example.invalid",
        )
        self.aluno = Aluno.objects.create(
            codigo=987654, nome="ALUNO FICTICIO DE LAYOUT",
            nascimento="10/05/2015",
        )
        RegistroAcademico.objects.create(
            aluno=self.aluno, nome_original=self.aluno.nome,
            ano=2025, serie=5, resultado="APROVADO",
        )
        self.client.force_login(self.user)

    def abrir(self, largura, altura):
        motor = sync_playwright().start()
        self.addCleanup(motor.stop)
        navegador = motor.chromium.launch(headless=True, args=["--no-sandbox"])
        self.addCleanup(navegador.close)
        contexto = navegador.new_context(viewport={"width": largura, "height": altura})
        self.addCleanup(contexto.close)
        contexto.add_cookies([{
            "name": settings.SESSION_COOKIE_NAME,
            "value": self.client.cookies[settings.SESSION_COOKIE_NAME].value,
            "url": self.live_server_url,
        }])
        contexto.route("https://**/*", lambda route: route.abort())
        pagina = contexto.new_page()
        return pagina

    def test_guardian(self):
        import time
        now = int(time.time())
        data = dict(at=now, since=now-600, hold=0, interval=90, samples=10, success=10,
                    metrics=dict(web=True, gateway=True, uptime=36000, cpu=12, ram=40,
                                 temperature=42, free=32, power=6, period=90, ext4=0, io=1),
                    reference=dict(watts=6, seconds=60, smart=dict(
                        at=now, passed=True, warning=True, temperature=45,
                        attrs={"5": 1, "196": 1, "197": 0, "198": 0, "199": 1})),
                    events=[dict(key="web", start=now-90, end=now-60)])
        pagina = self.abrir(1366, 820)
        Path("qa_screens").mkdir(exist_ok=True)
        with patch("usuarioSec.guardian.STATE") as state:
            state.stat.return_value.st_size = 1024
            state.read_bytes.return_value = json.dumps(data).encode()
            self.navegar(pagina, "guardian")
            pagina.locator(".guard summary").click()
            for width in (1366, 768, 390):
                pagina.set_viewport_size({"width": width, "height": 844})
                if width == 390:
                    pagina.evaluate("document.documentElement.dataset.tema = 'escuro'")
                self.assertIn("Realocações", pagina.locator(".guard").inner_text())
                self.assertTrue(pagina.evaluate("document.documentElement.scrollWidth <= innerWidth"))
                pagina.evaluate("window.scrollTo(0, 0)")
                pagina.wait_for_function("document.querySelector('.sidebar').getBoundingClientRect().top <= 1")
                self.assertTrue(pagina.evaluate("""() => {
                    const rect = selector => document.querySelector(selector).getBoundingClientRect()
                    const top = rect('.sidebar'), header = rect('.guard h1')
                    return top.right <= header.left || top.bottom <= header.top
                }"""))
                pagina.screenshot(path=f"qa_screens/guardian-{width}.png", full_page=True,
                                  animations="disabled")

    @patch("usuarioSec.whatsapp_views.gateway_configurado", return_value=False)
    def test_tema_acompanha_menu_e_preserva_documentos(self, gateway):
        pagina = self.abrir(1366, 768)
        self.navegar(pagina, "secretaria_inicio")
        pagina.locator("#tema-painel").click()
        Path("qa_screens").mkdir(exist_ok=True)
        for rota in ("dashboard", "telaDeclaracao", "historico:inicio", "site_publico:gestao_boletins",
                     "site_publico:gestao_site", "whatsapp", "gerenciar_acessos"):
            self.navegar(pagina, rota)
            self.assertEqual(pagina.locator("body").evaluate("e=>getComputedStyle(e).backgroundColor"),
                             "rgb(15, 30, 49)", rota)
            self.assertEqual(pagina.locator(".sidebar [data-tema]").get_attribute("aria-pressed"), "true")
            pagina.screenshot(path=f"qa_screens/tema-{rota.split(':')[-1]}.png")
        pagina.locator("#novo-usuario").click()
        self.assertEqual(pagina.locator("#conta-dialog").evaluate("e=>getComputedStyle(e).colorScheme"), "dark")
        pagina.keyboard.press("Escape")
        self.navegar(pagina, "historico:historico", [self.aluno.codigo])
        self.assertNotEqual(pagina.locator(".document-sheet").evaluate("e=>getComputedStyle(e).colorScheme"), "dark")
        pagina.emulate_media(media="print")
        self.assertFalse(pagina.locator(".sidebar").is_visible())
        self.assertNotEqual(pagina.locator(".document-sheet").evaluate("e=>getComputedStyle(e).colorScheme"), "dark")
        pagina.emulate_media(media="screen")
        pagina.goto(self.live_server_url + "/")
        self.assertNotEqual(pagina.locator("html").get_attribute("data-tema"), "escuro")
        pagina.set_viewport_size({"width": 390, "height": 844})
        self.navegar(pagina, "dashboard")
        pagina.locator(".sidebar-toggle").click()
        pagina.locator(".sidebar [data-tema]").click()
        self.navegar(pagina, "secretaria_inicio")
        self.assertEqual(pagina.locator("#tema-painel").get_attribute("aria-pressed"), "false")

    @patch("usuarioSec.whatsapp_views.gateway_configurado", return_value=False)
    def test_icones_submenus_recolhidos(self, gateway):
        pagina = self.abrir(1366, 768)
        self.navegar(pagina, "dashboard")
        pagina.locator(".sidebar-toggle").click()
        Path("qa_screens").mkdir(exist_ok=True)
        for rota in ("historico:inicio", "site_publico:gestao_boletins", "whatsapp", "telaDeclaracao"):
            self.navegar(pagina, rota)
            links = pagina.locator(".sidebar-subnav .sidebar-subitem, details[open] .sidebar-subitem")
            self.assertGreater(links.count(), 1)
            for link in links.all():
                self.assertTrue(link.is_visible(), rota)
                self.assertTrue(link.get_attribute("aria-label"))
                self.assertTrue(link.locator("svg").is_visible())
                self.assertFalse(link.locator("span").is_visible())
            pagina.screenshot(path=f"qa_screens/icones-{rota.split(':')[-1]}.png")

    def test_matricula_em_etapas(self):
        from cadastro.models import matricula
        aluno = matricula.objects.create(nomeDoAluno="ALUNO DE TESTE", nomePai="PAI DE TESTE",
                                         situacaoCasa="CEDIDA", tipoResponsavel="OUTRO", descricaoLaudo="Texto inicial")
        pagina = self.abrir(390, 844)
        self.navegar(pagina, "edit_aluno", [aluno.pk])
        Path("qa_screens").mkdir(exist_ok=True)
        self.assertEqual(pagina.locator("[name=nomePai]").count(), 1)
        self.assertEqual(pagina.locator("input[value=None]").count(), 0)
        self.assertEqual(pagina.locator("[data-etapa]").count(), 5)
        pagina.locator("[name=escolaAnteriorAluno]").fill("Escola de teste")
        pagina.locator("[name=nomeDoAluno]").fill("")
        pagina.locator("#proxima-etapa").click()
        self.assertTrue(pagina.locator("[name=nomeDoAluno]").is_visible())
        pagina.locator("[name=nomeDoAluno]").fill("ALUNO DE TESTE")
        pagina.locator("#proxima-etapa").click()
        self.assertTrue(pagina.locator("[name=nomePai]").is_visible())
        pagina.locator("#voltar-etapa").click()
        self.assertEqual(pagina.locator("[name=escolaAnteriorAluno]").input_value(), "Escola de teste")
        pagina.locator("[data-etapa]").nth(2).click()
        self.assertEqual(pagina.locator("#selectResp").input_value(), "OUTRO")
        pagina.locator("#selectResp").select_option("PAIS")
        pagina.locator("[data-etapa]").nth(3).click()
        pagina.screenshot(path="qa_screens/etapas-390.png")
        pagina.set_viewport_size({"width": 1366, "height": 768})
        pagina.locator("#proxima-etapa").click()
        pagina.screenshot(path="qa_screens/etapas-1366.png")
        pagina.locator("#revisar-ficha").click()
        self.assertEqual(pagina.locator(".section-card:visible").count(), 8)
        pagina.locator(".actions [type=submit]").click()
        pagina.wait_for_url(self.live_server_url + reverse("dashboard"))
        self.doCleanups()  # Encerra o loop do Playwright antes do ORM síncrono.
        aluno.refresh_from_db()
        self.assertEqual(aluno.nomePai, "PAI DE TESTE")
        self.assertEqual(aluno.escolaAnteriorAluno, "ESCOLA DE TESTE")
        self.assertEqual(aluno.tipoResponsavel, "PAIS")
        self.assertEqual(aluno.descricaoLaudo, "Texto inicial")
        self.assertEqual(aluno.internado, "")
        self.assertEqual(aluno.situacaoCasa, "CEDIDA")

    def test_painel_tema_navegacao_e_destaques(self):
        from site_publico.models import DestaqueHome
        DestaqueHome.objects.create(titulo="Destaque QA sintético um", categoria="COMUNICADO")
        DestaqueHome.objects.create(titulo="Destaque QA sintético dois", categoria="EVENTO")
        pagina = self.abrir(1366, 768)
        erros = []
        pagina.on("pageerror", lambda e: erros.append(str(e)))
        pagina.goto(self.live_server_url + reverse("secretaria_inicio"))
        self.assertEqual(pagina.locator(".indicadores a").count(), 4)
        self.assertEqual(pagina.locator(".indicadores .simbolo svg").count(), 4)
        pagina.locator("#tema-painel").click()
        pagina.reload()
        self.assertEqual(pagina.locator("#tema-painel").get_attribute("aria-pressed"), "true")
        Path("qa_screens").mkdir(exist_ok=True)
        pagina.screenshot(path="qa_screens/painel-escuro.png", full_page=True)
        pagina.locator("#tema-painel").click()
        for largura in (1920, 1366, 1024, 768, 390):
            pagina.set_viewport_size({"width": largura, "height": 844})
            self.assertLessEqual(pagina.evaluate("document.documentElement.scrollWidth"), largura)
            self.assertTrue(pagina.locator(".atalhos a").first.is_visible())
            pagina.screenshot(path=f"qa_screens/painel-{largura}.png", full_page=True)
        pagina.locator(".linha[href*='tipo=incompletos']").click()
        self.assertIn("tipo=incompletos", pagina.url)
        pagina.goto(self.live_server_url + "/")
        pagina.locator("[data-carousel-next]").click()
        self.assertEqual(pagina.locator("[data-slide]:not([inert])").count(), 1)
        self.assertTrue(pagina.locator("[data-slide]").nth(1).is_visible())
        pagina.locator(".mobile-menu-button").click()
        pagina.locator(".site-nav-more summary").click()
        pagina.keyboard.press("Escape")
        self.assertTrue(pagina.locator(".site-nav-more summary").evaluate("e => document.activeElement === e"))
        self.assertEqual(erros, [])

    def test_declaracoes_modal_e_linha_de_aluno(self):
        from usuarioSec.models import declaracao
        declaracao.objects.create(nomeDoAluno="Aluno fictício de navegador")
        pagina = self.abrir(390, 844)
        self.navegar(pagina, "telaDeclaracao")
        pagina.locator(".btn-add-student").click()
        modal = pagina.locator("#modalAluno")
        self.assertTrue(modal.evaluate("e => e.matches(':modal')"))
        Path("qa_screens").mkdir(exist_ok=True)
        self.assertTrue(modal.evaluate("""e => {
            const salvar = e.querySelector('button[type=submit]').getBoundingClientRect();
            return salvar.bottom <= e.getBoundingClientRect().bottom && e.scrollWidth <= e.clientWidth;
        }"""))
        pagina.screenshot(path="qa_screens/declaracao-novo.png")
        pagina.keyboard.press("Escape")
        self.assertFalse(modal.is_visible())
        pagina.locator("#campoBusca").fill("Aluno fictício")
        pagina.locator(".declaration-search-form button[type=submit]").click()
        pagina.locator(".btn-decl").first.click()
        pagina.locator("tr.form-row").wait_for()
        self.assertEqual(pagina.locator('tr.form-row input[value="None"]').count(), 0)
        for largura in (390, 768, 1366):
            pagina.set_viewport_size({"width": largura, "height": 844})
            self.assertLessEqual(pagina.locator(".results-container").evaluate("e=>e.scrollWidth-e.clientWidth"), 1)
            pagina.screenshot(path=f"qa_screens/declaracao-edicao-{largura}.png", full_page=True)

    def test_portal_menu_sem_sobreposicao(self):
        with patch("site_publico.views._config", return_value=None):
            self.assertContains(self.client.get("/"), "A escola é um espaço de aprendizagem")
        pagina = self.abrir(1024, 768)
        resposta = pagina.goto(self.live_server_url + "/")
        self.assertEqual(resposta.status, 200)
        self.assertEqual(pagina.url, self.live_server_url + "/")
        menu = pagina.locator("#menu-principal")
        botao = pagina.locator(".mobile-menu-button")
        for largura in (1024, 1021, 1160, 1161, 1020, 390):
            with self.subTest(largura=largura):
                pagina.set_viewport_size({"width": largura, "height": 768})
                if largura <= 1020:
                    self.assertTrue(botao.is_visible())
                    self.assertFalse(menu.is_visible())
                    botao.click()
                    self.assertTrue(menu.is_visible())
                    pagina.keyboard.press("Escape")
                    self.assertFalse(menu.is_visible())
                else:
                    self.assertTrue(menu.is_visible())
                    self.assertFalse(botao.is_visible())
                    self.assertEqual(menu.evaluate("e => getComputedStyle(e).position"), "static")
                    caixa = menu.bounding_box()
                    self.assertLessEqual(caixa["y"] + caixa["height"], pagina.locator("#conteudo").bounding_box()["y"] + 1)
                    self.assertLessEqual(menu.evaluate("e => e.scrollWidth - e.clientWidth"), 1)
                if largura == 1024:
                    destino = Path("qa_screens/portal-1024.png")
                    destino.parent.mkdir(exist_ok=True)
                    pagina.screenshot(path=str(destino))

    def test_limpeza_exibe_progresso_e_pausa_retoma_no_celular(self):
        from django.urls import reverse
        from .models import LimpezaWhatsApp, SessaoWhatsAppAtiva
        sid = "qa-progresso"
        self.enterContext(self.settings(WA_AKG_LIMPEZA_PESSOAL_SESSAO=sid))
        SessaoWhatsAppAtiva.objects.create(sessao_id=sid, limpeza_pendente=True)
        LimpezaWhatsApp.objects.create(sessao=sid, total=750, removidos=500)
        pagina = self.abrir(390, 844)
        pagina.goto(self.live_server_url + reverse("whatsapp_gerenciamento"))
        painel = pagina.locator("#wa-progresso")
        painel.get_by_text("500 de 750", exact=False).wait_for()
        self.assertEqual(painel.locator("progress").evaluate("(p) => p.value"), 500)
        painel.get_by_role("button", name="Pausar após o lote atual").click()
        painel.get_by_text("Limpeza pausada", exact=False).wait_for()
        painel.get_by_role("button", name="Retomar limpeza").click()
        painel.get_by_text("Limpeza em andamento", exact=False).wait_for()

    def navegar(self, pagina, nome, args=None):
        from django.urls import reverse
        resposta = pagina.goto(
            self.live_server_url + reverse(nome, args=args or []),
            wait_until="domcontentloaded",
        )
        self.assertEqual(resposta.status, 200, nome)
        pagina.locator("body > .sidebar.emeca-menu-ready").wait_for()
        self.assertEqual(pagina.locator("body > .sidebar").count(), 1, nome)
        self.assertEqual(pagina.locator(".document-sidebar").count(), 0, nome)
        self.assertTrue(pagina.locator(".sidebar-toggle").is_visible(), nome)
        self.assertEqual(pagina.locator(".sidebar").evaluate(
            "(e) => getComputedStyle(e).backgroundColor"), "rgb(23, 56, 88)", nome)

    def test_desktop_menu_persiste_em_modulos_e_historico_imprime_sem_menu(self):
        pagina = self.abrir(1366, 850)
        self.navegar(pagina, "historico:inicio")
        menu = pagina.locator(".sidebar")
        botao = pagina.locator(".sidebar-toggle")
        self.assertAlmostEqual(menu.bounding_box()["width"], 248, delta=1)
        botao.click()
        self.assertEqual(botao.get_attribute("aria-expanded"), "false")
        self.assertAlmostEqual(menu.bounding_box()["width"], 76, delta=1)
        for nome in ("dashboard", "telaDeclaracao", "importar_alunos",
                     "gerenciar_acessos", "site_publico:gestao_site",
                     "site_publico:gestao_boletins"):
            with self.subTest(modulo=nome):
                self.navegar(pagina, nome)
                self.assertEqual(botao.get_attribute("aria-expanded"), "false")
                self.assertAlmostEqual(menu.bounding_box()["width"], 76, delta=1)
                self.assertGreaterEqual(pagina.locator("body > main").bounding_box()["x"], 75)
        self.navegar(pagina, "historico:historico", [self.aluno.codigo])
        self.assertEqual(botao.get_attribute("aria-expanded"), "false")
        self.assertAlmostEqual(menu.bounding_box()["width"], 76, delta=1)
        self.assertGreaterEqual(pagina.locator(".document-app-shell").bounding_box()["x"], 75)
        botao.click()
        self.assertAlmostEqual(menu.bounding_box()["width"], 248, delta=1)
        QANavegadorWhatsAppTests.salvar_tela(pagina, "historico_layout_desktop.png")
        pagina.emulate_media(media="print")
        self.assertFalse(menu.is_visible())
        self.assertFalse(pagina.locator(".editor-toolbar").is_visible())
        self.assertTrue(pagina.locator(".document-sheet").is_visible())
        self.assertAlmostEqual(pagina.locator(".document-sheet").bounding_box()["width"], 210 * 96 / 25.4, delta=2)

    def test_matricula_publica_preserva_protocolo_e_exibe_falha_no_reenvio(self):
        pagina = self.abrir(390, 844)
        protocolos = []
        logs = []
        pagina.on("console", lambda mensagem: logs.append(mensagem.text))

        def interceptar(route):
            protocolos.append(route.request.headers.get("idempotency-key"))
            falhou = len(protocolos) == 1
            route.fulfill(
                status=503 if falhou else 201,
                json={"mensagem": "Tente novamente em instantes."} if falhou else {"status": "sucesso"},
            )

        pagina.route("**/matricula/", interceptar)
        pagina.goto(self.live_server_url + "/matricula-online/#/HistoricoDaCrianca")
        pagina.get_by_role("button", name="Finalizar", exact=True).wait_for()
        pagina.get_by_label("Tipo de parto *", exact=True).select_option("NATURAL")
        pagina.evaluate("() => { const form = document.querySelector('.formulario-page form'); form.requestSubmit(); form.requestSubmit(); }")
        pagina.get_by_role("alert").get_by_text("Tente novamente em instantes.").wait_for()
        self.assertEqual(len(protocolos), 1)
        pagina.get_by_role("button", name="Finalizar", exact=True).click()
        pagina.wait_for_url("**/#/sucesso")
        self.assertEqual(len(protocolos), 2)
        self.assertTrue(protocolos[0])
        self.assertEqual(protocolos[0], protocolos[1])
        self.assertFalse(any("enviado:" in linha for linha in logs))

    def test_mobile_matriculas_busca_pagina_e_exibe_validacao(self):
        from cadastro.models import matricula
        matricula.objects.bulk_create(
            matricula(nomeDoAluno=f"Turma fictícia {i:02}") for i in range(31)
        )
        pagina = self.abrir(390, 844)
        self.navegar(pagina, "dashboard")
        pagina.get_by_role("textbox", name="Termo de pesquisa").fill("Turma fictícia")
        pagina.get_by_role("button", name="Pesquisar", exact=True).click()
        pagina.get_by_text("Página 1 de 2", exact=True).wait_for()
        pagina.get_by_role("button", name="Próxima", exact=True).click()
        pagina.get_by_text("Turma fictícia 30", exact=True).wait_for()
        pagina.locator(".sidebar.emeca-menu-ready").wait_for()
        self.assertLessEqual(pagina.evaluate("document.documentElement.scrollWidth"), 390)
        pagina.get_by_label("Tipo de pesquisa").select_option("cpf")
        pagina.get_by_role("textbox", name="Termo de pesquisa").fill("11111111111")
        pagina.get_by_role("button", name="Pesquisar", exact=True).click()
        pagina.get_by_role("alert").get_by_text("Informe um CPF válido com 11 dígitos.").wait_for()

    def test_mobile_historico_menu_teclado_e_folha_em_area_rolavel(self):
        pagina = self.abrir(390, 844)
        self.navegar(pagina, "historico:historico", [self.aluno.codigo])
        botao = pagina.locator(".sidebar-toggle")
        nav = pagina.locator(".sidebar-nav")
        self.assertEqual(botao.get_attribute("aria-expanded"), "false")
        self.assertFalse(nav.is_visible())
        botao.click()
        self.assertTrue(nav.is_visible())
        pagina.keyboard.press("Escape")
        self.assertFalse(nav.is_visible())
        self.assertEqual(botao.get_attribute("aria-expanded"), "false")
        self.assertTrue(pagina.locator(".document-shell").evaluate(
            "(e) => e.scrollWidth > e.clientWidth"
        ))
        self.assertLessEqual(pagina.evaluate("document.documentElement.scrollWidth"), 391)
        QANavegadorWhatsAppTests.salvar_tela(pagina, "historico_layout_mobile.png")
