"""Testes da exclusão permanente por sessão; WA-AKG sempre simulado.

O teste NUNCA usa WhatsApp real. A exclusão remota é substituída por mocks.
"""
from secrets import token_urlsafe
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse

from .models import (
    ContatoAgendaWhatsApp,
    EstadoConversaWhatsApp,
    GrupoOcultoWhatsApp,
    IdentidadeContatoWhatsApp,
    SessaoWhatsAppAtiva,
)
from .sessao_whatsapp import sessao_atual_id, limpeza_historico_pendente
from .limpeza_historico_whatsapp import enfileirar, processar_lote
from .whatsapp_gateway import WhatsAppGatewayError


@override_settings(WA_AKG_SESSION_ID="conta-antiga-teste", WA_AKG_LIMPEZA_PESSOAL_SESSAO="conta-antiga-teste")
class LimpezaHistoricoWhatsAppTests(TestCase):
    def setUp(self):
        self.admin = get_user_model().objects.create_user(
            username="admin-limpeza-123", password=token_urlsafe(30), is_superuser=True
        )
        self.client.force_login(self.admin)
        self.url = reverse("whatsapp_desconectar")
        self.old = sessao_atual_id()
        if self._testMethodName != "test_gateway_legado_nao_revoga":
            self.enterContext(patch("usuarioSec.whatsapp_views.conferir_fila_sessao"))
        self.jid = "5538999991234@s.whatsapp.net"

    def _dados_exemplo(self):
        ContatoAgendaWhatsApp.objects.create(
            sessao=self.old, telefone_jid=self.jid, nome="Antigo"
        )
        IdentidadeContatoWhatsApp.objects.create(
            sessao=self.old, jid=self.jid, nome_exibicao="Antigo"
        )
        EstadoConversaWhatsApp.objects.create(
            sessao=self.old, jid=self.jid, fixado=True
        )
        GrupoOcultoWhatsApp.objects.create(
            sessao=self.old, jid="120363777777777777@g.us"
        )

    def _post(self, acao="finalizar_limpeza", extras=None):
        dados = {
            "wa_session_id": self.old,
            "acao": acao,
            "confirmacao": {"desvincular": "DESVINCULAR",
                            "finalizar_limpeza": "APAGAR"}.get(acao, ""),
            "confirmar_exclusao": "APAGAR_HISTORICO",
        }
        dados.update(extras or {})
        return self.client.post(self.url, dados)

    @patch("usuarioSec.whatsapp_views.desvincular_sessao", return_value={"status": True})
    @patch("usuarioSec.whatsapp_views.obter_sessao", return_value={"data": {"status": "LOGGED_OUT"}})
    @patch("usuarioSec.whatsapp_views.gateway_configurado", return_value=True)
    def test_limpeza_apenas_enfileira_antes_da_resposta(self, config, status, logout):
        self._dados_exemplo()
        self.assertEqual(self._post().status_code, 302)
        logout.assert_not_called()
        self.assertTrue(limpeza_historico_pendente())
        self.assertEqual(sessao_atual_id(), self.old)
        self.assertTrue(ContatoAgendaWhatsApp.objects.filter(sessao=self.old).exists())
        from .models import LimpezaWhatsApp
        self.assertTrue(LimpezaWhatsApp.objects.filter(sessao=self.old).exists())

    @override_settings(WA_AKG_LIMPEZA_PESSOAL_SESSAO="")
    @patch("usuarioSec.whatsapp_views.desvincular_sessao")
    @patch("usuarioSec.whatsapp_views.obter_sessao", return_value={"data": {"status": "LOGGED_OUT"}})
    @patch("usuarioSec.whatsapp_views.gateway_configurado", return_value=True)
    def test_confirmacao_de_outra_sessao_nao_enfileira_limpeza(self, _config, _status, logout):
        self.assertEqual(self._post(extras={"wa_session_id":"outra"}).status_code, 302)
        logout.assert_not_called()
        self.assertFalse(limpeza_historico_pendente())

    @patch("usuarioSec.whatsapp_views.iniciar_sessao")
    def test_nao_reconecta_enquanto_a_limpeza_estiver_pendente(self, iniciar):
        SessaoWhatsAppAtiva.objects.create(
            chave="secretaria", sessao_id=self.old, limpeza_pendente=True
        )
        response = self.client.post(reverse("whatsapp_conectar"))
        self.assertEqual(response.status_code, 302)
        iniciar.assert_not_called()

    @patch("usuarioSec.whatsapp_views.obter_sessao",
           return_value={"data": {"status": "STOPPED"}})
    @patch("usuarioSec.whatsapp_views.gateway_configurado", return_value=True)
    def test_pausa_nao_apaga(self, _config, _status):
        self._dados_exemplo()
        with patch("usuarioSec.whatsapp_views.pausar_sessao",
                   return_value={"status": True}):
            response = self.client.post(self.url, {"acao": "pausar"})
        self.assertEqual(response.status_code, 302)
        self.assertTrue(ContatoAgendaWhatsApp.objects.filter(sessao=self.old).exists())

    @patch("usuarioSec.whatsapp_views.desvincular_sessao")
    def test_sem_confirmacao_destrutiva_nada_e_apagado(self, logout):
        response = self._post(extras={"confirmar_exclusao": ""})
        self.assertEqual(response.status_code, 302)
        logout.assert_not_called()

    @patch("usuarioSec.whatsapp_views.obter_sessao",
           return_value={"data": {"status": "LOGGED_OUT"}})
    @patch("usuarioSec.whatsapp_views.gateway_configurado", return_value=True)
    def test_finalizar_enfileira_uma_vez(self, _config, _status):
        from .models import LimpezaWhatsApp
        for _ in range(2):
            self.assertEqual(self._post(acao="finalizar_limpeza").status_code, 302)
        self.assertEqual(LimpezaWhatsApp.objects.filter(sessao=self.old).count(), 1)
        self.assertEqual(sessao_atual_id(), self.old)

    @patch("usuarioSec.whatsapp_views.gateway_configurado", return_value=True)
    @patch("usuarioSec.whatsapp_views.obter_sessao", return_value={"data": {"status": "LOGGED_OUT"}})
    @patch("usuarioSec.whatsapp_views.iniciar_sessao")
    def test_conta_pessoal_exige_limpeza_antes_da_troca(self, iniciar, estado, config):
        self._post(extras={"wa_session_id": ""})
        self.assertFalse(limpeza_historico_pendente())
        self.client.post(reverse("whatsapp_conectar"), {
            "acao": "nova_sessao", "wa_session_id": self.old,
        })
        iniciar.assert_not_called()
        self.assertEqual(sessao_atual_id(), self.old)

    @patch("usuarioSec.whatsapp_views.gateway_configurado", return_value=True)
    @patch("usuarioSec.whatsapp_views.obter_sessao", side_effect=[
        {"data": {"status": "CONNECTED"}}, {"data": {"status": "LOGGED_OUT"}},
    ])
    @patch("usuarioSec.whatsapp_views.desvincular_sessao", return_value={
        "status": True, "data": {"status": "LOGGED_OUT", "authRevoked": True},
    })
    def test_revogacao_com_consentimento_enfileira_so_a_sessao_autorizada(self, logout, estado, config):
        from .models import LimpezaWhatsApp
        self._dados_exemplo()
        self._post("desvincular", {"limpeza_apos_revogacao": "APAGAR"})
        self.assertTrue(limpeza_historico_pendente())
        self.assertTrue(LimpezaWhatsApp.objects.filter(sessao=self.old).exists())
        self.assertTrue(ContatoAgendaWhatsApp.objects.filter(sessao=self.old).exists())
        self.assertEqual(estado.call_count, 2)

    @patch("usuarioSec.whatsapp_views.gateway_configurado", return_value=True)
    @patch("usuarioSec.whatsapp_views.obter_sessao", return_value={"data": {"status": "CONNECTED"}})
    @patch("usuarioSec.whatsapp_views.desvincular_sessao", return_value={
        "status": True, "data": {"status": "LOGGED_OUT", "authRevoked": True},
    })
    def test_sem_segunda_confirmacao_do_gateway_nao_limpa(self, logout, estado, config):
        self._post("desvincular", {"limpeza_apos_revogacao": "APAGAR"})
        self.assertEqual(estado.call_count, 2)
        self.assertFalse(limpeza_historico_pendente())

    def test_limite_tambem_no_gateway_legado(self):
        from .whatsapp_gateway import obter_mensagens_chat
        with patch("usuarioSec.whatsapp_gateway._request") as http:
            obter_mensagens_chat(self.jid)
            self.assertTrue(http.call_args.args[1].endswith("?limit=50"))

    @override_settings(WA_AKG_LIMPEZA_PESSOAL_SESSAO="")
    @patch("usuarioSec.whatsapp_views.gateway_configurado", return_value=True)
    @patch("usuarioSec.whatsapp_views.obter_sessao", return_value={"data": {"status": "LOGGED_OUT"}})
    @patch("usuarioSec.whatsapp_views.iniciar_sessao")
    def test_conta_institucional_tambem_deve_limpar(self, iniciar, estado, config):
        self.client.post(reverse("whatsapp_conectar"), {"acao":"nova_sessao", "wa_session_id":self.old})
        iniciar.assert_not_called()
        self.assertEqual(sessao_atual_id(), self.old)

    @override_settings(WA_AKG_LIMPEZA_PESSOAL_SESSAO="")
    @patch("usuarioSec.whatsapp_views.gateway_configurado", return_value=True)
    @patch("usuarioSec.whatsapp_views.obter_sessao", return_value={"data":{"status":"CONNECTED"}})
    @patch("usuarioSec.whatsapp_views.desvincular_sessao")
    def test_sem_consentimento_nao_revoga(self, logout, estado, config):
        self._post("desvincular")
        logout.assert_not_called()
        self.assertFalse(limpeza_historico_pendente())

    @patch("usuarioSec.whatsapp_views.gateway_configurado", return_value=True)
    @patch("usuarioSec.whatsapp_views.obter_sessao", return_value={"data":{"status":"CONNECTED"}})
    @patch("usuarioSec.whatsapp_views.desvincular_sessao")
    @patch("usuarioSec.whatsapp_gateway._request", return_value={"status":True, "data":{"protocol":1}})
    def test_gateway_legado_nao_revoga(self, http, logout, estado, config):
        self._post("desvincular", {"limpeza_apos_revogacao":"APAGAR"})
        logout.assert_not_called()
        self.assertFalse(limpeza_historico_pendente())

    def test_limpeza_nao_apaga_conta_diferente(self):
        from .models import EtiquetaConversaWhatsApp
        self._dados_exemplo()
        EtiquetaConversaWhatsApp.objects.create(
            sessao="outra-conta", jid=self.jid,
            etiqueta_id="etiqueta", nome="Teste"
        )
        SessaoWhatsAppAtiva.objects.create(sessao_id=self.old, limpeza_pendente=True)
        job = enfileirar(self.old)
        job.remota_concluida = True
        job.save()
        for _ in range(10):
            if not processar_lote():
                break
        self.assertNotEqual(sessao_atual_id(), self.old)
        self.assertFalse(ContatoAgendaWhatsApp.objects.filter(sessao=self.old).exists())
        self.assertTrue(EtiquetaConversaWhatsApp.objects.filter(
            sessao="outra-conta"
        ).exists())

    def test_worker_limita_lote_local_e_respeita_pausa_persistida(self):
        SessaoWhatsAppAtiva.objects.create(sessao_id=self.old, limpeza_pendente=True)
        job = enfileirar(self.old)
        job.remota_concluida = True
        job.save()
        ContatoAgendaWhatsApp.objects.bulk_create([
            ContatoAgendaWhatsApp(sessao=self.old, telefone_jid=str(i), nome="QA")
            for i in range(501)
        ])
        self.assertTrue(processar_lote())
        self.assertEqual(ContatoAgendaWhatsApp.objects.filter(sessao=self.old).count(), 1)
        url = reverse("whatsapp_limpeza")
        self.client.post(url, {"wa_session_id": self.old, "acao": "pausar"})
        self.assertFalse(processar_lote())
        self.assertEqual(self.client.get(url, {"wa_session_id": self.old}).json()["locais"], 500)
        self.client.post(url, {"wa_session_id": self.old, "acao": "retomar"})
        self.assertTrue(processar_lote())
        self.assertTrue(processar_lote())
        job.refresh_from_db()
        self.assertTrue(job.concluida)

    @patch("usuarioSec.whatsapp_gateway._request")
    def test_worker_repete_posicao_apos_timeout_e_bloqueia_sessao_errada(self, gateway):
        SessaoWhatsAppAtiva.objects.create(sessao_id=self.old, limpeza_pendente=True)
        job = enfileirar(self.old)
        data = {"protocol": 2, "sessionId": self.old, "total": 501, "removed": 500, "done": False}
        gateway.side_effect = [WhatsAppGatewayError("Timeout"), {"status": True, "data": data},
                               {"status": True, "data": dict(data, sessionId="outra", done=True)}]
        self.assertFalse(processar_lote())
        self.assertTrue(processar_lote())
        self.assertFalse(processar_lote())
        self.assertEqual([c.args[2]["offset"] for c in gateway.call_args_list], [0, 0, 500])
        job.refresh_from_db()
        self.assertTrue(job.pausada)
        self.assertEqual(job.removidos, 500)
        self.assertTrue(limpeza_historico_pendente())

    def test_fila_legada_nao_ganha_autorizacao_nova(self):
        from .models import LimpezaWhatsApp
        SessaoWhatsAppAtiva.objects.create(sessao_id=self.old, limpeza_pendente=True)
        job = LimpezaWhatsApp.objects.create(sessao=self.old)
        with patch("usuarioSec.limpeza_historico_whatsapp.executar_lote_historico") as lote:
            self.assertFalse(processar_lote())
        lote.assert_not_called()
        job.refresh_from_db()
        self.assertTrue(job.pausada)

    @patch("usuarioSec.whatsapp_gateway.urlopen")
    def test_arquivo_de_sessao_com_prefixo_parecido_e_bloqueado(self, urlopen):
        from .whatsapp_gateway import baixar_midia_por_caminho
        with self.assertRaises(WhatsAppGatewayError):
            baixar_midia_por_caminho("/api/media/" + self.old + "-outra-teste.jpg")
        urlopen.assert_not_called()

    @patch("usuarioSec.whatsapp_gateway._request")
    def test_arquivos_pendentes_impedem_troca_apos_ultimo_lote_sql(self, gateway):
        from .whatsapp_gateway import executar_lote_historico
        gateway.return_value = {"status": True, "data": {
            "protocol": 2, "sessionId": self.old, "total": 500,
            "removed": 500, "done": False, "filesPending": True,
        }}
        self.assertFalse(executar_lote_historico(self.old, 500)["done"])
        gateway.return_value["data"].pop("filesPending")
        with self.assertRaises(WhatsAppGatewayError):
            executar_lote_historico(self.old, 500)

    def test_worker_concorrente_e_bloqueado_antes_da_api(self):
        import fcntl
        from django.conf import settings
        SessaoWhatsAppAtiva.objects.create(sessao_id=self.old, limpeza_pendente=True)
        enfileirar(self.old)
        with (settings.DATA_DIR / "limpeza-whatsapp.lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            with patch("usuarioSec.limpeza_historico_whatsapp.executar_lote_historico") as lote:
                self.assertFalse(processar_lote())
                lote.assert_not_called()

    def test_limpeza_envio_preserva_boletim_periodo_aluno_e_declaracao(self):
        from site_publico.models import AlunoBoletim, BoletimAluno, PeriodoBoletim
        from .models import declaracao, EnvioBoletimWhatsApp, ItemEnvioBoletimWhatsApp
        cadastro = declaracao.objects.create(nomeDoAluno="Aluno QA")
        periodo = PeriodoBoletim.objects.create(tipo="TRIMESTRE", numero=1, ano=2026, turma="QA", publicado=True)
        aluno = AlunoBoletim.objects.create(nome="Aluno QA", declaracao=cadastro)
        boletim = BoletimAluno.objects.create(periodo=periodo, aluno=aluno, faltas_totais=7)
        envio = EnvioBoletimWhatsApp.objects.create(sessao=self.old, ano=2026, numero_periodo=1,
                                                    tipo_periodo="TRIMESTRE", status="CONCLUIDO")
        ItemEnvioBoletimWhatsApp.objects.create(envio=envio, boletim=boletim, jid="qa")
        SessaoWhatsAppAtiva.objects.create(sessao_id=self.old, limpeza_pendente=True)
        from .models import LimpezaWhatsApp
        with self.settings(WA_AKG_LIMPEZA_PESSOAL_SESSAO=""):
            self._dados_exemplo()
            job = enfileirar(self.old)
            with patch("usuarioSec.limpeza_historico_whatsapp.executar_lote_historico",
                       return_value={"total": 1, "removed": 1, "done": True}) as remoto:
                for _ in range(12):
                    if not processar_lote():
                        break
            remoto.assert_called_once_with(self.old, 0)
            job.refresh_from_db()
            self.assertTrue(job.concluida)
            self.assertFalse(ContatoAgendaWhatsApp.objects.filter(sessao=self.old).exists())
        self.assertTrue(EnvioBoletimWhatsApp.objects.filter(pk=envio.pk).exists())
        self.assertTrue(ItemEnvioBoletimWhatsApp.objects.filter(envio=envio).exists())
        boletim.refresh_from_db()
        self.assertEqual(boletim.faltas_totais, 7)
        self.assertTrue(boletim.periodo.publicado)
        self.assertEqual(boletim.aluno.declaracao_id, cadastro.pk)
