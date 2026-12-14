from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import parse_qs, urlsplit

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse

from cadastro.models import matricula


@override_settings(EMECA_RBAC_STRICT=True)
class MatriculaQualidadeTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.admin = get_user_model().objects.create_superuser("qualidade-operador")
        cls.aluno = matricula.objects.create(
            nomeDoAluno="Aluno sintético", cpfDoAluno="529.982.247-25",
            telefoneMae="00000000000",
        )
        matricula.objects.create(nomeDoAluno="Aluno sem CPF", cpfDoAluno="")

    def setUp(self):
        self.client.force_login(self.admin)

    def test_cpf_invalido_nao_retorna_matriculas(self):
        resposta = self.client.post(reverse("buscar_cadrasto"), {"tipo": "cpf", "busca": "---"})
        self.assertContains(resposta, "Informe um CPF válido")
        self.assertNotContains(resposta, "Aluno sintético")

    def test_cpf_exato_encontra_cadastro_com_mascara(self):
        resposta = self.client.post(reverse("buscar_cadrasto"), {"tipo": "cpf", "busca": "52998224725"})
        self.assertContains(resposta, "Aluno sintético")
        self.assertNotContains(resposta, "Aluno sem CPF")

    def test_atalho_legado_de_declaracoes_abre_o_modulo_atual(self):
        self.assertRedirects(self.client.get(reverse("declaracoes")), reverse("telaDeclaracao"))

    def test_busca_por_nome_pagina_sem_por_dados_no_endereco(self):
        matricula.objects.bulk_create(matricula(nomeDoAluno=f"Lote sintético {i:02}") for i in range(31))
        dados = {"tipo": "nome", "busca": "Lote sintético"}
        primeira = self.client.post(reverse("buscar_cadrasto"), dados)
        self.assertContains(primeira, "Lote sintético 00")
        self.assertNotContains(primeira, "Lote sintético 30")
        segunda = self.client.post(reverse("buscar_cadrasto"), {**dados, "pagina": "2"})
        self.assertContains(segunda, "Lote sintético 30")
        self.assertNotContains(segunda, "Lote sintético 00")

    def test_edicao_salva_descricoes_e_tipo_sem_sobrescrever_responsavel_legado(self):
        self.aluno.quemResponsavel = "Responsável anterior"
        self.aluno.save()
        campos = dict(descricaoBeneficio="Benefício", descricaoAlergia="Alergia",
                      descricaoLaudo="Laudo", tipoResponsavel="OUTRO")
        r = self.client.post(reverse("edit_aluno", args=[self.aluno.pk]),
                             dict(nomeDoAluno=self.aluno.nomeDoAluno, **campos))
        self.assertRedirects(r, reverse("dashboard"))
        self.aluno.refresh_from_db()
        for nome, valor in campos.items():
            self.assertEqual(getattr(self.aluno, nome), valor)
        self.assertEqual(self.aluno.quemResponsavel, "Responsável anterior")

    def test_edicao_rejeita_valor_duplicado_e_tipo_desconhecido(self):
        for invalido in ({"nomePai": ["origem", "pai"]}, {"tipoResponsavel": "desconhecido"}):
            r = self.client.post(reverse("edit_aluno", args=[self.aluno.pk]),
                                 dict(nomeDoAluno="Rascunho", **invalido))
            self.assertEqual(r.status_code, 400)
        self.aluno.refresh_from_db()
        self.assertEqual(self.aluno.nomeDoAluno, "Aluno sintético")

    def test_edicao_incompleta_preserva_campos_ausentes(self):
        resposta = self.client.post(reverse("edit_aluno", args=[self.aluno.pk]), {"nomeDoAluno": "Nome revisto"})
        self.assertRedirects(resposta, reverse("dashboard"))
        self.aluno.refresh_from_db()
        self.assertEqual(self.aluno.nomeDoAluno, "NOME REVISTO")
        self.assertEqual(self.aluno.telefoneMae, "00000000000")

    def test_edicao_com_data_invalida_nao_grava_alteracao_parcial(self):
        resposta = self.client.post(reverse("edit_aluno", args=[self.aluno.pk]), {
            "nomeDoAluno": "Não deve gravar", "dataNascimentoAluno": "2026-02-30",
        })
        self.assertContains(resposta, "Informe uma data válida", status_code=400)
        self.aluno.refresh_from_db()
        self.assertEqual(self.aluno.nomeDoAluno, "Aluno sintético")


class SuperficiesQualidadeTests(TestCase):
    def test_login_preserva_parametros_do_destino(self):
        destino = reverse("gerenciar_acessos") + "?situacao=ativos&pagina=2"
        resposta = self.client.get(destino)
        self.assertEqual(parse_qs(urlsplit(resposta["Location"]).query), {"next": [destino]})

    def test_midia_publica_restringe_destino_real_ao_diretorio_publico(self):
        with TemporaryDirectory() as pasta, self.settings(MEDIA_ROOT=pasta):
            raiz = Path(pasta)
            publica = raiz / "site_publico"
            publica.mkdir()
            protegido = raiz / "privado.pdf"
            protegido.write_bytes(b"fixture privado")
            (publica / "link.pdf").symlink_to(protegido)
            (publica / "publico.pdf").write_bytes(b"fixture publico")
            self.assertEqual(self.client.get(reverse("site_publico_media", args=["site_publico/link.pdf"])).status_code, 404)
            normal = self.client.get(reverse("site_publico_media", args=["site_publico/publico.pdf"]))
            self.assertEqual(normal.status_code, 200)
            self.assertIn("attachment", normal["Content-Disposition"])
            normal.close()


class CentralQualidadeTests(TestCase):
    def test_lista_delegada_nao_consulta_permissoes_por_usuario(self):
        from django.contrib.auth.models import Group
        from django.db import connection
        from django.test.utils import CaptureQueriesContext
        from .access_control import GRUPOS_EMECA

        user_model = get_user_model()
        operador = user_model.objects.create_user("delegado-qualidade")
        operador.groups.add(Group.objects.create(name=GRUPOS_EMECA["usuarios"]))
        self.client.force_login(operador)
        url = reverse("gerenciar_acessos")
        with CaptureQueriesContext(connection) as pequeno:
            self.assertEqual(self.client.get(url).status_code, 200)
        user_model.objects.bulk_create(user_model(username=f"fixture-{i:03}") for i in range(65))
        with CaptureQueriesContext(connection) as grande:
            self.assertContains(self.client.get(url), "fixture-000")
        self.assertLessEqual(len(grande), len(pequeno) + 2)
