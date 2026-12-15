import json
from unittest.mock import patch

from django.test import TestCase

from .models import matricula


class ConsultaCepTests(TestCase):
    url = "/matricula-online/cep/"

    def consultar(self, cep="01001000"):
        return self.client.post(self.url, {"cep": cep}, content_type="application/json")

    def test_consulta_limita_entrada_e_resposta(self):
        with patch("http.client.HTTPSConnection") as https:
            servidor = https.return_value
            resposta = servidor.getresponse.return_value
            resposta.status = 200
            resposta.read.return_value = json.dumps(dict(
                cep="01001-000", logradouro="Praça da Sé", bairro="Sé", localidade="São Paulo",
                uf="SP", complemento="lado ímpar", ibge="outro",
            )).encode()
            resultado = self.consultar()
            self.assertEqual(resultado.status_code, 200)
            self.assertEqual(resultado.json(), {
                "rua": "Praça da Sé", "bairro": "Sé", "cidade": "São Paulo", "estado": "SP",
            })
            https.assert_called_once_with("viacep.com.br", timeout=4)
            servidor.request.assert_called_once_with("GET", "/ws/01001000/json/")
            servidor.close.assert_called_once()

    def test_recusa_dados_extras_e_cep_invalido(self):
        with patch("http.client.HTTPSConnection") as https:
            for valor in ("1234567", "123456789", "12a45678", "１２３４５６７８", None, 12345678):
                self.assertEqual(self.consultar(valor).status_code, 400)
            self.assertEqual(self.client.post(self.url, {"cep": "01001000", "nome": "QA"},
                                               content_type="application/json").status_code, 400)
            self.assertEqual(self.client.get(self.url).status_code, 405)
            https.assert_not_called()

    def test_falhas_e_resposta_divergente(self):
        with patch("http.client.HTTPSConnection") as https:
            servidor = https.return_value
            resposta = servidor.getresponse.return_value
            for status, corpo, esperado in [
                (200, b'{"erro":"true"}', 404), (200, b'{"erro":true}', 404),
                (200, b'{"cep":"99999-999","localidade":"X","uf":"SP"}', 503),
                (200, b'[]', 503), (200, b'<html>', 503), (302, b'', 503), (500, b'', 503),
            ]:
                resposta.status, resposta.read.return_value = status, corpo
                self.assertEqual(self.consultar().status_code, esperado)
            servidor.request.side_effect = TimeoutError
            self.assertEqual(self.consultar().status_code, 503)

    def test_pagina_desativada_impede_consulta(self):
        with patch("site_publico.services.pagina_esta_ativa", return_value=False), \
                patch("http.client.HTTPSConnection") as https:
            self.assertEqual(self.consultar().status_code, 404)
            https.assert_not_called()

    def test_endereco_antigo_e_novo_sem_migracao(self):
        base = {campo: "NAO" for campo in (
            "temIrmaosEscola", "problemaSaude", "tratamentoSaude", "necessidadeEspecial",
            "medicamento", "internado", "atendimentoEspecializado", "salaRecurso",
            "gestacao", "cras", "visitaSocial", "conselhoTutelar", "atendimentoDomiciliar",
            "transporteEscolar",
        )}
        for dados, esperado in [
            ({"rua": "Rua Antiga, 12"}, "RUA ANTIGA, 12"),
            ({"rua": "Rua Nova", "numero": "10A", "complemento": "apto 4"}, "RUA NOVA, 10A, APTO 4"),
        ]:
            resposta = self.client.post("/matricula/", {"nomeDoAluno": "ALUNO FICTÍCIO", **base, **dados},
                                        content_type="application/json")
            self.assertEqual(resposta.status_code, 201)
            self.assertEqual(matricula.objects.latest("pk").rua, esperado)

    def test_limite_por_ip(self):
        with patch("cadastro.cep.consumir_limite", return_value=(False, 45)), \
                patch("http.client.HTTPSConnection") as https:
            resposta = self.consultar()
            self.assertEqual(resposta.status_code, 429)
            self.assertEqual(resposta["Retry-After"], "45")
            https.assert_not_called()

    def test_post_exige_csrf(self):
        from django.test import Client
        with patch("http.client.HTTPSConnection") as https:
            resposta = Client(enforce_csrf_checks=True).post(
                self.url, {"cep": "01001000"}, content_type="application/json",
            )
            self.assertEqual(resposta.status_code, 403)
            https.assert_not_called()
