from tempfile import TemporaryDirectory
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import IntegrityError
from django.test import Client, TestCase
from django.urls import reverse

from .models import ArquivoPaginaPublica, PaginaPublica


class RemocaoDocumentoSeguraTests(TestCase):
    def setUp(self):
        pasta = self.enterContext(TemporaryDirectory())
        self.enterContext(self.settings(MEDIA_ROOT=pasta))
        self.operador = get_user_model().objects.create_superuser("operador-ficticio-documentos")
        self.client.force_login(self.operador)
        self.pagina = PaginaPublica.objects.get(chave="documentos")
        self.doc = ArquivoPaginaPublica.objects.create(
            pagina=self.pagina, titulo="Documento fictício",
            arquivo=SimpleUploadedFile("fixture.pdf", b"%PDF-1.4\n"),
        )
        self.nome = self.doc.arquivo.name
        self.storage = self.doc.arquivo.storage

    def url(self, chave=None, pk=None):
        return reverse("site_publico:gestao_pagina_documento_excluir",
                       args=[chave or self.pagina.chave, pk or self.doc.pk])

    def test_arquivo_compartilhado_so_some_apos_a_ultima_remocao(self):
        outra = PaginaPublica.objects.exclude(pk=self.pagina.pk).first()
        compartilhado = ArquivoPaginaPublica.objects.create(
            pagina=outra, titulo="Outra referência fictícia", arquivo=self.nome,
        )
        with self.captureOnCommitCallbacks(execute=True):
            self.assertEqual(self.client.post(self.url()).status_code, 302)
        self.assertTrue(ArquivoPaginaPublica.objects.filter(pk=compartilhado.pk).exists())
        self.assertTrue(self.storage.exists(self.nome))
        with self.captureOnCommitCallbacks(execute=True):
            self.assertEqual(self.client.post(self.url(outra.chave, compartilhado.pk)).status_code, 302)
        self.assertFalse(self.storage.exists(self.nome))

    def test_falha_no_banco_nao_remove_o_arquivo(self):
        cliente = Client(raise_request_exception=False)
        cliente.force_login(self.operador)
        with patch.object(ArquivoPaginaPublica, "delete", side_effect=IntegrityError("fixture")):
            self.assertEqual(cliente.post(self.url()).status_code, 500)
        self.assertTrue(ArquivoPaginaPublica.objects.filter(pk=self.doc.pk).exists())
        self.assertTrue(self.storage.exists(self.nome))
