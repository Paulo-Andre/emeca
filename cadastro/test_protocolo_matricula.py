from uuid import uuid4

from django.test import TestCase
from django.urls import reverse

from .models import matricula


class ProtocoloMatriculaTests(TestCase):
    def setUp(self):
        self.url = reverse("matricula")
        self.chave = str(uuid4())
        self.dados = {"nomeDoAluno": "Aluno fictício"}
        for campo in ("temIrmaosEscola", "problemaSaude", "tratamentoSaude", "necessidadeEspecial",
                      "medicamento", "internado", "atendimentoEspecializado", "salaRecurso",
                      "gestacao", "cras", "visitaSocial", "conselhoTutelar", "atendimentoDomiciliar",
                      "transporteEscolar"):
            self.dados[campo] = "NAO"

    def enviar(self, dados, chave=None):
        return self.client.post(self.url, dados, content_type="application/json",
                                HTTP_IDEMPOTENCY_KEY=chave or self.chave)

    def test_repetir_mesma_solicitacao_grava_so_uma_ficha(self):
        self.assertEqual(self.enviar(self.dados).status_code, 201)
        self.assertEqual(self.enviar(self.dados).status_code, 201)
        self.assertEqual(matricula.objects.count(), 1)

    def test_mesma_chave_com_dados_outros_retorna_conflito(self):
        self.assertEqual(self.enviar(self.dados).status_code, 201)
        self.assertEqual(self.enviar({**self.dados, "nomeDoAluno": "Outro fixture"}).status_code, 409)
        self.assertEqual(matricula.objects.count(), 1)

    def test_chave_invalida_nao_cadastra(self):
        self.assertEqual(self.enviar(self.dados, "invalida").status_code, 400)
        self.assertFalse(matricula.objects.exists())

    def test_dados_invalidos_nao_reservam_chave(self):
        self.assertEqual(self.enviar({**self.dados, "dataNascimentoAluno": "2026-02-30"}).status_code, 400)
        self.assertEqual(self.enviar(self.dados).status_code, 201)
        self.assertEqual(matricula.objects.count(), 1)

    def test_protocolo_distinto_preserva_matriculas_legitimas(self):
        self.assertEqual(self.enviar(self.dados).status_code, 201)
        self.assertEqual(self.enviar(self.dados, str(uuid4())).status_code, 201)
        self.assertEqual(matricula.objects.count(), 2)
