from io import BytesIO

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse
from PIL import Image

from .forms import get_content_form
from .models import DestaqueHome


def imagem_teste():
    buffer = BytesIO()
    Image.new("RGB", (1200, 600), "#35658a").save(buffer, format="JPEG")
    return SimpleUploadedFile("destaque.jpg", buffer.getvalue(), content_type="image/jpeg")


class DestaqueModoExibicaoTests(TestCase):
    def test_formulario_expoe_modo_e_orientacao_de_dimensoes(self):
        form = get_content_form("carrossel")()

        self.assertIn("modo_exibicao", form.fields)
        self.assertEqual(
            list(form.fields["modo_exibicao"].choices),
            [("IMAGEM_TEXTO", "Imagem com texto"), ("BANNER_COMPLETO", "Banner completo")],
        )
        self.assertIn("1920", form.fields["imagem"].help_text)

    def test_banner_completo_exige_imagem_no_cadastro(self):
        form = get_content_form("carrossel")({
            "titulo": "Banner sem arquivo",
            "categoria": "COMUNICADO",
            "modo_exibicao": "BANNER_COMPLETO",
            "ordem": 1,
        })

        self.assertFalse(form.is_valid())
        self.assertIn("imagem", form.errors)

    def test_home_oculta_textos_embutidos_em_banner_completo(self):
        DestaqueHome.objects.create(
            titulo="Orgulho de ser Nota 10",
            descricao="Texto incorporado na arte",
            categoria="COMUNICADO",
            imagem=imagem_teste(),
            modo_exibicao="BANNER_COMPLETO",
        )

        response = self.client.get(reverse("site_publico:home"))

        self.assertContains(response, "hero-slide--banner")
        self.assertTrue(response.context["slides_home"][0]["imagem"])
        self.assertNotContains(response, "Texto incorporado na arte")

    def test_home_mantem_texto_separado_no_modo_imagem_com_texto(self):
        DestaqueHome.objects.create(
            titulo="Título do destaque",
            descricao="Descrição do destaque",
            categoria="EVENTO",
            imagem=imagem_teste(),
            modo_exibicao="IMAGEM_TEXTO",
        )

        response = self.client.get(reverse("site_publico:home"))

        self.assertContains(response, "Título do destaque")
        self.assertContains(response, "Descrição do destaque")
        self.assertContains(response, "hero-slide__content")

    def test_tela_administrativa_contem_previa_responsiva(self):
        User = get_user_model()
        admin = User.objects.create_superuser(username="qa-destaques", password="senha-sintetica")
        self.client.force_login(admin)

        response = self.client.get(reverse("site_publico:gestao_conteudo_novo", args=["carrossel"]))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Prévia do destaque")
        self.assertContains(response, "Prévia para computador")
        self.assertContains(response, "Prévia para celular")

    def test_edicao_mantem_modo_e_imagem_atual_na_previa(self):
        User = get_user_model()
        admin = User.objects.create_superuser(username="qa-edicao-destaque", password="senha-sintetica")
        self.client.force_login(admin)
        item = DestaqueHome.objects.create(
            titulo="Banner para edição",
            categoria="COMUNICADO",
            imagem=imagem_teste(),
            modo_exibicao="BANNER_COMPLETO",
        )

        response = self.client.get(reverse("site_publico:gestao_conteudo_editar", args=["carrossel", item.pk]))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "data-current-image=")
        self.assertContains(response, 'value="BANNER_COMPLETO" selected')

