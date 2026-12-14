"""Uma passagem do worker confirma no máximo um lote da conta desvinculada."""
import fcntl
import logging

from django.conf import settings
from django.db import transaction

from .models import (
    ContatoAgendaWhatsApp, ConversaExcluidaWhatsApp, EnvioBoletimWhatsApp,
    EstadoConversaWhatsApp, EtiquetaConversaWhatsApp, GrupoOcultoWhatsApp,
    IdentidadeContatoWhatsApp, LeituraChatWhatsApp,
    LimpezaWhatsApp, MensagemOcultaWhatsApp, SessaoWhatsAppAtiva,
)
from .sessao_whatsapp import criar_sessao_isolada
from .whatsapp_gateway import executar_lote_historico, WhatsAppGatewayError

logger = logging.getLogger(__name__)


def verificar_limpeza_sessao(sessao):
    from .sessao_whatsapp import sessao_atual_id
    if not sessao or sessao != sessao_atual_id():
        raise ValueError("A sessão mudou. Reabra o gerenciamento.")
    if EnvioBoletimWhatsApp.objects.filter(status__in=["PENDENTE", "PROCESSANDO"]).exists():
        raise ValueError("Conclua os envios institucionais antes de desvincular.")
    # Os envios e itens institucionais ficam nas suas tabelas escolares.
    # Nunca incluí-los na lista de modelos transitórios de lote_local.


def enfileirar(sessao):
    verificar_limpeza_sessao(sessao)
    if not SessaoWhatsAppAtiva.objects.filter(sessao_id=sessao, limpeza_pendente=True).exists():
        raise ValueError("A sessão não está em limpeza.")
    job, _ = LimpezaWhatsApp.objects.get_or_create(sessao=sessao, defaults={"protocolo": 2})
    if job.concluida or job.protocolo != 2:
        raise ValueError("Fila anterior incompatível. Revise o inventário antes de continuar.")
    return job


@transaction.atomic
def lote_local(job):
    ativa = SessaoWhatsAppAtiva.objects.select_for_update().get(chave="secretaria")
    if ativa.sessao_id != job.sessao or not ativa.limpeza_pendente:
        raise ValueError("Sessão alterada durante a limpeza.")
    verificar_limpeza_sessao(job.sessao)
    modelos = (LeituraChatWhatsApp, IdentidadeContatoWhatsApp,
               ContatoAgendaWhatsApp, EstadoConversaWhatsApp, EtiquetaConversaWhatsApp,
               MensagemOcultaWhatsApp, ConversaExcluidaWhatsApp, GrupoOcultoWhatsApp)
    for modelo in modelos:
        qs = modelo.objects.filter(sessao=job.sessao)
        ids = list(qs.order_by("pk").values_list("pk", flat=True)[:500])
        if ids:
            n, _ = qs.filter(pk__in=ids).delete()
            if n > 500:
                raise ValueError("Cascata inesperada no lote local.")
            job.locais += n
            job.save(update_fields=["locais"])
            return
    criar_sessao_isolada()
    job.concluida = True
    job.aviso = ""
    job.save(update_fields=["concluida", "aviso"])


def processar_lote():
    # Mesmo volume /data para todos os workers no Mini PC. O kernel libera
    # o lock em SIGKILL. O checkpoint remoto cobre perda da resposta HTTP.
    with (settings.DATA_DIR / "limpeza-whatsapp.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return False
        sid = SessaoWhatsAppAtiva.objects.filter(
            chave="secretaria", limpeza_pendente=True).values_list("sessao_id", flat=True).first()
        job = LimpezaWhatsApp.objects.filter(sessao=sid, pausada=False, concluida=False).first()
        if not job:
            return False
        try:
            verificar_limpeza_sessao(sid)
            if job.protocolo != 2:
                raise ValueError("Fila legada. Revisão administrativa necessária.")
            if job.remota_concluida:
                lote_local(job)
            else:
                dados = executar_lote_historico(sid, job.removidos)
                job.total = dados["total"]
                job.removidos = dados["removed"]
                job.remota_concluida = dados["done"]
                job.aviso = ""
                job.save(update_fields=["total", "removidos", "remota_concluida", "aviso"])
            return True
        except (ValueError, WhatsAppGatewayError) as exc:
            # Falhas de transporte podem ocorrer depois do commit remoto.
            # Repetir o mesmo offset é idempotente.
            permanente = isinstance(exc, ValueError) or getattr(exc, "status_code", None) in (400, 401, 403, 404, 409, 410)
            campos = {"aviso": "Lote não confirmado. Verifique o gateway e a fila de envios."}
            if isinstance(exc, ValueError):
                campos["aviso"] = str(exc)[:160]
            if permanente:
                campos["pausada"] = True
            LimpezaWhatsApp.objects.filter(pk=sid).update(**campos)
            logger.warning("Limpeza WhatsApp interrompida. HTTP %s", getattr(exc, "status_code", None))
            return False
