import json
from pathlib import Path

from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.test import TestCase
from .models import matricula


class CpfAlunoOpcionalTests(TestCase):
    dados_base = {
        "nomeDoAluno": "ESTUDANTE DE TESTE",
        "temIrmaosEscola": "NAO",
        "problemaSaude": "NAO",
        "tratamentoSaude": "NAO",
        "necessidadeEspecial": "NAO",
        "medicamento": "NAO",
        "internado": "NAO",
        "atendimentoEspecializado": "NAO",
        "salaRecurso": "NAO",
        "gestacao": "NAO",
        "cras": "NAO",
        "visitaSocial": "NAO",
        "conselhoTutelar": "NAO",
        "atendimentoDomiciliar": "NAO",
        "transporteEscolar": "NAO",
    }

    def enviar(self, **alteracoes):
        dados = {**self.dados_base, **alteracoes}
        return self.client.post(
            "/matricula/",
            data=json.dumps(dados),
            content_type="application/json",
        )

    def test_cpf_do_aluno_pode_ficar_em_branco(self):
        resposta = self.enviar(cpfDoAluno="")
        self.assertEqual(resposta.status_code, 201, resposta.content)
        self.assertFalse(matricula.objects.get().cpfDoAluno)

    def test_cpf_valido_informado_e_preservado(self):
        resposta = self.enviar(cpfDoAluno="529.982.247-25")
        self.assertEqual(resposta.status_code, 201, resposta.content)
        self.assertEqual(matricula.objects.get().cpfDoAluno, "529.982.247-25")

    def test_cpf_invalido_informado_e_rejeitado(self):
        resposta = self.enviar(cpfDoAluno="111.111.111-11")
        self.assertEqual(resposta.status_code, 400)
        self.assertEqual(matricula.objects.count(), 0)

    def test_cpf_invalido_de_responsavel_continua_rejeitado(self):
        resposta = self.enviar(cpfMae="111.111.111-11")
        self.assertEqual(resposta.status_code, 400)
        self.assertEqual(matricula.objects.count(), 0)


class IntegracaoPublicaEInternaTests(TestCase):
    def test_historico_exige_login(self):
        response = self.client.get("/historico/")
        self.assertEqual(response.status_code, 302)
        self.assertTrue(response["Location"].startswith("/login/"))

    def test_validacao_publica_nao_redireciona_para_login(self):
        response = self.client.get("/historico/validar/00000000-0000-0000-0000-000000000000/")
        self.assertNotEqual(response.status_code, 302)

    def test_api_matricula_permanece_publica(self):
        response = self.client.post(
            "/matricula/",
            data=json.dumps({}),
            content_type="application/json",
        )
        self.assertNotEqual(response.status_code, 302)

    def test_matricula_online_nao_exige_login(self):
        response = self.client.get("/matricula-online/")
        self.assertNotEqual(response.status_code, 302)

    def test_historico_abre_para_usuario_autenticado(self):
        User = get_user_model()
        user = User.objects.create_user(username="teste")
        from usuarioSec.access_control import GRUPO_HISTORICO
        user.groups.add(Group.objects.get_or_create(name=GRUPO_HISTORICO)[0])
        self.client.force_login(user)
        response = self.client.get("/historico/")
        self.assertEqual(response.status_code, 200)
