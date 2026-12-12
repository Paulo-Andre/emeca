from functools import reduce
from operator import or_

from django.core.paginator import Paginator
from django.db.models import Exists, F, IntegerField, OuterRef, Q, Value
from django.db.models.functions import Coalesce, NullIf, Trim
from django.http import QueryDict
from django.urls import reverse

from .forms import FiltrosIntegridadeForm, TIPOS_INTEGRIDADE
from .models import Aluno, Nota, RegistroAcademico


def filtros_integridade(dados):
    form = FiltrosIntegridadeForm(dados, label_suffix="")
    form.is_valid()
    query = QueryDict(mutable=True)
    query.update({campo: valor for campo, valor in form.cleaned_data.items() if valor})
    return form, query


def retorno_integridade(request):
    if request.GET.get("origem") != "integridade":
        return ""
    _, filtros = filtros_integridade(request.GET)
    caminho = reverse("historico:integridade_dados")
    return f"{caminho}?{filtros.urlencode()}" if filtros else caminho


def _linhas(queryset, tipo, *, nome, codigo, ano=None, serie=None):
    return queryset.order_by().values(
        audit_id=F("pk"),
        audit_tipo=Value(tipo),
        audit_nome=nome,
        audit_codigo=codigo,
        audit_ano=ano if ano is not None else Value(None, output_field=IntegerField()),
        audit_serie=serie if serie is not None else Value(None, output_field=IntegerField()),
    )


def consultas_integridade(filtros):
    registros = RegistroAcademico.objects.all()
    ano = filtros.get("ano")
    serie = filtros.get("serie")
    if ano:
        registros = registros.filter(ano=ano)
    if serie:
        registros = registros.filter(serie=serie)

    alunos = Aluno.objects.alias(
        nome_limpo=Trim("nome"), nascimento_limpo=Trim("nascimento"),
        naturalidade_limpa=Trim("naturalidade"), mae_limpa=Trim("mae"),
    )
    if ano or serie:
        alunos = alunos.filter(Exists(registros.filter(aluno_id=OuterRef("pk"))))
    registros = registros.alias(
        nome_pesquisa=Coalesce(NullIf(Trim("aluno__nome"), Value("")), "nome_original"),
    )
    termo = filtros.get("q")
    if termo:
        aluno_match = Q(nome__icontains=termo)
        registro_match = Q(nome_pesquisa__icontains=termo)
        if termo.isdecimal() and len(termo) <= 10:
            aluno_match |= Q(codigo=int(termo))
            registro_match |= Q(aluno__codigo=int(termo))
        alunos = alunos.filter(aluno_match)
        registros = registros.filter(registro_match)

    sem_letras = r"[^\W\d_]"
    outras_pessoas = Aluno.objects.filter(nome=OuterRef("nome")).exclude(pk=OuterRef("pk"))
    dados_aluno = {"nome": F("nome"), "codigo": F("codigo")}
    dados_registro = {
        "nome": F("nome_pesquisa"), "codigo": F("aluno__codigo"),
        "ano": F("ano"), "serie": F("serie"),
    }
    campos_vazios = ("nome_limpo", "nascimento_limpo", "naturalidade_limpa", "mae_limpa")
    alunos_incompletos = alunos.filter(reduce(or_, (Q(**{campo: ""}) for campo in campos_vazios)))
    notas_preenchidas = (
        Nota.objects.filter(registro_id=OuterRef("pk"))
        .alias(valor_limpo=Trim("valor")).exclude(valor_limpo__in=("", "-", "*"))
    )
    return {
        "incompletos": _linhas(alunos_incompletos, "incompletos", **dados_aluno),
        "sem_notas": _linhas(registros.filter(~Exists(notas_preenchidas)), "sem_notas", **dados_registro),
        "sem_matriz": _linhas(registros.filter(matriz_curricular__isnull=True), "sem_matriz", **dados_registro),
        "duplicados": _linhas(
            alunos.filter(nome_limpo__regex=sem_letras).filter(Exists(outras_pessoas)),
            "duplicados", **dados_aluno,
        ),
        "invalidos": _linhas(alunos.exclude(nome_limpo__regex=sem_letras), "invalidos", **dados_aluno),
    }


def consultar_integridade(filtros):
    consultas = consultas_integridade(filtros)
    ordem = {
        "nome": ("audit_nome", "-audit_ano"),
        "-nome": ("-audit_nome", "-audit_ano"),
        "-ano": ("-audit_ano", "audit_nome"),
        "ano": (F("audit_ano").asc(nulls_last=True), "audit_nome"),
    }
    tipo = filtros.get("tipo")
    if tipo in consultas:
        resultados = consultas[tipo]
    else:
        primeira, *restantes = consultas.values()
        resultados = primeira.union(*restantes, all=True)
    resultados = resultados.order_by(*ordem.get(filtros.get("ordem"), ordem["nome"]), "audit_tipo", "audit_id")
    rotulos = dict(TIPOS_INTEGRIDADE)
    cards = [
        {"tipo": chave, "rotulo": rotulos[chave], "total": consulta.count()}
        for chave, consulta in consultas.items()
    ]
    # UNION ALL preserva cada ocorrência, inclusive quando há mais de uma por aluno.
    # Reutilizar as cinco contagens evita repetir o COUNT da consulta paginada.
    paginador = Paginator(resultados, 25)
    paginador.count = sum(c["total"] for c in cards if tipo not in consultas or c["tipo"] == tipo)
    pagina = paginador.get_page(filtros.get("pagina"))
    for linha in pagina:
        linha["rotulo"] = rotulos[linha["audit_tipo"]]
    return pagina, cards
