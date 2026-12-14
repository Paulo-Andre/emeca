from secrets import token_urlsafe
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse

from .access_control import usuario_tem_modulo
from .models import ContatoAgendaWhatsApp, LimpezaWhatsApp
from .sessao_whatsapp import sessao_atual_id


class ReautenticacaoPrioridadeTests(TestCase):
    def setUp(self):
        self.segredo = token_urlsafe(30)
        self.admin = get_user_model().objects.create_superuser("operador-fixture", password=self.segredo)
        self.conta = get_user_model().objects.create_user("usuario-fixture")
        self.client.force_login(self.admin)

    def postar(self, acao, **campos):
        return self.client.post(reverse("gerenciar_acessos"),
            {"acao": acao, "usuario_id": self.conta.pk, "username": self.conta.username, **campos})

    def test_edicao_rotineira_e_modulo_operacional_sem_senha(self):
        self.postar("editar", first_name="Nome atualizado", perfis=["matriculas"])
        self.conta.refresh_from_db()
        self.assertEqual(self.conta.first_name, "Nome atualizado")
        self.assertTrue(usuario_tem_modulo(self.conta, "matriculas"))

    def test_elevacao_exige_senha_e_prazo_curto(self):
        self.postar("editar", perfis=["administracao"])
        self.assertFalse(usuario_tem_modulo(self.conta, "administracao"))
        self.postar("editar", perfis=["administracao"], senha_admin=self.segredo)
        self.assertTrue(usuario_tem_modulo(self.conta, "administracao"))
        nova = token_urlsafe(30)
        self.postar("senha", password1=nova, password2=nova)
        self.conta.refresh_from_db()
        self.assertTrue(self.conta.check_password(nova))
        with patch("usuarioSec.gestao_usuarios.time.time", return_value=9999999999):
            outra = token_urlsafe(30)
            self.postar("senha", password1=outra, password2=outra)
        self.conta.refresh_from_db()
        self.assertTrue(self.conta.check_password(nova))

    def test_usuario_comum_nao_pode_editar_ao_ignorar_a_interface(self):
        self.client.force_login(self.conta)
        self.assertEqual(self.postar("editar", first_name="Indevido").status_code, 403)
        self.conta.refresh_from_db()
        self.assertFalse(self.conta.first_name)


@override_settings(WA_AKG_SESSION_ID="wa-fixture", WA_AKG_LIMPEZA_PESSOAL_SESSAO="")
class VinculoPrioridadeTests(TestCase):
    def setUp(self):
        admin = get_user_model().objects.create_superuser("operador-whatsapp-fixture")
        self.client.force_login(admin)
        self.contato = ContatoAgendaWhatsApp.objects.create(
            sessao="wa-fixture", telefone_jid="fixture", nome="Contato fictício",
        )

    @patch("usuarioSec.whatsapp_views.gateway_configurado", return_value=True)
    @patch("usuarioSec.whatsapp_views.obter_sessao", side_effect=[
        {"data": {"status": "CONNECTED"}}, {"data": {"status": "LOGGED_OUT"}},
    ])
    @patch("usuarioSec.whatsapp_views.desvincular_sessao",
           return_value={"status": True, "data": {"status": "LOGGED_OUT", "authRevoked": True}})
    def test_logout_sem_consentimento_recusado(self, logout, estado, config):
        self.client.post(reverse("whatsapp_desconectar"),
            {"acao": "desvincular", "confirmacao": "DESVINCULAR", "wa_session_id": "wa-fixture"})
        logout.assert_not_called()
        estado.assert_not_called()
        self.assertTrue(ContatoAgendaWhatsApp.objects.filter(pk=self.contato.pk).exists())
        self.assertFalse(LimpezaWhatsApp.objects.exists())

    @patch("usuarioSec.whatsapp_views.gateway_configurado", return_value=True)
    @patch("usuarioSec.whatsapp_views.obter_sessao", return_value={"data": {"status": "CONNECTED"}})
    @patch("usuarioSec.whatsapp_views.desvincular_sessao",
           return_value={"status": True, "data": {"status": "LOGGED_OUT", "authRevoked": True}})
    def test_desvinculacao_sem_confirmacao_do_estado_retorna_erro(self, logout, estado, config):
        with patch("usuarioSec.whatsapp_views.conferir_fila_sessao"):
            resposta = self.client.post(reverse("whatsapp_desconectar"), {
                "acao": "desvincular", "confirmacao": "DESVINCULAR", "wa_session_id": "wa-fixture",
                "limpeza_apos_revogacao": "APAGAR", "confirmar_exclusao": "APAGAR_HISTORICO",
            })
        avisos = [str(aviso) for aviso in resposta.wsgi_request._messages]
        self.assertIn("A revogação ainda não foi confirmada. Consulte o estado da conexão.", avisos)
        self.assertFalse(LimpezaWhatsApp.objects.exists())

    @patch("usuarioSec.whatsapp_views.gateway_configurado", return_value=True)
    @patch("usuarioSec.whatsapp_views.obter_sessao", return_value={"data": {"status": "LOGGED_OUT"}})
    @patch("usuarioSec.whatsapp_views.iniciar_sessao")
    def test_novo_numero_bloqueado_antes_da_limpeza(self, iniciar, estado, config):
        self.client.post(reverse("whatsapp_conectar"), {"acao": "nova_sessao", "wa_session_id": "wa-fixture"})
        iniciar.assert_not_called()
        self.assertEqual(sessao_atual_id(), "wa-fixture")
        self.assertTrue(ContatoAgendaWhatsApp.objects.filter(pk=self.contato.pk, sessao="wa-fixture").exists())
