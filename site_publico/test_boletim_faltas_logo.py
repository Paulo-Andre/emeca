"""Regressões de faltas totais (H) e símbolo no PDF dos boletins.

Os testes criam planilhas/dados fictícios e não utilizam informações reais.
"""
from decimal import Decimal
from io import BytesIO
from unittest.mock import patch

import pandas as pd
import pdfplumber
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase

from .boletim_importacao import (
    ImportacaoBoletimErro,
    ler_planilha_boletim,
)
from .boletim_services import (
    _imagem_simbolo_boletim,
    gerar_pdf_boletim,
    importar_dados_boletim,
)
from .models import AlunoBoletim, BoletimAluno, PeriodoBoletim


def planilha_turma(faltas_h=3):
    linhas = [[""] * 12 for _ in range(8)]
    linhas[0][0] = "Notas e Faltas 2º Trimestre Turma 1 Tulipa - 2026"
    linhas[2][6] = "Língua Portuguesa"
    linhas[2][8] = "Matemática"
    linhas[2][10] = "Ciências"
    linhas[3][0] = "Num."
    linhas[3][1] = "Nome"
    linhas[3][6:12] = ["N", "F", "N", "F", "N", "F"]
    linhas[4][0] = 1
    linhas[4][1] = "ALUNA FICTICIA"
    linhas[4][5] = 99  # Antiga coluna F não é a falta real.
    linhas[4][6:12] = [24, faltas_h, 27, 1, 29, 2]
    return pd.DataFrame(linhas)


class ImportacaoFaltasColunaHTests(TestCase):
    def _ler(self, faltas_h):
        arquivo = SimpleUploadedFile("notas.xls", b"planilha-de-teste")
        with patch(
            "site_publico.boletim_importacao.pd.read_excel",
            return_value=planilha_turma(faltas_h),
        ):
            return ler_planilha_boletim(arquivo)

    def test_coluna_h_e_total_nao_soma_decomposicao(self):
        leitura = self._ler(3)
        self.assertEqual(leitura["alunos"][0]["faltas_totais"], 3)
        self.assertEqual(
            [r["faltas"] for r in leitura["alunos"][0]["resultados"]],
            [3, 1, 2],
        )
        resultado = importar_dados_boletim(leitura)
        self.assertEqual(resultado["importados"], 1)
        boletim = BoletimAluno.objects.get()
        self.assertEqual(boletim.faltas_totais, 3)
        self.assertFalse(
            boletim.resultados.filter(faltas__isnull=False).exists()
        )

    def test_zero_em_h_nao_herda_faltas_de_outras_colunas(self):
        leitura = self._ler(0)
        self.assertEqual(leitura["alunos"][0]["faltas_totais"], 0)

    def test_h_vazia_e_traco_sao_zero_para_aluno_existente(self):
        for valor in ("", "-", None):
            with self.subTest(valor=valor):
                leitura = self._ler(valor)
                self.assertEqual(len(leitura["alunos"]), 1)
                self.assertEqual(leitura["alunos"][0]["faltas_totais"], 0)

    def test_h_com_texto_inesperado_permanece_para_revisao(self):
        leitura = self._ler("pendente")
        self.assertIsNone(leitura["alunos"][0]["faltas_totais"])

    def test_linha_sem_aluno_na_coluna_c_nao_gera_nota_nem_falta(self):
        planilha = planilha_turma(3)
        planilha.iat[3, 1] = ""
        planilha.iat[3, 2] = "Nome"
        planilha.iat[4, 1] = ""
        planilha.iat[4, 2] = "ALUNA FICTICIA"
        planilha.iat[5, 0] = 2
        planilha.iat[5, 2] = ""  # Sem aluno na coluna C.
        planilha.iat[5, 6] = 30  # Não pode gerar nota.
        planilha.iat[5, 7] = 9   # Não pode gerar faltas.
        arquivo = SimpleUploadedFile("notas.xls", b"planilha-de-teste")
        with patch(
            "site_publico.boletim_importacao.pd.read_excel",
            return_value=planilha,
        ):
            leitura = ler_planilha_boletim(arquivo)
        self.assertEqual(len(leitura["alunos"]), 1)
        self.assertEqual(leitura["alunos"][0]["nome"], "ALUNA FICTICIA")
        self.assertEqual(leitura["alunos"][0]["faltas_totais"], 3)

    def test_arquivo_sem_coluna_h_mantem_notas_sem_inventar_total(self):
        arquivo = SimpleUploadedFile("notas.xls", b"planilha-de-teste")
        sem_h = planilha_turma().iloc[:, :7].copy()
        with patch(
            "site_publico.boletim_importacao.pd.read_excel",
            return_value=sem_h,
        ):
            leitura = ler_planilha_boletim(arquivo)
        self.assertIsNone(leitura["alunos"][0]["faltas_totais"])


class PDFBoletimSimboloTests(TestCase):
    def test_simbolo_oficial_esta_disponivel_sem_configuracao(self):
        resultado = _imagem_simbolo_boletim(None)
        self.assertIsNotNone(
            resultado,
            "O símbolo institucional padrão precisa estar incluído no projeto.",
        )
        dados, largura, altura = resultado
        self.assertTrue(dados.startswith(b"\x89PNG\r\n\x1a\n"))
        self.assertGreater(largura, 0)
        self.assertGreater(altura, 0)

    def test_pdf_usa_imagem_em_vez_de_apenas_selo_em_texto(self):
        periodo = PeriodoBoletim.objects.create(
            tipo="TRIMESTRE", numero=2, ano=2026,
            turma="1º TESTE", regente="Docente Fictício",
        )
        aluno = AlunoBoletim.objects.create(nome="ALUNA FICTICIA")
        boletim = BoletimAluno.objects.create(
            periodo=periodo, aluno=aluno, faltas_totais=3,
        )
        arquivo = gerar_pdf_boletim(boletim)
        with pdfplumber.open(BytesIO(arquivo.getvalue())) as pdf:
            self.assertTrue(pdf.pages)
            for titulo in ("COMPONENTE CURRICULAR", "NOTA"):
                resultado = pdf.pages[0].search(titulo, regex=False)[0]
                for letra in resultado["chars"]:
                    self.assertEqual(tuple(letra["non_stroking_color"]), (1, 1, 1), titulo)
            self.assertGreater(
                len(pdf.pages[0].images), 0,
                "O PDF deve embutir o símbolo como imagem no cabeçalho.",
            )
        arquivo.close()
