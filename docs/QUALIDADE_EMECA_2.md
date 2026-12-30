# Qualidade EMECA 2.0

## Verificação de 14/12/2026

- SQLite em leitura com integrity_check e foreign_key_check. Verificação de 33 cópias SQLite e um snapshot adicional. MySQL com leitura transacional completa e validação dos 17 relacionamentos. Os dumps foram inspecionados sem restauração. A leitura não certifica a saúde física do SSD.
- Chromium isolado com dados sintéticos, 21 testes aprovados incluindo uma varredura local em quatro larguras. Revisão de 84 capturas de telas e estados em 1366, 1024, 768 e 390 px. Impressões, modais, navegação recolhida, tema e edição por etapas cobertos.
- Na matrícula, o nome do pai e a escola anterior compartilhavam uma chave. Corrigidos também o tipo de responsável e as descrições de laudo, alergia e benefício. O servidor rejeita campos repetidos e conserva valores legados. A correção não reconstitui dados de cadastros anteriores.
- Histórico antigo em memória deduplicado, limitado a 500 linhas adicionais e com prazo contado desde a primeira página. A mídia só carrega por ação do operador e oferece nova tentativa em caso de falha. Três testes da política de histórico e o ensaio isolado de mídia sob demanda passaram na imagem do gateway.
- A regressão diferencia contas institucionais de contas pessoais autorizadas. Revogação e confirmação do estado são verificadas antes da fila. A retomada da limpeza preserva o indicador de progresso. Sem desvinculação real, envio ou limpeza de contas na validação. Recuperação integral de anexos antigos permanece sem comprovação.

## Painel, componentes administrativos e portal em 12/12/2026

A [PR #65](https://github.com/Paulo-Andre/emeca/pull/65) entrou em produção na revisão `fbb18dcc9c91`. Passaram a [integração Django](https://github.com/Paulo-Andre/emeca/actions/runs/49007574185), o [Chromium](https://github.com/Paulo-Andre/emeca/actions/runs/49007574236) e o [ensaio MySQL isolado](https://github.com/Paulo-Andre/emeca/actions/runs/49007574197).

### Correções e escopo

- O painel vazio deu lugar a uma visão por perfil. Os totais abrangem os cadastros disponíveis, sem restringi-los ao ano mostrado. Histórico reutiliza as consultas da auditoria. Boletins pendentes contam os boletins individuais em períodos sem publicação e abrem os períodos correspondentes. Os indicadores não exibem nomes de alunos. O tema escuro é opcional e restrito ao painel.
- O menu repetia a consulta de grupos por módulo. Agora o mapa é reutilizado apenas durante a requisição. Testes em modo estrito verificaram a ausência de consultas a tabelas não autorizadas, a negação direta, o isolamento de não lidas por sessão e operador, as contagens e os filtros.
- A pesquisa de matrículas tinha um espaço de validação que empurrava o botão para outra linha. Em Declarações, a tabela vazia transbordava e o rodapé fixo cortava o botão no celular. Foram ajustados o formulário, a edição responsiva, os valores nulos e o diálogo de cadastro com fechamento por Escape.
- Os estilos administrativos novos só se aplicam em tela. O portal separa controles e conteúdo do carrossel, melhora o foco do menu e filtra links para páginas inativas também em comunicados e destaques. Textos, imagens, rotas e modelos de impressão continuam sob os mecanismos existentes.

### Evidências e limites

- A suíte local encontrou 566 testes. Passaram 550 na imagem web. Os 16 reservados ao Chromium passaram na execução com navegador, junto de uma varredura local adicional. Foram gerados dez PDFs com dados fictícios. O Django não detectou migração pendente de criação.
- A comparação capturou 25 páginas em 1366 × 768, 1024 × 768, 768 × 1024 e 390 × 844. O excesso horizontal máximo medido no documento foi zero. Outros cenários incluíram 1920 px, menus, filtros, tema persistente, modais, tabelas preenchidas e vazias. As capturas de QA usam dados fictícios. As capturas de CI ficam no artefato temporário do fluxo do Chromium.
- No servidor, as consultas foram medidas diretamente nas views com SQLite em leitura, sem rede, com um administrador e três execuções após aquecimento. A mediana da Secretaria passou de 3,2 ms e 3 consultas na tela vazia para 31,4 ms e 13 consultas com os indicadores. A lista de boletins manteve 4 consultas e mediana de 3,8 ms, substituindo o carregamento das coleções por contagens. As medições não incluem o navegador ou o tempo de rede.
- A produção respondeu 200 no portal, na matrícula pública e no boletim. O acesso anônimo à Secretaria redirecionou para autenticação. A validação interna em leitura conferiu a entrada, os filtros, a gestão de usuários, a importação, a auditoria, o cadastro de anos e a impressão de matrícula fictícia. No portal publicado, o Chromium percorreu quatro larguras e testou a mudança de destaque e o menu móvel, sem erros de página. O 404 de Contato correspondeu à configuração desativada. O carrossel não tinha foto publicada nessa amostra.
- O SQLite passou em `quick_check` e `foreign_key_check`. Contagens de 39 tabelas e conteúdo de 20 tabelas protegidas foram comparados. As políticas e o vínculo do WhatsApp permaneceram iguais. Não houve limpeza, envio, troca de conta ou alteração de acesso remoto.

## Impressão, navegação e desempenho em 12/12/2026

A [PR #63](https://github.com/Paulo-Andre/emeca/pull/63) passou na integração Django, no Chromium e no ensaio MySQL isolado. A revisão implantada é `4122d35a7604`.

### Documentos

As alturas fixas, as margens acumuladas e as quebras forçadas deixavam folhas com apenas bordas. No Chromium a 100%, o caso completo passou de cinco para três páginas A4 e o incompleto de quatro para três. O caso extremo usou sete páginas e preservou cada um dos 110 trechos, o fim do nome e o endereço. As assinaturas ficam agrupadas. A normalização de valores ausentes ocorre apenas na apresentação.

A inspeção das 25 páginas renderizadas cobriu dez PDFs fictícios. Foram três matrículas, quatro declarações, um histórico, um relatório individual de cinco anos e um boletim. O boletim usa o gerador PDF do sistema. O cabeçalho da tabela passou a usar texto branco no estilo dos parágrafos. O tipo legado Empresa usa o modelo de escolaridade já selecionado pelo botão. Tipos malformados retornam HTTP 400. O modelo oficial do histórico foi preservado.

### Interface e desempenho

- Estilos antigos ativavam o posicionamento fixo do menu público até 1160 px. O menu compacto agora segue o mesmo limite de 1020 px. A CI também revelou que o portal falhava sem a configuração inicial. A página usa textos de reserva nesse cenário.
- Os botões de ações deixavam de mostrar ícones quando o CDN falhava. A geração local eliminou essa dependência em 14 templates. A inspeção de nove módulos em cinco resoluções cobriu 45 capturas, sem expansão horizontal da página nem exceções JavaScript detectadas pelo roteiro.
- A paginação reutiliza as contagens das categorias. A consulta de auditoria passou de sete para seis instruções SQL. A medição pontual em produção para todas as categorias passou de 136,0 para 45,7 ms. Os tempos dependem da carga e do cache. O teste de regressão verifica a quantidade de consultas.

### Evidências e limites

- A suíte registrou 546 testes Django e 14 casos de navegador aprovados. A verificação adicional de rotas cobriu 93 nomes sem parâmetros e 44 com parâmetros sintéticos. Os testes distinguiram a indisponibilidade prevista do gateway isolado e o retorno de um anexo fictício. A varredura de GET não comprova todos os fluxos de gravação.
- As regressões incluíram parâmetros anuais após 2030, filtros, acesso por módulo, alterações rotineiras sem senha, elevação protegida e redefinição com invalidação da sessão. Alterações ocorreram apenas nos bancos de teste.
- A imagem do WA-AKG usada nos testes isolados corresponde à imagem ativa. Os casos verificaram política de histórico, mídia sob demanda, concorrência, validade do cache, isolamento e confirmação de desvinculação. Recuperar dados reais antigos depende da disponibilidade no dispositivo ou de arquivo íntegro. Não houve limpeza ou envio real.
- Após a implantação, a prova com HTML gerado no serviço web, dados fictícios em memória e estáticos servidos pelo domínio confirmou três folhas A4. O conjunto de capturas sintéticas está no [workflow de navegador](https://github.com/Paulo-Andre/emeca/actions/runs/49004145273), sujeito à expiração dos artefatos.

## Etapa 1 — segurança, matrículas e interface compartilhada

A revisão partiu da PR #57. A auditoria inicial cruzou rotas Django, verificação de módulos no middleware, templates de navegação, busca e edição de dados, downloads públicos e a renderização da Central de Usuários. A entrega preserva o esquema do banco e utiliza as estruturas existentes de RBAC e impressão.

| Prioridade | Evidência inicial | Correção |
| --- | --- | --- |
| Alta | O caminho público aceitava um destino real fora do diretório de mídias do site | O destino resolvido deve permanecer no diretório público. O download usa os cabeçalhos do Django e mantém os formatos permitidos. |
| Alta | CPF malformado podia retornar matrículas sem relação com a busca, e um CPF válido sem máscara não encontrava o cadastro mascarado | Validação dos dígitos e pesquisa exata das duas representações. |
| Alta | Edição de matrícula lançava erro com certos campos omitidos e podia apagar outros valores ausentes | Validação antes da gravação, preservação dos campos omitidos e atualização apenas das colunas efetivamente alteradas. |
| Alta | A rota legada de Declarações referenciava um template ausente e devolvia HTTP 500 | Redirecionamento para a tela atual de Declarações, preservando a URL antiga. |
| Média | Parâmetros do destino de login se separavam da URL original | Redirecionamento com codificação de parâmetros do Django. |
| Média | A pesquisa enviava todos os registros e carregava campos além dos usados na tela | Paginação de 30 registros, projeção de três colunas e navegação por POST para manter o termo fora da URL. |
| Média | A Central fazia consultas repetidas às permissões de cada linha para gestores delegados | Permissões de grupo calculadas em SQL, delegação calculada uma vez e preparação da interface limitada à página atual. |

A interface compartilhada adota azul e branco com verde para sucesso, âmbar para atenção e vermelho para erro. O menu recolhível, o logotipo e o foco visível permanecem no shell comum. Foram padronizados a interface de pesquisa, a paginação e os avisos de validação. A edição bloqueia novos envios no mesmo formulário enquanto aguarda a resposta. Os documentos oficiais continuam com as folhas de impressão próprias.

## Comparativo em dados fictícios

| Operação | Revisão anterior | Etapa 1 |
| --- | ---: | ---: |
| Matrículas, primeira resposta para 250 resultados | 250 linhas, 332.675 bytes, 11 consultas | 30 linhas, 49.535 bytes, 12 consultas |
| Central de Usuários para gestor delegado com 66 contas | 224 consultas | 29 consultas |

A paginação acrescenta uma consulta de contagem. O HTML da primeira resposta de matrículas caiu cerca de 85%. As consultas da Central caíram cerca de 87% na fixture. A comparação mede bytes de HTML sem compressão e consultas em SQLite isolado. Os resultados não medem latência de produção.

## Verificação e continuidade

As regressões novas cobrem CPF inválido e mascarado, paginação, edição com campos ausentes ou data inválida, rota legada de Declarações, login com múltiplos parâmetros, isolamento de mídia pública e quantidade de consultas da Central. O workflow Chromium inclui a navegação compartilhada, a preservação da impressão e a nova pesquisa móvel.

As próximas etapas abrangem testes de cada operação interna de importação, exportação e edição, auditoria completa das integrações e revisão dos demais percursos de interface. A exclusão automática de mensagens permanece desativada, a conta pessoal continua protegida e o SSH exclusivo segue adiado.

## Etapa 2 — matrícula e portal públicos

A tela final registrava a ficha no console, mantinha o botão disponível durante o envio e deixava falhas sem aviso. A aplicação mostra o estado do envio, bloqueia cliques simultâneos e reaproveita um protocolo aleatório quando a mesma solicitação é reenviada. A API grava o protocolo e a ficha numa transação, rejeita a reutilização do protocolo com dados diferentes e valida CPFs informados. Nenhum campo pessoal é gravado na tabela de protocolos, que armazena apenas um identificador aleatório e um resumo autenticado. Clientes legados sem protocolo conservam o comportamento de matrícula anterior.

O portal público e a matrícula React compartilham uma navegação azul com superfícies claras. O logotipo, as páginas e os serviços continuam os mesmos. A migração acrescenta uma tabela com chave única e preserva as tabelas escolares existentes.

## Etapa 3 — operações de integridade

O carregador legado de históricos removia os registros antes de conferir se o pacote tinha as seções esperadas. Um pacote vazio podia concluir sem sinalizar o apagamento. Agora o comando recusa pacotes incompletos e exige a opção explícita `--substituir-existentes` quando já há dados na base. A carga inicial permanece disponível e a substituição autorizada continua transacional.

A exclusão de documento de uma página pública removia o arquivo antes de excluir a referência no banco. A limpeza física passou a ocorrer depois do commit e apenas quando nenhuma outra página usa o mesmo arquivo. A falha de armazenamento é registrada sem identificar o documento.

Os testes usam apenas registros e arquivos fictícios. Eles cobrem a carga inicial, a substituição explícita, a rejeição de pacotes incompletos, a permanência de arquivos compartilhados e a preservação do arquivo quando a exclusão do registro falha.

## Portal público e matrícula — 30/12/2026

### Implementação preparada

- Camada visual pública com paleta institucional azul, branco e cinza, acentos equilibrados, tipografia do sistema e estilos para cabeçalho, menu, carrossel, serviços, cards de conteúdo, formulários, estados vazios, paginação e rodapé.
- Navegação móvel, foco de teclado, movimento reduzido e rótulos acessíveis. O carrossel mantém a configuração do CMS, inicia no padrão de cinco segundos, pausa ao hover, aceita controle manual e gestos, e oculta rotação/controles quando existe um único slide. Sem banners reais, o fallback é uma única apresentação institucional estática.
- Imagens editoriais e de notícias com carregamento lazy, `decoding=async`, prioridade alta somente para a primeira imagem do destaque, e visualizador acessível de fotos em álbuns. Fontes externas foram removidas.
- CPF do aluno opcional, com validação frontend/backend quando informado. CPFs dos responsáveis continuam obrigatórios conforme as regras existentes; sem mudança de schema ou migração.
- SEO por página, canonical, Open Graph, `robots.txt`, sitemap filtrado pelas páginas habilitadas, `noindex` em consulta de boletins e fluxo de matrícula, e 404 visual institucional.
- Paginação de listas de notícias, projetos, atividades, galeria, documentos e perguntas frequentes para limitar o HTML e as consultas de renderização.

### Causas encontradas

O CSS público histórico redefinia os tokens institucionais com valores divergentes: vinho estava verde e azul estava vermelho. As folhas antigas também mantinham regras conflitantes do carrossel. O formulário React marcava CPF do aluno como obrigatório, embora a API e o modelo aceitassem vazio. O middleware de login redirecionava `robots.txt`, `sitemap.xml` e rotas inexistentes, impedindo SEO e a página 404. O fallback do carrossel criava um segundo slide sintético mesmo sem destaque ativo.

### Verificações desta branch

- `manage.py test cadastro.tests.CpfAlunoOpcionalTests site_publico.tests.SitePublicoTests site_publico.test_portal_browser site_publico.test_carrossel_browser`: 86 planejados, 75 aprovados no runner local e 11 ignorados ali porque Playwright/Chromium não estava instalado. O CI Chromium mostrou 500 em páginas com configuração do site ausente; home e oito descrições do CMS avaliavam atributos de `None` dentro de filtros. Todos usam `firstof` e fallback seguro agora. Um teste administrativo legado que assumia dois slides sintéticos também foi ajustado para criar dois destaques fictícios.
- `manage.py check`: aprovado.
- `npm run build` (TypeScript e Vite): aprovado; bundle principal do formulário com 303,72 kB (86,71 kB gzip), CSS com 35,56 kB (7,12 kB gzip).
- `npm run lint`: aprovado.
- `npm audit --omit=dev --audit-level=moderate`: zero vulnerabilidades em dependências de produção. O CI acusa Pillow 13.0.0 (CVE-2026-137940). Embora o advisory oficial liste 13.1.0 como corrigido, o índice PyPI consultado só disponibiliza 13.0.0; a tentativa de exigir a versão ainda indisponível não instalou, então não foi mantida. O código do EMECA não chama `PIL.ImageMath`; a vulnerabilidade depende dessa operação. O finding permanece sem supressão e bloqueia a conclusão verde da auditoria de dependências até a publicação/disponibilidade da versão corrigida.
- O workflow Chromium/Lighthouse terminou com sucesso no run `52772538830`, commit `6d8d95d41dbf074a8b06c4df0401d6c450f115e9`. Foram geradas capturas antes/depois da página inicial, seis larguras (360, 390, 430, 768, 1280 e 1920 px), além dos estados do carrossel e da edição administrativa. O pacote está no artefato [`qa-telas-emeca-sinteticas`](https://github.com/Paulo-Andre/emeca/actions/runs/52772538830/artifacts/18250755592), disponível até 06/01/2027. Inspecionei a captura móvel, corrigi o texto quase invisível em “Nossa escola” e adicionei uma asserção Chromium de regressão; a nova rodada passou. Lighthouse no runner sintético: desempenho 97, acessibilidade 91, boas práticas 100, SEO 100.

### Resultado de implantação

PR #88 foi mesclada por squash (`204506d590d197e59738d8622d8ab29688c303bb`) e implantada no serviço EMECA `web` após autorização explícita para aceitar o finding residual de Pillow 13.0.0/CVE-2026-137940. A auditoria permaneceu sem supressão. A imagem anterior foi preservada como `emeca-web:pre-portal-pr88-20261230`; a imagem atual tem ID `sha256:7d8b7cfa4a5d574f65cbab938f0a644ddcd57db34ea12812330a7a1cba2d49f0`.

O container está `running` com restart count zero. `manage.py check` passou e `migrate --check --noinput` confirmou nenhuma migração pendente. As rotas públicas `/`, `robots.txt`, `sitemap.xml` e `matricula-online/` responderam 200 externamente; o CSS atualizado foi servido e a página 404 personalizada foi verificada. `/contato/` e `/boletim/` seguem 404 de acordo com a configuração administrativa. Nenhum dado escolar foi modificado; o volume persistente `emeca_emeca_data` ficou montado em `/data`. Os serviços do Núcleo Concursos, WA-AKG e Guardian permaneceram ativos.

Nenhum dado escolar foi usado nas fixtures. A única alteração de produção foi a substituição do container EMECA `web`; WA-AKG, Guardian, EcoPower, Núcleo Concursos e suas configurações não foram alterados.

## Etapa 4 — correções finais de acessibilidade e produção, 30/12/2026

A PR #90 ajustou os problemas remanescentes que o relatório Lighthouse anterior havia identificado: contraste de texto teal em fundo claro, correspondência do nome acessível da marca com seu texto visível, rótulos das imagens com texto sobreposto e contraste da abreviação de mês na lista de eventos. O Chromium adicionou regressões para o contraste e os nomes acessíveis.

- Workflow Chromium/Lighthouse `52778152527`: sucesso no commit `8f331acd7fe208ee9d104fe5493022b01ad0bd0e`; artifact `qa-telas-emeca-sinteticas` (`18253040963`, expira em 06/01/2027).
- Workflow de API `52778152296`: sucesso.
- Workflow geral `52778152326`: o único job falhou na auditoria pip-audit por Pillow 13.0.0 / CVE-2026-137940. Esse finding preexistente foi comunicado e o usuário autorizou explicitamente a implantação; não foi suprimido. A dependência não foi alterada nesta etapa.
- PR #90 merged por squash na revisão `1de166e97b84d0125db977ee5164689395fa6b97`. Imagem de produção: `sha256:662bd8d0b812f5b9c0c1bc778a0f0762fc46f9d77b72ffc2820ce0974d6d1cb5`. Rollback: `emeca-web:pre-portal-a11y-pr90-20261230` (`sha256:7d8b7cfa4a5d574f65cbab938f0a644ddcd57db34ea12812330a7a1cba2d49f0`).
- Pós-implantação: Django check aprovado; checagem de migrações terminou sem pendências; homepage, robots, sitemap e formulário público de matrícula responderam 200. Somente `emeca-web-1` foi recriado. Volume escolar em `/data` preservado. Guardian, WhatsApp/WA-AKG, bancos e Núcleo Concursos permaneceram em execução. Espaço livre: 20 GiB.

O artefato da rodada final contém as capturas automatizadas. A pontuação do Lighthouse não foi transcrita nesta atualização; não usar o escore da PR #88 como escore desta rodada. O finding de Pillow continua sendo a pendência de dependência explicitamente aceita, sem supressão.
