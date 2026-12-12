from django.contrib.auth import get_user_model
from django.db import connection
from django.test import TestCase, override_settings
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone

from cadastro.models import matricula
from historico.models import Aluno, ConfiguracaoAno, RegistroAcademico
from site_publico.models import AlunoBoletim, Aviso, BoletimAluno, PaginaPublica, PeriodoBoletim

from .access_control import atribuir_perfis
from .models import LeituraChatWhatsApp, declaracao


@override_settings(EMECA_RBAC_STRICT=True, WA_AKG_SESSION_ID="teste-ativa")
class PainelTestes(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user("operador-qa", first_name="Ana")
        self.client.force_login(self.user)
        self.url = reverse("secretaria_inicio")

    def test_somente_secretaria_sem_consultas_a_outros_modulos(self):
        atribuir_perfis(self.user, ["secretaria"])
        with CaptureQueriesContext(connection) as queries:
            r = self.client.get(self.url)
        self.assertContains(r, "Olá, Ana")
        self.assertContains(r, "Nenhum outro módulo")
        self.assertIn("no-store", r["Cache-Control"])
        sql = " ".join(q["sql"] for q in queries).lower()
        for tabela in ("historico_", "cadastro_", "usuariosec_declaracao", "site_publico_", LeituraChatWhatsApp._meta.db_table.lower()):
            self.assertNotIn(tabela, sql)
        self.assertLessEqual(sql.count('from "auth_group"'), 1)

    def test_entrada_e_acesso_direto(self):
        atribuir_perfis(self.user, ["matriculas"])
        self.assertEqual(self.client.get(self.url).status_code, 403)
        self.assertRedirects(self.client.get(reverse("entrada")), reverse("dashboard"), fetch_redirect_response=False)
        atribuir_perfis(self.user, ["secretaria", "matriculas"])
        self.assertRedirects(self.client.get(reverse("entrada")), self.url, fetch_redirect_response=False)
        r = self.client.get(self.url)
        self.assertContains(r, "Matrículas")
        self.assertNotContains(r, "Declarações")
        self.assertNotContains(r, "Boletins")
        self.assertNotContains(r, "WhatsApp")

    def test_painel_contagens_filtros_e_sessao(self):
        atribuir_perfis(self.user, ["administracao"])
        ano = timezone.localdate().year
        ConfiguracaoAno.objects.create(ano=ano)
        ConfiguracaoAno.objects.create(ano=ano + 4)
        matricula.objects.create(nomeDoAluno="Cadastro sigiloso")
        d = declaracao.objects.create(nomeDoAluno="Cadastro sigiloso")
        aluno = Aluno.objects.create(codigo=123, nome="Cadastro sigiloso")
        RegistroAcademico.objects.create(aluno=aluno, serie=1, ano=ano)
        pessoa = AlunoBoletim.objects.create(nome=aluno.nome, declaracao=d)
        for numero in (1, 2):
            periodo = PeriodoBoletim.objects.create(tipo="BIMESTRE", numero=numero, ano=ano, turma="A", publicado=numero == 1)
            BoletimAluno.objects.create(aluno=pessoa, periodo=periodo)
        outro = get_user_model().objects.create_user("teste-outro")
        for user, sessao, total in ((self.user, "teste-ativa", 3), (outro, "teste-ativa", 12), (self.user, "antiga", 7)):
            LeituraChatWhatsApp.objects.create(usuario=user, sessao=sessao, jid="teste", nao_lidas=total)
        r = self.client.get(self.url)
        self.assertNotContains(r, "Cadastro sigiloso")
        self.assertEqual(r.context["ano_letivo"], ano)
        self.assertEqual([c["valor"] for c in r.context["indicadores"]], [1, 1, 1, 2])
        self.assertEqual(r.context["nao_lidas"], 3)
        self.assertEqual(r.context["rascunhos"], 1)
        self.assertContains(r, "?tipo=sem_notas")
        self.assertContains(r, "?tipo=incompletos")
        self.assertContains(r, "?nao_lidas=1")
        filtrada = self.client.get(reverse("site_publico:gestao_boletins"), {"pendentes": "1"})
        self.assertEqual([p.pk for p in filtrada.context["periodos"]], [periodo.pk])
        self.assertEqual(LeituraChatWhatsApp.objects.get(usuario=self.user, sessao="teste-ativa").nao_lidas, 3)

    def test_avisos_nao_contornam_paginas_desativadas(self):
        PaginaPublica.objects.update_or_create(chave="noticias", defaults={"ativa": False})
        Aviso.objects.create(titulo="Aviso de exemplo", texto="Texto de teste", link="/noticias/?origem=aviso")
        r = self.client.get("/")
        self.assertContains(r, "Aviso de exemplo")
        self.assertNotContains(r, 'href="/noticias/')
