"""Regressão: a impressão deve funcionar em aba HTTP e manter o template original."""
import json
from unittest.mock import patch

from django.test import RequestFactory, TestCase
from django.template.loader import get_template
from django.utils.html import strip_tags
from datetime import date, time

from usuarioSec.views import imprimirDeclaracao, normalizar_serie


class ImpressaoDeclaracoesTestes(TestCase):
    def test_normaliza_series_sem_repetir_ordinal_ou_ano(self):
        for entrada in ("3", "3º", "3°", "3º ano", "3° ano", "Terceiro ano", "3º A", "5º Girassol"):
            with self.subTest(entrada=entrada):
                self.assertEqual(normalizar_serie(entrada), "3º ano" if entrada.startswith(("3", "Terceiro")) else "5º ano")

    def setUp(self):
        self.factory = RequestFactory()
        self.dados = {
            "tipo": "Transferência",
            "nome": "ALUNO FICTICIO",
            "nasc": "2015-06-17",
            "naturalidade": "MONTES CLAROS",
            "serie": "5º ANO",
            "mae": "MAE FICTICIA",
            "pai": "PAI FICTICIO",
            "ano": "2026",
            "anoCursa": "6",
            "assinatura": False,
            "carimbo": False,
        }

    @patch("usuarioSec.views.render")
    def test_form_post_abre_template_correto(self, renderizar):
        request = self.factory.post("/imprimirDeclaracao/1/", {
            "dados": json.dumps(self.dados)
        })
        imprimirDeclaracao(request, 1)
        self.assertEqual(renderizar.call_args.args[1], "declaracoes/transferencia.html")
        contexto = renderizar.call_args.args[2]
        self.assertEqual(contexto["nome"], "ALUNO FICTICIO")
        self.assertEqual(contexto["serie"], "5º ano")
        self.assertEqual(contexto["serie_formatada"], "5º ano")
        self.assertEqual(contexto["serie_apta"], "6º ano")
        self.assertEqual(contexto["ano_ingresso"], "")

    @patch("usuarioSec.views.render")
    def test_emissao_usa_campos_manualmente_editados_sem_persistir(self, renderizar):
        dados = {**self.dados, "serie": "5º Girassol", "ano": "2022", "serieApta": "3° ano",
                 "anoIngresso": "2023", "situacao": "Retido", "observacoes": "Texto manual"}
        request = self.factory.post("/imprimirDeclaracao/1/", {"dados": json.dumps(dados)})
        imprimirDeclaracao(request, 1)
        contexto = renderizar.call_args.args[2]
        self.assertEqual(contexto["serie"], "5º ano")
        self.assertEqual(contexto["serie_apta"], "3º ano")
        self.assertEqual(contexto["ano"], "2022")
        self.assertEqual(contexto["ano_ingresso"], "2023")
        self.assertEqual(contexto["situacao"], "Retido")
        self.assertEqual(contexto["observacoes"], "Texto manual")

    def test_campos_obrigatorios_ausentes_exibem_erro_especifico(self):
        resposta = imprimirDeclaracao(self.factory.post("/imprimirDeclaracao/1/", {
            "dados": json.dumps({"tipo": "Transferência", "nome": "Teste"})
        }), 1)
        self.assertEqual(resposta.status_code, 400)
        self.assertIn("série cursada", json.loads(resposta.content)["mensagem"])

    @patch("usuarioSec.views.render")
    def test_regencia_escolar_conforme_situacao(self, renderizar):
        esperadas = {
            "Concluiu": "Concluiu o 5º ano",
            "Cursou": "Cursou o 5º ano",
            "Cursando": "Está cursando o 5º ano",
            "Matriculado": "Está matriculado(a) no 5º ano",
            "Aprovado": "Foi aprovado(a) no 5º ano",
            "Retido": "Foi retido(a) no 5º ano",
            "Apto a cursar": "Está apto(a) a ingressar no 6º ano",
            "Transferido": "Foi transferido(a) do 5º ano",
        }
        for situacao, frase in esperadas.items():
            with self.subTest(situacao=situacao):
                dados = {**self.dados, "tipo": "Escolaridade", "situacao": situacao}
                request = self.factory.post("/imprimirDeclaracao/1/", {"dados": json.dumps(dados)})
                imprimirDeclaracao(request, 1)
                self.assertEqual(renderizar.call_args.args[2]["frase_situacao"], frase)

    @patch("usuarioSec.views.render")
    def test_json_antigo_continua_compativel(self, renderizar):
        request = self.factory.post("/imprimirDeclaracao/1/",
                                    data=json.dumps(self.dados),
                                    content_type="application/json")
        imprimirDeclaracao(request, 1)
        self.assertEqual(renderizar.call_args.args[1], "declaracoes/transferencia.html")

    def test_form_post_invalido_retorna_400(self):
        request = self.factory.post("/imprimirDeclaracao/1/", {"dados": "invalido"})
        self.assertEqual(imprimirDeclaracao(request, 1).status_code, 400)

    def test_empresa_usa_a_mesma_declaracao_de_escolaridade_do_botao(self):
        dados = {**self.dados, "tipo": "Empresa"}
        request = self.factory.post("/imprimirDeclaracao/1/", {"dados": json.dumps(dados)})
        resposta = imprimirDeclaracao(request, 1)
        self.assertContains(resposta, "DECLARAÇÃO DE ESCOLARIDADE")
        self.assertContains(resposta, dados["nome"])

    def test_tipo_nao_textual_e_recusado_sem_erro_interno(self):
        for tipo in ([], {}, 1, None):
            with self.subTest(tipo=tipo):
                request = self.factory.post("/imprimirDeclaracao/1/", {"dados": json.dumps({"tipo": tipo})})
                self.assertEqual(imprimirDeclaracao(request, 1).status_code, 400)
    @patch("usuarioSec.views.render")
    def test_serie_apta_selecionada_e_normalizada_sem_sobrescrita(self, renderizar):
        for escolhida, esperada in (("1", "1º ano"), ("5", "5º ano"), ("9", "9º ano")):
            with self.subTest(escolhida=escolhida):
                dados = {**self.dados, "tipo": "Transferência", "serieApta": escolhida}
                req = self.factory.post("/imprimirDeclaracao/1/", {"dados": json.dumps(dados)})
                imprimirDeclaracao(req, 1)
                self.assertEqual(renderizar.call_args.args[2]["serie_apta"], esperada)

    @patch("usuarioSec.views.render")
    def test_comparecimento_respeita_vinculo_sem_assumir_responsavel_legal(self, renderizar):
        for vinculo, nome in (("PAI", "Paulo de Exemplo"), ("MAE", "Maria de Exemplo"),
                               ("RESPONSAVEL", "Joana de Exemplo"), ("OUTRO", "Pessoa Convidada de Exemplo")):
            with self.subTest(vinculo=vinculo):
                dados = {"tipo": "Comparecimento", "nome": "ALUNO FICTICIO", "nasc": "2015-01-02",
                         "responsavel": nome,
                         "vinculo": vinculo, "datareuniao": "2026-12-28", "horarioin": "09:00", "horariofim": "10:00"}
                request = self.factory.post("/imprimirDeclaracao/1/", {"dados": json.dumps(dados)})
                imprimirDeclaracao(request, 1)
                self.assertEqual(renderizar.call_args.args[1], "declaracoes/comparecimento.html")
                self.assertEqual(renderizar.call_args.args[2]["frase_comparecimento"], nome)


    def test_texto_impresso_usa_vinculo_generico_e_frase_da_data(self):
        contexto = {"nome": "ALUNO FICTICIO", "nasc": "02 / 01 / 2015", "frase_comparecimento": "Maria de Exemplo",
                    "vinculo": "MAE", "datareuniao": date(2026, 12, 28), "horarioin": time(9, 0), "horariofim": time(10, 0),
                    "assinatura": False, "carimbo": False, "data_emissao": date(2026, 12, 28), "data_atual": date(2026, 12, 28)}
        texto = strip_tags(get_template("declaracoes/comparecimento.html").render(contexto))
        self.assertIn("Maria de Exemplo, responsável pelo(a) estudante abaixo identificado(a):", texto)
        self.assertIn("Compareceu a esta instituição de ensino no dia", texto)
        self.assertIn("no período das", texto)
        self.assertNotIn("acompanhando o(a) aluno(a)", texto)
        self.assertNotIn("responsável legal", texto)

    def test_outro_tem_texto_neutro_sem_presumir_responsabilidade(self):
        contexto = {"nome": "ALUNO FICTICIO", "nasc": "02 / 01 / 2015", "frase_comparecimento": "Pessoa Convidada",
                    "vinculo": "OUTRO", "datareuniao": date(2026, 12, 28), "horarioin": time(9, 0), "horariofim": time(10, 0),
                    "assinatura": False, "carimbo": False, "data_emissao": date(2026, 12, 28), "data_atual": date(2026, 12, 28)}
        texto = strip_tags(get_template("declaracoes/comparecimento.html").render(contexto))
        self.assertIn("Pessoa Convidada compareceu para tratar de assuntos relacionados ao estudante abaixo identificado(a):", texto)
        self.assertIn("O atendimento para tratar de assuntos relacionados ao estudante ocorreu nesta instituição de ensino no dia", texto)
        self.assertNotIn("responsável pelo(a) estudante", texto)
        self.assertNotIn("responsável legal", texto)
        self.assertNotIn("acompanhando o(a) aluno(a)", texto)

    def test_comparecimento_exige_nome_de_quem_foi(self):
        dados = {"tipo": "Comparecimento", "nome": "ALUNO FICTICIO", "vinculo": "OUTRO", "datareuniao": "2026-12-28"}
        response = imprimirDeclaracao(self.factory.post("/imprimirDeclaracao/1/", {"dados": json.dumps(dados)}), 1)
        self.assertEqual(response.status_code, 400)
        self.assertIn("nome da pessoa", json.loads(response.content)["mensagem"])
