"""Inventário em lotes. O processo lê metadados e nunca autoriza exclusão."""
from datetime import timedelta
from uuid import uuid4

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db.models import F, Q
from django.http import HttpResponseForbidden
from django.shortcuts import redirect
from django.utils import timezone
from django.views.decorators.http import require_POST

from .access_control import usuario_tem_modulo
from .models import InventarioRetencaoWhatsApp
from .sessao_whatsapp import limpeza_historico_pendente, sessao_atual_id
from .whatsapp_gateway import WhatsAppGatewayError, inventariar_mensagens_antigas
from .whatsapp_storage import RETENTION_HOURS, parse_cursor

Estado = InventarioRetencaoWhatsApp.Estado


def _processar_lote(job):
    token = uuid4().hex
    if not job.filter(estado=Estado.PRONTO).update(
        estado=Estado.EXECUTANDO, token=token, atualizado_em=timezone.now(),
    ):
        return "Coloque o inventário em andamento antes de processar um lote."
    lease = job.filter(estado=Estado.EXECUTANDO, token=token)
    atual = lease.first()
    if not atual:
        return "Inventário pausado."
    try:
        retorno = inventariar_mensagens_antigas(
            sessao_id=atual.sessao, corte=atual.corte.isoformat(),
            before=atual.cursor_data, before_id=atual.cursor_id,
        )
        dados = retorno.get("data") or {}
        total = dados.get("count")
        data, chave = parse_cursor(dados.get("before") or "", dados.get("beforeId") or "")
        if (retorno.get("status") is not True or type(total) is not int or not 0 <= total <= 200
                or (chave and (total != 200 or (atual.cursor_data and
                    (data, chave) >= (atual.cursor_data, atual.cursor_id))))
                or atual.sessao != sessao_atual_id()):
            raise ValueError("Resposta ou cursor inválido")
    except (WhatsAppGatewayError, TypeError, ValueError, AttributeError):
        if lease.update(estado=Estado.FALHA, falhas=F("falhas") + 1, token="", atualizado_em=timezone.now()):
            return "O lote falhou. Retome para tentar novamente a partir do último cursor."
        return "Inventário pausado."
    if not lease.update(
        mensagens=F("mensagens") + total, lotes=F("lotes") + 1,
        cursor_data=data, cursor_id=chave, token="", atualizado_em=timezone.now(),
        estado=Estado.PRONTO if chave else Estado.CONCLUIDO,
    ):
        return "Inventário pausado."
    return "Lote conferido sem alterar mensagens."


@login_required
@require_POST
def inventario_retencao(request):
    if not usuario_tem_modulo(request.user, "administracao"):
        return HttpResponseForbidden("A ação exige acesso à Administração.")
    sessao = sessao_atual_id()
    if sessao != request.POST.get("wa_session_id") or limpeza_historico_pendente():
        return HttpResponseForbidden("Sessão indisponível para inventário.")
    acao = request.POST.get("acao")
    agora = timezone.now()
    job = InventarioRetencaoWhatsApp.objects.filter(sessao=sessao)
    if acao == "iniciar":
        corte = agora - timedelta(hours=RETENTION_HOURS)
        _, criado = job.get_or_create(sessao=sessao, defaults={"corte": corte})
        if not criado:
            job.filter(estado=Estado.CONCLUIDO).update(
                corte=corte, mensagens=0, lotes=0, falhas=0, cursor_data="",
                cursor_id="", token="", estado=Estado.PRONTO, atualizado_em=agora,
            )
    elif acao == "pausar":
        job.filter(estado__in=[Estado.PRONTO, Estado.EXECUTANDO]).update(
            estado=Estado.PAUSADO, token="", atualizado_em=agora,
        )
    elif acao == "retomar":
        job.filter(
            Q(estado__in=[Estado.PAUSADO, Estado.FALHA]) |
            Q(estado=Estado.EXECUTANDO, atualizado_em__lt=agora - timedelta(minutes=2))
        ).update(estado=Estado.PRONTO, token="", atualizado_em=agora)
    elif acao == "lote":
        messages.info(request, _processar_lote(job))
    else:
        return HttpResponseForbidden("Operação inválida.")
    return redirect("whatsapp_gerenciamento")
