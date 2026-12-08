"""Guardas contra menus paralelos e regressões de layout (sem dados reais)."""
from pathlib import Path

from django.template.loader import get_template
from django.test import SimpleTestCase
from django.contrib.staticfiles.finders import find


def source(template):
    return Path(get_template(template).origin.name).read_text(encoding="utf-8")


INTERNAL_LAYOUTS = (
    "dashboard.html", "edit_aluno.html",
    "declaracoes/telaDeclaracao.html", "declaracoes/editar_aluno_declaracao.html",
    "declaracoes/importardados.html", "registration/signup_form.html",
    "registration/user_access.html",
    "whatsapp.html", "whatsapp_mensagens.html",
    "whatsapp_gerenciamento.html", "whatsapp_importar_agenda.html",
    "historico/base.html", "historico/document_base.html",
    "site_publico/gestao/base.html",
)


class LayoutConsistenteTests(SimpleTestCase):
    def test_telas_internas_usam_o_mesmo_menu_e_css(self):
        for nome in INTERNAL_LAYOUTS:
            with self.subTest(template=nome):
                html = source(nome)
                self.assertEqual(html.count("{% include 'includes/sidebar.html' %}"), 1)
                self.assertIn("includes/school_styles.html", html)
                self.assertNotIn('<aside class="sidebar"', html)
                self.assertNotIn('<aside class="document-sidebar', html)

    def test_historico_oficial_separa_interface_e_impressao(self):
        html = source("historico/document_base.html")
        self.assertIn("screen_only=True", html)
        self.assertIn("{% block content %}", html)
        self.assertIn("historico/css/document-screen-shell.css", html)
        styles = source("includes/school_styles.html")
        self.assertIn('media="screen"', styles)
        css = Path(find("historico/css/document-screen-shell.css")).read_text(encoding="utf-8")
        self.assertIn("@media print", css)
        self.assertIn("body.document-app > .sidebar", css)
        documento = source("historico/historico.html")
        self.assertIn('media="print"', documento)
        self.assertIn("historico/css/print-fidelity.css", documento)
        self.assertIn('data-historico-editor', documento)

    def test_menu_unico_retem_permissoes_e_logout_post(self):
        html = source("includes/sidebar.html")
        for modulo in ("secretaria", "historico", "boletins", "whatsapp", "site", "administracao"):
            self.assertIn("acessos_emeca." + modulo, html)
        self.assertIn('aria-controls="emeca-sidebar-nav"', html)
        self.assertIn('method="post" action="{% url \'sair\' %}"', html)
        self.assertIn("{% csrf_token %}", html)
        self.assertIn("js/emeca-sidebar.js", html)
