from django.http import HttpResponse
from django.shortcuts import render, get_object_or_404, redirect
from django.contrib import messages
from django.contrib.auth import get_user_model
from django.conf import settings
from .access_control import acessos_da_requisicao, usuario_tem_modulo
from .painel import dados_painel
from cadastro.models import matricula
from cadastro.validacao import cpf_digitado
from django.core.exceptions import ValidationError
from django.core.paginator import Paginator
from django.contrib.auth import logout
import re
from datetime import date, datetime
from .models import declaracao, TelefoneDeclaracao
from .importacao_declaracoes import (
    ImportacaoDeclaracaoErro,
    deduplicar_telefones,
    ler_planilha,
    normalizar_cpf,
)
from django.http import JsonResponse
import json
from django.utils import timezone
from django.db import transaction
from django.db.models.deletion import ProtectedError
from django.http import HttpResponseForbidden
from functools import wraps
from django.views.decorators.http import require_POST
from django.views.decorators.cache import never_cache

User = get_user_model()

def usuario_administrador(view_func):
    @wraps(view_func)
    def _wrapped_view(request, *args, **kwargs):
        if not (
            request.user.is_authenticated
            and usuario_tem_modulo(
                request.user,
                "administracao",
                strict=getattr(settings, "EMECA_RBAC_STRICT", True),
            )
        ):
            return HttpResponseForbidden("Acesso negado")
        return view_func(request, *args, **kwargs)
    return _wrapped_view

def entrada(request):
    acessos = acessos_da_requisicao(request)
    destinos = [
        ("secretaria", "secretaria_inicio"),
        ("matriculas", "dashboard"),
        ("declaracoes", "telaDeclaracao"),
        ("historico", "historico:inicio"),
        ("boletins", "site_publico:gestao_boletins"),
        ("site", "site_publico:gestao_site"),
        ("whatsapp", "whatsapp"),
        ("usuarios", "gerenciar_acessos"),
    ]
    for modulo, destino in destinos:
        if acessos[modulo]:
            return redirect(destino)
    return HttpResponseForbidden("Seu usuário não possui módulos liberados. Procure um administrador.")


@never_cache
def secretaria_inicio(request):
    acessos = acessos_da_requisicao(request)
    if not acessos["secretaria"]:
        return HttpResponseForbidden("Acesso negado.")
    return render(request, "registration/secretaria_inicio.html", dados_painel(request.user, acessos))


def dashboard(request):
    return render(request, "dashboard.html", {
        "alunos": None,
        "pesquisa_realizada": False,
    })


@never_cache
def buscar_cadrasto(request):
    if request.method != "POST":
        return redirect("dashboard")

    tipo = request.POST.get("tipo", "")
    valor = request.POST.get("busca", "").strip()
    erro = ""
    consulta = None
    if tipo == "nome" and 2 <= len(valor) <= 255:
        consulta = matricula.objects.filter(nomeDoAluno__icontains=valor)
    elif tipo in {"cpf", "cpf_mae"}:
        digitos = cpf_digitado(valor)
        if digitos:
            cpf_com_mascara = f"{digitos[:3]}.{digitos[3:6]}.{digitos[6:9]}-{digitos[9:]}"
            campo = "cpfDoAluno" if tipo == "cpf" else "cpfMae"
            consulta = matricula.objects.filter(**{f"{campo}__in": (digitos, cpf_com_mascara)})
        else:
            erro = "Informe um CPF válido com 11 dígitos."
    else:
        erro = "Informe um nome com 2 a 255 caracteres ou escolha a pesquisa por CPF."

    pagina = None
    if consulta is not None:
        consulta = consulta.order_by("nomeDoAluno", "pk").values("id", "nomeDoAluno", "cpfDoAluno")
        pagina = Paginator(consulta, 30).get_page(request.POST.get("pagina", 1))

    return render(request, "dashboard.html", {
        "alunos": pagina, "pesquisa_realizada": True, "erro_pesquisa": erro,
        "tipo_busca": tipo, "termo_busca": valor[:255],
    })


CAMPOS_EDICAO_MATRICULA = {
    "caixa_alta": (
        "tipoResponsavel", "nomeDoAluno", "nacionaliadeAluno", "natularidadeAluno", "ufAluno", "sexoDoAluno",
        "racaCorDoAluno", "laudoAluno", "orgaoEmissorAluno", "recebeBeneficioAluno",
        "alergiaAluno", "temIrmaosEscola", "nomeIrmao", "escolaAnteriorAluno", "nomePai",
        "nacionalidadePai", "natularidadePai", "ufPai", "orgaoEmissorPai", "profissaoPai",
        "nomeMae", "nacionalidadeMae", "natularidadeMae", "ufMae", "orgaoEmissorMae",
        "profissaoMae", "nomeResponsavel", "parentesco", "orgaoEmissorResponsavel",
        "profissaoResponsavel", "rua", "bairro", "cidade", "estado", "situacaoCasa",
        "estadoCivilPais", "nomeEmergencia1", "nomeEmergencia2", "nomeEmergencia3",
        "problemaSaude", "problemaSaudeQual", "tratamentoSaude", "tratamentoSaudeQual",
        "necessidadeEspecial", "necessidadeEspecialQual", "medicamento", "medicamentoQual",
        "internado", "internadoMotivo", "atendimentoEspecializado",
        "atendimentoEspecializadoMotivo", "salaRecurso", "salaRecursoMotivo", "tipoDeParto",
        "gestacao", "gestacaoMotivo", "cras", "crasMotivo", "visitaSocial",
        "visitaSocialMotivo", "conselhoTutelar", "conselhoTutelarMotivo",
        "atendimentoDomiciliar", "atendimentoDomiciliarMotivo", "trasporteEscolar",
        "trasporteEscolarMotivo",
    ),
    "texto": (
        "descricaoBeneficio", "descricaoAlergia", "descricaoLaudo",
        "cartaoSusDoAluno", "rgAluno", "numeroNisAluno", "rgPai", "telefonePai",
        "whatsappPai", "rgMae", "telefoneMae", "whatsappMae", "rgResponsavel",
        "telefoneResponsavel", "whatsappResponsavel", "cep", "telefoneEmergencia1",
        "telefoneEmergencia2", "telefoneEmergencia3",
    ),
    "datas": (
        "dataNascimentoAluno", "dataExpedicaoAluno", "dataDeNascimentoPai",
        "dataExpedicaoPai", "dataDeNascimentoMae", "dataExpedicaoMae",
        "dataExpedicaoResponsavel",
    ),
    "cpfs": (
        "cpfDoAluno", "cpfPai", "cpfMae", "cpfResponsavel",
    ),
}


_SIM_NAO = (("NAO", "Não"), ("SIM", "Sim"))
_OPCOES_FICHA = {
    **dict.fromkeys((
        "temIrmaosEscola", "problemaSaude", "tratamentoSaude", "necessidadeEspecial",
        "medicamento", "internado", "atendimentoEspecializado", "salaRecurso", "gestacao",
        "cras", "visitaSocial", "conselhoTutelar", "atendimentoDomiciliar", "trasporteEscolar",
    ), _SIM_NAO),
    "tipoResponsavel": (("PAIS", "Pais"), ("OUTRO", "Outro")),
    "estadoCivilPais": [(v, v) for v in (
        "Solteiro(a)", "Casado(a)", "Divorciado(a)", "Separado(a)", "Viúvo(a)", "União estável",
    )],
    "situacaoCasa": [(v, v) for v in (
        "Própria (quitada)", "Alugada", "Arrendada", "Cedida", "Cedida pelo empregador",
        "Herdada", "Ocupada / Posse",
    )],
    "tipoDeParto": [(v, v) for v in (
        "Parto normal (vaginal)", "Parto natural", "Parto cesáreo (cesariana)", "Parto induzido",
        "Parto fórceps", "Parto com vácuo extrator", "Parto domiciliar",
    )],
}


def _ficha(request, aluno, erros=None):
    opcoes = {}
    for nome, alternativas in _OPCOES_FICHA.items():
        atual = getattr(aluno, nome) or ""
        itens = [("", "Selecione", not atual)]
        for valor, rotulo in alternativas:
            itens.append((valor, rotulo, atual.casefold() == valor.casefold()))
        if atual and not any(item[2] for item in itens):
            itens.append((atual, atual, True))  # Preserva opções legadas.
        opcoes[nome] = itens
    return render(request, "edit_aluno.html", {
        "aluno": aluno, "opcoes": opcoes, "erros": erros,
    }, status=400 if erros else 200)


@never_cache
def edit_aluno(request, id):
    aluno = get_object_or_404(matricula, id=id)
    if request.method != "POST":
        return _ficha(request, aluno)

    dados = request.POST.copy()
    if "responsavel" in dados:
        dados["tipoResponsavel"] = dados["responsavel"]

    alteracoes = {}
    erros = []
    if not dados.get("nomeDoAluno", "").strip():
        erros.append("Informe o nome do aluno.")

    for tipo, campos in CAMPOS_EDICAO_MATRICULA.items():
        for nome in campos:
            if nome not in dados:
                continue
            campo = matricula._meta.get_field(nome)
            atual = getattr(aluno, nome)
            if len(dados.getlist(nome)) != 1:
                erros.append(f"Campo repetido na ficha: {campo.verbose_name}. Reabra a matrícula.")
                continue
            if dados[nome] == atual:
                continue
            valor = dados[nome].strip()
            if nome in _OPCOES_FICHA and valor:
                if valor.casefold() == (atual or "").casefold():
                    continue
                if valor.casefold() not in {v.casefold() for v, _ in _OPCOES_FICHA[nome]}:
                    erros.append(f"Escolha uma opção válida em {campo.verbose_name}.")
                    continue
            if tipo == "caixa_alta":
                valor = valor.upper()
            if valor == atual or (atual is None and not valor):
                continue
            if tipo == "cpfs" and valor and not cpf_digitado(valor):
                erros.append(f"Informe um CPF válido em {campo.verbose_name}.")
                continue
            try:
                alteracoes[nome] = campo.clean(valor or (None if campo.null else valor), aluno)
            except ValidationError as erro:
                if tipo == "datas":
                    erros.append(f"Informe uma data válida em {campo.verbose_name}.")
                else:
                    erros.extend(f"{campo.verbose_name.capitalize()}: {texto}" for texto in erro.messages)

    for nome, valor in alteracoes.items():
        setattr(aluno, nome, valor)
    if erros:
        return _ficha(request, aluno, erros)
    if alteracoes:
        aluno.save(update_fields=alteracoes)
    messages.success(request, "Dados atualizados com sucesso!")
    return redirect("dashboard")


def deletar_aluno(request, id):

    aluno = get_object_or_404(matricula, id=id)

    if request.method == "POST":
        aluno.delete()
        messages.success(request, "Aluno removido do sistema com sucesso!")
        return redirect('dashboard')

    return redirect('dashboard')

def matriculaimpressao(request, id):
    registro = get_object_or_404(matricula, id=id)
    aluno = {}
    for campo in registro._meta.concrete_fields:
        valor = getattr(registro, campo.attname)
        if valor is None or (isinstance(valor, str) and valor.strip().lower() in {"none", "null", "undefined"}):
            valor = ""
        aluno[campo.attname] = valor

    def juntar(*valores):
        return " / ".join(
            valor.strftime("%d-%m-%Y") if isinstance(valor, date) else valor
            for valor in valores if valor
        )

    documentos = {
        "expedicaoAluno": juntar(aluno["dataExpedicaoAluno"], aluno["orgaoEmissorAluno"]),
    }
    for pessoa in ("Pai", "Mae", "Responsavel"):
        documentos[f"rg{pessoa}"] = juntar(aluno[f"rg{pessoa}"], aluno[f"dataExpedicao{pessoa}"], aluno[f"orgaoEmissor{pessoa}"])
    for pessoa in ("Pai", "Mae"):
        documentos[f"naturalidade{pessoa}"] = juntar(aluno[f"natularidade{pessoa}"], aluno[f"uf{pessoa}"])

    return render(request, "matriculaimpressao.html", {"aluno": aluno, "documentos": documentos})

def sair(request):
    if request.method == "POST":
        logout(request)
        return redirect("login")
    return render(request, "registration/logout_confirm.html")

def declaracoes(request):
    return redirect("telaDeclaracao")


def historico(request):
    return render(request, "historico.html")


def transferencia(request):
    
    return render(request, "declaracoes/transferencia.html")
def escolaridade(request):
    return render(request, "declaracoes/escolaridade.html")
def bolsaFamilia(request):
    return render(request, "declaracoes/bolsaFamilia.html")
def comparecimento(request):
    return render(request, "declaracoes/comparecimento.html")
def telaDeclaracao(request):
    return render(request, "declaracoes/telaDeclaracao.html")
@usuario_administrador
def importar_alunos(request):
    if request.method == "POST":
        arquivo = request.FILES.get("arquivo")

        if not arquivo:
            messages.error(request, "Selecione um arquivo!")
            return redirect("importar_alunos")

        try:
            resultado = ler_planilha(arquivo)
        except ImportacaoDeclaracaoErro as exc:
            messages.error(request, str(exc))
            return redirect("importar_alunos")

        importados = 0
        telefones_salvos = 0
        boletins_religados = 0
        boletins_pendentes = 0
        aviso_vinculacao = False

        try:
            with transaction.atomic():
                for dados in resultado["registros"]:
                    telefones = dados.pop("telefones", {})
                    aluno = declaracao.objects.create(**dados)
                    importados += 1

                    registros_telefone = []
                    for tipo, numeros in telefones.items():
                        for numero in numeros:
                            registros_telefone.append(
                                TelefoneDeclaracao(
                                    declaracao=aluno,
                                    tipo=tipo,
                                    telefone=numero,
                                )
                            )

                    if registros_telefone:
                        TelefoneDeclaracao.objects.bulk_create(
                            registros_telefone,
                            ignore_conflicts=True,
                        )
                        telefones_salvos += len(registros_telefone)
                # A importação cadastral deve concluir mesmo se a rotina
                # de associação dos boletins apresentar erro inesperado.
                # Um savepoint isola a associação, sem comprometer CPFs.
                try:
                    with transaction.atomic():
                        from site_publico.boletim_services import religar_boletins_apos_importar_declaracoes
                        boletins_religados, boletins_pendentes = religar_boletins_apos_importar_declaracoes()
                except Exception:
                    import logging
                    logging.getLogger(__name__).exception(
                        "Falha ao religar boletins após importar Declarações; "
                        "cadastros da planilha foram preservados."
                    )
                    aviso_vinculacao = True
        except Exception:
            messages.error(
                request,
                "Não foi possível concluir a importação. Nenhum dado foi alterado.",
            )
            return redirect("importar_alunos")

        resumo = (
            f"{importados} aluno{'s' if importados != 1 else ''} importado"
            f"{'s' if importados != 1 else ''} com sucesso."
        )
        if telefones_salvos:
            resumo += f" {telefones_salvos} telefone{'s' if telefones_salvos != 1 else ''} associado{'s' if telefones_salvos != 1 else ''} aos responsáveis."
        if resultado["telefones_duplicados"]:
            total = resultado["telefones_duplicados"]
            resumo += f" {total} telefone{'s' if total != 1 else ''} duplicado{'s' if total != 1 else ''} foi{'ram' if total != 1 else ''} ignorado{'s' if total != 1 else ''}."
        if resultado["ignoradas"]:
            resumo += f" {resultado['ignoradas']} linha{'s' if resultado['ignoradas'] != 1 else ''} sem aluno foi{'ram' if resultado['ignoradas'] != 1 else ''} ignorada{'s' if resultado['ignoradas'] != 1 else ''}."

        resumo += (
            f" Boletins vinculados automaticamente: {boletins_religados}."
            f" Boletins pendentes de conferência: {boletins_pendentes}."
            " Nenhuma nota ou falta foi alterada."
        )
        if aviso_vinculacao:
            messages.warning(
                request,
                "Declarações importadas, mas a vinculação automática com "
                "boletins não pôde ser concluída. Notas e faltas permanecem intactas."
            )
        messages.success(request, resumo)
        return redirect("importar_alunos")

    return render(request, "declaracoes/importardados.html")

def buscar_dados_declaracao(request):
    valor = request.POST.get("busca")
    tipo = request.POST.get("tipo")

    resultados = None

    if valor:
        if tipo == "nome":
            resultados = declaracao.objects.filter(
                nomeDoAluno__icontains=valor
            )

        elif tipo == "cpf":
            valor = re.sub(r'\D', '', valor)
            resultados = declaracao.objects.filter(
                cpfDoAluno__icontains=valor
            )

        elif tipo == "cpf_mae":
            valor = re.sub(r'\D', '', valor)
            resultados = declaracao.objects.filter(
                cpfMae__icontains=valor
            )

    contexto = {
        "alunos": resultados
    }
    
    # fallback normal
    return render(request, "declaracoes/telaDeclaracao.html", contexto)
@require_POST
def salvar_declaracao(request, id):
    try:
        data = json.loads(request.body.decode("utf-8"))
    except (json.JSONDecodeError, UnicodeDecodeError):
        return JsonResponse({"status": "erro", "mensagem": "JSON inválido."}, status=400)

    aluno = get_object_or_404(declaracao, id=id)

    aluno.nomeDoAluno = (data.get("nome") or "").strip()
    aluno.dataNascimentoAluno = data.get("nasc") or None
    aluno.natularidadeAluno = (data.get("naturalidade") or "").strip()
    aluno.turmaDoAluno = (data.get("serie") or "").strip()
    aluno.nomeMae = (data.get("mae") or "").strip()
    aluno.nomePai = (data.get("pai") or "").strip()
    aluno.full_clean()
    aluno.save()

    return JsonResponse({"status": "ok"})


@require_POST
def imprimirDeclaracao(request, id):
    try:
        # Formulário POST permite abrir a impressão numa página HTTP real,
        # sem document.write/about:blank (que perdia o estilo de impressão).
        bruto = request.POST.get("dados") if request.POST else request.body.decode("utf-8")
        data = json.loads(bruto)
        if not isinstance(data, dict):
            raise ValueError("Objeto JSON esperado")
    except (ValueError, UnicodeDecodeError, TypeError):
        return JsonResponse({"status": "erro", "mensagem": "Dados inválidos."}, status=400)
    # A opção Empresa da tela de declarações emite o modelo oficial de escolaridade.
    modelo = {
        "Escolaridade": "declaracoes/escolaridade.html",
        "Transferência": "declaracoes/transferencia.html",
        "Bolsa Família": "declaracoes/bolsaFamilia.html",
        "Empresa": "declaracoes/escolaridade.html",
        "Comparecimento": "declaracoes/comparecimento.html",
    }
    tipo = data.get("tipo")
    if not isinstance(tipo, str) or tipo not in modelo:
        return JsonResponse({"status": "erro", "mensagem": "Tipo de declaração inválido."}, status=400)

    def converter(campo, formato):
        try:
            return datetime.strptime(data.get(campo), formato)
        except (ValueError, TypeError):
            return None

    nascimento = converter("nasc", "%Y-%m-%d")
    reuniao = converter("datareuniao", "%Y-%m-%d")
    inicio = converter("horarioin", "%H:%M")
    fim = converter("horariofim", "%H:%M")

    contexto = {
        "nome": data.get("nome"),
        "nasc": nascimento.strftime("%d / %m / %Y") if nascimento else "",
        "naturalidade": data.get("naturalidade"),
        "serie": (str(data.get("serie") or "").strip().split("º")[0].split(" ")[0]),
        "mae": data.get("mae"),
        "pai": data.get("pai"),
        "anoCursa": data.get("anoCursa"),
        "responsavel": data.get("responsavel"),
        "ano":data.get("ano"),
        "data_atual": timezone.now(),
        "mostrar_assinatura": str(data.get("assinatura")).lower() == "true",
        "mostrar_carimbo": str(data.get("carimbo")).lower() == "true",
        "horarioin": inicio.time() if inicio else None,
        "horariofim": fim.time() if fim else None,
        "datareuniao": reuniao.date() if reuniao else None,
    }
    return render(request, modelo[tipo], contexto)


@require_POST
def deletar_aluno_declaracao(request, id):
    aluno = get_object_or_404(declaracao, id=id)
    try:
        aluno.delete()
    except ProtectedError:
        messages.error(
            request,
            "Não é possível excluir este cadastro de Declarações: existem "
            "boletins vinculados a ele. Os lançamentos de notas foram preservados.",
        )
    else:
        messages.success(request, "Aluno removido do sistema com sucesso!")
    return redirect("telaDeclaracao")
def cadastrar_aluno(request):
    if request.method != "POST":
        return redirect("telaDeclaracao")

    nome = request.POST.get("nomeDoAluno", "").strip()
    if not nome:
        messages.error(request, "Informe o nome do aluno.")
        return redirect("telaDeclaracao")

    telefones_por_tipo = {
        "PAI": request.POST.getlist("telefonePai"),
        "MAE": request.POST.getlist("telefoneMae"),
        "RESPONSAVEL": request.POST.getlist("telefoneResponsavel"),
    }

    try:
        with transaction.atomic():
            aluno = declaracao(
                nomeDoAluno=nome,
                nacionaliadeAluno=request.POST.get("nacionaliadeAluno", "").strip(),
                natularidadeAluno=request.POST.get("natularidadeAluno", "").strip(),
                ufAluno=request.POST.get("ufAluno", "").strip(),
                dataNascimentoAluno=request.POST.get("dataNascimentoAluno") or None,
                sexoDoAluno=request.POST.get("sexoDoAluno", "").strip(),
                turmaDoAluno=request.POST.get("turmaDoAluno", "").strip(),
                cartaoSusDoAluno=request.POST.get("cartaoSusDoAluno", "").strip(),
                cpfDoAluno=normalizar_cpf(request.POST.get("cpfDoAluno", "")),
                nomePai=request.POST.get("nomePai", "").strip(),
                cpfPai=normalizar_cpf(request.POST.get("cpfPai", "")),
                nomeMae=request.POST.get("nomeMae", "").strip(),
                cpfMae=normalizar_cpf(request.POST.get("cpfMae", "")),
                nomeResponsavel=request.POST.get("nomeResponsavel", "").strip(),
                cpfResponsavel=normalizar_cpf(request.POST.get("cpfResponsavel", "")),
            )
            aluno.full_clean()
            aluno.save()

            telefones_salvos = 0
            duplicados_ignorados = 0
            for tipo, valores in telefones_por_tipo.items():
                unicos, duplicados = deduplicar_telefones(valores)
                duplicados_ignorados += duplicados
                for numero in unicos:
                    TelefoneDeclaracao.objects.create(
                        declaracao=aluno,
                        tipo=tipo,
                        telefone=numero,
                    )
                    telefones_salvos += 1
    except Exception:
        messages.error(request, "Não foi possível cadastrar o aluno. Verifique os dados informados.")
        return redirect("telaDeclaracao")

    mensagem = "Aluno cadastrado com sucesso."
    if telefones_salvos:
        mensagem += f" {telefones_salvos} telefone{'s' if telefones_salvos != 1 else ''} associado{'s' if telefones_salvos != 1 else ''}."
    if duplicados_ignorados:
        mensagem += f" {duplicados_ignorados} telefone{'s' if duplicados_ignorados != 1 else ''} repetido{'s' if duplicados_ignorados != 1 else ''} foi{'ram' if duplicados_ignorados != 1 else ''} ignorado{'s' if duplicados_ignorados != 1 else ''}."

    messages.success(request, mensagem)
    return redirect("telaDeclaracao")
@require_POST
@usuario_administrador
def apagar_todos_alunos(request):
    if not request.user.is_superuser:
        messages.error(request, "Somente um superusuário pode apagar todos os dados de declarações.")
        return redirect("telaDeclaracao")

    try:
        with transaction.atomic():
            from site_publico.models import AlunoBoletim
            total_declaracoes = declaracao.objects.count()
            total_telefones = TelefoneDeclaracao.objects.count()
            # Desvincula as identidades dos boletins antes de apagar a fonte.
            # As notas, faltas, períodos e nomes históricos permanecem intactos.
            perfis = AlunoBoletim.objects.filter(declaracao__isnull=False)
            total_desvinculados = perfis.count()
            perfis.update(declaracao=None, cpf_mae="", cpf_responsavel="")
            declaracao.objects.all().delete()
    except Exception:
        messages.error(
            request,
            "Não foi possível apagar os dados das declarações. Nenhum dado foi removido.",
        )
        return redirect("telaDeclaracao")

    messages.success(
        request,
        (
            f"Registros de declarações removidos: {total_declaracoes}. "
            f"Telefones vinculados removidos: {total_telefones}. "
            f"Perfis de boletim desvinculados: {total_desvinculados}. "
            "Notas e faltas foram preservadas."
        ),
    )
    return redirect("telaDeclaracao")


@require_POST
@usuario_administrador
def apagar_todos_alunos_matricula(request):
    if not request.user.is_superuser:
        messages.error(request, "Somente um superusuário pode apagar todas as matrículas.")
        return redirect("dashboard")

    try:
        with transaction.atomic():
            total = matricula.objects.count()
            matricula.objects.all().delete()
    except Exception:
        messages.error(
            request,
            "Não foi possível apagar as matrículas. Nenhum dado foi removido.",
        )
        return redirect("dashboard")

    messages.success(
        request,
        f"{total} matrícula{'s' if total != 1 else ''} removida{'s' if total != 1 else ''} com sucesso.",
    )
    return redirect("dashboard")
    
