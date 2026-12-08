from unittest.mock import patch

from django.test import SimpleTestCase, TestCase, RequestFactory
from django.contrib.auth import get_user_model
from django.contrib.messages.storage.fallback import FallbackStorage

from usuarioSec import whatsapp_gateway as gateway
from usuarioSec import whatsapp_views as views


class SessaoEnvioRedesignTests(SimpleTestCase):
    @patch("usuarioSec.whatsapp_gateway.sessao_atual_id", return_value="conta-nova")
    @patch("usuarioSec.whatsapp_gateway._request_multipart", return_value={"status": True})
    def test_anexo_usa_sessao_explicita_do_lote(self, enviar, sessao):
        gateway.enviar_midia("contato@s.whatsapp.net", b"pdf", "arquivo.pdf",
                            "application/pdf", "document", sessao_id="conta-original")
        self.assertTrue(enviar.call_args.args[0].startswith("messages/conta-original/"))
        sessao.assert_not_called()

    @patch("usuarioSec.whatsapp_gateway._request_multipart")
    @patch("usuarioSec.whatsapp_gateway.sessao_atual_id", return_value="conta-atual")
    def test_anexo_legado_preserva_contrato(self, sessao, enviar):
        gateway.enviar_midia("contato@s.whatsapp.net", b"pdf", "arquivo.pdf",
                            "application/pdf", "document")
        self.assertTrue(enviar.call_args.args[0].startswith("messages/conta-atual/"))


class EnvioExplicitoRedesignTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(username="teste-redesign")
        self.factory = RequestFactory()

    def request(self, data):
        request = self.factory.post("/whatsapp/enviar/", data)
        request.user = self.user
        request.session = {}
        request._messages = FallbackStorage(request)
        return request

    @patch("usuarioSec.whatsapp_views._resolver_destinatarios")
    @patch("usuarioSec.whatsapp_views._enfileirar_boletins")
    @patch("usuarioSec.whatsapp_views.limpeza_historico_pendente", return_value=False)
    def test_modo_ausente_nao_dispara_para_todos(self, limpeza, boletins, destinatarios):
        for conteudo in ("mensagem", "boletim"):
            resposta = views.whatsapp_enviar(self.request({"conteudo": conteudo, "mensagem": "teste"}))
            self.assertEqual(resposta.status_code, 302)
        destinatarios.assert_not_called()
        boletins.assert_not_called()

    @patch("usuarioSec.whatsapp_views._resolver_destinatarios")
    @patch("usuarioSec.whatsapp_views.limpeza_historico_pendente", return_value=True)
    def test_limpeza_pendente_bloqueia_envio_individual(self, limpeza, destinatarios):
        resposta = views.whatsapp_enviar(self.request({"modo": "individual", "mensagem": "teste"}))
        self.assertEqual(resposta.status_code, 302)
        destinatarios.assert_not_called()

    def test_identificador_repetido_reserva_apenas_uma_vez(self):
        token = "a" * 32
        request = self.request({"envio_id": token})
        self.assertIsNone(views._reservar_envio_whatsapp(request, "conta"))
        self.assertEqual(views._reservar_envio_whatsapp(request, "conta").status_code, 429)

    def test_previa_com_quantidade_alterada_nao_confirma(self):
        self.assertFalse(views._conferir_quantidade_whatsapp(
            self.request({"quantidade_confirmada": "4"}), 5))
        self.assertTrue(views._conferir_quantidade_whatsapp(
            self.request({"quantidade_confirmada": "5"}), 5))
