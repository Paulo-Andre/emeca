"""Integração com dados fictícios. O backup real é validado fora do banco de testes."""
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management.base import CommandError
from django.db import IntegrityError
from django.test import TestCase
from django.urls import reverse

from .importacao_cpfs_web import CHAVE
from .models import declaracao, TelefoneDeclaracao
from .test_reconciliar_cpfs_declaracoes import _gerar_cpf


class FluxoCPFsWebTestes(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_superuser(username="teste_importacao")
        self.client.force_login(self.user)
        self.url = reverse("importar_alunos")
        pasta = TemporaryDirectory()
        self.addCleanup(pasta.cleanup)
        self.pasta = Path(pasta.name)
        for alvo, valor in (("PASTA", self.pasta), ("_fazer_backup", None)):
            p = patch("usuarioSec.importacao_cpfs_web." + alvo, valor) if valor else patch(
                "usuarioSec.importacao_cpfs_web." + alvo)
            self.backup = p.start()
            self.addCleanup(p.stop)
        self.cpf = _gerar_cpf("529982247")

    def enviar(self, texto, modo="novos", nome="teste.csv"):
        return self.client.post(self.url, {
            "modo_importacao": modo, "acao": "previsualizar",
            "arquivo": SimpleUploadedFile(nome, texto.encode()),
        })

    def agir(self, resposta, acao="confirmar", **campos):
        return self.client.post(self.url, {
            "acao": acao, "token": resposta.context["token"], **campos,
        }, follow=True)

    def aluno(self, **dados):
        return declaracao.objects.create(nomeDoAluno="Lívia Teste",
                                         dataNascimentoAluno=date(2017, 3, 4), **dados)

    def test_opcoes_e_arquivo_invalido(self):
        self.assertContains(self.client.get(self.url), 'name="modo_importacao"', count=3)
        self.assertContains(self.enviar("teste", nome="arquivo.txt"), "Formato não permitido")
        self.assertNotIn(CHAVE, self.client.session)

    def test_novos_previa_mapeamento_confirmacao_e_reenvio(self):
        texto = ("Escola\nNome da mãe;Dt. nasc.;Aluno(a);Filiação paterna;WhatsApp mãe;"
                 "Município de nascimento;Extra;Cel. resp.;CPF aluno\n"
                 f"Ana;2017-03-04;Lívia Teste;João;38999990001;Cidade;X;38999990002;{self.cpf}")
        r = self.enviar(texto)
        self.assertContains(r, "Lívia Teste")
        self.assertNotContains(r, self.cpf)
        self.assertFalse(declaracao.objects.exists())
        self.agir(r)
        registro = declaracao.objects.get()
        self.assertEqual((registro.nomeMae, registro.nomePai, registro.natularidadeAluno),
                         ("Ana", "João", "Cidade"))
        self.assertEqual(registro.dataNascimentoAluno, date(2017, 3, 4))
        self.assertEqual(set(registro.telefones.values_list("tipo", flat=True)), {"MAE", "RESPONSAVEL"})
        self.agir(r)
        self.assertEqual(declaracao.objects.count(), 1)
        self.backup.assert_called_once()

    def test_colunas_ambiguas_exigem_escolha(self):
        r = self.enviar(f"CPF;Filiação 1;Nome;Nasc.\n{self.cpf};Ana;Lívia;04/03/2017")
        self.assertContains(r, "Revisar colunas")
        self.assertNotContains(r, 'value="confirmar"')
        r = self.agir(r, "mapear", col_0="cpf_aluno", col_1="mae", col_2="nome", col_3="nascimento")
        self.assertContains(r, "CPF do aluno")
        self.agir(r)
        self.assertEqual(declaracao.objects.get().nomeMae, "Ana")

    def test_alteracao_preserva_vazios_e_telefones(self):
        a = self.aluno(nomeMae="Ana", turmaDoAluno="Anterior")
        a.telefones.create(tipo="MAE", telefone="(38) 99999-0001")
        r = self.enviar("Turma;Nasc;Mãe;Nome;WhatsApp mãe\nNova;04/03/2017;; LIVIA   teste;38999990002",
                        "dados")
        self.assertContains(r, "Anterior")
        self.assertContains(r, "Nova")
        self.agir(r)
        a.refresh_from_db()
        self.assertEqual((a.nomeMae, a.turmaDoAluno, a.telefones.count()), ("Ana", "Nova", 2))
        self.assertEqual(a.nomeDoAluno, "Lívia Teste")

    def test_somente_cpfs_rota_anterior(self):
        a = self.aluno(turmaDoAluno="A")
        self.url = reverse("importar_cpfs")
        r = self.enviar(f"CPF do aluno;Nome;Nascimento;Turma\n{self.cpf};Livia Teste;04/03/2017;B",
                        "atualizar")
        self.agir(r)
        a.refresh_from_db()
        self.assertEqual(a.turmaDoAluno, "A")
        self.assertTrue(a.cpfDoAluno)
        self.assertFalse(a.telefones.exists())

    def test_cadastro_alterado_apos_previa(self):
        a = self.aluno()
        r = self.enviar("Nome;Nascimento;Turma\nLivia Teste;04/03/2017;B", "dados")
        a.turmaDoAluno = "C"
        a.save()
        self.assertContains(self.agir(r), "mudaram")
        a.refresh_from_db()
        self.assertEqual(a.turmaDoAluno, "C")

    def test_duplicados_no_banco_na_planilha_e_datas_invalidas(self):
        self.aluno()
        self.aluno()
        r = self.enviar("Nome;Nascimento;Turma\nLivia Teste;04/03/2017;B\nAna;31/02/2018;A\n"
                        "Bia;01/02/2018;A\nBIA;01/02/2018;B", "dados")
        for motivo in ("cadastro correspondente", "Nascimento inválido", "repetido na planilha"):
            self.assertContains(r, motivo)
        self.assertNotContains(r, 'value="confirmar"')

    def test_cpfs_invalidos_conflitantes_e_reutilizados(self):
        self.aluno(cpfDoAluno=self.cpf)
        for nome, cpf, motivo, modo in [
            ("Outra", self.cpf, "outro aluno", "novos"),
            ("Outra", "11111111111", "inválido", "novos"),
            ("Livia Teste", _gerar_cpf("123456789"), "divergente", "cpfs"),
        ]:
            r = self.enviar(f"Nome;Nascimento;CPF aluno\n{nome};04/03/2017;{cpf}", modo)
            self.assertContains(r, motivo)
            self.assertNotContains(r, 'value="confirmar"')

    def test_sem_previa_cancelamento_e_token_invalido(self):
        self.client.post(self.url, {"acao": "confirmar"})
        r = self.enviar("Nome;Nascimento\nTeste;04/03/2017")
        self.client.post(self.url, {"acao": "confirmar", "token": "outra"})
        self.agir(r, "cancelar")
        self.assertNotIn(CHAVE, self.client.session)
        self.assertFalse(list(self.pasta.iterdir()))
        self.backup.assert_not_called()

    def test_erro_backup_e_rollback(self):
        texto = "Nome;Nascimento;Telefone pai\nTeste;04/03/2017;38999990001"
        self.backup.side_effect = CommandError("falha")
        self.assertContains(self.agir(self.enviar(texto)), "backup")
        self.assertFalse(declaracao.objects.exists())
        self.backup.side_effect = None
        with patch.object(TelefoneDeclaracao.objects, "bulk_create", side_effect=IntegrityError()):
            self.assertContains(self.agir(self.enviar(texto)), "banco")
        self.assertFalse(declaracao.objects.exists())

    def test_acesso_restrito(self):
        self.client.force_login(get_user_model().objects.create_user(username="sem_acesso"))
        for nome in ("importar_alunos", "importar_cpfs"):
            r = self.client.post(reverse(nome), {"acao": "confirmar"})
            self.assertIn(r.status_code, (302, 403))
        self.backup.assert_not_called()

    def test_mesmo_nome_outro_nascimento_e_reimportacao(self):
        self.aluno()
        texto = "Nome;Nascimento\nLivia Teste;05/03/2017\nLivia Teste;04/03/2017"
        r = self.enviar(texto)
        self.assertEqual(r.context["total"], 1)
        self.agir(r)
        self.assertEqual(declaracao.objects.count(), 2)
        self.assertEqual(self.enviar(texto).context["total"], 0)

    def test_colunas_repetidas_e_obrigatorias(self):
        r = self.enviar("Nome;Nome;Nasc\nAna;Bia;03/02/2016")
        self.assertContains(r, "Revisar colunas")
        r = self.agir(r, "mapear", col_0="nome", col_1="nome", col_2="nascimento")
        self.assertContains(r, "mais de uma coluna")
        r = self.agir(r, "mapear", col_1="nome", col_2="ignorar")
        self.assertContains(r, "obrigatória")
        self.assertFalse(declaracao.objects.exists())

    def test_real_xlsx_sem_posicoes_fixas(self):
        from io import BytesIO
        from openpyxl import Workbook
        arquivo = BytesIO()
        wb = Workbook()
        wb.active.append(["Relatório sintético"])
        wb.active.append(["Extra"] * 55 + ["Nome da Mãe", "Dt Nasc. Aluno", "Nome completo", "UF"])
        wb.active.append([""] * 55 + ["Ana", date(2018, 12, 10), "Criança Teste", "MG"])
        wb.save(arquivo)
        r = self.client.post(self.url, {"arquivo": SimpleUploadedFile("teste.xlsx", arquivo.getvalue())})
        self.agir(r)
        a = declaracao.objects.get()
        self.assertEqual((a.nomeMae, a.nomeDoAluno, a.ufAluno), ("Ana", "Criança Teste", "MG"))

    def test_paginacao_sem_gravar(self):
        texto = "Nome;Nascimento\n" + "\n".join(f"Teste {i};04/03/2017" for i in range(55))
        r = self.enviar(texto)
        self.assertEqual(r.context["total"], 55)
        r = self.agir(r, "pagina", pagina="2")
        self.assertEqual(len(r.context["itens"]), 5)
        self.assertFalse(declaracao.objects.exists())

    def test_expiracao_e_integridade_do_arquivo(self):
        texto = "Nome;Nascimento\nTeste;04/03/2017"
        r = self.enviar(texto)
        next(self.pasta.iterdir()).write_bytes(b"alterado")
        self.assertContains(self.agir(r), "O arquivo mudou")
        r = self.enviar(texto)
        sessao = self.client.session
        sessao[CHAVE]["inicio"] = 0
        sessao.save()
        self.assertContains(self.agir(r), "expirou")
        self.backup.assert_not_called()

    def test_preserva_boletins_e_so_liga_o_perfil_da_previa(self):
        from site_publico.models import AlunoBoletim, BoletimAluno, PeriodoBoletim
        periodo = PeriodoBoletim.objects.create(tipo="BIMESTRE", numero=1, ano=2026, turma="A")
        for nascimento in (date(2017, 3, 4), date(2017, 4, 3), None):
            perfil = AlunoBoletim.objects.create(nome="Criança Teste", data_nascimento=nascimento)
            BoletimAluno.objects.create(aluno=perfil, periodo=periodo, faltas_totais=4)
        antes = list(BoletimAluno.objects.order_by("pk").values())
        r = self.enviar("Nome;Nascimento\nCrianca Teste;04/03/2017")
        self.assertContains(r, "Vincular boletim sem declaração")
        self.agir(r)
        self.assertEqual(list(BoletimAluno.objects.order_by("pk").values()), antes)
        vinculado = AlunoBoletim.objects.get(declaracao__isnull=False)
        self.assertEqual(vinculado.data_nascimento, date(2017, 3, 4))
        self.assertEqual(vinculado.declaracao_id, declaracao.objects.get().pk)

    def test_dados_nao_trocam_documento_ou_responsavel(self):
        a = self.aluno(nomeMae="Ana", turmaDoAluno="A")
        r = self.enviar("Nome;Nascimento;Nome mãe;Turma\nLivia Teste;04/03/2017;Bia;B", "dados")
        self.assertContains(r, "divergente")
        self.assertFalse(r.context["total"])
        a.refresh_from_db()
        self.assertEqual((a.nomeMae, a.turmaDoAluno), ("Ana", "A"))
