"""Consulta de CEP da matrícula. Nenhum cabeçalho do navegador é repassado."""
import http.client
import json
import re

from django.http import JsonResponse
from django.views.decorators.http import require_POST

from site_publico.services import pagina_publica_required
from usuarioSec.security_rate_limit import consumir_limite, ip_cliente


def consultar_viacep(cep):
    if not isinstance(cep, str) or not re.fullmatch(r"[0-9]{8}", cep):
        raise ValueError("CEP inválido")
    conexao = http.client.HTTPSConnection("viacep.com.br", timeout=4)
    try:
        conexao.request("GET", f"/ws/{cep}/json/")
        resposta = conexao.getresponse()
        if resposta.status != 200:
            raise ValueError("Status inesperado")
        corpo = resposta.read(4097)
    finally:
        conexao.close()
    if len(corpo) > 4096:
        raise ValueError("Resposta excessiva")
    dados = json.loads(corpo.decode("utf-8"))
    if not isinstance(dados, dict):
        raise ValueError("Resposta inválida")
    if dados.get("erro") in (True, "true"):
        return None
    if dados.get("cep") not in (cep, f"{cep[:5]}-{cep[5:]}"):
        raise ValueError("CEP divergente")

    endereco = {}
    for destino, origem, limite in (("rua", "logradouro", 255), ("bairro", "bairro", 100),
                                    ("cidade", "localidade", 100), ("estado", "uf", 2)):
        valor = dados.get(origem, "")
        if not isinstance(valor, str) or len(valor) > limite:
            raise ValueError("Campo inválido")
        endereco[destino] = valor.strip()
    if not endereco["cidade"] or not re.fullmatch("[A-Z]{2}", endereco["estado"]):
        raise ValueError("Localidade incompleta")
    return endereco


@require_POST
@pagina_publica_required("matricula")
def consultar_cep(request):
    if request.content_type != "application/json" or len(request.body) > 80:
        return JsonResponse({"erro": "Entrada inválida."}, status=400)
    try:
        dados = json.loads(request.body)
    except (UnicodeError, ValueError):
        dados = None
    if (not isinstance(dados, dict) or set(dados) != {"cep"}
            or not isinstance(dados["cep"], str) or not re.fullmatch("[0-9]{8}", dados["cep"])):
        return JsonResponse({"erro": "CEP inválido."}, status=400)

    permitido, espera = consumir_limite("matricula-cep", ip_cliente(request), 30, 60)
    if not permitido:
        return JsonResponse({"erro": "Aguarde e tente novamente."}, status=429,
                            headers={"Retry-After": str(espera)})
    try:
        resultado = consultar_viacep(dados["cep"])
    except (OSError, http.client.HTTPException, ValueError, RecursionError):
        return JsonResponse({"erro": "Consulta indisponível."}, status=503)
    if resultado is None:
        return JsonResponse({"erro": "CEP não encontrado."}, status=404)
    return JsonResponse(resultado, headers={"Cache-Control": "no-store"})
