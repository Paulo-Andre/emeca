from django.test import SimpleTestCase
from usuarioSec.importacao_declaracoes import mapear_colunas


class ColunasCPFOficialTests(SimpleTestCase):
    def test_cpfs_genericos_na_posicao_oficial(self):
        colunas = [""] * 31
        colunas[0] = "NOME"
        colunas[1] = "NASCIMENTO"
        colunas[27:31] = ["CPF DA MAE", "CPF", "CPF", "CPF DO PAI"]
        mapa = mapear_colunas(colunas, legado=True)
        self.assertEqual(mapa["cpf_mae"], 27)
        self.assertEqual(mapa["cpf_responsavel"], 28)
        self.assertEqual(mapa["cpf_aluno"], 29)
        self.assertEqual(mapa["cpf_pai"], 30)

    def test_planilha_diferente_nao_inventa_associacoes(self):
        colunas = ["NOME", "NASCIMENTO", "CPF", "CPF"]
        mapa = mapear_colunas(colunas)
        self.assertIsNone(mapa["cpf_responsavel"])
        self.assertIsNone(mapa["cpf_aluno"])

    def test_genericos_exigem_escolha_fora_do_comando_legado(self):
        colunas = ["NOME", "CPF DA MÃE", "CPF", "CPF", "CPF DO PAI", "Dt. Nasc."]
        self.assertIsNone(mapear_colunas(colunas)["cpf_aluno"])
        mapa = mapear_colunas(colunas, legado=True)
        self.assertEqual(mapa["cpf_aluno"], 3)
        self.assertEqual(mapa["cpf_responsavel"], 2)

    def test_cpf_abreviado_filiacao_e_nascimento_da_mae(self):
        mapa = mapear_colunas(["Data de nascimento mãe", "Nome da mãe", "Dt Nasc Aluno",
                               "Nome completo do aluno", "C.P.F. Resp.", "WhatsApp do pai",
                               "Filiação paterna", "Naturalidade", "C.P.F. do estudante"])
        self.assertEqual([mapa[c] for c in ("mae", "nascimento", "nome", "cpf_responsavel",
                                            "pai", "naturalidade", "cpf_aluno")], [1, 2, 3, 4, 6, 7, 8])
        self.assertEqual(mapa["telefones"]["PAI"], [5])
