from django.contrib.auth import get_user_model
from django.test import override_settings
from django.urls import reverse
from django.contrib.staticfiles.testing import StaticLiveServerTestCase
from .models import declaracao
from playwright.sync_api import sync_playwright

@override_settings(EMECA_RBAC_STRICT=False)
class SerieAptaBrowserQA(StaticLiveServerTestCase):
 def test_combo_sugere_proxima_mas_aceita_qualquer_serie(self):
  u=get_user_model().objects.create_superuser(username='qa-serie-apta')
  self.client.force_login(u)
  a=declaracao.objects.create(nomeDoAluno='ALUNA FICTICIA QA',turmaDoAluno='5º Girassol')
  with sync_playwright() as p:
   b=p.chromium.launch(args=['--no-sandbox']);ctx=b.new_context(viewport={'width':1366,'height':900})
   ctx.add_cookies([{'name':'sessionid','value':self.client.cookies['sessionid'].value,'url':self.live_server_url}])
   page=ctx.new_page();page.goto(self.live_server_url+reverse('telaDeclaracao'))
   page.get_by_label('Termo de pesquisa').fill('ALUNA FICTICIA QA');page.get_by_role('button',name='Pesquisar').click()
   page.get_by_role('button',name='Transf.').click()
   combo=page.locator(f'#serieApta-{a.pk}')
   assert combo.locator('option').count()==10
   assert combo.locator('option').first.inner_text()=='Selecione a série'
   assert combo.input_value()=='6'
   combo.select_option('2');assert combo.input_value()=='2'
   page.screenshot(path='/app/qa_screens/serie-apta-seletor.png',full_page=True)
   ctx.close();b.close()
