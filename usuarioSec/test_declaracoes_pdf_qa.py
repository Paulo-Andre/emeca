import json
from pathlib import Path
from django.contrib.auth import get_user_model
from django.contrib.staticfiles.testing import StaticLiveServerTestCase
from django.urls import reverse
from playwright.sync_api import sync_playwright

class PDFsDeclaracoesQA(StaticLiveServerTestCase):
 def test_quatro_modelos_pdf_a4_e_dados_sinteticos(self):
  self.client.force_login(get_user_model().objects.create_superuser(username='qa-pdf'))
  dados={'nome':'ALUNA FICTICIA QA','nasc':'2015-03-12','naturalidade':'MONTES CLAROS','serie':'5º Girassol','ano':'2026','serieApta':'6','anoIngresso':'2027','situacao':'Aprovado','mae':'MAE FICTICIA','pai':'','observacoes':'OBSERVACAO DE TESTE','assinatura':True,'carimbo':True}
  Path('qa_screens').mkdir(exist_ok=True)
  with sync_playwright() as p:
   b=p.chromium.launch(args=['--no-sandbox'])
   page=b.new_page()
   for tipo in ('Escolaridade','Transferência','Bolsa Família','Comparecimento'):
    payload={**dados,'tipo':tipo}
    r=self.client.post(reverse('imprimirDeclaracao',args=[1]),{'dados':json.dumps(payload)})
    assert r.status_code==200,(tipo,r.status_code,r.content[:200])
    page.goto(self.live_server_url+'/login/')
    page.set_content(r.content.decode(),wait_until='domcontentloaded')
    page.emulate_media(media='print')
    pdf=page.pdf(format='A4',print_background=True)
    Path(f'qa_screens/declaracao-{tipo.lower().replace(" ","-")}.pdf').write_bytes(pdf)
    assert 'ALUNA FICTICIA QA' in page.locator('body').inner_text()
    assert pdf.startswith(b'%PDF')
    import pdfplumber
    import io
    with pdfplumber.open(io.BytesIO(pdf)) as doc:
     assert len(doc.pages)==1,(tipo,len(doc.pages))
     assert abs(doc.pages[0].width-595.28)<1
     assert abs(doc.pages[0].height-841.89)<1
    page.screenshot(path=f'qa_screens/declaracao-{tipo.lower().replace(" ","-")}.png',full_page=True)
   b.close()
