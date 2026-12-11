import re
from datetime import date, datetime
from decimal import Decimal

from django import forms

from .models import Aluno, ConfiguracaoAno, RegistroAcademico


UF_CHOICES = [
    ("", "Selecione..."),
    ("AC", "AC — Acre"),
    ("AL", "AL — Alagoas"),
    ("AP", "AP — Amapá"),
    ("AM", "AM — Amazonas"),
    ("BA", "BA — Bahia"),
    ("CE", "CE — Ceará"),
    ("DF", "DF — Distrito Federal"),
    ("ES", "ES — Espírito Santo"),
    ("GO", "GO — Goiás"),
    ("MA", "MA — Maranhão"),
    ("MT", "MT — Mato Grosso"),
    ("MS", "MS — Mato Grosso do Sul"),
    ("MG", "MG — Minas Gerais"),
    ("PA", "PA — Pará"),
    ("PB", "PB — Paraíba"),
    ("PR", "PR — Paraná"),
    ("PE", "PE — Pernambuco"),
    ("PI", "PI — Piauí"),
    ("RJ", "RJ — Rio de Janeiro"),
    ("RN", "RN — Rio Grande do Norte"),
    ("RS", "RS — Rio Grande do Sul"),
    ("RO", "RO — Rondônia"),
    ("RR", "RR — Roraima"),
    ("SC", "SC — Santa Catarina"),
    ("SP", "SP — São Paulo"),
    ("SE", "SE — Sergipe"),
    ("TO", "TO — Tocantins"),
]

SEXO_CHOICES = [
    ("", "Selecione..."),
    ("FEMININO", "Feminino"),
    ("MASCULINO", "Masculino"),
]

CURSO_CHOICES = [
    ("", "Selecione..."),
    ("ENSINO FUNDAMENTAL", "Ensino Fundamental"),
]


TIPOS_INTEGRIDADE = (
    ("incompletos", "Cadastros incompletos"),
    ("sem_notas", "Anos sem notas"),
    ("sem_matriz", "Sem matriz curricular"),
    ("duplicados", "Nomes duplicados"),
    ("invalidos", "Nomes inválidos"),
)


class FiltrosIntegridadeForm(forms.Form):
    q = forms.CharField(label="Nome ou código do aluno", max_length=120, required=False)
    tipo = forms.ChoiceField(label="Inconsistência", choices=[("", "Todas as inconsistências"), *TIPOS_INTEGRIDADE], required=False)
    ano = forms.IntegerField(label="Ano letivo", min_value=1, max_value=9999, required=False)
    serie = forms.TypedChoiceField(
        label="Série", choices=[("", "Todas as séries"), *((i, f"{i}º ano") for i in range(1, 10))],
        coerce=int, empty_value=None, required=False,
    )
    ordem = forms.ChoiceField(
        label="Ordenar por", choices=[
            ("nome", "Nome (A–Z)"), ("-nome", "Nome (Z–A)"),
            ("-ano", "Ano mais recente"), ("ano", "Ano mais antigo"),
        ], required=False,
    )
    pagina = forms.IntegerField(min_value=1, required=False, widget=forms.HiddenInput)


class AlunoCadastroForm(forms.ModelForm):
    uf = forms.ChoiceField(
        choices=UF_CHOICES,
        required=False,
        label="UF de nascimento",
    )
    sexo = forms.ChoiceField(
        choices=SEXO_CHOICES,
        required=False,
        label="Sexo",
    )
    curso = forms.ChoiceField(
        choices=CURSO_CHOICES,
        required=False,
        label="Curso",
    )

    class Meta:
        model = Aluno
        fields = [
            "codigo",
            "nome",
            "matricula",
            "cpf",
            "curso",
            "identidade",
            "orgao_expedidor",
            "data_conclusao",
            "serie_conclusao",
            "data_expedicao",
            "uf",
            "pai",
            "mae",
            "nascimento",
            "naturalidade",
            "nacionalidade",
            "sexo",
            "observacao_historico",
            "ativo",
        ]
        labels = {
            "codigo": "Código do aluno",
            "nome": "Nome completo",
            "matricula": "Matrícula",
            "cpf": "CPF",
            "curso": "Curso",
            "identidade": "Carteira de identidade",
            "orgao_expedidor": "Órgão expedidor / Estado",
            "data_conclusao": "Data de conclusão",
            "serie_conclusao": "Série de conclusão no certificado",
            "data_expedicao": "Data de expedição",
            "pai": "Nome do pai",
            "mae": "Nome da mãe",
            "nascimento": "Data de nascimento",
            "naturalidade": "Naturalidade",
            "nacionalidade": "Nacionalidade",
            "observacao_historico": "Observações do histórico",
            "ativo": "Aluno ativo",
        }
        widgets = {
            "observacao_historico": forms.Textarea(
                attrs={
                    "rows": 4,
                    "placeholder": "Observações que devem constar no histórico",
                }
            ),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)

        # Preserva valores antigos/importados que eventualmente não estejam
        # na lista padronizada, sem impedir a edição do cadastro.
        if self.instance and self.instance.pk:
            if self.instance.uf and self.instance.uf not in dict(self.fields["uf"].choices):
                self.fields["uf"].choices = list(self.fields["uf"].choices) + [
                    (self.instance.uf, self.instance.uf)
                ]
            if (
                self.instance.sexo
                and self.instance.sexo not in dict(self.fields["sexo"].choices)
            ):
                self.fields["sexo"].choices = list(self.fields["sexo"].choices) + [
                    (self.instance.sexo, self.instance.sexo)
                ]
            if (
                self.instance.curso
                and self.instance.curso not in dict(self.fields["curso"].choices)
            ):
                self.fields["curso"].choices = list(self.fields["curso"].choices) + [
                    (self.instance.curso, self.instance.curso)
                ]

    def clean_codigo(self):
        codigo = self.cleaned_data["codigo"]
        if codigo <= 0:
            raise forms.ValidationError("Informe um código maior que zero.")
        return codigo

    def clean_nome(self):
        nome = (self.cleaned_data.get("nome") or "").strip()
        if not nome:
            raise forms.ValidationError("Informe o nome completo do aluno.")
        return nome



class ConfiguracaoAnoForm(forms.ModelForm):
    uf = forms.ChoiceField(
        choices=UF_CHOICES,
        required=False,
        label="UF",
    )

    class Meta:
        model = ConfiguracaoAno
        error_messages = {"ano": {"unique": "Uma configuração já existe para esse ano letivo."}}
        fields = [
            "ano",
            "media_minima",
            "ch_anual",
            "dias_letivos",
            "ch_ingles",
            "ch_sem_ingles",
            "data_conclusao",
            "matriz_curricular",
            "escola",
            "municipio",
            "uf",
        ]
        labels = {
            "ano": "Ano letivo",
            "media_minima": "Mínimo para aprovação",
            "ch_anual": "Carga horária anual",
            "dias_letivos": "Dias letivos",
            "ch_ingles": "Carga horária de Inglês",
            "ch_sem_ingles": "Carga horária sem Inglês",
            "data_conclusao": "Data de conclusão",
            "matriz_curricular": "Matriz curricular",
            "escola": "Escola",
            "municipio": "Município",
            "uf": "UF",
        }
        widgets = {
            "ano": forms.NumberInput(attrs={"min": 1000, "max": 9999}),
            "media_minima": forms.TextInput(
                attrs={"placeholder": "Ex.: 60 ou 0,60"}
            ),
            "ch_anual": forms.TextInput(
                attrs={"placeholder": "Ex.: 800 ou 833:20"}
            ),
            "dias_letivos": forms.TextInput(attrs={"placeholder": "Ex.: 200"}),
            "ch_ingles": forms.TextInput(attrs={"placeholder": "Ex.: 66:40"}),
            "ch_sem_ingles": forms.TextInput(attrs={"placeholder": "Ex.: 766:40"}),
            "data_conclusao": forms.TextInput(
                attrs={"placeholder": "DD/MM/AAAA"}
            ),
            "municipio": forms.TextInput(attrs={"placeholder": "MONTES CLAROS"}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.instance and self.instance.pk:
            self.fields["ano"].disabled = True
            atual = self.instance.uf
            if atual and atual not in dict(self.fields["uf"].choices):
                self.fields["uf"].choices = list(self.fields["uf"].choices) + [
                    (atual, atual)
                ]

    def clean_ano(self):
        ano = self.cleaned_data["ano"]
        if not self.instance.pk and not 1000 <= ano <= 9999:
            raise forms.ValidationError("Informe um ano com quatro dígitos.")
        return ano

    def clean(self):
        dados = super().clean()
        alterados = set(self.changed_data)
        for campo in ("ch_anual", "ch_ingles", "ch_sem_ingles"):
            valor = dados.get(campo)
            if valor and campo in alterados and not re.fullmatch(r"[0-9]+([.,][0-9]+|:[0-5][0-9])?", valor):
                self.add_error(campo, "Informe uma carga horária válida, como 800 ou 833:20.")
        dias = dados.get("dias_letivos")
        if dias and "dias_letivos" in alterados and (not dias.isdecimal() or not 1 <= int(dias) <= 366):
            self.add_error("dias_letivos", "Informe de 1 a 366 dias letivos.")
        media = dados.get("media_minima")
        if media and "media_minima" in alterados and (
            not re.fullmatch(r"[0-9]+([.,][0-9]+)?%?", media)
            or Decimal(media.rstrip("%").replace(",", ".")) > 100
        ):
            self.add_error("media_minima", "Informe uma média entre 0 e 100.")
        data = dados.get("data_conclusao")
        if data and "data_conclusao" in alterados:
            try:
                if "/" in data:
                    datetime.strptime(data, "%d/%m/%Y")
                else:
                    dados["data_conclusao"] = date.fromisoformat(data).strftime("%d/%m/%Y")
            except ValueError:
                self.add_error("data_conclusao", "Informe uma data válida no formato DD/MM/AAAA.")
        ano = dados.get("ano")
        matriz = dados.get("matriz_curricular")
        if ano and matriz and "matriz_curricular" in alterados and (
            ano < matriz.vigente_de or (matriz.vigente_ate and ano > matriz.vigente_ate)
        ):
            self.add_error("matriz_curricular", "Escolha uma matriz vigente para o ano letivo informado.")
        return dados


class CorrecaoRegistroForm(forms.ModelForm):
    codigo_aluno = forms.IntegerField(label="Código do aluno", min_value=1, max_value=2147483647, required=False)

    class Meta:
        model = RegistroAcademico
        fields = ["matriz_curricular"]
        labels = {"matriz_curricular": "Matriz curricular"}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        registro = self.instance
        if registro.aluno_id:
            self.fields.pop("codigo_aluno")
        if registro.matriz_curricular_id:
            self.fields["matriz_curricular"].disabled = True

    def clean_codigo_aluno(self):
        codigo = self.cleaned_data.get("codigo_aluno")
        if codigo is None:
            return None
        aluno = Aluno.objects.filter(codigo=codigo).first()
        if not aluno:
            raise forms.ValidationError("Nenhum aluno foi encontrado com esse código.")
        registro = self.instance
        if registro.ativo_no_historico and registro.serie and aluno.registros_academicos.filter(
            serie=registro.serie, ativo_no_historico=True,
        ).exists():
            raise forms.ValidationError("O aluno já tem um registro ativo para essa série.")
        return aluno

    def clean_matriz_curricular(self):
        matriz = self.cleaned_data["matriz_curricular"]
        ano = self.instance.ano
        if matriz and "matriz_curricular" in self.changed_data and (
            ano < matriz.vigente_de or (matriz.vigente_ate and ano > matriz.vigente_ate)
        ):
            raise forms.ValidationError("Escolha uma matriz vigente para esse ano letivo.")
        return matriz



class ImportacaoAlunosForm(forms.Form):
    arquivo = forms.FileField(
        label="Lista de alunos",
        help_text="Envie um arquivo .xls ou .xlsx com os dados dos alunos.",
        widget=forms.ClearableFileInput(
            attrs={
                "accept": ".xls,.xlsx",
                "class": "file-input",
            }
        ),
    )

    def clean_arquivo(self):
        arquivo = self.cleaned_data["arquivo"]
        nome = (arquivo.name or "").lower()
        if not (nome.endswith(".xls") or nome.endswith(".xlsx")):
            raise forms.ValidationError("Envie um arquivo no formato .xls ou .xlsx.")
        if arquivo.size > 15 * 1024 * 1024:
            raise forms.ValidationError("O arquivo deve ter no máximo 15 MB.")
        return arquivo



class ImportacaoNotasPdfForm(forms.Form):
    arquivo = forms.FileField(
        label="PDF com notas dos alunos",
        help_text=(
            "Envie um PDF contendo nome do aluno, turma, ano letivo, "
            "série e notas."
        ),
        widget=forms.ClearableFileInput(
            attrs={
                "accept": ".pdf,application/pdf",
                "class": "file-input",
            }
        ),
    )

    def clean_arquivo(self):
        arquivo = self.cleaned_data["arquivo"]
        nome = (arquivo.name or "").lower()
        if not nome.endswith(".pdf"):
            raise forms.ValidationError("Envie um arquivo no formato PDF.")
        if arquivo.size > 25 * 1024 * 1024:
            raise forms.ValidationError("O PDF deve ter no máximo 25 MB.")

        assinatura = arquivo.read(5)
        arquivo.seek(0)
        if assinatura != b"%PDF-":
            raise forms.ValidationError("O arquivo enviado não é um PDF válido.")
        return arquivo
