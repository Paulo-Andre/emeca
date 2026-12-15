from datetime import date
import json
from pathlib import Path
import re
import unittest

from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.staticfiles.testing import StaticLiveServerTestCase
from django.urls import reverse
import pdfplumber
import pypdfium2

from cadastro.models import matricula
from historico.models import Aluno, ConfiguracaoAno, Nota, RegistroAcademico
from site_publico.boletim_services import gerar_pdf_boletim
from site_publico.models import AlunoBoletim, BoletimAluno, DisciplinaBoletim, NotaBoletim, PeriodoBoletim
from .models import declaracao

try:
    from playwright.sync_api import sync_playwright
except ImportError:
    sync_playwright = None


def renderizar_paginas_pdf(caminho):
    documento = pypdfium2.PdfDocument(caminho)
    try:
        for indice in range(len(documento)):
            pagina = documento[indice]
            try:
                bitmap = pagina.render(scale=1.35)
                try:
                    bitmap.to_pil().save(caminho.with_name(f"{caminho.stem}-{indice + 1:02}.png"))
                finally:
                    bitmap.close()
            finally:
                pagina.close()
    finally:
        documento.close()


def salvar_pdf_chromium(pagina, caminho):
    pagina.wait_for_function("() => [...document.images].every(img => img.complete && img.naturalWidth)")
    pagina.pdf(
        path=caminho, format="A4", prefer_css_page_size=True, print_background=True, scale=1,
        margin={"top": "10mm", "right": "10mm", "bottom": "10mm", "left": "10mm"},
    )
    renderizar_paginas_pdf(caminho)


@unittest.skipUnless(sync_playwright, "Requer Chromium via Playwright")
class MatriculaImpressaoBrowserTests(StaticLiveServerTestCase):
    def test_fichas_a4_paginacao_e_conteudo(self):
        self.client.force_login(get_user_model().objects.create_superuser("qa-impressao-matricula"))
        completos = {
            "nacionaliadeAluno": "BRASILEIRA", "natularidadeAluno": "MONTES CLAROS",
            "ufAluno": "MG", "dataNascimentoAluno": date(2017, 8, 19), "sexoDoAluno": "FEMININO",
            "racaCorDoAluno": "PARDA", "cartaoSusDoAluno": "000 0000 0000 0000",
            "cpfDoAluno": "000.000.000-00", "rgAluno": "EXEMPLO01", "orgaoEmissorAluno": "QA-MG",
            "dataExpedicaoAluno": date(2020, 3, 4), "numeroNisAluno": "00000000000",
            "laudoAluno": "SIM", "descricaoLaudo": "LAUDO FICTÍCIO PARA CONFERÊNCIA",
            "recebeBeneficioAluno": "SIM", "descricaoBeneficio": "BENEFÍCIO DE EXEMPLO",
            "alergiaAluno": "SIM", "descricaoAlergia": "ALERGIA FICTÍCIA PARA CONFERÊNCIA",
            "temIrmaosEscola": "SIM", "nomeIrmao": "IRMÃO DE EXEMPLO",
            "escolaAnteriorAluno": "ESCOLA FICTÍCIA DE ORIGEM",
            "nomePai": "PAI FICTÍCIO PARA CONFERÊNCIA", "nacionalidadePai": "BRASILEIRA",
            "natularidadePai": "MONTES CLAROS", "ufPai": "MG", "dataDeNascimentoPai": date(1990, 6, 5),
            "cpfPai": "000.000.000-00", "rgPai": "EXEMPLO02", "orgaoEmissorPai": "QA-MG",
            "dataExpedicaoPai": date(2016, 1, 5), "profissaoPai": "MARCENEIRO",
            "telefonePai": "(00) 00000-0000", "whatsappPai": "(00) 00000-0000",
            "nomeMae": "MÃE FICTÍCIA PARA CONFERÊNCIA", "nacionalidadeMae": "BRASILEIRA",
            "natularidadeMae": "MONTES CLAROS", "ufMae": "MG", "dataDeNascimentoMae": date(1991, 4, 9),
            "cpfMae": "000.000.000-00", "rgMae": "EXEMPLO03", "orgaoEmissorMae": "QA-MG",
            "dataExpedicaoMae": date(2016, 3, 5), "profissaoMae": "COSTUREIRA",
            "telefoneMae": "(00) 00000-0000", "whatsappMae": "(00) 00000-0000",
            "tipoResponsavel": "OUTRO", "nomeResponsavel": "RESPONSÁVEL DE EXEMPLO",
            "parentesco": "TIA", "cpfResponsavel": "000.000.000-00", "rgResponsavel": "EXEMPLO04",
            "orgaoEmissorResponsavel": "QA-MG", "dataExpedicaoResponsavel": date(2016, 3, 6),
            "profissaoResponsavel": "COMERCIANTE", "telefoneResponsavel": "(00) 00000-0000",
            "whatsappResponsavel": "(00) 00000-0000", "rua": "RUA FICTÍCIA, 123",
            "bairro": "BAIRRO DE EXEMPLO", "cidade": "MONTES CLAROS", "estado": "MG", "cep": "00000-000",
            "situacaoCasa": "PRÓPRIA", "estadoCivilPais": "CASADOS",
            "nomeEmergencia1": "CONTATO FICTÍCIO UM", "telefoneEmergencia1": "(00) 00000-0000",
            "nomeEmergencia2": "CONTATO FICTÍCIO DOIS", "telefoneEmergencia2": "(00) 00000-0000",
            "nomeEmergencia3": "CONTATO FICTÍCIO TRÊS", "telefoneEmergencia3": "(00) 00000-0000",
            "tipoDeParto": "NATURAL", "trasporteEscolar": "SIM",
            "trasporteEscolarMotivo": "TRANSPORTE FICTÍCIO PARA CONFERÊNCIA",
        }
        for campo in (
            "problemaSaude", "tratamentoSaude", "necessidadeEspecial", "medicamento", "internado",
            "atendimentoEspecializado", "salaRecurso", "gestacao", "cras", "visitaSocial",
            "conselhoTutelar", "atendimentoDomiciliar",
        ):
            completos[campo] = "NAO"
        marcadores = [f"TRECHOEXTENSO{i:03}" for i in range(1, 111)]
        casos = {
            "completa": matricula.objects.create(nomeDoAluno="ALUNA FICTÍCIA COMPLETA", **completos),
            "incompleta": matricula.objects.create(
                nomeDoAluno="ALUNO FICTÍCIO COM CAMPOS EM BRANCO", nomeMae="None",
                nomePai="null", rua="undefined",
            ),
            "extensa": matricula.objects.create(
                nomeDoAluno="ALUNA FICTÍCIA COM NOME EXTENSO " + "DOS SANTOS DE EXEMPLO " * 8 + "FIMNOME",
                **{
                    **completos,
                    "rua": "LOGRADOUROFICTICIOSEMESPACO" * 8 + " FIMENDERECO",
                    "descricaoLaudo": "\n".join(f"{m} Registro fictício com informações adicionais." for m in marcadores),
                },
            ),
        }
        saida = Path("qa_screens/matricula-impressao")
        saida.mkdir(parents=True, exist_ok=True)
        with sync_playwright() as pw:
            browser = pw.chromium.launch(args=["--no-sandbox"])
            contexto = browser.new_context(locale="pt-BR")
            contexto.add_cookies([{
                "name": settings.SESSION_COOKIE_NAME,
                "value": self.client.cookies[settings.SESSION_COOKIE_NAME].value,
                "url": self.live_server_url,
            }])
            contexto.route("https://**/*", lambda rota: rota.abort())
            pagina = contexto.new_page()
            for caso, aluno in casos.items():
                resposta = pagina.goto(self.live_server_url + reverse("matriculaimpressao", args=[aluno.pk]))
                self.assertEqual(resposta.status, 200)
                caminho = saida / f"matricula-{caso}.pdf"
                salvar_pdf_chromium(pagina, caminho)
            contexto.close()
            browser.close()

        for caso in casos:
            with self.subTest(caso=caso), pdfplumber.open(saida / f"matricula-{caso}.pdf") as pdf:
                textos = [" ".join((p.extract_text() or "").split()) for p in pdf.pages]
                if caso == "extensa":
                    self.assertGreater(len(textos), 3)
                else:
                    self.assertEqual(len(textos), 3)
                for numero, (pag, texto) in enumerate(zip(pdf.pages, textos), start=1):
                    self.assertAlmostEqual(float(pag.width), 595.28, delta=1)
                    self.assertAlmostEqual(float(pag.height), 841.89, delta=1)
                    self.assertGreater(len(texto), 40, f"Folha {numero} vazia ou quase vazia")
                    self.assertIsNone(re.search(r"\b(?:None|null|undefined)\b", texto, re.IGNORECASE))
                    self.assertTrue(all(0 <= c["x0"] < c["x1"] <= pag.width for c in pag.chars))
                    self.assertTrue(all(0 <= c["top"] < c["bottom"] <= pag.height for c in pag.chars))
                self.assertIn("FICHA DE MATRÍCULA", textos[0])
                self.assertIn("TERMO DE AUTORIZAÇÃO", textos[-1])
                self.assertIn("Assinatura do Responsável", textos[-1])
                ficha = next(t for t in textos if "ASS. DO RESPONSÁVEL" in t)
                self.assertIn("ASS. DO FUNCIONÁRIO", ficha)
                renovacoes = next(i for i, t in enumerate(textos) if "RENOVAÇÕES DE MATRÍCULA" in t)
                self.assertLess(textos.index(ficha), renovacoes)
                if caso == "completa":
                    self.assertIn("RUA FICTÍCIA, 123", ficha)
                    self.assertIn("MONTES CLAROS / MG", ficha)
                if caso == "extensa":
                    completo = " ".join(textos)
                    self.assertIn("FIMNOME", completo)
                    self.assertIn("FIMENDERECO", completo)
                    for marcador in marcadores:
                        self.assertEqual(completo.count(marcador), 1)
                else:
                    for folha in pdf.pages[:2]:
                        # Medir a borda preta, ignorando o fundo branco da área imprimível.
                        bordas = [r for r in folha.rects if r["non_stroking_color"] == (0, 0, 0)]
                        fim_mm = max(r["bottom"] for r in bordas) * 25.4 / 72
                        self.assertGreaterEqual(fim_mm, 278)
                        self.assertLessEqual(fim_mm, 289.6)
                    self.assertGreater(max(c["bottom"] for c in pdf.pages[2].chars) * 25.4 / 72, 222)
                    self.assertEqual(renovacoes, 1)
                    self.assertIn("HISTÓRICO DA CRIANÇA", textos[1])
                    self.assertIn("OBSERVAÇÕES", textos[1])
                    self.assertEqual(textos[1].count("RENOVAÇÕES DE MATRÍCULA"), 4)

    def test_documentos_escolares_preservam_a_impressao(self):
        self.client.force_login(get_user_model().objects.create_superuser("qa-impressao-documentos"))
        nome = "ALUNO FICTÍCIO PARA IMPRESSÃO"
        emissao = declaracao.objects.create(nomeDoAluno=nome)
        aluno = Aluno.objects.create(
            codigo=287, nome=nome, mae="MÃE FICTÍCIA", pai="PAI FICTÍCIO",
            nascimento="17/06/2015", naturalidade="MONTES CLAROS", nacionalidade="BRASILEIRA",
            observacao_historico="OBSERVAÇÃO ESCOLAR FICTÍCIA",
        )
        for serie in range(1, 6):
            ano = 2020 + serie
            config = ConfiguracaoAno.objects.create(ano=ano, ch_anual="800", dias_letivos="200")
            registro = RegistroAcademico.objects.create(
                aluno=aluno, ano=ano, serie=serie, resultado="APROVADO",
                escola="ESCOLA FICTÍCIA", carga_horaria=config.ch_anual,
            )
            Nota.objects.create(registro=registro, componente=Nota.MATEMATICA, valor="89")
        periodo = PeriodoBoletim.objects.create(tipo="BIMESTRE", numero=1, ano=2026, turma="5º ANO QA")
        perfil = AlunoBoletim.objects.create(nome=nome, declaracao=emissao)
        boletim = BoletimAluno.objects.create(aluno=perfil, periodo=periodo, faltas_totais=2)
        disciplina = DisciplinaBoletim.objects.create(periodo=periodo, nome="Matemática")
        NotaBoletim.objects.create(boletim=boletim, disciplina=disciplina, nota="89", faltas=2)
        saida = Path("qa_screens/outros-documentos-impressao")
        saida.mkdir(parents=True, exist_ok=True)
        pdf_boletim = saida / "boletim.pdf"
        pdf_boletim.write_bytes(gerar_pdf_boletim(boletim).getvalue())
        renderizar_paginas_pdf(pdf_boletim)

        url_declaracoes = reverse("telaDeclaracao")
        self.client.get(url_declaracoes)
        token_csrf = self.client.cookies[settings.CSRF_COOKIE_NAME].value
        with sync_playwright() as pw:
            browser = pw.chromium.launch(args=["--no-sandbox"])
            contexto = browser.new_context(locale="pt-BR")
            contexto.add_cookies([
                {"name": nome_cookie, "value": self.client.cookies[nome_cookie].value, "url": self.live_server_url}
                for nome_cookie in (settings.SESSION_COOKIE_NAME, settings.CSRF_COOKIE_NAME)
            ])
            contexto.route("https://**/*", lambda rota: rota.abort())
            pagina = contexto.new_page()
            for tipo, arquivo in (
                ("Escolaridade", "escolaridade"), ("Transferência", "transferencia"),
                ("Bolsa Família", "bolsa-familia"), ("Comparecimento", "comparecimento"),
            ):
                pagina.goto(self.live_server_url + url_declaracoes)
                valores = {
                    "tipo": tipo, "nome": nome, "nasc": "2015-06-17",
                    "naturalidade": "MONTES CLAROS", "serie": "5º ANO", "anoCursa": "6",
                    "mae": "MÃE FICTÍCIA", "pai": "PAI FICTÍCIO",
                    "responsavel": "RESPONSÁVEL FICTÍCIO", "ano": "2026",
                    "assinatura": False, "carimbo": False, "datareuniao": "2026-12-11",
                    "horarioin": "08:00", "horariofim": "09:00",
                }
                with pagina.expect_navigation(wait_until="load") as navegacao:
                    pagina.evaluate(
                        """({url, campos}) => {
                            const form = document.createElement("form");
                            form.method = "post"; form.action = url;
                            for (const [nome, valor] of Object.entries(campos)) {
                              const input = document.createElement("input");
                              input.type = "hidden"; input.name = nome; input.value = valor;
                              form.append(input);
                            }
                            document.body.append(form); form.submit();
                        }""",
                        {"url": reverse("imprimirDeclaracao", args=[emissao.pk]), "campos": {
                            "csrfmiddlewaretoken": token_csrf, "dados": json.dumps(valores),
                        }},
                    )
                self.assertEqual(navegacao.value.status, 200)
                salvar_pdf_chromium(pagina, saida / f"{arquivo}.pdf")
            for rota, arquivo in (("historico:historico", "historico"), ("historico:relatorio_aluno", "relatorio")):
                resposta = pagina.goto(self.live_server_url + reverse(rota, args=[aluno.codigo]))
                self.assertEqual(resposta.status, 200)
                salvar_pdf_chromium(pagina, saida / f"{arquivo}.pdf")
            contexto.close()
            browser.close()

        for arquivo in ("escolaridade", "transferencia", "bolsa-familia", "comparecimento", "historico", "relatorio", "boletim"):
            with self.subTest(arquivo=arquivo), pdfplumber.open(saida / f"{arquivo}.pdf") as pdf:
                textos = [" ".join((folha.extract_text() or "").split()) for folha in pdf.pages]
                self.assertIn(nome, " ".join(textos))
                for numero, (folha, texto) in enumerate(zip(pdf.pages, textos), start=1):
                    self.assertGreater(len(texto), 35, f"Folha {numero} sem conteúdo no documento {arquivo}")
                    self.assertAlmostEqual(float(folha.width), 595.28, delta=1)
                    self.assertAlmostEqual(float(folha.height), 841.89, delta=1)
                    self.assertTrue(all(-1 <= c["x0"] and c["x1"] <= folha.width + 1 for c in folha.chars))
                if arquivo != "relatorio":
                    self.assertEqual(len(textos), 1)


@unittest.skipUnless(sync_playwright, "Requer Chromium via Playwright")
class EnderecoBrowserTests(StaticLiveServerTestCase):
    def test_cep_na_matricula(self):
        from playwright.sync_api import expect

        with sync_playwright() as pw:
            browser = pw.chromium.launch(args=["--no-sandbox"])
            pagina = browser.new_page(locale="pt-BR")
            pagina.route("https://**/*", lambda rota: rota.abort())
            consultas = []
            def atender(rota):
                pedido = rota.request.post_data_json
                consultas.append(pedido)
                if pedido["cep"] == "99999999":
                    rota.fulfill(status=404, json={"erro": "inexistente"})
                elif pedido["cep"] == "88888888":
                    rota.abort()
                else:
                    rota.fulfill(json={"rua": "Praça da Sé", "bairro": "Sé",
                                       "cidade": "São Paulo", "estado": "SP"})

            pagina.route("**/matricula-online/cep/", atender)
            pagina.goto(self.live_server_url + "/matricula-online/#/Endereco")
            def campo(nome):
                return pagina.locator(f'[name="{nome}"]')

            cep = campo("cep")
            cep.fill("123")
            cep.blur()
            expect(pagina.get_by_text("Informe os 8 dígitos do CEP.")).to_be_visible(timeout=2500)
            self.assertFalse(consultas)
            cep.fill("01001000")
            expect(campo("rua")).to_have_value("Praça da Sé")
            self.assertEqual(consultas, [{"cep": "01001000"}])
            for chave, valor in [("bairro", "Sé"), ("cidade", "São Paulo"), ("estado", "SP")]:
                expect(campo(chave)).to_have_value(valor)
            campo("numero").fill("12")
            campo("complemento").fill("Sala A")
            campo("rua").fill("Rua manual")
            cep.fill("99999999")
            expect(pagina.get_by_text("CEP não encontrado", exact=False)).to_be_visible()
            expect(campo("cidade")).to_have_value("")
            cep.fill("88888888")
            expect(pagina.get_by_text("Consulta indisponível", exact=False)).to_be_visible()
            campo("bairro").fill("Bairro manual")
            cep.fill("01001-000")
            expect(campo("cidade")).to_have_value("São Paulo")
            expect(campo("rua")).to_have_value("Rua manual")
            expect(campo("bairro")).to_have_value("Bairro manual")
            campo("situacaoCasa").select_option("PROPRIA")
            pagina.get_by_role("button", name="Próximo").click()
            pagina.wait_for_url("**/HistoricoDaCrianca")
            pagina.go_back()
            for nome, valor in [("cep","01001-000"), ("numero","12"), ("complemento","Sala A"),
                                ("rua","Rua manual"), ("situacaoCasa","PROPRIA")]:
                expect(campo(nome)).to_have_value(valor)
            browser.close()

    def test_cep_atrasado_e_edicao_durante_consulta(self):
        from playwright.sync_api import expect

        with sync_playwright() as pw:
            browser = pw.chromium.launch(args=["--no-sandbox"])
            pagina = browser.new_page(locale="pt-BR", viewport={"width": 390, "height": 844})
            pagina.route("https://**/*", lambda rota: rota.abort())
            pagina.goto(self.live_server_url + "/matricula-online/#/Endereco")
            # Resolver em ordem inversa mesmo que o transporte ignore o cancelamento.
            pagina.evaluate("""() => {
                const original = window.fetch;
                window.pendentes = {};
                window.fetch = (url, opcoes) => url !== "/matricula-online/cep/"
                    ? original(url, opcoes)
                    : new Promise(resolve => {
                        window.pendentes[JSON.parse(opcoes.body).cep] = cidade =>
                            resolve(Response.json({rua:"Rua recebida", bairro:"Centro", cidade, estado:"MG"}));
                    });
            }""")
            cep = pagina.locator("#cep")
            cep.fill("12345678")
            expect(pagina.get_by_role("status")).to_contain_text("Consultando CEP")
            cep.fill("87654321")
            pagina.locator("#rua").fill("Rua digitada")
            pagina.evaluate("window.pendentes['87654321']('Cidade atual')")
            expect(pagina.locator("#cidade")).to_have_value("Cidade atual")
            pagina.evaluate("window.pendentes['12345678']('Cidade antiga')")
            pagina.evaluate("() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)))")
            expect(pagina.locator("#cidade")).to_have_value("Cidade atual")
            expect(pagina.locator("#rua")).to_have_value("Rua digitada")
            self.assertTrue(pagina.evaluate("document.documentElement.scrollWidth <= innerWidth"))
            self.assertTrue(pagina.evaluate("""() =>
                document.querySelector(".form-actions").getBoundingClientRect().top >=
                document.querySelector("#situacaoCasa").getBoundingClientRect().bottom"""))
            pagina.screenshot(path="qa_screens/endereco-celular.png", full_page=True)
            browser.close()

    def test_consulta_integrada_com_csrf(self):
        from unittest.mock import patch
        from playwright.sync_api import expect

        with patch("cadastro.cep.consultar_viacep", return_value={
            "rua": "", "bairro": "", "estado": "MG", "cidade": "Cidade de teste",
        }) as via, sync_playwright() as pw:
            browser = pw.chromium.launch(args=["--no-sandbox"])
            pagina = browser.new_page(locale="pt-BR")
            pagina.route("https://**/*", lambda rota: rota.abort())
            pagina.goto(self.live_server_url + "/matricula-online/#/Endereco")
            pagina.locator("#cep").fill("12345678")
            expect(pagina.locator("#cidade")).to_have_value("Cidade de teste")
            via.assert_called_once_with("12345678")
            pagina.locator("#rua").fill("Rua de teste")
            pagina.locator("#numero").fill("S/N")
            pagina.locator("#bairro").fill("Centro")
            pagina.screenshot(path="qa_screens/endereco-desktop.png", full_page=True)
            browser.close()
