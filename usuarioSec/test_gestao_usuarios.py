from secrets import token_urlsafe

from django.contrib.admin.models import LogEntry
from django.contrib.auth import get_user_model
from django.test import Client, TestCase
from django.urls import reverse

from .access_control import GRUPO_SECRETARIA, usuario_tem_modulo


class GestaoUsuariosTests(TestCase):
    def setUp(self):
        self.senha_admin = token_urlsafe(30)
        self.senha_nova = token_urlsafe(30)
        self.senha_anterior = token_urlsafe(30)
        self.User = get_user_model()
        self.admin = self.User.objects.create_superuser("admin-teste", password=self.senha_admin)
        self.alvo = self.User.objects.create_user("conta-teste", password=self.senha_anterior)
        self.client.force_login(self.admin)
        self.url = reverse("gerenciar_acessos")

    def acao(self, acao, **valores):
        return self.client.post(self.url, {
            "acao": acao, "usuario_id": self.alvo.pk, "senha_admin": self.senha_admin, **valores,
        })

    def test_cadastro_separa_matriculas_e_declaracoes(self):
        self.acao("novo", username="operador-ficticio", first_name="Ana", last_name="Teste",
                  email="teste@example.invalid", password1=self.senha_nova, password2=self.senha_nova,
                  perfis=["matriculas"])
        usuario = self.User.objects.get(username="operador-ficticio")
        self.assertTrue(usuario.check_password(self.senha_nova))
        self.assertTrue(usuario_tem_modulo(usuario, "matriculas"))
        self.assertFalse(usuario_tem_modulo(usuario, "declaracoes"))
        self.client.force_login(usuario)
        self.assertEqual(self.client.get(reverse("dashboard")).status_code, 200)
        self.assertEqual(self.client.get(reverse("telaDeclaracao")).status_code, 403)

    def test_redefinicao_invalida_sessao_e_exige_troca(self):
        outro = Client()
        outro.force_login(self.alvo)
        resp = self.acao("senha", password1=self.senha_nova, password2=self.senha_nova, exigir_troca="1")
        self.assertEqual(resp.status_code, 302)
        self.assertFalse(outro.login(username=self.alvo.username, password=self.senha_anterior))
        self.assertNotIn("_auth_user_id", outro.get(reverse("entrada")).wsgi_request.session)
        self.assertTrue(outro.login(username=self.alvo.username, password=self.senha_nova))
        self.assertRedirects(outro.get(reverse("entrada")), reverse("troca_senha_obrigatoria"), fetch_redirect_response=False)
        nova = token_urlsafe(30)
        resp = outro.post(reverse("troca_senha_obrigatoria"), {
            "old_password": self.senha_nova, "new_password1": nova, "new_password2": nova,
        })
        self.assertEqual(resp.status_code, 302)
        self.alvo.refresh_from_db()
        self.assertTrue(self.alvo.check_password(nova))
        self.assertNotIn(self.senha_nova, str(list(LogEntry.objects.values_list("change_message", flat=True))))

    def test_reautenticacao_e_protecao_do_superusuario(self):
        self.acao("estado", ativo="0", senha_admin="errada")
        self.alvo.refresh_from_db()
        self.assertTrue(self.alvo.is_active)
        self.alvo = self.admin
        self.acao("excluir", confirmar=self.admin.username)
        self.acao("estado", ativo="0")
        self.assertTrue(self.User.objects.filter(pk=self.admin.pk, is_active=True).exists())

    def test_estado_altera_possibilidade_de_login(self):
        self.acao("estado", ativo="0")
        self.assertFalse(Client().login(username=self.alvo.username, password=self.senha_anterior))
        self.acao("estado", ativo="1")
        self.assertTrue(Client().login(username=self.alvo.username, password=self.senha_anterior))

    def test_secretaria_legada_preserva_acesso_ate_edicao_explicita(self):
        from django.contrib.auth.models import Group
        self.alvo.groups.add(Group.objects.get(name=GRUPO_SECRETARIA))
        self.assertTrue(usuario_tem_modulo(self.alvo, "matriculas"))
        self.assertTrue(usuario_tem_modulo(self.alvo, "declaracoes"))
        self.acao("editar", username=self.alvo.username, perfis=["secretaria"])
        self.assertTrue(usuario_tem_modulo(self.alvo, "secretaria"))
        self.assertFalse(usuario_tem_modulo(self.alvo, "declaracoes"))

    def test_usuario_comum_e_gestor_delegado_nao_elevam_privilegios(self):
        from django.contrib.auth.models import Group
        from .access_control import GRUPOS_EMECA
        comum = self.User.objects.create_user("gestor-ficticio", password=self.senha_admin)
        self.client.force_login(comum)
        self.assertEqual(self.acao("editar", username=self.alvo.username, perfis=["administracao"]).status_code, 403)
        comum.groups.add(Group.objects.get_or_create(name=GRUPOS_EMECA["usuarios"])[0])
        self.assertEqual(self.client.get(self.url).status_code, 200)
        self.acao("editar", username=self.alvo.username, perfis=["administracao"])
        self.assertFalse(usuario_tem_modulo(self.alvo, "administracao"))

    def test_exclusao_preserva_registros_vinculados(self):
        from .models import LeituraChatWhatsApp
        self.alvo.is_active = False
        self.alvo.save(update_fields=["is_active"])
        registro = LeituraChatWhatsApp.objects.create(usuario=self.alvo, jid="123456789@lid")
        self.acao("excluir", confirmar=self.alvo.username)
        self.assertTrue(self.User.objects.filter(pk=self.alvo.pk).exists())
        self.assertTrue(LeituraChatWhatsApp.objects.filter(pk=registro.pk).exists())

    def test_perfil_reutilizavel_e_conta_sem_modulos(self):
        from .models import PerfilAcessoEMECA
        self.acao("perfil", nome_perfil="Perfil de teste", perfis=["whatsapp", "boletins"])
        perfil = PerfilAcessoEMECA.objects.get(nome="Perfil de teste")
        self.acao("editar", username=self.alvo.username, perfil=f"p:{perfil.pk}", perfis=["whatsapp", "boletins"])
        self.assertTrue(usuario_tem_modulo(self.alvo, "whatsapp"))
        self.assertTrue(usuario_tem_modulo(self.alvo, "boletins"))
        self.acao("editar", username=self.alvo.username)
        self.assertFalse(usuario_tem_modulo(self.alvo, "whatsapp"))
        self.assertFalse(usuario_tem_modulo(self.alvo, "boletins"))
