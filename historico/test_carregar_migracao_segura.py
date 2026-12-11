import json
from pathlib import Path
from tempfile import TemporaryDirectory

from django.core.management import call_command, CommandError
from django.test import TestCase

from .models import Aluno


class CarregarMigracaoSeguraTests(TestCase):
    def carregar(self, pacote, *, substituir=False):
        with TemporaryDirectory() as pasta:
            arquivo = Path(pasta) / "fixture.json"
            arquivo.write_text(json.dumps(pacote), encoding="utf-8")
            opcoes = {"substituir_existentes": True} if substituir else {}
            call_command("carregar_migracao", str(arquivo), verbosity=0, **opcoes)

    def pacote(self):
        return {
            "alunos": [{"codigo": 84, "nome": "Aluno fictício importado"}],
            "parametros_ano": [],
            "registros_academicos": [],
        }

    def test_pacote_incompleto_nao_apaga_aluno(self):
        anterior = Aluno.objects.create(codigo=45, nome="Aluno fictício anterior")
        with self.assertRaisesMessage(CommandError, "incompleto"):
            self.carregar({"alunos": []})
        self.assertTrue(Aluno.objects.filter(pk=anterior.pk).exists())

    def test_substituicao_exige_opcao_expressa(self):
        anterior = Aluno.objects.create(codigo=45, nome="Aluno fictício anterior")
        with self.assertRaisesMessage(CommandError, "--substituir-existentes"):
            self.carregar(self.pacote())
        self.assertTrue(Aluno.objects.filter(pk=anterior.pk).exists())
        self.assertFalse(Aluno.objects.filter(codigo=84).exists())

    def test_migracao_inicial_continua_disponivel(self):
        self.carregar(self.pacote())
        self.assertTrue(Aluno.objects.filter(codigo=84).exists())

    def test_migracao_autorizada_preserva_a_funcionalidade(self):
        Aluno.objects.create(codigo=45, nome="Aluno fictício anterior")
        self.carregar(self.pacote(), substituir=True)
        self.assertEqual(list(Aluno.objects.values_list("codigo", flat=True)), [84])
