"""A prévia e a confirmação usam a mesma comparação, sem gravar durante o cálculo."""
import hashlib
import json
import re
from collections import Counter, defaultdict

from django.utils import timezone

from cadastro.validacao import cpf_digitado
from site_publico.models import AlunoBoletim

from .importacao_declaracoes import (
    CAMPOS, ROTULOS, TELEFONES, ImportacaoDeclaracaoErro,
    deduplicar_telefones, normalizar_cabecalho,
)
from .models import TelefoneDeclaracao, declaracao


MODOS = {
    "novos": "Importar novos alunos",
    "dados": "Atualizar dados dos alunos existentes",
    "cpfs": "Atualizar somente CPFs ausentes",
}
TITULOS = dict(CAMPOS.values())
CPFS = [campo for campo in TITULOS if campo.startswith("cpf")]
FAMILIA = {"MAE": ("nomeMae", "cpfMae"), "PAI": ("nomePai", "cpfPai"),
           "RESPONSAVEL": ("nomeResponsavel", "cpfResponsavel")}


def digitos(valor):
    return re.sub(r"\D", "", valor or "")


def _validar(linha, atual, modo, existentes, usados):
    if linha["erros"]:
        return linha["erros"][0]
    for campo, titulo in TITULOS.items():
        valor = linha[campo]
        if not valor or campo == "dataNascimentoAluno":
            continue
        if len(valor) > declaracao._meta.get_field(campo).max_length:
            return f"{titulo} excede o tamanho permitido."
        if campo in CPFS:
            if not cpf_digitado(valor):
                return f"{titulo} inválido."
            anterior = getattr(atual, campo, "")
            if anterior and digitos(anterior) != digitos(valor):
                return f"{titulo} divergente do cadastro. Confira o titular."
    doc = digitos(linha["cpfDoAluno"] or getattr(atual, "cpfDoAluno", ""))
    if doc and (usados[doc] > 1 or existentes[doc] - {getattr(atual, "pk", None)}):
        return "CPF utilizado por outro aluno."
    for tipo, (nome, cpf) in FAMILIA.items():
        if doc and doc == digitos(linha[cpf] or getattr(atual, cpf, "")):
            return "CPF do aluno igual ao CPF de um familiar."
        antigo = getattr(atual, nome, None)
        if antigo and linha[nome] and normalizar_cabecalho(antigo) != normalizar_cabecalho(linha[nome]):
            if modo != "cpfs" or linha[cpf]:
                return f"{TITULOS[nome]} divergente. Confira o cadastro individualmente."
    return ""


def _perfis_disponiveis():
    perfis = defaultdict(list)
    for perfil in AlunoBoletim.objects.filter(
        declaracao__isnull=True, data_nascimento__isnull=False, boletins__isnull=False
    ).distinct():
        perfis[(normalizar_cabecalho(perfil.nome), perfil.data_nascimento)].append(perfil)
    return perfis


def planejar(registros, modo, bloquear=False):
    banco = defaultdict(list)
    existentes = defaultdict(set)
    consulta = declaracao.objects.order_by("pk")
    if bloquear:
        consulta = consulta.select_for_update()
    if modo == "dados":
        consulta = consulta.prefetch_related("telefones")
    for aluno in consulta:
        banco[(normalizar_cabecalho(aluno.nomeDoAluno), aluno.dataNascimentoAluno)].append(aluno)
        if aluno.cpfDoAluno:
            existentes[digitos(aluno.cpfDoAluno)].add(aluno.pk)
    perfis = _perfis_disponiveis() if modo == "novos" else {}
    chaves = [(normalizar_cabecalho(r["nomeDoAluno"]), r["dataNascimentoAluno"]) for r in registros]
    repetidos = Counter(chaves)
    usados = Counter(digitos(r["cpfDoAluno"]) for r in registros if r["cpfDoAluno"])
    resultado = []
    for linha, chave in zip(registros, chaves):
        nome, nascimento = chave
        candidatos = banco.get(chave, [])
        atual = candidatos[0] if len(candidatos) == 1 else None
        item = dict(linha=linha["linha"], nome=linha["nomeDoAluno"], nascimento=nascimento,
                    id=atual.pk if atual else None, novos={}, anteriores={}, telefones=[], perfil=None)
        resultado.append(item)
        if not re.search("[A-Z]", nome):
            motivo = "Nome do aluno ausente ou inválido."
        elif not nascimento or nascimento > timezone.localdate():
            motivo = "Nascimento inválido ou ausente. Use dia/mês/ano."
        elif repetidos[chave] > 1:
            motivo = "Nome e nascimento repetido na planilha."
        elif len(candidatos) > 1:
            motivo = "Mais de um cadastro correspondente no sistema."
        elif modo == "novos" and atual:
            motivo = "Aluno já cadastrado."
        elif not atual and banco.get((nome, None)):
            motivo = "Há um homônimo sem nascimento no sistema. Revise o cadastro."
        elif not atual and modo != "novos":
            motivo = "Nenhum cadastro correspondente por nome e nascimento."
        else:
            motivo = _validar(linha, atual, modo, existentes, usados)
        if motivo:
            item["motivo"] = motivo
            continue

        for campo in CPFS if modo == "cpfs" else TITULOS:
            valor = linha[campo]
            anterior = getattr(atual, campo, None)
            if atual and (campo in ("nomeDoAluno", "dataNascimentoAluno") or
                          (campo in CPFS and anterior)):
                continue
            if valor and anterior != valor:
                item["novos"][campo] = valor
                item["anteriores"][campo] = anterior
        if modo != "cpfs":
            anteriores = defaultdict(list)
            if atual:
                for tel in atual.telefones.all():
                    anteriores[tel.tipo].append(tel.telefone)
            for tipo, numeros in linha["telefones"].items():
                for numero in numeros:
                    if not any(deduplicar_telefones([n, numero])[1] for n in anteriores[tipo]):
                        item["telefones"].append((tipo, numero))
        if modo == "novos" and len(perfis.get(chave, [])) == 1:
            perfil = perfis[chave][0]
            if all(not a or not b or digitos(a) == digitos(b) for a, b in (
                (perfil.cpf_mae, linha["cpfMae"]), (perfil.cpf_responsavel, linha["cpfResponsavel"])
            )):
                item["perfil"] = perfil.pk
        if not item["novos"] and not item["telefones"]:
            item["motivo"] = "Sem alterações."
    return resultado


def assinatura(plano):
    return hashlib.sha256(json.dumps(plano, sort_keys=True, default=str).encode()).hexdigest()


def exibir(item):
    mudancas = []
    for campo, valor in item["novos"].items():
        if campo in ("nomeDoAluno", "dataNascimentoAluno"):
            continue
        anterior = item["anteriores"][campo]
        if campo in CPFS:
            valor = "•••" + digitos(valor)[-4:]
        mudancas.append((TITULOS[campo], anterior, valor))
    for tipo, numero in item["telefones"]:
        chave = next(c for c, t in TELEFONES.items() if t == tipo)
        mudancas.append((ROTULOS[chave], None, numero))
    if item["perfil"]:
        mudancas.append(("Vincular boletim sem declaração", None, f'#{item["perfil"]}'))
    return {**item, "mudancas": mudancas}


def gravar(plano):
    contatos = []
    for item in plano:
        if item.get("motivo"):
            continue
        pk = item["id"]
        if pk:
            if item["novos"] and not declaracao.objects.filter(pk=pk).update(**item["novos"]):
                raise ImportacaoDeclaracaoErro("Cadastro alterado durante a importação.")
        else:
            pk = declaracao.objects.create(**item["novos"]).pk
        if item["perfil"]:
            alterados = AlunoBoletim.objects.filter(
                pk=item["perfil"], declaracao__isnull=True
            ).update(declaracao_id=pk)
            if not alterados:
                raise ImportacaoDeclaracaoErro("Vínculo do boletim alterado. Refaça a prévia.")
        contatos.extend(TelefoneDeclaracao(declaracao_id=pk, tipo=t, telefone=n)
                        for t, n in item["telefones"])
    if contatos:
        TelefoneDeclaracao.objects.bulk_create(contatos, batch_size=250)
