import json
import uuid
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode
from urllib.request import Request, urlopen

from django.conf import settings

from .sessao_whatsapp import sessao_atual_id


class WhatsAppGatewayError(RuntimeError):
    def __init__(self, message, status_code=None, payload=None):
        super().__init__(message)
        self.status_code = status_code
        self.payload = payload or {}


def configurado():
    return bool(
        getattr(settings, "WA_AKG_BASE_URL", "")
        and getattr(settings, "WA_AKG_API_KEY", "")
        and getattr(settings, "WA_AKG_SESSION_ID", "")
    )


def _request(method, path, payload=None):
    if not configurado():
        raise WhatsAppGatewayError(
            "A integração com o WhatsApp ainda não foi configurada no servidor."
        )

    base_url = settings.WA_AKG_BASE_URL.rstrip("/")
    url = f"{base_url}/{path.lstrip('/')}"
    body = None if payload is None else json.dumps(payload).encode("utf-8")
    headers = {
        "Accept": "application/json",
        "X-API-Key": settings.WA_AKG_API_KEY,
    }
    if body is not None:
        headers["Content-Type"] = "application/json"

    request = Request(url, data=body, headers=headers, method=method.upper())

    try:
        with urlopen(request, timeout=settings.WA_AKG_TIMEOUT_SECONDS) as response:
            raw = response.read().decode("utf-8")
            try:
                return json.loads(raw) if raw else {}
            except json.JSONDecodeError as exc:
                raise WhatsAppGatewayError(
                    "O WA-AKG retornou resposta inválida. Nenhuma ação será repetida automaticamente."
                ) from exc
    except HTTPError as exc:
        raw = exc.read().decode("utf-8", errors="replace")
        try:
            data = json.loads(raw) if raw else {}
        except json.JSONDecodeError:
            data = {}
        if not isinstance(data, dict):
            data = {}
        message = (
            data.get("message")
            or data.get("error")
            or f"WA-AKG respondeu com HTTP {exc.code}."
        )
        raise WhatsAppGatewayError(str(message), exc.code, data) from exc
    except URLError as exc:
        raise WhatsAppGatewayError(
            "Não foi possível conectar ao serviço WA-AKG."
        ) from exc
    except (TimeoutError, ConnectionError) as exc:
        # urllib pode propagar timeout de socket diretamente, fora de URLError.
        # Propagar o erro bruto causava HTTP 500 ao abrir /whatsapp/.
        # Sem reenvio automático: POST pode ter sido aceito antes do timeout.
        raise WhatsAppGatewayError(
            "O serviço WhatsApp não respondeu no prazo. "
            "Não repita envios nem exclusões sem verificar o estado."
        ) from exc
    except OSError as exc:
        # TimeoutError/socket resets nem sempre vêm encapsulados em URLError.
        # Evita erro 500 na página e não tenta novamente POSTs de envio/purga.
        raise WhatsAppGatewayError(
            "A conexão com o WA-AKG falhou ou expirou. Verifique o estado antes de repetir a operação."
        ) from exc


def obter_sessao(sessao_id=None):
    session_id = quote(sessao_id or sessao_atual_id(), safe="")
    return _request("GET", f"sessions/{session_id}")


def preparar_sessao():
    try:
        return obter_sessao()
    except WhatsAppGatewayError as exc:
        if exc.status_code != 404:
            raise

    criada = _request(
        "POST",
        "sessions",
        {
            "name": "EMECA Secretaria",
            "sessionId": sessao_atual_id(),
        },
    )
    return criada


def iniciar_sessao():
    preparar_sessao()
    session_id = quote(sessao_atual_id(), safe="")
    return _request("POST", f"sessions/{session_id}/start", {})


def pausar_sessao():
    """Pausa o socket do WA-AKG sem apagar credenciais ou mensagens."""
    session_id = quote(sessao_atual_id(), safe="")
    return _request("POST", f"sessions/{session_id}/stop", {})


def desvincular_sessao(sessao_id=None):
    """Faz logout do aparelho: revoga o vínculo, mas não apaga mensagens."""
    session_id = quote(sessao_id or sessao_atual_id(), safe="")
    return _request("POST", f"sessions/{session_id}/logout", {})


def executar_lote_historico(sid, offset):
    resposta = _request("POST", f"sessions/{quote(sid, safe='')}/history-batch",
                        {"protocol": 1, "offset": offset})
    data = resposta.get("data") if isinstance(resposta, dict) else None
    if (not isinstance(data, dict) or resposta.get("status") is not True
            or type(data.get("protocol")) is not int or data["protocol"] != 1
            or data.get("sessionId") != sid or type(data.get("total")) is not int
            or type(data.get("removed")) is not int or type(data.get("done")) is not bool
            or not offset <= data["removed"] <= min(data["total"], offset + 500)
            or data["done"] != (data["removed"] == data["total"])
            or (not data["done"] and data["removed"] == offset)):
        raise WhatsAppGatewayError("Checkpoint de limpeza inválido.", 409)
    return data


def obter_qr():
    session_id = quote(sessao_atual_id(), safe="")
    return _request("GET", f"sessions/{session_id}/qr")


def enviar_broadcast(recipients, message, *, sessao_id=None):
    session_id = quote(sessao_id or sessao_atual_id(), safe="")
    return _request(
        "POST",
        f"messages/{session_id}/broadcast",
        {
            "recipients": recipients,
            "message": message,
            "delay": settings.WA_AKG_BROADCAST_DELAY_MS,
        },
    )



def enviar_broadcast_midia(recipients, message, content, filename, content_type, *, sessao_id=None):
    """Inicia um lote de mensagens individuais com imagem/PDF.

    Não envia uma mensagem coletiva a um grupo do WhatsApp.
    """
    session_id = quote(sessao_id or sessao_atual_id(), safe="")
    return _request_multipart(
        f"messages/{session_id}/broadcast",
        {
            "recipients": json.dumps(recipients),
            "message": message,
            "delay": settings.WA_AKG_BROADCAST_DELAY_MS,
        },
        filename,
        content_type,
        content,
    )


def _request_multipart(path, fields, filename, content_type, content):
    if not configurado():
        raise WhatsAppGatewayError(
            "A integração com o WhatsApp ainda não foi configurada no servidor."
        )

    boundary = f"----emeca-{uuid.uuid4().hex}"
    chunks = []

    for nome, valor in fields.items():
        chunks.extend(
            [
                f"--{boundary}\r\n".encode("utf-8"),
                f'Content-Disposition: form-data; name="{nome}"\r\n\r\n'.encode("utf-8"),
                str(valor).encode("utf-8"),
                b"\r\n",
            ]
        )

    chunks.extend(
        [
            f"--{boundary}\r\n".encode("utf-8"),
            (
                f'Content-Disposition: form-data; name="file"; filename="{filename}"\r\n'
            ).encode("utf-8"),
            f"Content-Type: {content_type}\r\n\r\n".encode("utf-8"),
            content,
            b"\r\n",
            f"--{boundary}--\r\n".encode("utf-8"),
        ]
    )

    base_url = settings.WA_AKG_BASE_URL.rstrip("/")
    url = f"{base_url}/{path.lstrip('/')}"
    request = Request(
        url,
        data=b"".join(chunks),
        headers={
            "Accept": "application/json",
            "X-API-Key": settings.WA_AKG_API_KEY,
            "Content-Type": f"multipart/form-data; boundary={boundary}",
        },
        method="POST",
    )

    try:
        with urlopen(request, timeout=max(settings.WA_AKG_TIMEOUT_SECONDS, 30)) as response:
            raw = response.read().decode("utf-8")
            try:
                return json.loads(raw) if raw else {}
            except json.JSONDecodeError as exc:
                raise WhatsAppGatewayError(
                    "O WA-AKG retornou resposta inválida. Nenhuma ação será repetida automaticamente."
                ) from exc
    except HTTPError as exc:
        raw = exc.read().decode("utf-8", errors="replace")
        try:
            data = json.loads(raw) if raw else {}
        except json.JSONDecodeError:
            data = {}
        if not isinstance(data, dict):
            data = {}
        message = (
            data.get("message")
            or data.get("error")
            or f"WA-AKG respondeu com HTTP {exc.code}."
        )
        raise WhatsAppGatewayError(str(message), exc.code, data) from exc
    except URLError as exc:
        raise WhatsAppGatewayError(
            "Não foi possível conectar ao serviço WA-AKG."
        ) from exc
    except (TimeoutError, ConnectionError) as exc:
        # urllib pode propagar timeout de socket diretamente, fora de URLError.
        # Propagar o erro bruto causava HTTP 500 ao abrir /whatsapp/.
        # Sem reenvio automático: POST pode ter sido aceito antes do timeout.
        raise WhatsAppGatewayError(
            "O serviço WhatsApp não respondeu no prazo. "
            "Não repita envios nem exclusões sem verificar o estado."
        ) from exc
    except OSError as exc:
        # TimeoutError/socket resets nem sempre vêm encapsulados em URLError.
        # Evita erro 500 na página e não tenta novamente POSTs de envio/purga.
        raise WhatsAppGatewayError(
            "A conexão com o WA-AKG falhou ou expirou. Verifique o estado antes de repetir a operação."
        ) from exc


def enviar_midia(jid, conteudo, nome_arquivo, content_type, tipo, legenda="", *, sessao_id=None):
    session_id = quote(sessao_id or sessao_atual_id(), safe="")
    jid_codificado = quote(jid, safe="")
    return _request_multipart(
        f"messages/{session_id}/{jid_codificado}/media",
        {
            "type": tipo,
            "caption": legenda,
        },
        nome_arquivo,
        content_type or "application/octet-stream",
        conteudo,
    )


def enviar_documento(jid, conteudo_pdf, nome_arquivo, legenda="", *, sessao_id=None):
    # Lotes antigos nunca devem passar a enviar pela conta nova.
    session_id = quote(sessao_id or sessao_atual_id(), safe="")
    jid_codificado = quote(jid, safe="")
    return _request_multipart(
        f"messages/{session_id}/{jid_codificado}/media",
        {
            "type": "document",
            "caption": legenda,
        },
        nome_arquivo,
        "application/pdf",
        conteudo_pdf,
    )


def listar_chats_pagina(*, limit=30, before=""):
    """Carrega somente uma página da caixa de entrada, sem percorrer histórico inteiro.

    A paginação ocorre na API WA-AKG. O cursor é um horário ISO retornado
    pelo próprio gateway; a validação da requisição do navegador ocorre na view.
    A rota de exportação/listagem completa existente permanece inalterada.
    """
    limite = max(1, min(50, int(limit)))
    session_id = quote(sessao_atual_id(), safe="")
    url = f"chat/{session_id}?limit={limite}"
    if before:
        url += "&before=" + quote(str(before), safe="")
    resposta = _request("GET", url)
    if not isinstance(resposta, dict) or resposta.get("status") is False:
        return resposta
    dados = resposta.get("data")
    meta = resposta.get("meta")
    return {
        "status": True,
        "data": dados if isinstance(dados, list) else [],
        "meta": meta if isinstance(meta, dict) else {},
    }


def listar_chats():
    """Recebe todas as páginas disponíveis, com proteção contra cursores repetidos.

    O WA-AKG antigo só fornecia 50 conversas. A versão corrigida aceita
    ?limit=500&before=... e retorna meta.nextBefore.
    """
    session_id = quote(sessao_atual_id(), safe="")
    por_jid = {}
    cursors = set()
    cursor = ""
    for _ in range(25):
        url = f"chat/{session_id}?limit=500"
        if cursor:
            url += "&before=" + quote(cursor, safe="")
        resposta = _request("GET", url)
        if not isinstance(resposta, dict) or resposta.get("status") is False:
            return resposta
        pagina = resposta.get("data")
        if not isinstance(pagina, list):
            return resposta
        for chat in pagina:
            if not isinstance(chat, dict) or not chat.get("jid"):
                continue
            jid = str(chat["jid"])
            anterior = por_jid.get(jid)
            if anterior is None or str(
                (chat.get("lastMessage") or {}).get("timestamp") or ""
            ) > str((anterior.get("lastMessage") or {}).get("timestamp") or ""):
                por_jid[jid] = chat
        meta = resposta.get("meta") or {}
        proximo = meta.get("nextBefore") if isinstance(meta, dict) else None
        if not pagina or not proximo or proximo in cursors:
            break
        cursors.add(proximo)
        cursor = proximo
    chats = sorted(
        por_jid.values(),
        key=lambda chat: str((chat.get("lastMessage") or {}).get("timestamp") or ""),
        reverse=True,
    )
    return {"status": True, "data": chats}


def obter_mensagens_chat(jid):
    session_id = quote(sessao_atual_id(), safe="")
    jid_codificado = quote(jid, safe="")
    return _request("GET", f"chat/{session_id}/{jid_codificado}")


def obter_pagina_armazenamento(jid, before="", before_id="", *, sessao_id=None):
    session = quote(sessao_id or sessao_atual_id(), safe="")
    chat = quote(jid, safe="")
    params = urlencode({"before": before, "beforeId": before_id})
    return _request("GET", f"chat/{session}/{chat}/storage-history?{params}")


def armazenamento_whatsapp(*, sessao_id, limpar_cache=False):
    caminho = f"sessions/{quote(sessao_id, safe='')}/storage"
    if limpar_cache:
        return _request("POST", caminho, {"action": "clear-media-cache"})
    return _request("GET", caminho)


def solicitar_historico_remoto(jid, anchor, *, sessao_id=None):
    session = quote(sessao_id or sessao_atual_id(), safe="")
    chat = quote(jid, safe="")
    return _request("POST", f"chat/{session}/{chat}/storage-history", {"anchor": anchor})


def enviar_mensagem_chat(jid, texto, *, sessao_id=None):
    session_id = quote(sessao_id or sessao_atual_id(), safe="")
    jid_codificado = quote(jid, safe="")
    return _request(
        "POST",
        f"messages/{session_id}/{jid_codificado}/send",
        {"message": {"text": texto}},
    )


def marcar_chat_como_lido(jid):
    session_id = quote(sessao_atual_id(), safe="")
    jid_codificado = quote(jid, safe="")
    return _request(
        "PUT",
        f"chat/{session_id}/{jid_codificado}/read",
        {},
    )


def status_sessao():
    resposta = obter_sessao()
    dados = resposta.get("data") if isinstance(resposta, dict) else None
    if isinstance(dados, dict):
        bruto = dados.get("status")
    else:
        bruto = resposta.get("status") if isinstance(resposta, dict) else ""
    return str(bruto or "").upper()


def listar_contatos():
    session_id = quote(sessao_atual_id(), safe="")
    return _request("GET", f"contacts/{session_id}?limit=all")


def obter_foto_perfil(jid):
    session_id = quote(sessao_atual_id(), safe="")
    jid_codificado = quote(jid, safe="")
    return _request(
        "POST",
        f"chat/{session_id}/{jid_codificado}/profile-picture",
        {},
    )


def obter_perfil_contato(jid):
    """Dados de perfil que o WhatsApp autoriza a sessão WA-AKG a consultar."""
    session_id = quote(sessao_atual_id(), safe="")
    jid_codificado = quote(jid, safe="")
    return _request("GET", f"chat/{session_id}/{jid_codificado}/contact-profile")


def verificar_numeros(numbers):
    session_id = quote(sessao_atual_id(), safe="")
    return _request("POST", f"chat/{session_id}/check", {"numbers": numbers})


def confirmar_operacao_wa(resposta, descricao="ação"):
    """Aceita os dois contratos existentes do WA-AKG, mas rejeita falhas.

    O WA-AKG mistura {status: true} e {success: true}; antes, HTTP 200
    com status:false podia ser tratado como sucesso na interface.
    """
    if not isinstance(resposta, dict):
        raise WhatsAppGatewayError(f"Resposta inválida ao executar {descricao}.")
    if resposta.get("status") is False or resposta.get("success") is False:
        raise WhatsAppGatewayError(
            str(resposta.get("error") or resposta.get("message")
                or f"O WA-AKG não conseguiu executar {descricao}.")
        )
    if resposta.get("status") is not True and resposta.get("success") is not True:
        raise WhatsAppGatewayError(f"O WA-AKG não confirmou {descricao}.")
    return resposta


def gerenciar_chat(jid, acao, ativo=True):
    session_id = quote(sessao_atual_id(), safe="")
    jid_codificado = quote(jid, safe="")
    if acao == "pin":
        resposta = _request("PUT", f"chat/{session_id}/{jid_codificado}/pin", {"pin": bool(ativo)})
    elif acao == "archive":
        resposta = _request("PUT", f"chat/{session_id}/{jid_codificado}/archive", {"archive": bool(ativo)})
    elif acao == "mute":
        resposta = _request("PUT", f"chat/{session_id}/{jid_codificado}/mute", {"mute": bool(ativo)})
    elif acao == "read":
        resposta = marcar_chat_como_lido(jid)
    else:
        raise WhatsAppGatewayError("Ação de conversa inválida.")
    return confirmar_operacao_wa(resposta, f"{acao} da conversa")


def buscar_mensagens(q="", jid="", tipo="", page=1, limit=50):
    session_id = quote(sessao_atual_id(), safe="")
    params = []
    if q:
        params.append(f"q={quote(str(q), safe='')}")
    if jid:
        params.append(f"jid={quote(str(jid), safe='')}")
    if tipo:
        params.append(f"type={quote(str(tipo), safe='')}")
    params.append(f"page={int(page)}")
    params.append(f"limit={min(max(int(limit), 1), 100)}")
    return _request("GET", f"messages/{session_id}/search?{'&'.join(params)}")


def responder_mensagem_citada(jid, message_id, texto, *, sessao_id=None):
    session_id = quote(sessao_id or sessao_atual_id(), safe="")
    jid_codificado = quote(jid, safe="")
    message_id_codificado = quote(message_id, safe="")
    return _request(
        "POST",
        f"messages/{session_id}/{jid_codificado}/{message_id_codificado}/reply",
        {"message": {"text": texto}},
    )


def favoritar_mensagem(jid, message_id, star=True, from_me=False):
    session_id = quote(sessao_atual_id(), safe="")
    jid_codificado = quote(jid, safe="")
    message_id_codificado = quote(message_id, safe="")
    return _request(
        "POST",
        f"messages/{session_id}/{jid_codificado}/{message_id_codificado}/star",
        {"star": bool(star), "fromMe": bool(from_me)},
    )


def reagir_mensagem(jid, message_id, emoji):
    session_id = quote(sessao_atual_id(), safe="")
    jid_codificado = quote(jid, safe="")
    message_id_codificado = quote(message_id, safe="")
    return _request(
        "POST",
        f"messages/{session_id}/{jid_codificado}/{message_id_codificado}/react",
        {"emoji": emoji},
    )


def editar_mensagem(jid, message_id, texto):
    session_id = quote(sessao_atual_id(), safe="")
    jid_codificado = quote(jid, safe="")
    message_id_codificado = quote(message_id, safe="")
    return _request(
        "PATCH",
        f"messages/{session_id}/{jid_codificado}/{message_id_codificado}",
   …28008 tokens truncated…lecione um contato ou informe um número."}, status=400)
    arquivo = request.FILES.get("arquivo")
    if not mensagem and not arquivo:
        return JsonResponse({"ok": False, "erro": "Digite uma mensagem ou escolha um arquivo."}, status=400)
    if len(mensagem) > 4000:
        return JsonResponse({"ok": False, "erro": "Mensagem muito longa."}, status=400)
    if arquivo:
        if arquivo.size > 25 * 1024 * 1024:
            return JsonResponse({"ok": False, "erro": "O arquivo deve ter no máximo 25 MB."}, status=400)
        nome = arquivo.name or "arquivo"
        extensao = nome.rsplit(".", 1)[-1].lower() if "." in nome else ""
        if extensao in {"exe", "msi", "bat", "cmd", "com", "scr", "ps1", "vbs", "js", "jar"}:
            return JsonResponse({"ok": False, "erro": "Esse tipo de arquivo não é permitido."}, status=400)
        content_type = (arquivo.content_type or "application/octet-stream").lower()
        tipo = ("image" if content_type.startswith("image/") else
                "video" if content_type.startswith("video/") else
                "audio" if content_type.startswith("audio/") else "document")

    if sessao_envio != sessao_atual_id() or limpeza_historico_pendente():
        return JsonResponse({"ok": False, "erro": "Sessão alterada; envio cancelado."}, status=409)
    reserva = _reservar_envio_whatsapp(request, sessao_envio)
    if reserva is not None:
        return reserva
    try:
        if arquivo:
            resposta = confirmar_operacao_wa(
                enviar_midia(jid, arquivo.read(), nome, content_type, tipo, mensagem, sessao_id=sessao_envio),
                "envio de anexo",
            )
        else:
            resposta = confirmar_operacao_wa(
                enviar_mensagem_chat(jid, mensagem, sessao_id=sessao_envio), "nova conversa",
            )
        return JsonResponse({"ok": True, "jid": jid, "resposta": resposta})
    except WhatsAppGatewayError as exc:
        return JsonResponse({"ok": False, "erro": str(exc)}, status=exc.status_code or 502)


@login_required
@require_POST
def whatsapp_excluir_conversa_api(request):
    """Exclui a conversa apenas da visualização do operador no EMECA.

    Sem DELETE no WA-AKG: preserva a caixa de outros atendentes, o histórico
    auditável da escola e as mensagens no aparelho vinculado.
    """
    erro_sessao = _validar_sessao_cliente(request)
    if erro_sessao is not None:
        return erro_sessao
    jid = (request.POST.get("jid") or "").strip()
    if not jid or len(jid) > 120:
        return JsonResponse({"ok": False, "erro": "Conversa inválida."}, status=400)
    if request.POST.get("confirmacao") != "EXCLUIR":
        return JsonResponse({"ok": False, "erro": "Confirme a exclusão da conversa."}, status=400)
    if not gateway_configurado():
        return JsonResponse({"ok": False, "erro": "WhatsApp indisponível."}, status=503)

    try:
        resposta = listar_chats()
        if not isinstance(resposta, dict) or resposta.get("status") is False:
            raise WhatsAppGatewayError("Não foi possível conferir a conversa no WA-AKG.")
        brutos = resposta.get("data") or []
        chats = _enriquecer_chats(brutos if isinstance(brutos, list) else [])
        chat = next((
            item for item in chats
            if jid == item.get("jid") or jid in (item.get("aliases") or [])
        ), None)
        if chat is None:
            return JsonResponse({"ok": False, "erro": "Conversa não localizada."}, status=404)
        instante = _instante_mensagem_whatsapp(
            (chat.get("lastMessage") or {}).get("timestamp")
        )
        # Evitar que repositórios sem timestamp façam o chat reaparecer sem
        # nova mensagem; o momento da ação passa a ser o corte.
        instante = max(
            [instante, timezone.now()] if instante is not None else [timezone.now()]
        ).isoformat()
        aliases = [
            alias for alias in dict.fromkeys(
                [chat.get("jid"), *(chat.get("aliases") or [])]
            ) if alias
        ][:30]
        with transaction.atomic():
            for alias in aliases:
                ConversaExcluidaWhatsApp.objects.update_or_create(
                    usuario=request.user, sessao=sessao_atual_id(), jid=alias,
                    defaults={"ultima_mensagem_em": instante},
                )
        return JsonResponse({
            "ok": True,
            "jid": chat["jid"],
            "mensagem": (
                "Conversa removida da sua lista. O histórico do WhatsApp "
                "e dos demais operadores foi preservado."
            ),
        })
    except WhatsAppGatewayError as exc:
        return JsonResponse({"ok": False, "erro": str(exc)}, status=exc.status_code or 502)


@login_required
@require_POST
def whatsapp_gerenciar_chat_api(request):
    erro_sessao = _validar_sessao_cliente(request)
    if erro_sessao is not None:
        return erro_sessao
    jid = (request.POST.get("jid") or "").strip()
    acao = (request.POST.get("acao") or "").strip()
    ativo = str(request.POST.get("ativo") or "1").lower() not in {"0", "false", "nao", "não"}

    if not jid or len(jid) > 120:
        return JsonResponse({"ok": False, "erro": "Conversa inválida."}, status=400)
    campos = {"pin": "fixado", "archive": "arquivado", "mute": "silenciado"}
    if acao not in {*campos, "read"}:
        return JsonResponse({"ok": False, "erro": "Ação inválida."}, status=400)
    try:
        resposta = gerenciar_chat(jid, acao, ativo)
        if acao == "read":
            _marcar_como_vista_no_emeca(request.user, jid)
            return JsonResponse({"ok": True, "resposta": resposta, "acao": acao})
        estado, _ = EstadoConversaWhatsApp.objects.get_or_create(
            sessao=sessao_atual_id(), jid=jid
        )
        campo = campos[acao]
        setattr(estado, campo, ativo)
        estado.save(update_fields=[campo, "atualizado_em"])
        return JsonResponse({
            "ok": True, "resposta": resposta, "acao": acao,
            "ativo": ativo, "estado": {
                "fixado": estado.fixado, "silenciado": estado.silenciado,
                "arquivado": estado.arquivado, "bloqueado": estado.bloqueado,
            },
        })
    except WhatsAppGatewayError as exc:
        return JsonResponse({"ok": False, "erro": str(exc)}, status=exc.status_code or 502)


@login_required
@require_POST
def whatsapp_enviar_midia_api(request):
    erro_sessao = _validar_sessao_cliente(request)
    if erro_sessao is not None:
        return erro_sessao
    if limpeza_historico_pendente():
        return JsonResponse({"ok": False, "erro": "Limpeza da sessão pendente. Nenhum envio realizado."}, status=423)
    jid = (request.POST.get("jid") or "").strip()
    legenda = (request.POST.get("legenda") or "").strip()
    arquivo = request.FILES.get("arquivo")

    if not jid or len(jid) > 120:
        return JsonResponse({"ok": False, "erro": "Conversa inválida."}, status=400)
    if not arquivo:
        return JsonResponse({"ok": False, "erro": "Selecione um arquivo."}, status=400)
    if arquivo.size > 25 * 1024 * 1024:
        return JsonResponse(
            {"ok": False, "erro": "O arquivo deve ter no máximo 25 MB."},
            status=400,
        )

    nome = arquivo.name or "arquivo"
    extensao = nome.rsplit(".", 1)[-1].lower() if "." in nome else ""
    bloqueadas = {"exe", "msi", "bat", "cmd", "com", "scr", "ps1", "vbs", "js", "jar"}
    if extensao in bloqueadas:
        return JsonResponse(
            {"ok": False, "erro": "Esse tipo de arquivo não é permitido."},
            status=400,
        )

    content_type = (arquivo.content_type or "application/octet-stream").lower()
    if content_type.startswith("image/"):
        tipo = "image"
    elif content_type.startswith("video/"):
        tipo = "video"
    elif content_type.startswith("audio/"):
        tipo = "audio"
    else:
        tipo = "document"

    sessao_envio = _sessao_envio_whatsapp(request)
    if sessao_envio != sessao_atual_id() or limpeza_historico_pendente():
        return JsonResponse({"ok": False, "erro": "Sessão alterada; envio cancelado."}, status=409)
    reserva = _reservar_envio_whatsapp(request, sessao_envio)
    if reserva is not None:
        return reserva
    try:
        resposta = confirmar_operacao_wa(
            enviar_midia(jid, arquivo.read(), nome, content_type, tipo, legenda, sessao_id=sessao_envio),
            "envio de arquivo na conversa",
        )
        return JsonResponse({"ok": True, "tipo": tipo, "resposta": resposta})
    except WhatsAppGatewayError as exc:
        return JsonResponse(
            {"ok": False, "erro": str(exc)},
            status=exc.status_code or 502,
        )


@login_required
@require_POST
def whatsapp_responder_api(request):
    erro_sessao = _validar_sessao_cliente(request)
    if erro_sessao is not None:
        return erro_sessao
    if limpeza_historico_pendente():
        return JsonResponse({"ok": False, "erro": "Limpeza da sessão pendente. Nenhum envio realizado."}, status=423)
    try:
        dados = request.POST
        jid = (dados.get("jid") or "").strip()
        texto = (dados.get("mensagem") or "").strip()
        if not jid or len(jid) > 120:
            raise ValueError("Conversa inválida.")
        if not texto:
            raise ValueError("Digite uma mensagem.")
        if len(texto) > 4000:
            raise ValueError("A mensagem deve ter no máximo 4.000 caracteres.")

        sessao_envio = _sessao_envio_whatsapp(request)
        if sessao_envio != sessao_atual_id() or limpeza_historico_pendente():
            return JsonResponse({"ok": False, "erro": "Sessão alterada; envio cancelado."}, status=409)
        reserva = _reservar_envio_whatsapp(request, sessao_envio)
        if reserva is not None:
            return reserva
        resposta = confirmar_operacao_wa(
            enviar_mensagem_chat(jid, texto, sessao_id=sessao_envio), "mensagem de conversa",
        )
        return JsonResponse({"ok": True, "resposta": resposta})
    except ValueError as exc:
        return JsonResponse({"ok": False, "erro": str(exc)}, status=400)
    except WhatsAppGatewayError as exc:
        return JsonResponse(
            {"ok": False, "erro": str(exc)},
            status=exc.status_code or 502,
        )



@login_required
@require_GET
def whatsapp_buscar_mensagens_api(request):
    erro_sessao = _validar_sessao_cliente(request)
    if erro_sessao is not None:
        return erro_sessao
    q = (request.GET.get("q") or "").strip()
    jid = (request.GET.get("jid") or "").strip()
    tipo = (request.GET.get("type") or "").strip()
    try:
        page = max(int(request.GET.get("page") or 1), 1)
    except ValueError:
        page = 1

    if not q and not jid:
        return JsonResponse({"ok": False, "erro": "Informe uma busca ou conversa."}, status=400)

    try:
        # Conversas unificadas por LID/telefone podem ter mensagens
        # armazenadas sob mais de um JID. Pesquisar todos os aliases conhecidos.
        aliases = _aliases_contato_wa(jid) if jid else []
        if not aliases:
            aliases = [jid] if jid else [""]
        mensagens_por_id = {}
        paginas = []
        for alias in aliases[:12]:
            payload = buscar_mensagens(q=q, jid=alias, tipo=tipo, page=page, limit=50)
            if isinstance(payload, dict) and payload.get("status") is False:
                raise WhatsAppGatewayError(str(payload.get("message") or "Busca recusada pelo WA-AKG."))
            encontrados = payload.get("data") if isinstance(payload, dict) else []
            if not isinstance(encontrados, list):
                encontrados = []
            for msg in encontrados:
                if isinstance(msg, dict):
                    ident = str(msg.get("keyId") or msg.get("id") or (
                        f'{msg.get("timestamp")}-{msg.get("content")}-{msg.get("fromMe")}'
                    ))
                    mensagens_por_id[ident] = msg
            pagination = payload.get("pagination") if isinstance(payload, dict) else None
            if isinstance(pagination, dict):
                paginas.append(pagination)
        mensagens = sorted(
            mensagens_por_id.values(),
            key=lambda msg: str(msg.get("timestamp") or ""),
        )
        limite = _limite_exclusao_conversa_wa(
            request.user, _aliases_contato_wa(jid)
        ) if jid else None
        if limite is not None:
            mensagens = [
                msg for msg in mensagens
                if (data := _instante_mensagem_whatsapp(msg.get("timestamp")))
                is not None and data > limite
            ]
        ids = [
            str(msg.get("keyId") or msg.get("id") or "")
            for msg in mensagens
        ]
        ocultas = set(
            MensagemOcultaWhatsApp.objects.filter(
                usuario=request.user, sessao=sessao_atual_id(),
                mensagem_id__in=ids
            ).values_list("mensagem_id", flat=True)
        )
        if ocultas:
            mensagens = [
                msg for msg in mensagens
                if str(msg.get("keyId") or msg.get("id") or "") not in ocultas
            ]
        return JsonResponse({
            "ok": True,
            "mensagens": mensagens,
            "pagination": {
                "total": sum(int(p.get("total") or 0) for p in paginas),
                "page": page, "limit": 50,
            },
        })
    except WhatsAppGatewayError as exc:
        return JsonResponse({"ok": False, "erro": str(exc)}, status=exc.status_code or 502)


@login_required
@require_POST
def whatsapp_acao_mensagem_api(request):
    erro_sessao = _validar_sessao_cliente(request)
    if erro_sessao is not None:
        return erro_sessao
    jid = (request.POST.get("jid") or "").strip()
    message_id = (request.POST.get("message_id") or "").strip()
    acao = (request.POST.get("acao") or "").strip()
    texto = (request.POST.get("texto") or "").strip()
    emoji = (request.POST.get("emoji") or "").strip()
    from_me = str(request.POST.get("from_me") or "").lower() in {"1", "true", "sim"}

    if not jid or not message_id or len(jid) > 120 or len(message_id) > 190:
        return JsonResponse({"ok": False, "erro": "Mensagem inválida."}, status=400)

    # Remover da tela do operador não apaga o conteúdo em WA-AKG nem no celular.
    if acao == "hide_local":
        MensagemOcultaWhatsApp.objects.get_or_create(
            usuario=request.user,
            sessao=sessao_atual_id(),
            mensagem_id=message_id
        )
        return JsonResponse({
            "ok": True, "acao": "hide_local",
            "mensagem": "Mensagem ocultada somente para você no EMECA."
        })

    try:
        if acao == "reply":
            if not texto or len(texto) > 4000:
                raise ValueError("Digite uma resposta de até 4.000 caracteres.")
            sessao_envio = _sessao_envio_whatsapp(request)
            if sessao_envio != sessao_atual_id() or limpeza_historico_pendente():
                return JsonResponse({"ok": False, "erro": "Sessão alterada ou em limpeza; resposta cancelada."}, status=409)
            reserva = _reservar_envio_whatsapp(request, sessao_envio)
            if reserva is not None:
                return reserva
            resposta = confirmar_operacao_wa(
                responder_mensagem_citada(jid, message_id, texto, sessao_id=sessao_envio),
                "resposta citada",
            )
        elif acao == "star":
            resposta = favoritar_mensagem(jid, message_id, True, from_me)
        elif acao == "unstar":
            resposta = favoritar_mensagem(jid, message_id, False, from_me)
        elif acao == "react":
            resposta = reagir_mensagem(jid, message_id, emoji)
        elif acao == "edit":
            if not from_me:
                raise ValueError("Somente mensagens enviadas pela escola podem ser editadas.")
            if not texto:
                raise ValueError("Digite o novo texto.")
            resposta = editar_mensagem(jid, message_id, texto)
        elif acao == "delete":
            if not from_me:
                raise ValueError("Somente mensagens enviadas pela escola podem ser apagadas para todos.")
            # Nunca confiar só no from_me enviado pelo navegador: conferir
            # o remetente diretamente no histórico desta sessão WA-AKG.
            mensagem_encontrada = None
            for alias in _aliases_contato_wa(jid)[:12]:
                historico = obter_mensagens_chat(alias)
                dados = historico.get("data") if isinstance(historico, dict) else []
                if isinstance(dados, dict):
                    dados = dados.get("messages") or []
                if not isinstance(dados, list):
                    continue
                mensagem_encontrada = next(
                    (item for item in dados if isinstance(item, dict) and
                     str(item.get("keyId") or item.get("id") or "") == message_id),
                    None
                )
                if mensagem_encontrada is not None:
                    break
            if mensagem_encontrada is None:
                raise ValueError(
                    "Mensagem não localizada no histórico recente do WhatsApp. "
                    "Não é seguro solicitar exclusão para todos."
                )
            if not mensagem_encontrada.get("fromMe"):
                raise ValueError("A mensagem não foi enviada pela escola.")
            resposta = apagar_mensagem(
                str(mensagem_encontrada.get("remoteJid") or jid), message_id
            )
            if not isinstance(resposta, dict) or (
                resposta.get("status") is not True and resposta.get("success") is not True
            ) or resposta.get("status") is False or resposta.get("success") is False:
                raise WhatsAppGatewayError(
                    str((resposta or {}).get("error") or (resposta or {}).get("message")
                        or "WA-AKG não confirmou a solicitação de exclusão.")
                )
            # A revogação pode levar alguns segundos para refletir no MySQL;
            # evitar que reapareça na caixa deste operador durante o intervalo.
            MensagemOcultaWhatsApp.objects.get_or_create(
                usuario=request.user, sessao=sessao_atual_id(),
                mensagem_id=message_id
            )
            return JsonResponse({
                "ok": True, "resposta": resposta, "acao": acao,
                "mensagem": "Exclusão para todos solicitada ao WhatsApp."
            })
        else:
            raise ValueError("Ação de mensagem inválida.")
        return JsonResponse({"ok": True, "resposta": resposta})
    except ValueError as exc:
        return JsonResponse({"ok": False, "erro": str(exc)}, status=400)
    except WhatsAppGatewayError as exc:
        return JsonResponse({"ok": False, "erro": str(exc)}, status=exc.status_code or 502)


@login_required
@require_POST
def whatsapp_encaminhar_api(request):
    erro_sessao = _validar_sessao_cliente(request)
    if erro_sessao is not None:
        return erro_sessao
    from_jid = (request.POST.get("from_jid") or "").strip()
    message_id = (request.POST.get("message_id") or "").strip()
    destinos = [item.strip() for item in request.POST.getlist("to_jids") if item.strip()]
    if not from_jid or not message_id or not destinos:
        return JsonResponse({"ok": False, "erro": "Informe a mensagem e o destino."}, status=400)
    destinos = list(dict.fromkeys(destinos))
    if len(destinos) > 20:
        return JsonResponse({"ok": False, "erro": "Encaminhe para no máximo 20 conversas por vez."}, status=400)
    if len(from_jid) > 120 or len(message_id) > 190 or any(len(jid) > 120 for jid in destinos):
        return JsonResponse({"ok": False, "erro": "Mensagem ou destino inválido."}, status=400)
    sessao_envio = _sessao_envio_whatsapp(request)
    if sessao_envio != sessao_atual_id() or limpeza_historico_pendente():
        return JsonResponse({"ok": False, "erro": "Sessão alterada ou em limpeza; encaminhamento cancelado."}, status=409)
    reserva = _reservar_envio_whatsapp(request, sessao_envio)
    if reserva is not None:
        return reserva
    try:
        resposta = confirmar_operacao_wa(
            encaminhar_mensagem(from_jid, message_id, destinos, sessao_id=sessao_envio),
            "encaminhamento",
        )
        return JsonResponse({"ok": True, "resposta": resposta})
    except WhatsAppGatewayError as exc:
        return JsonResponse({"ok": False, "erro": str(exc)}, status=exc.status_code or 502)


@login_required
@require_POST
def whatsapp_bloqueio_api(request):
    erro_sessao = _validar_sessao_cliente(request)
    if erro_sessao is not None:
        return erro_sessao
    jid = (request.POST.get("jid") or "").strip()
    bloquear = str(request.POST.get("bloquear") or "1").lower() not in {"0", "false", "nao", "não"}
    if not jid or len(jid) > 120 or jid.endswith("@g.us"):
        return JsonResponse({"ok": False, "erro": "Selecione um contato individual válido."}, status=400)
    try:
        resposta = bloquear_contato(jid, bloquear)
        estado, _ = EstadoConversaWhatsApp.objects.get_or_create(
            sessao=sessao_atual_id(), jid=jid
        )
        estado.bloqueado = bloquear
        estado.save(update_fields=["bloqueado", "atualizado_em"])
        return JsonResponse({
            "ok": True, "resposta": resposta,
            "bloqueado": estado.bloqueado,
        })
    except WhatsAppGatewayError as exc:
        return JsonResponse({"ok": False, "erro": str(exc)}, status=exc.status_code or 502)


@login_required
@require_POST
def whatsapp_presenca_api(request):
    erro_sessao = _validar_sessao_cliente(request)
    if erro_sessao is not None:
        return erro_sessao
    jid = (request.POST.get("jid") or "").strip()
    presence = (request.POST.get("presence") or "").strip()
    if presence not in {"composing", "recording", "paused", "available", "unavailable"}:
        return JsonResponse({"ok": False, "erro": "Presença inválida."}, status=400)
    try:
        resposta = enviar_presenca(jid, presence)
        return JsonResponse({"ok": True, "resposta": resposta})
    except WhatsAppGatewayError as exc:
        return JsonResponse({"ok": False, "erro": str(exc)}, status=exc.status_code or 502)


@login_required
@require_GET
def whatsapp_etiquetas_api(request):
    erro_sessao = _validar_sessao_cliente(request)
    if erro_sessao is not None:
        return erro_sessao
    jid = (request.GET.get("jid") or "").strip()
    try:
        gerais = listar_etiquetas()
        if not isinstance(gerais, dict) or gerais.get("status") is False:
            raise WhatsAppGatewayError(
                str((gerais or {}).get("message") or "WA-AKG não retornou etiquetas.")
            )
        todas = gerais.get("data", {}).get("labels", []) or []
        atuais = []
        if jid:
            payload = listar_etiquetas_chat(jid)
            if isinstance(payload, dict):
                if payload.get("status") is False:
                    raise WhatsAppGatewayError(str(payload.get("message") or "Erro ao consultar etiquetas da conversa."))
                atuais = payload.get("data", {}).get("labels", []) or payload.get("labels", []) or []
        # Reconciliar a apresentação do EMECA com a lista confirmada pelo WA.
        if jid:
            _sincronizar_etiquetas_wa(jid, atuais)
        return JsonResponse({"ok": True, "etiquetas": todas, "atuais": atuais})
    except WhatsAppGatewayError as exc:
        return JsonResponse({"ok": False, "erro": str(exc)}, status=exc.status_code or 502)


@login_required
@require_POST
def whatsapp_etiquetas_criar_api(request):
    erro_sessao = _validar_sessao_cliente(request)
    if erro_sessao is not None:
        return erro_sessao
    """Permite criar etiquetas dentro da conversa sem sair da caixa de entrada."""
    nome = (request.POST.get("nome") or "").strip()
    try:
        cor = int(request.POST.get("cor") or 0)
    except (ValueError, TypeError):
        return JsonResponse({"ok": False, "erro": "Cor inválida."}, status=400)
    if not 1 <= len(nome) <= 50 or not 0 <= cor <= 19:
        return JsonResponse({"ok": False, "erro": "Informe nome (até 50 caracteres) e cor válida."}, status=400)
    try:
        jid = (request.POST.get("jid") or "").strip()
        if not jid or len(jid) > 120:
            return JsonResponse({"ok": False, "erro": "Selecione uma conversa."}, status=400)
        resposta = criar_etiqueta(nome, cor)
        etiqueta = (resposta.get("data") or {}).get("label")
        if not isinstance(etiqueta, dict) or not etiqueta.get("id"):
            raise WhatsAppGatewayError("WA-AKG criou etiqueta sem retornar identificador.")
        # Criar etiqueta dentro da conversa deve também aplicá-la imediatamente.
        try:
            atribuicao = atualizar_etiquetas_chat(jid, [str(etiqueta["id"])], "add")
        except WhatsAppGatewayError as exc:
            return JsonResponse({
                "ok": False,
                "erro": "Etiqueta criada, mas não associada à conversa: " + str(exc),
                "etiqueta_criada": True,
            }, status=502)
        etiquetas_atualizadas = atribuicao.get("labels")
        if not isinstance(etiquetas_atualizadas, list):
            raise WhatsAppGatewayError("WA-AKG não confirmou as etiquetas da conversa.")
        visiveis = _sincronizar_etiquetas_wa(jid, etiquetas_atualizadas)
        return JsonResponse({
            "ok": True,
            "etiqueta": etiqueta,
            "etiquetas_conversa": visiveis,
        })
    except WhatsAppGatewayError as exc:
        return JsonResponse({"ok": False, "erro": str(exc)}, status=exc.status_code or 502)


@login_required
@require_POST
def whatsapp_etiquetas_atualizar_api(request):
    erro_sessao = _validar_sessao_cliente(request)
    if erro_sessao is not None:
        return erro_sessao
    jid = (request.POST.get("jid") or "").strip()
    action = (request.POST.get("action") or "").strip()
    label_ids = [item.strip() for item in request.POST.getlist("label_ids") if item.strip()]
    if not jid or action not in {"add", "remove"} or not label_ids:
        return JsonResponse({"ok": False, "erro": "Dados de etiqueta inválidos."}, status=400)
    try:
        resposta = atualizar_etiquetas_chat(jid, label_ids, action)
        atuais = resposta.get("labels") if isinstance(resposta, dict) else None
        visiveis = _sincronizar_etiquetas_wa(jid, atuais)
        return JsonResponse({"ok": True, "resposta": resposta, "etiquetas_conversa": visiveis})
    except WhatsAppGatewayError as exc:
        return JsonResponse({"ok": False, "erro": str(exc)}, status=exc.status_code or 502)



@login_required
@require_GET
def whatsapp_midia_recebida(request, message_id):
    if _validar_sessao_cliente(request) is not None:
        return HttpResponse(status=409)
    try:
        media_url = (request.GET.get("media") or "").strip()
        if media_url:
            conteudo, content_type, disposition = baixar_midia_por_caminho(media_url)
        else:
            conteudo, content_type, disposition = baixar_midia_mensagem(message_id)
        resposta = HttpResponse(conteudo, content_type=content_type)
        if content_type.startswith(("image/", "video/", "audio/")):
            resposta["Content-Disposition"] = "inline"
        elif disposition:
            resposta["Content-Disposition"] = disposition
        resposta["Cache-Control"] = "private, max-age=300"
        return resposta
    except WhatsAppGatewayError as exc:
        return JsonResponse(
            {"ok": False, "erro": str(exc)},
            status=exc.status_code or 502,
        )



@login_required
def whatsapp_importar_agenda(request):
    """Importa agenda Android sem tocar mensagens, sessões ou dados WA-AKG."""
    if not request.user.is_staff:
        return HttpResponseForbidden("Apenas administradores podem importar a agenda.")
    if request.method == "GET":
        return render(request, "whatsapp_importar_agenda.html", {
            "total_agenda": ContatoAgendaWhatsApp.objects.filter(
                sessao=sessao_atual_id()
            ).count(),
        })
    if request.method != "POST":
        return JsonResponse({"ok": False, "erro": "Método não permitido."}, status=405)
    arquivo = request.FILES.get("arquivo")
    if not arquivo or not arquivo.name.lower().endswith(".vcf"):
        return JsonResponse({
            "ok": False, "erro": "Selecione um arquivo de contatos .vcf exportado do Android."
        }, status=400)
    if arquivo.size > MAX_VCF_BYTES:
        return JsonResponse({
            "ok": False, "erro": "O arquivo deve ter no máximo 8 MB."
        }, status=400)
    modo = (request.POST.get("modo") or "previa").strip()
    if modo not in ("previa", "importar"):
        return JsonResponse({"ok": False, "erro": "Operação inválida."}, status=400)
    try:
        resultado = processar_agenda_vcf(
            arquivo.read(),
            sessao=sessao_atual_id(),
            aplicar=(modo == "importar"),
        )
    except AgendaImportError as exc:
        return JsonResponse({"ok": False, "erro": str(exc)}, status=400)
    return JsonResponse({
        "ok": True, "modo": modo, "resultado": resultado,
    })


@login_required
def whatsapp_gerenciamento(request):
    if request.method == "POST":
        if limpeza_historico_pendente():
            messages.error(request, "Aguarde a conclusão da limpeza para alterar esta conta.")
            return redirect("whatsapp_gerenciamento")
        if _validar_sessao_cliente(request) is not None:
            messages.error(request, "A conta WhatsApp foi trocada. Atualize a página.")
            return redirect("whatsapp_gerenciamento")
        acao = (request.POST.get("acao") or "").strip()
        if acao in {"apagar_etiqueta", "sair_grupo", "remover_grupo", "limpar_cache_midia"} and not _pode_desconectar_whatsapp(request.user):
            return HttpResponseForbidden("A ação exige acesso à Administração.")
        try:
            if acao == "limpar_cache_midia":
                if request.POST.get("wa_session_id") != sessao_atual_id():
                    raise ValueError("A conta WhatsApp foi trocada. Atualize a página.")
                payload = armazenamento_whatsapp(sessao_id=request.POST["wa_session_id"], limpar_cache=True)
                if payload.get("status") is not True:
                    raise WhatsAppGatewayError("O WA-AKG não confirmou a limpeza do cache.")
                messages.success(request, "Cache temporário de mídia limpo.")
            elif acao == "criar_etiqueta":
                nome = (request.POST.get("nome") or "").strip()
                cor = int(request.POST.get("cor") or 0)
                if not 1 <= len(nome) <= 80 or not 0 <= cor < len(CORES_ETIQUETAS_WA):
                    raise ValueError("Informe o nome da etiqueta e escolha uma cor válida.")
                criar_etiqueta(nome, cor)
                messages.success(request, "Etiqueta criada no WhatsApp.")
            elif acao == "apagar_etiqueta":
                label_id = (request.POST.get("id") or "").strip()
                if not label_id or len(label_id) > 120 or request.POST.get("confirmacao") != "EXCLUIR":
                    raise ValueError("Confirme qual etiqueta deseja excluir.")
                apagar_etiqueta(label_id)
                EtiquetaConversaWhatsApp.objects.filter(
                    sessao=sessao_atual_id(), etiqueta_id=label_id
                ).delete()
                messages.success(request, "Etiqueta excluída e removida das conversas. Mensagens preservadas.")
            elif acao == "criar_auto_resposta":
                palavra = (request.POST.get("palavra") or "").strip()
                resposta = (request.POST.get("resposta") or "").strip()
                match_type = (request.POST.get("match_type") or "EXACT").strip()
                trigger_type = (request.POST.get("trigger_type") or "ALL").strip()
                if not palavra or not resposta:
                    raise ValueError("Informe a palavra-chave e a resposta.")
                criar_resposta_automatica(palavra, resposta, match_type, trigger_type)
                messages.success(request, "Resposta automática criada.")
            elif acao == "apagar_auto_resposta":
                apagar_resposta_automatica((request.POST.get("id") or "").strip())
                messages.success(request, "Resposta automática removida.")
            elif acao == "criar_agendamento":
                numero = re.sub(r"\D", "", request.POST.get("numero") or "")
                jid = _normalizar_jid(numero)
                conteudo = (request.POST.get("conteudo") or "").strip()
                enviar_em = (request.POST.get("enviar_em") or "").strip()
                if not jid or not conteudo or not enviar_em:
                    raise ValueError("Informe número válido, mensagem e data/hora.")
                resposta = criar_agendamento(jid, conteudo, enviar_em)
                if not isinstance(resposta, dict) or (
                    resposta.get("status") is not True and resposta.get("success") is not True
                ) or resposta.get("status") is False or resposta.get("success") is False:
                    raise WhatsAppGatewayError(
                        str((resposta or {}).get("message")
                            or "WA-AKG não confirmou o agendamento.")
                    )
                messages.success(
                    request,
                    "Mensagem agendada e confirmada pelo WA-AKG. "
                    "O envio depende de a conta continuar conectada no horário."
                )
            elif acao == "apagar_agendamento":
                apagar_agendamento((request.POST.get("id") or "").strip())
                messages.success(request, "Agendamento removido.")
            elif acao == "configurar_sistema":
                timezone = (request.POST.get("timezone") or "America/Sao_Paulo").strip()
                salvar_config_sistema(
                    "EMECA WhatsApp",
                    "",
                    "/favicon.ico",
                    timezone,
                    False,
                )
                messages.success(request, "Configuração do WA-AKG atualizada.")
            elif acao == "criar_grupo":
                assunto = (request.POST.get("assunto") or "").strip()
                numeros = [
                    _normalizar_jid(item)
                    for item in re.split(r"[,;\n]+", request.POST.get("participantes") or "")
                ]
                participantes = [item for item in numeros if item]
                if not assunto or not participantes:
                    raise ValueError("Informe o nome do grupo e pelo menos um telefone válido.")
                criado = criar_grupo(assunto, participantes)
                if not isinstance(criado, dict) or (
                    criado.get("status") is not True
                    and criado.get("success") is not True
                ):
                    raise WhatsAppGatewayError(
                        str((criado or {}).get("message") or
                            "O WA-AKG não confirmou a criação do grupo.")
                    )
                dados = criado.get("data") or {}
                jid_novo = (dados.get("group") or {}).get("id") if isinstance(dados, dict) else ""
                if jid_novo:
                    messages.success(
                        request,
                        "Grupo criado no WhatsApp. Abra Mensagens e atualize "
                        "a lista para iniciar o atendimento."
                    )
                else:
                    messages.success(request, "Grupo criado. Aguarde a sincronização.")
            elif acao in {"sair_grupo", "remover_grupo"}:
                jid = (request.POST.get("jid") or "").strip()
                if not re.fullmatch(r"[0-9-]{5,85}@g\.us", jid):
                    raise ValueError("Selecione um grupo WhatsApp válido.")
                confirmacao = "SAIR" if acao == "sair_grupo" else "REMOVER"
                if request.POST.get("confirmacao") != confirmacao:
                    raise ValueError("Confirme a ação antes de continuar.")
                resultado_grupos = listar_grupos()
                if not isinstance(resultado_grupos, dict) or resultado_grupos.get("status") is False:
                    raise WhatsAppGatewayError("Não foi possível verificar os grupos da sessão.")
                grupos_atuais = resultado_grupos.get("data") or []
                if not isinstance(grupos_atuais, list) or not any(
                    isinstance(grupo, dict) and grupo.get("jid") == jid
                    for grupo in grupos_atuais
                ):
                    raise ValueError("Grupo não localizado nesta conta WhatsApp.")
                if acao == "sair_grupo":
                    sair_grupo(jid)
                GrupoOcultoWhatsApp.objects.update_or_create(
                    sessao=sessao_atual_id(), jid=jid,
                    defaults={"motivo": "SAIU" if acao == "sair_grupo" else "REMOVIDO"},
                )
                if acao == "sair_grupo":
                    messages.success(request, "A conta institucional saiu do grupo. O histórico antigo foi preservado.")
                else:
                    messages.success(request, "Grupo removido da lista EMECA. A conta continua participante no WhatsApp.")
            else:
                raise ValueError("Ação inválida.")
        except (ValueError, WhatsAppGatewayError) as exc:
            messages.error(request, str(exc))
        return redirect("whatsapp_gerenciamento")

    dados = {
        "gateway_configurado": gateway_configurado(),
        "gateway_status": "NAO_CONFIGURADO",
        "limpeza_pendente": limpeza_historico_pendente(),
        "wa_sessao_id": sessao_atual_id(),
        "pode_desconectar": _pode_desconectar_whatsapp(request.user),
        "etiquetas": [],
        "cores_etiquetas": CORES_ETIQUETAS_WA,
        "auto_respostas": [],
        "agendamentos": [],
        "historico_agendamentos": [],
        "grupos": [],
        "config_sistema": {},
    }
    if gateway_configurado() and not dados["limpeza_pendente"]:
        try:
            sessao = obter_sessao()
            dados["gateway_status"] = str(
                (sessao.get("data") or {}).get("status") or sessao.get("status") or ""
            ).upper()
        except WhatsAppGatewayError:
            dados["gateway_status"] = "INDISPONIVEL"
        try:
            labels = listar_etiquetas()
            dados["etiquetas"] = labels.get("data", {}).get("labels", []) if isinstance(labels, dict) else []
        except WhatsAppGatewayError:
            pass
        try:
            payload = listar_respostas_automaticas()
            dados["auto_respostas"] = payload.get("data", []) if isinstance(payload, dict) else []
        except WhatsAppGatewayError:
            pass
        try:
            payload = listar_agendamentos("pending")
            dados["agendamentos"] = payload.get("data", []) if isinstance(payload, dict) else []
            hist = listar_agendamentos("history")
            dados["historico_agendamentos"] = hist.get("data", []) if isinstance(hist, dict) else []
        except WhatsAppGatewayError:
            pass
        try:
            payload = listar_grupos()
            grupos = payload.get("data", []) if isinstance(payload, dict) else []
            grupos_ocultos = set(
                GrupoOcultoWhatsApp.objects.filter(
                    sessao=sessao_atual_id()
                ).values_list("jid", flat=True)
            )
            dados["grupos"] = [
                grupo for grupo in grupos
                if isinstance(grupo, dict) and grupo.get("jid") not in grupos_ocultos
            ] if isinstance(grupos, list) else []
        except WhatsAppGatewayError:
            pass
        try:
            payload = obter_config_sistema()
            dados["config_sistema"] = payload.get("data", {}) if isinstance(payload, dict) else {}
        except WhatsAppGatewayError:
            pass

    if dados["pode_desconectar"] and dados["gateway_configurado"] and not dados["limpeza_pendente"]:
        try:
            payload = armazenamento_whatsapp(sessao_id=dados["wa_sessao_id"])
            if payload.get("status") is True:
                dados["armazenamento"] = payload.get("data")
        except WhatsAppGatewayError:
            pass

    return render(request, "whatsapp_gerenciamento.html", dados)



@login_required
@require_GET
def whatsapp_foto_imagem(request):
    if _validar_sessao_cliente(request) is not None:
        return HttpResponse(status=409)
    jid = (request.GET.get("jid") or "").strip()
    if not jid or len(jid) > 120:
        return HttpResponse(status=404)

    for alias in _aliases_contato_wa(jid):
        try:
            payload = obter_foto_perfil(alias)
            url = payload.get("profilePicUrl") if isinstance(payload, dict) else None
            if not url or not str(url).startswith("https://"):
                continue

            req = Request(
                str(url),
                headers={"User-Agent": "Mozilla/5.0 EMECA-WhatsApp/1.0"},
                method="GET",
            )
            with urlopen(req, timeout=10) as response:
                content_type = response.headers.get("Content-Type") or ""
                if not content_type.startswith("image/"):
                    continue
                tamanho = response.headers.get("Content-Length")
                if tamanho and int(tamanho) > 5 * 1024 * 1024:
                    continue
                conteudo = response.read(5 * 1024 * 1024 + 1)
                if len(conteudo) > 5 * 1024 * 1024:
                    continue
                resposta = HttpResponse(conteudo, content_type=content_type)
                resposta["Cache-Control"] = "private, max-age=900"
                resposta["Content-Security-Policy"] = "default-src 'none'"
                return resposta
        except (WhatsAppGatewayError, HTTPError, URLError, ValueError):
            continue

    return HttpResponse(status=404)

@login_required
def whatsapp_limpeza(request):
    if not _pode_desconectar_whatsapp(request.user):
        return HttpResponseForbidden()
    if request.method not in ("GET", "POST"):
        return JsonResponse({"erro": "Método inválido."}, status=405)
    sid = request.POST.get("wa_session_id") or request.GET.get("wa_session_id")
    job = LimpezaWhatsApp.objects.filter(sessao=sid).first()
    if not job:
        return JsonResponse({"estado": "aguardando"}, status=200 if request.method == "GET" else 409)
    if request.method == "POST":
        acao = request.POST.get("acao")
        if sid != sessao_atual_id() or job.concluida or acao not in ("pausar", "retomar"):
            return JsonResponse({"erro": "Operação inválida."}, status=409)
        LimpezaWhatsApp.objects.filter(pk=sid, concluida=False).update(pausada=acao == "pausar", aviso="")
        return redirect("whatsapp_gerenciamento")
    estado = ("concluída" if job.concluida else "pausada" if job.pausada else
              "limpeza local" if job.remota_concluida else "em andamento")
    return JsonResponse({"estado": estado, "total": job.total, "removidos": job.removidos,
                         "locais": job.locais, "aviso": job.aviso})
