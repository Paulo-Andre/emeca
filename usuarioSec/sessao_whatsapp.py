"""Isolamento não destrutivo entre contas WhatsApp no EMECA.

Uma nova conta usa um ID de sessão WA-AKG único. Desvincular/login na mesma
sessão antiga reutilizava a mesma FK e misturava todas as mensagens.
"""
import secrets

from django.conf import settings
from django.db import transaction

from .models import SessaoWhatsAppAtiva


def sessao_atual_id():
    """Compatível com a instalação legada até a primeira troca de conta."""
    return (
        SessaoWhatsAppAtiva.objects.filter(chave="secretaria")
        .values_list("sessao_id", flat=True)
        .first()
        or settings.WA_AKG_SESSION_ID
    )


def limpeza_historico_pendente():
    return bool(
        SessaoWhatsAppAtiva.objects.filter(
            chave="secretaria", limpeza_pendente=True
        ).exists()
    )


def marcar_limpeza_historico_pendente(sessao_id):
    """Impede novos QR Codes até excluir dados da conta anterior."""
    with transaction.atomic():
        registro, _ = SessaoWhatsAppAtiva.objects.select_for_update().get_or_create(
            chave="secretaria",
            defaults={"sessao_id": settings.WA_AKG_SESSION_ID},
        )
        if registro.sessao_id != sessao_id:
            raise ValueError("A sessão WhatsApp foi alterada durante a exclusão.")
        registro.limpeza_pendente = True
        registro.save(update_fields=["limpeza_pendente", "atualizado_em"])


def criar_sessao_isolada(*, sessao_esperada=None):
    """Troca atomicamente o apontador, preservando todos os dados anteriores.

    O ID novo é criptograficamente aleatório e nunca reutiliza uma sessão já
    existente. Deve ser chamado após interromper o socket da conta anterior.
    """
    with transaction.atomic():
        registro, _ = SessaoWhatsAppAtiva.objects.select_for_update().get_or_create(
            chave="secretaria",
            defaults={"sessao_id": settings.WA_AKG_SESSION_ID},
        )
        anterior = registro.sessao_id
        if sessao_esperada is not None and (anterior != sessao_esperada or registro.limpeza_pendente):
            raise ValueError("A sessão mudou ou há uma limpeza pendente. Reabra a página.")
        nova = "emeca-" + secrets.token_hex(16)
        while nova == anterior or SessaoWhatsAppAtiva.objects.filter(
            sessao_id=nova
        ).exists():
            nova = "emeca-" + secrets.token_hex(16)
        registro.sessao_id = nova
        registro.limpeza_pendente = False
        registro.save(update_fields=["sessao_id", "limpeza_pendente", "atualizado_em"])
        return {"anterior": anterior, "atual": nova}
