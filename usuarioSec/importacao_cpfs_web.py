"""Importação em duas etapas. A sessão contém referências, nunca as linhas enviadas."""
import hashlib
import secrets
import tempfile
import time
from pathlib import Path

from django.contrib import messages
from django.core.management.base import CommandError
from django.core.paginator import Paginator
from django.db import DatabaseError, transaction
from django.http import HttpResponseForbidden
from django.shortcuts import redirect, render
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods

from .access_control import usuario_tem_modulo
from .importacao_declaracoes import (
    ROTULOS, ImportacaoDeclaracaoErro, abrir_planilha, registros_planilha, sugerir, texto_celula,
)
from .management.commands.reconciliar_cpfs_declaracoes import _fazer_backup
from .plano_declaracoes import MODOS, assinatura, digitos, exibir, gravar, planejar

PASTA = Path(tempfile.gettempdir()) / "emeca-importacao"
CHAVE = "emeca_previa_declaracoes"
VALIDADE = 30 * 60
PAGINA = "declaracoes/importardados.html"


def _limpar(request):
    estado = request.session.pop(CHAVE, None)
    if estado:
        (PASTA / estado["arquivo"]).unlink(missing_ok=True)


def _iniciar(request, modo):
    arquivo = request.FILES.get("arquivo")
    if modo not in MODOS:
        raise ImportacaoDeclaracaoErro("Selecione o tipo de importação.")
    if not arquivo:
        raise ImportacaoDeclaracaoErro("Selecione uma planilha.")
    headers, linhas = abrir_planilha(arquivo)
    _limpar(request)
    arquivo.seek(0)
    conteudo = arquivo.read()
    with tempfile.NamedTemporaryFile(dir=PASTA, prefix="lote-", delete=False,
                                     suffix=Path(arquivo.name).suffix.lower()) as destino:
        destino.write(conteudo)
    escolhas = sugerir(headers)
    for i, titulo in enumerate(headers):
        if not titulo and not any(texto_celula(v) for v in linhas.iloc[:, i]):
            escolhas[i] = ""
    estado = dict(arquivo=Path(destino.name).name, hash=hashlib.sha256(conteudo).hexdigest(),
                  usuario=request.user.pk, modo=modo, escolhas=escolhas, inicio=time.time())
    return estado, headers, linhas


def _retomar(request, apenas_cpfs):
    estado = request.session.get(CHAVE)
    if (not estado or estado["usuario"] != request.user.pk
            or request.POST.get("token") != estado["token"]
            or (apenas_cpfs and estado["modo"] != "cpfs")):
        raise ImportacaoDeclaracaoErro("Prévia inválida. Confira se abriu outra importação.")
    caminho = PASTA / estado["arquivo"]
    if time.time() - estado["inicio"] > VALIDADE or not caminho.is_file():
        _limpar(request)
        raise ImportacaoDeclaracaoErro("A prévia expirou. Reenvie a planilha.")
    with caminho.open("rb") as arquivo:
        if hashlib.sha256(arquivo.read()).hexdigest() != estado["hash"]:
            _limpar(request)
            raise ImportacaoDeclaracaoErro("O arquivo mudou. Reenvie a planilha.")
        headers, linhas = abrir_planilha(arquivo)
    return estado, headers, linhas


def _colunas(headers, linhas, escolhas):
    for i, (titulo, campo) in enumerate(zip(headers, escolhas)):
        amostra = next((texto_celula(v) for v in linhas.iloc[:, i] if texto_celula(v)), "")
        if len(digitos(amostra)) >= 9:
            amostra = "•••" + digitos(amostra)[-4:]
        yield dict(indice=i, titulo=titulo or "Sem título", valor=campo,
                   exemplo=amostra[:64], destino=ROTULOS.get(campo, "Ignorar"))


def _processar(request, apenas_cpfs):
    PASTA.mkdir(mode=0o700, exist_ok=True)
    for caminho in PASTA.glob("lote-*"):
        if caminho.is_file() and time.time() - caminho.stat().st_mtime > VALIDADE:
            caminho.unlink(missing_ok=True)
    if request.method == "GET":
        return redirect("importar_alunos") if apenas_cpfs else render(request, PAGINA)
    acao = "pagina" if "pagina" in request.POST else request.POST.get("acao") or "previsualizar"
    if acao == "previsualizar":
        modo = "cpfs" if apenas_cpfs else request.POST.get("modo_importacao", "novos")
        estado, headers, linhas = _iniciar(request, modo)
    else:
        estado, headers, linhas = _retomar(request, apenas_cpfs)
        if acao == "cancelar":
            _limpar(request)
            return redirect("importar_alunos")
        if acao not in ("mapear", "revisar", "pagina", "confirmar"):
            raise ImportacaoDeclaracaoErro("Ação inválida.")
    modo = estado["modo"]
    if acao == "mapear":
        escolhas = [request.POST.get(f"col_{i}", "?" if c == "?" else "")
                    for i, c in enumerate(estado["escolhas"])]
        escolhas = ["" if c == "ignorar" else c for c in escolhas]
        if any(c not in ROTULOS and c not in ("", "?") for c in escolhas):
            raise ImportacaoDeclaracaoErro("Campo desconhecido na correspondência.")
        estado["escolhas"] = escolhas
    escolhas = estado["escolhas"]
    contexto = dict(modo=MODOS[modo], opcoes=ROTULOS.items(),
                    colunas=list(_colunas(headers, linhas, escolhas)))
    revisar = acao == "revisar" or "?" in escolhas
    if not revisar:
        try:
            if modo == "cpfs" and not any(c.startswith("cpf_") for c in escolhas):
                raise ImportacaoDeclaracaoErro("Associe ao menos uma coluna de CPF.")
            ler = escolhas
            if modo == "cpfs":
                ler = [c if c.startswith("cpf_") or c in ("nome", "nascimento", "pai", "mae",
                                                           "responsavel") else "" for c in escolhas]
            registros = registros_planilha(headers, linhas, ler)["registros"]
        except ImportacaoDeclaracaoErro as exc:
            contexto["erro"] = str(exc)
            revisar = True
    if revisar:
        estado.pop("plano", None)
        contexto["revisar"] = True
    else:
        plano = planejar(registros, modo)
        total = sum(not item.get("motivo") for item in plano)
        atual = assinatura(plano)
        if acao in ("confirmar", "pagina") and estado.get("plano") != atual:
            contexto["erro"] = "Os dados mudaram. Revise a nova prévia antes de confirmar."
        elif acao == "confirmar" and total:
            _fazer_backup()
            with transaction.atomic():
                final = planejar(registros, modo, bloquear=True)
                if assinatura(final) != atual:
                    raise ImportacaoDeclaracaoErro("Os dados mudaram. Refaça a prévia.")
                gravar(final)
            messages.success(request, f"Importação concluída com backup. {total} cadastro(s) "
                                      f"gravado(s) e {len(plano) - total} linha(s) ignorada(s).")
            try:
                _limpar(request)
            except OSError:
                messages.warning(request, "Importação salva. O arquivo temporário aguarda limpeza.")
            return redirect("importar_alunos")
        estado["plano"] = atual
        pagina = Paginator(plano, 50).get_page(request.POST.get("pagina"))
        contexto.update(pagina=pagina, itens=[exibir(i) for i in pagina], total=total,
                        ignoradas=len(plano) - total)
    estado["token"] = secrets.token_urlsafe(32)
    request.session[CHAVE] = estado
    return render(request, PAGINA, {**contexto, "token": estado["token"]})


@never_cache
@require_http_methods(["GET", "POST"])
def importar(request, apenas_cpfs=False):
    if not request.user.is_authenticated or not usuario_tem_modulo(
        request.user, "administracao", strict=True
    ):
        return HttpResponseForbidden("Acesso negado")
    try:
        return _processar(request, apenas_cpfs)
    except ImportacaoDeclaracaoErro as exc:
        erro = str(exc)
    except CommandError:
        erro = "Não foi possível validar o backup. Nenhuma alteração foi aplicada."
    except DatabaseError:
        erro = "Falha no banco durante a importação. A transação foi cancelada. Refaça a prévia."
    except OSError:
        erro = "Falha de armazenamento ao acessar a planilha ou o backup. Confira o espaço livre."
    return render(request, PAGINA, {"erro": erro})


def importar_cpfs(request):
    return importar(request, apenas_cpfs=True)
