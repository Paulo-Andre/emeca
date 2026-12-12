from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.test import TestCase, override_settings
from django.urls import reverse

from usuarioSec.access_control import GRUPOS_EMECA

from .integridade import consultar_integridade
from .models import Aluno, ConfiguracaoAno, MatrizCurricularVersao, Nota, RegistroAcademico


@override_settings(EMECA_RBAC_STRICT=True)
class NavegacaoHistoricoTests(TestCase):
    def setUp(self):
        self.admin = get_user_model().objects.create_superuser("admin-historico-fixture")
        self.client.force_login(self.admin)
        self.auditoria = reverse("historico:integridade_dados")
        self.anos = reverse("historico:dados_extras_anuais")

    def test_contagens_dos_cards_sao_reutilizadas_na_paginacao(self):
        aluno = Aluno.objects.create(codigo=2031, nome="Aluno fictício")
        RegistroAcademico.objects.create(aluno=aluno, ano=2031, serie=2)
        for tipo in ("", "sem_notas", "sem_matriz"):
            with self.subTest(tipo=tipo), self.assertNumQueries(6):
                pagina, cards = consultar_integridade({"tipo": tipo})
                total = sum(c["total"] for c in cards if not tipo or c["tipo"] == tipo)
                self.assertEqual(pagina.paginator.count, total)
                self.assertEqual(len(pagina), total)

    def test_contagens_e_paginacao_acima_de_cinquenta(self):
        alunos = Aluno.objects.bulk_create(
            Aluno(codigo=i, nome=f"Aluno fictício {i:02}") for i in range(1, 64)
        )
        RegistroAcademico.objects.bulk_create(
            RegistroAcademico(aluno=aluno, ano=2031, serie=2) for aluno in alunos
        )
        resposta = self.client.get(self.auditoria, {"tipo": "incompletos", "pagina": 2})
        self.assertEqual(resposta.context["pagina"].paginator.count, 63)
        self.assertEqual(resposta.context["pagina"].number, 2)
        self.assertEqual({card["total"] for card in resposta.context["cards"][:3]}, {63})

    def test_filtros_usam_o_mesmo_registro_e_reconhecem_nome_invalido(self):
        aluno = Aluno.objects.create(codigo=41, nome="19/04/2017")
        RegistroAcademico.objects.create(aluno=aluno, ano=2032, serie=1)
        RegistroAcademico.objects.create(aluno=aluno, ano=2031, serie=2)
        filtro = {"tipo": "invalidos", "q": "41", "ano": 2032, "serie": 1}
        resposta = self.client.get(self.auditoria, filtro)
        self.assertContains(resposta, "19/04/2017")
        self.assertEqual(resposta.context["pagina"].paginator.count, 1)
        filtro["serie"] = 2
        self.assertEqual(self.client.get(self.auditoria, filtro).context["pagina"].paginator.count, 0)

    def test_homonimos_mantem_cadastros_e_correcao_independentes(self):
        for codigo in (41, 42):
            Aluno.objects.create(codigo=codigo, nome="Homônimo de teste")
        resposta = self.client.get(self.auditoria, {"tipo": "duplicados", "ordem": "-nome"})
        self.assertEqual(resposta.context["pagina"].paginator.count, 2)
        for codigo in (41, 42):
            self.assertContains(resposta, reverse("historico:aluno_editar", args=[codigo]))
        self.assertEqual(Aluno.objects.count(), 2)

    def test_ordena_por_ano_e_conta_ocorrencias_de_tipos_distintos(self):
        aluno = Aluno.objects.create(codigo=55, nome="Aluno fictício")
        primeiro = RegistroAcademico.objects.create(aluno=aluno, ano=2031, serie=2)
        segundo = RegistroAcademico.objects.create(aluno=aluno, ano=2032, serie=3)
        Nota.objects.create(registro=segundo, componente=Nota.MATEMATICA, valor="87")
        resposta = self.client.get(self.auditoria, {"ordem": "ano"})
        pagina = resposta.context["pagina"]
        self.assertEqual(pagina.paginator.count, 4)
        self.assertEqual([linha["audit_ano"] for linha in pagina], [2031, 2031, 2032, None])
        self.assertEqual([linha["audit_id"] for linha in pagina][:2], [primeiro.pk] * 2)

    def test_correcao_retorna_com_filtros_sem_redirecionar_a_outro_site(self):
        aluno = Aluno.objects.create(codigo=41, nome="Nome fictício")
        destino = reverse("historico:aluno_editar", args=[aluno.codigo])
        resposta = self.client.post(destino + "?origem=integridade&tipo=incompletos&ano=2031&q=41",
                                    {"codigo": 41, "nome": "Nome corrigido", "ativo": "on"})
        self.assertTrue(resposta["Location"].startswith(self.auditoria))
        self.assertIn("tipo=incompletos", resposta["Location"])
        self.assertIn("ano=2031", resposta["Location"])

    def test_cria_2031_2032_2101_e_ano_anterior_sem_duplicar(self):
        for ano in (2031, 2032, 2101, 1899):
            resposta = self.client.post(self.anos, {"acao": "novo", "ano": ano, "dias_letivos": 200, "municipio": "Município fictício"})
            self.assertEqual(resposta.status_code, 302)
        resposta = self.client.post(self.anos, {"acao": "novo", "ano": 2031, "municipio": "Município fictício"})
        self.assertContains(resposta, "já existe")
        self.assertEqual(list(ConfiguracaoAno.objects.values_list("ano", flat=True)), [1899, 2031, 2032, 2101])

    def test_edita_e_copia_parametros_sem_regravar_historico_individual(self):
        matriz = MatrizCurricularVersao.objects.create(codigo="QA", nome="Grade fictícia", vigente_de=2030)
        aluno = Aluno.objects.create(codigo=55, nome="Aluno fictício")
        registro = RegistroAcademico.objects.create(
            aluno=aluno, ano=2031, serie=3, carga_horaria="837:40", matriz_curricular=matriz,
        )
        nota = Nota.objects.create(registro=registro, componente=Nota.MATEMATICA, valor="87")
        config = ConfiguracaoAno.objects.create(ano=2031, ch_anual="800", matriz_curricular=matriz)
        copiar = self.client.get(self.anos, {"novo": 1, "copiar": config.pk})
        self.assertEqual(copiar.context["form_novo"].initial["ch_anual"], "800")
        resposta = self.client.post(self.anos, {
            "acao": "editar", "config_id": config.pk, "ano": 2032,
            "ch_anual": "850", "matriz_curricular": matriz.pk, "municipio": "Município fictício",
        })
        self.assertEqual(resposta.status_code, 302)
        config.refresh_from_db()
        registro.refresh_from_db()
        nota.refresh_from_db()
        self.assertEqual((config.ano, config.ch_anual), (2031, "850"))
        self.assertEqual((registro.ano, registro.carga_horaria, registro.matriz_curricular_id), (2031, "837:40", matriz.pk))
        self.assertEqual(nota.valor, "87")

    def test_valida_parametros_e_filtra_anos(self):
        ConfiguracaoAno.objects.create(ano=2031)
        ConfiguracaoAno.objects.create(ano=1965)
        resposta = self.client.get(self.anos, {"q": "203", "matriz": "sem"})
        self.assertEqual([linha["config"].ano for linha in resposta.context["linhas"]], [2031])
        resposta = self.client.post(self.anos, {
            "acao": "novo", "ano": 2032, "municipio": "Município fictício",
            "ch_anual": "800:72", "dias_letivos": 999, "media_minima": "111", "data_conclusao": "30/02/2032",
        })
        self.assertEqual(set(resposta.context["form_novo"].errors),
                         {"ch_anual", "dias_letivos", "media_minima", "data_conclusao"})
        self.assertFalse(ConfiguracaoAno.objects.filter(ano=2032).exists())

    def test_ano_vinculado_nao_pode_ser_excluido_no_admin(self):
        config = ConfiguracaoAno.objects.create(ano=2031)
        RegistroAcademico.objects.create(ano=2031, serie=2)
        url = reverse("admin:historico_configuracaoano_delete", args=[config.pk])
        resposta = self.client.post(url, {"post": "yes"})
        self.assertEqual(resposta.status_code, 200)
        self.assertContains(resposta, "Ano letivo 2031 com registros escolares")
        self.assertTrue(ConfiguracaoAno.objects.filter(pk=config.pk).exists())

    def test_correcao_de_registro_isola_a_matriz_e_o_vinculo_confirmado(self):
        aluno = Aluno.objects.create(codigo=38, nome="Aluno fictício")
        matriz = MatrizCurricularVersao.objects.create(codigo="FICTICIA", nome="Grade exemplo", vigente_de=2031)
        registro = RegistroAcademico.objects.create(ano=2031, nome_original=aluno.nome, serie=2, carga_horaria="800")
        Nota.objects.create(registro=registro, componente=Nota.MATEMATICA, valor="87")
        url = reverse("historico:corrigir_registro_integridade", args=[registro.pk])
        self.client.get(url)
        registro.refresh_from_db()
        self.assertIsNone(registro.aluno_id)
        resposta = self.client.post(url, {"codigo_aluno": 38, "matriz_curricular": matriz.pk})
        self.assertEqual(resposta.status_code, 302)
        registro.refresh_from_db()
        self.assertEqual((registro.aluno_id, registro.matriz_curricular_id, registro.carga_horaria),
                         (aluno.pk, matriz.pk, "800"))
        self.assertEqual(registro.notas.get().valor, "87")

    def test_modulos_respeitam_permissoes_e_submenu_usa_rotas_existentes(self):
        usuario = get_user_model().objects.create_user("operador-declaracoes-fixture")
        grupo = Group.objects.create(name=GRUPOS_EMECA["declaracoes"])
        usuario.groups.add(grupo)
        self.client.force_login(usuario)
        self.assertEqual(self.client.get(self.auditoria).status_code, 403)
        self.assertEqual(self.client.post(self.anos, {"acao": "novo", "ano": 2032}).status_code, 403)
        resposta = self.client.get(reverse("telaDeclaracao"), {"novo": "1"})
        self.assertContains(resposta, "declarations-nav")
        self.assertNotContains(resposta, reverse("importar_alunos"))
        self.assertContains(resposta, 'aria-current="page"')
        self.assertEqual(self.client.get(reverse("importar_alunos")).status_code, 403)
        self.client.force_login(self.admin)
        self.assertContains(self.client.get(reverse("telaDeclaracao")), reverse("importar_alunos"))
