import csv
import io
import re
import unicodedata
from collections import Counter
from datetime import date, datetime
from pathlib import Path

import pandas as pd


class ImportacaoDeclaracaoErro(ValueError):
    pass


CAMPOS = {
    "nome": ("nomeDoAluno", "Nome do aluno"),
    "nascimento": ("dataNascimentoAluno", "Nascimento"),
    "mae": ("nomeMae", "Nome da mãe"),
    "pai": ("nomePai", "Nome do pai"),
    "responsavel": ("nomeResponsavel", "Nome do responsável"),
    "cpf_aluno": ("cpfDoAluno", "CPF do aluno"),
    "cpf_mae": ("cpfMae", "CPF da mãe"),
    "cpf_pai": ("cpfPai", "CPF do pai"),
    "cpf_responsavel": ("cpfResponsavel", "CPF do responsável"),
    "naturalidade": ("natularidadeAluno", "Naturalidade"),
    "nacionalidade": ("nacionaliadeAluno", "Nacionalidade"),
    "uf": ("ufAluno", "UF de nascimento"),
    "sexo": ("sexoDoAluno", "Sexo"),
    "turma": ("turmaDoAluno", "Turma"),
    "sus": ("cartaoSusDoAluno", "Cartão SUS"),
}
TELEFONES = {"tel_mae": "MAE", "tel_pai": "PAI", "tel_responsavel": "RESPONSAVEL"}
ROTULOS = {chave: titulo for chave, (_, titulo) in CAMPOS.items()}
ROTULOS.update(tel_mae="Telefone / WhatsApp da mãe", tel_pai="Telefone / WhatsApp do pai",
               tel_responsavel="Telefone / WhatsApp do responsável")

ALIASES = {
    "nome": {"NOME", "NOME COMPLETO", "ALUNO", "NOME ALUNO", "NOME ALUNO COMPLETO", "NOME ESTUDANTE", "NOME COMPLETO ALUNO", "ALUNO NOME"},
    "nascimento": {"NASCIMENTO", "DATA NASCIMENTO", "DN", "D N", "DTNASC", "DATANASCIMENTO", "DATA NASC", "DNASC", "DT NASCIMENTO"},
    "naturalidade": {"NATURALIDADE", "NATURAL", "NAT", "CIDADE NASCIMENTO", "LOCAL NASCIMENTO",
                     "MUNICIPIO NASCIMENTO", "MUN NASCIMENTO", "CIDADE NATURALIDADE", "MUNICIPIO NATURALIDADE", "NATURALID", "LOCALIDADE NASCIMENTO"},
    "nacionalidade": {"NACIONALIDADE", "NACIONALIDAD", "NAC"},
    "uf": {"UF", "ESTADO NASCIMENTO", "UF NASCIMENTO", "UF NATURALIDADE", "NATURALIDADE UF"},
    "sexo": {"SEXO", "GENERO"},
    "turma": {"TURMA", "SERIE", "SERIE TURMA", "ANO TURMA", "ANO SERIE", "CLASSE"},
    "sus": {"SUS", "CARTAO SUS", "CNS", "CARTAO NACIONAL SAUDE"},
}
ABREVIACOES = {
    "DT": "DATA", "NASC": "NASCIMENTO", "NASCIM": "NASCIMENTO", "NASCTO": "NASCIMENTO",
    "NASCIMTO": "NASCIMENTO", "NASCIMEN": "NASCIMENTO", "ESTUDANTE": "ALUNO", "EDUCANDO": "ALUNO", "ALUNA": "ALUNO",
    "CRIANCA": "ALUNO", "DISCENTE": "ALUNO", "AL": "ALUNO",
    "RESP": "RESPONSAVEL", "RESPONS": "RESPONSAVEL", "RESPONSAV": "RESPONSAVEL",
    "MATERNO": "MAE", "MATERNA": "MAE", "PATERNA": "PAI", "PATERNO": "PAI",
    "FIL": "FILIACAO", "COMPL": "COMPLETO",
}
CONTATOS = {"TELEFONE", "TELEFONES", "TEL", "TELEF", "FONE", "CELULAR", "CEL", "WHATSAPP", "WHATS", "WHATSAP",
            "WPP", "ZAP", "CONTATO", "WAPP", "WAP"}


def normalizar_cabecalho(valor):
    texto = texto_celula(valor)
    if not texto:
        return ""
    texto = unicodedata.normalize("NFKD", texto)
    texto = "".join(c for c in texto if not unicodedata.combining(c))
    texto = texto.upper()
    texto = re.sub(r"[^A-Z0-9]+", " ", texto)
    return re.sub(r"\s+", " ", texto).strip()


def texto_celula(valor):
    if valor is None:
        return ""
    try:
        if pd.isna(valor):
            return ""
    except (TypeError, ValueError):
        pass

    if isinstance(valor, float) and valor.is_integer():
        return str(int(valor))

    return str(valor).strip()


def normalizar_cpf(valor):
    bruto = texto_celula(valor)
    if not bruto:
        return ""

    digitos = re.sub(r"\D", "", bruto)

    # Excel antigo às vezes salva CPF como número e remove o zero inicial.
    if len(digitos) == 10:
        digitos = digitos.zfill(11)

    if len(digitos) == 11:
        return f"{digitos[:3]}.{digitos[3:6]}.{digitos[6:9]}-{digitos[9:]}"

    # Não descarta um valor legado fora do padrão; apenas limita ao tamanho
    # suportado pelo banco para permitir posterior correção manual.
    return bruto[:14]


def identificar(valor):
    """Só classifica expressões completas. '?' exige decisão individual."""
    h = normalizar_cabecalho(valor).replace("C P F", "CPF").replace("WHATS APP", "WHATSAPP")
    h = re.sub(r"\b(ALUNO|ALUNA) A\b", "ALUNO", h)
    h = re.sub(r"([A-Z])(\d+)", r"\1 \2", h)
    tokens = [ABREVIACOES.get(t, t) for t in h.split() if t not in {"DA", "DE", "DO", "LEGAL"}]
    texto = " ".join(tokens)
    for campo, nomes in ALIASES.items():
        if texto in nomes or (campo != "nome" and texto.removesuffix(" ALUNO") in nomes):
            return campo
    palavras = set(tokens)
    pessoas = palavras & {"MAE", "PAI", "RESPONSAVEL", "ALUNO"}
    if len(pessoas) == 2 and h.endswith(("MAE DO ALUNO", "PAI DO ALUNO", "RESPONSAVEL DO ALUNO")):
        palavras.discard("ALUNO")
        pessoas.discard("ALUNO")
    if len(pessoas) == 1:
        pessoa = next(iter(pessoas)).lower()
        resto = palavras - pessoas
        if resto == {"CPF"}:
            return "cpf_" + pessoa
        if pessoa != "aluno":
            if resto <= {"NOME", "COMPLETO", "FILIACAO"}:
                return pessoa
            if resto & CONTATOS and all(t in CONTATOS or t.isdigit() for t in resto):
                return "tel_" + pessoa
    if h in {"UF NAT", "UF NASC"}:
        return "uf"
    if not h or palavras & (CONTATOS | {"CPF", "FILIACAO", "NOME", "NASCIMENTO"}) or pessoas:
        return "?"
    return ""


def encontrar_linha_cabecalho(df):
    candidato = None
    maior = -1
    for i, linha in enumerate(df.itertuples(index=False, name=None)):
        campos = {identificar(v) for v in linha if texto_celula(v)} - {"", "?"}
        if {"nome", "nascimento"} <= campos:
            return i
        pontos = len(campos) + 3 * len(campos & {"nome", "nascimento"})
        if pontos > maior and sum(bool(texto_celula(v)) for v in linha) >= 2:
            maior, candidato = pontos, i
    if candidato is None:
        raise ImportacaoDeclaracaoErro("Não foi possível localizar o cabeçalho com nome e nascimento.")
    return candidato


def sugerir(headers):
    campos = [identificar(h) for h in headers]
    contagem = Counter(campos)
    return ["?" if c in CAMPOS and contagem[c] > 1 else c for c in campos]


def mapear_colunas(headers, escolhas=None, *, legado=False):
    campos = sugerir(headers) if escolhas is None else list(escolhas)
    if len(campos) != len(headers) or any(c not in {*ROTULOS, "", "?"} for c in campos):
        raise ImportacaoDeclaracaoErro("Correspondência inválida. Revise as colunas.")
    if legado:
        # Apenas para a operação CLI do layout confirmado pela secretaria.
        titulos = [normalizar_cabecalho(h) for h in headers]
        indices = [i for i, h in enumerate(titulos) if "CPF" in h.split()]
        if (len(indices) == 4 and indices == list(range(indices[0], indices[0] + 4))
                and [titulos[i] for i in indices] == ["CPF DA MAE", "CPF", "CPF", "CPF DO PAI"]):
            campos[indices[1]], campos[indices[2]] = "cpf_responsavel", "cpf_aluno"
    mapa = {chave: None for chave in CAMPOS}
    mapa["telefones"] = {tipo: [] for tipo in TELEFONES.values()}
    for i, chave in enumerate(campos):
        if chave in TELEFONES:
            mapa["telefones"][TELEFONES[chave]].append(i)
        elif chave in CAMPOS:
            if mapa[chave] is not None:
                raise ImportacaoDeclaracaoErro(f"{ROTULOS[chave]} foi associado a mais de uma coluna.")
            mapa[chave] = i
    for chave in ("nome", "nascimento"):
        if mapa[chave] is None:
            raise ImportacaoDeclaracaoErro(f"Selecione a coluna obrigatória de {ROTULOS[chave]}.")
    return mapa


def normalizar_numero_telefone(valor):
    texto = texto_celula(valor)
    if not texto:
        return ""

    digitos = re.sub(r"\D", "", texto)
    if not digitos:
        return ""

    # Remove código do Brasil para comparar números nacionais de forma uniforme.
    if digitos.startswith("55") and len(digitos) in (12, 13):
        digitos = digitos[2:]

    return digitos


def _mesmo_telefone(a, b):
    if not a or not b:
        return False
    if a == b:
        return True

    # Planilhas antigas misturam o mesmo número com e sem DDD.
    if len(a) in (8, 9) and len(b) >= 10:
        return b.endswith(a)
    if len(b) in (8, 9) and len(a) >= 10:
        return a.endswith(b)

    return False


def formatar_telefone(digitos):
    if len(digitos) == 11:
        return f"({digitos[:2]}) {digitos[2:7]}-{digitos[7:]}"
    if len(digitos) == 10:
        return f"({digitos[:2]}) {digitos[2:6]}-{digitos[6:]}"
    if len(digitos) == 9:
        return f"{digitos[:5]}-{digitos[5:]}"
    if len(digitos) == 8:
        return f"{digitos[:4]}-{digitos[4:]}"
    return digitos


def deduplicar_telefones(valores):
    unicos = []
    duplicados = 0

    for valor in valores:
        numero = normalizar_numero_telefone(valor)
        if not numero:
            continue

        indice_duplicado = next(
            (i for i, existente in enumerate(unicos) if _mesmo_telefone(existente, numero)),
            None,
        )
        if indice_duplicado is not None:
            duplicados += 1
            # Prefere a versão mais completa, normalmente a que contém DDD.
            if len(numero) > len(unicos[indice_duplicado]):
                unicos[indice_duplicado] = numero
            continue

        unicos.append(numero)

    return [formatar_telefone(n) for n in unicos], duplicados


def _valor_linha(row, indice):
    if indice is None or indice >= len(row):
        return ""
    return texto_celula(row[indice])


def converter_data(valor):
    if valor is None:
        return None

    try:
        if pd.isna(valor):
            return None
    except (TypeError, ValueError):
        pass

    if isinstance(valor, datetime):
        return valor.date()
    if isinstance(valor, date):
        return valor

    if isinstance(valor, (int, float)) and not isinstance(valor, bool):
        if 1 <= float(valor) <= 80000:
            convertido = pd.to_datetime(
                float(valor),
                unit="D",
                origin="1899-12-30",
                errors="coerce",
            )
            if not pd.isna(convertido):
                return convertido.date()

    texto = texto_celula(valor)
    if not texto:
        return None

    for formato in ("%d/%m/%Y", "%d-%m-%Y", "%d.%m.%Y", "%Y-%m-%d", "%Y/%m/%d",
                    "%Y-%m-%d %H:%M:%S", "%d/%m/%Y %H:%M:%S"):
        try:
            return datetime.strptime(texto, formato).date()
        except ValueError:
            continue
    return None


def _csv(arquivo):
    bruto = arquivo.read()
    try:
        texto = bruto.decode("utf-8-sig")
    except UnicodeDecodeError:
        texto = bruto.decode("latin-1")
    # Títulos podem ter menos células que o cabeçalho.
    linhas = texto.splitlines()[:50]
    sep = max((";", ",", "\t", "|"), key=lambda s: sum(s in l for l in linhas))
    dados = []
    for linha in csv.reader(io.StringIO(texto), delimiter=sep, strict=True):
        if len(dados) >= 10000:
            raise ImportacaoDeclaracaoErro("Divida o arquivo em até 10.000 linhas por envio.")
        dados.append(linha)
    if len(dados) * max(map(len, dados), default=0) > 2_000_000:
        raise ImportacaoDeclaracaoErro("Planilha muito grande. Divida o arquivo em lotes menores.")
    return pd.DataFrame(dados, dtype=object)


def abrir_planilha(arquivo):
    extensao = Path(arquivo.name).suffix.lower()
    if extensao not in {".xls", ".xlsx", ".csv"}:
        raise ImportacaoDeclaracaoErro("Formato não permitido. Envie um arquivo .xls, .xlsx ou .csv.")
    if getattr(arquivo, "size", 0) > 10 * 1024 * 1024:
        raise ImportacaoDeclaracaoErro("O arquivo deve ter no máximo 10 MB.")
    arquivo.seek(0)
    try:
        if extensao == ".csv":
            df = _csv(arquivo)
        else:
            df = pd.read_excel(arquivo, header=None, dtype=object, keep_default_na=False,
                               nrows=10001, engine="xlrd" if extensao == ".xls" else "openpyxl")
    except ImportacaoDeclaracaoErro:
        raise
    except Exception as exc:
        raise ImportacaoDeclaracaoErro(
            f"Não foi possível ler o arquivo {extensao}. Confira o formato, a proteção e a integridade."
        ) from exc
    if df.empty:
        raise ImportacaoDeclaracaoErro("A planilha está vazia.")
    if len(df.index) > 10000:
        raise ImportacaoDeclaracaoErro("Divida o arquivo em até 10.000 linhas por envio.")
    i = encontrar_linha_cabecalho(df)
    headers = [texto_celula(v) for v in df.iloc[i]]
    return headers, df.iloc[i + 1:]


def registros_planilha(headers, linhas, escolhas=None):
    mapa = mapear_colunas(headers, escolhas)
    registros = []
    duplicados = 0
    for indice, *row in linhas.itertuples(name=None):
        if not any(texto_celula(v) for v in row):
            continue
        dados = {"linha": indice + 1, "telefones": {}, "erros": []}
        for chave, (campo, rotulo) in CAMPOS.items():
            valor = _valor_linha(row, mapa[chave])
            if chave == "nascimento":
                valor = converter_data(row[mapa[chave]])
            elif chave.startswith("cpf_") and valor:
                if not re.fullmatch(r"[0-9]{10,11}|[0-9]{3}\.[0-9]{3}\.[0-9]{3}-[0-9]{2}", valor):
                    dados["erros"].append(f"{rotulo} inválido.")
                valor = normalizar_cpf(valor)
            dados[campo] = valor
        for tipo, indices in mapa["telefones"].items():
            valores = [_valor_linha(row, i) for i in indices]
            for valor in valores:
                if valor and (not re.fullmatch(r"[\d\s().+-]+", valor)
                              or len(normalizar_numero_telefone(valor)) not in (8, 9, 10, 11)):
                    dados["erros"].append(f"Telefone inválido ({tipo}). Use um número por coluna.")
            unicos, repetidos = deduplicar_telefones(valores)
            dados["telefones"][tipo] = unicos
            duplicados += repetidos
        registros.append(dados)
    if not registros:
        raise ImportacaoDeclaracaoErro("Não há linhas de alunos depois do cabeçalho.")
    return {"registros": registros, "telefones_duplicados": duplicados, "cabecalhos": headers}


def ler_planilha(arquivo, escolhas=None):
    return registros_planilha(*abrir_planilha(arquivo), escolhas)
