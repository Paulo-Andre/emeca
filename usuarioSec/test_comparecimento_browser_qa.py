from pathlib import Path
from django.contrib.auth import get_user_model
from django.test import override_settings
from django.urls import reverse
from django.contrib.staticfiles.testing import StaticLiveServerTestCase
from .models import declaracao
from playwright.sync_api import sync_playwright

@override_settings(EMECA_RBAC_STRICT=False)
class ComparecimentoBrowserQA(StaticLiveServerTestCase):
 def test_formulario_compacto_vinculos_nomes_e_horarios(self):
  u=get_user_model().objects.create_superuser(username='qa-comparecimento')
  self.client.force_login(u)
  a=declaracao.objects.create(nomeDoAluno='ALUNO FICTICIO QA',dataNascimentoAluno='2015-02-03',nomePai='PAI DE TESTE',nomeMae='MAE DE TESTE',nomeResponsavel='RESPONSAVEL DE TESTE')
  with sync_playwright() as p:
   b=p.chromium.launch(args=['--no-sandbox']);ctx=b.new_context(viewport={'width':390,'height':844})
   ctx.add_cookies([{'name':'sessionid','value':self.client.cookies['sessionid'].value,'url':self.live_server_url}])
   page=ctx.new_page();page.goto(self.live_server_url+reverse('telaDeclaracao'))
   page.get_by_label('Termo de pesquisa').fill('ALUNO FICTICIO QA');page.get_by_role('button',name='Pesquisar').click()
   page.get_by_role('button',name='Comp.').click()
   for label in ['Nome Completo:','Data de Nascimento:','Pessoa que compareceu:','Data do comparecimento:','Horário de início:','Horário de término:','Data de emissão:','Incluir Assinatura','Incluir Carimbo']:
    assert page.get_by_text(label,exact=True).is_visible(),label
   for absent in ['Naturalidade:','Série cursada:','Ano letivo cursado:','Situação escolar:','Observações:','Mãe:','Pai:']:
    assert all(not item.is_visible() for item in page.get_by_text(absent,exact=True).all()),absent
   combo=page.locator(f'#vinculo-{a.pk}');name=page.locator(f'#resp-{a.pk}')
   assert combo.locator('option').all_text_contents()==['Pai','Mãe','Responsável','Outro']
   assert name.input_value()=='PAI DE TESTE'
   combo.select_option('MAE');assert name.input_value()=='MAE DE TESTE'
   name.fill('NOME EDITADO');assert name.input_value()=='NOME EDITADO'
   combo.select_option('OUTRO');assert name.input_value()==''
   name.fill('CONVIDADO TESTE');assert name.input_value()=='CONVIDADO TESTE'
   start=page.locator(f'#horarioin-{a.pk}').bounding_box();end=page.locator(f'#horariofim-{a.pk}').bounding_box()
   assert abs(start['y']-end['y'])<3
   Path('qa_screens').mkdir(exist_ok=True)
   page.screenshot(path='qa_screens/comparecimento-mobile.png',full_page=True)
   ctx.close();b.close()
