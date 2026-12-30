# Estado atual do EMECA

## Verificação após queda de energia e atualização de 14/12/2026

A inspeção após o reparo do EXT4 não apontou falha lógica no SQLite escolar, nos relacionamentos verificados do MySQL, nos dois repositórios ou nos arquivos examinados. O relógio foi corrigido pelo Chrony após a partida. Conferir a bateria do relógio e os dados SMART em manutenção. Nenhum backup foi restaurado.

A atualização leva o tema do painel aos módulos administrativos e mantém ícones nos submenus recolhidos. A edição interna da matrícula tem cinco etapas e opção de ficha inteira. Documentos oficiais continuam independentes do tema.

O histórico da conversa usa páginas de até 50 e cache temporário de 15 minutos. A janela de 24 horas restringe a importação automática inicial e recente no gateway existente. Não há expurgo por idade. A limpeza após revogação exige conta pessoal autorizada por ID, confirmação explícita e ausência de vínculos institucionais. A troca dessa conta fica bloqueada até a conclusão. Pausar não limpa. A atualização não agenda limpeza retroativa, não reativa o aparelho e não altera a infraestrutura do gateway.

Validar os três fluxos de CI antes de promover a imagem web. Sem migração. Em caso de regressão, reutilizar a imagem anterior apenas no serviço web, sem restaurar dados.

## Painel da Secretaria e portal em 12/12/2026

A [PR #65](https://github.com/Paulo-Andre/emeca/pull/65) foi implantada na revisão `fbb18dcc9c91f88c2ab13f60faf90212f3736259`. A árvore `087ab99deab237d82d319f3955875390b1f5c230` e os 23 arquivos da alteração foram conferidos. Apenas o serviço web foi recriado. A imagem anterior ficou disponível em `emeca-web-rollback:4122d35`. Não há migrações novas.

- A entrada prioriza `/secretaria/` quando o perfil permite. Os demais perfis mantêm o acesso ao primeiro módulo permitido. Indicadores, atalhos, pendências e registros recentes respeitam o mesmo mapa de permissões da requisição. A preferência de tema fica no navegador e vale para o painel.
- O ano letivo aparece quando o módulo Histórico está liberado e há configuração ou registro acadêmico do ano corrente. O sistema não declara qual ano está ativo. As não lidas refletem a última contagem local do operador e da sessão. A página inicial não consulta o aparelho.
- O portal mantém o logotipo, os conteúdos editáveis e a ativação das páginas. Na verificação, Contato estava desativado e ausente da navegação. Os destaques publicados não incluíam imagens, então o portal apresentou a ilustração de livro.
- Verificações de integridade e chaves estrangeiras passaram. As contagens de 39 tabelas e os hashes de 20 tabelas protegidas coincidiram antes e depois. O WhatsApp permaneceu conectado, com cache de 900 segundos, janela de 24 horas e exclusão automática desativada. O worker, o WA-AKG e o Núcleo Concursos mantiveram seus contêineres. A sessão tmux permaneceu ativa.

Ver [qualidade e evidências](QUALIDADE_EMECA_2.md) para os testes e o desempenho desta entrega.

## Produção em 12/12/2026

A [PR #63](https://github.com/Paulo-Andre/emeca/pull/63) entrou em produção na revisão `4122d35a7604fab8d0dc5fd6194cc5f10bf8c435`. O código foi conferido contra a árvore aprovada pelo GitHub. Somente o serviço web foi recriado. A imagem anterior continua disponível para reversão. Não houve migração de banco.

- A ficha de matrícula usa uma folha de estilo própria. A impressão normal separa ficha com assinaturas, renovações com histórico e observações, e termo. Registros excepcionais podem continuar em outras folhas.
- A geração dos ícones dos templates Django passou a integrar o build do frontend. A dependência Lucide já consta no arquivo de versões. Após alterar o catálogo em `frontend_publico/icones-emeca.cjs`, executar o build antes de coletar os estáticos.
- Após a implantação, o portal respondeu HTTP 200. A central de usuários, a importação de declarações, a auditoria do Histórico, os parâmetros anuais e a matrícula fictícia foram conferidos por leitura. O acesso anônimo à central e à ficha foi redirecionado para autenticação.
- As contagens de 39 tabelas e os hashes de 20 tabelas protegidas permaneceram iguais. O SQLite passou em `quick_check` e `foreign_key_check`. O snapshot escolar de 11/12 passou no teste de integridade e não apresentou violações de chaves estrangeiras.
- O WhatsApp manteve o vínculo, a janela de 24 horas, o cache de 900 segundos e a exclusão automática desligada. A recuperação completa de anexos antigos continua sem comprovação. A limpeza pessoal não foi autorizada. Nenhum teste exigiu envio externo ou desvinculação real.
- O pacote oficial de reparo foi conferido com o índice assinado. A reinstalação do rust-coreutils e a configuração do debianutils dependem de intervenção administrativa. O SSH exclusivo continua adiado.

As evidências e limitações da etapa estão no [relatório de qualidade](QUALIDADE_EMECA_2.md).

## Portal público e matrícula — 30/12/2026

Foi preparada na branch `feat/portal-publico-modernizacao` uma atualização do site público e da matrícula React. O layout público agora recebe uma camada visual consistente em azul institucional e superfícies claras, com tipografia local do sistema, foco de teclado, navegação móvel, cards compactos e imagens carregadas sob demanda. O carrossel conserva os destaques do CMS e seus dois modos; sem destaques configurados, exibe uma tela institucional estática e oculta os controles.

O formulário mantém as oito etapas; apenas o CPF do aluno ficou opcional. CPF preenchido continua mascarado e validado no navegador e no backend. CPFs de responsáveis não tiveram suas regras alteradas. Foram adicionados metadados por página, `robots.txt`, sitemap somente com páginas públicas habilitadas, paginação de listas públicas, visualizador de fotos e 404 institucional. Boletim, matrícula, páginas desativadas e rotas administrativas recebem proteção contra indexação ou não entram no sitemap.

Não houve migração de dados nem alteração em matrículas existentes. No runner isolado, `manage.py check` e 75 testes de CPF/site passaram. O CI Chromium mostrou que todas as páginas públicas repetiam um 500 quando não existia configuração persistida: oito descrições SEO avaliavam `config_site.subtitulo` de forma insegura. Todos os fallbacks foram corrigidos; o teste administrativo legado agora cria dois destaques sintéticos antes de testar as setas. O build React e o ESLint passaram; `npm audit --omit=dev` encontrou zero vulnerabilidades. O CI identificou CVE-2026-137940 em Pillow 13.0.0; a versão 13.1.0 mencionada pelo advisory ainda não está disponível no índice de pacotes consultado, então a tentativa de atualização falhou e foi revertida para evitar uma dependência impossível de instalar. A imagem validada não usa `PIL.ImageMath`; a pendência de auditoria continua explícita. A validação Chromium final, o relatório Lighthouse, CI, revisão e implantação permanecem pendentes até esta data; não tratar esta branch como produção.

## Referência de produção

- A PR #56 foi implantada na revisão `87fb0e9e0947`. A central de usuários está em Gerenciar acessos, com redefinição administrativa de senha, permissões por módulo e auditoria. O WhatsApp usa uma permissão de módulo.
- A homologação das conversas e do contador de não lidas foi registrada na PR #56.
- O inventário de retenção é de leitura, com janela de 24 horas, lotes de até 200 mensagens e checkpoint por sessão. O cache binário de anexos expira em 15 minutos.

## Recuperação e retenção

- A homologação ainda não comprovou a recuperação automática de anexos antigos. No teste autorizado, o histórico de mensagens estava disponível e a leitura de um anexo antigo retornou HTTP 502.
- Uma cópia original com SHA-256 disponível no descritor pode ser restaurada com `deploy/wa-akg/restaurar_anexo_verificado.sh`. A cópia precisa corresponder aos bytes originais e à sessão. Depois da restauração, a leitura verifica novamente a integridade do arquivo.
- A exclusão automática permanece desativada até que a recuperação ou um arquivo confiável esteja comprovado. O inventário ajuda a medir o acervo, mas não comprova restauração.

## Limpeza da conta pessoal

- A limpeza em lotes depende de autorização para a sessão exata no EMECA e no WA-AKG e da confirmação na interface. A opção de autorização é vazia por padrão. A conta pessoal continua em uso para homologação.
- Registros de envio institucionais bloqueiam a limpeza. Envios legados sem identificação de sessão também exigem revisão. A fila, os comprovantes e os dados escolares devem ser preservados.
- Antes de autorizar uma limpeza integral, é preciso identificar a origem de mídias, grupos, etiquetas, dados de desenvolvimento e backups. As mídias sem propriedade exclusiva comprovada devem permanecer preservadas.

## Pendências de infraestrutura

- O acesso SSH pelo navegador depende de uma rota no túnel existente e de um aplicativo Cloudflare Access com renderização SSH e política limitada à identidade autorizada. Acesso SSH atual e sessão `tmux emeca` devem ser mantidos durante a validação.
- O diagnóstico de `debianutils` apontou divergência no binário instalado do `rust-coreutils`. A cópia extraída do pacote oficial passou em um teste isolado de `chown --reference`. A reparação do pacote no servidor exige privilégios administrativos.

## Portal público e matrícula — validação da branch, 30/12/2026

- PR #88 foi mesclada por squash na revisão `204506d590d197e59738d8622d8ab29688c303bb` e implantada no serviço `web` do EMECA.
- O CI Chromium/Lighthouse (`52772538830`) passou. Capturas antes/depois, seis larguras responsivas e o JSON Lighthouse estão em [`qa-telas-emeca-sinteticas`](https://github.com/Paulo-Andre/emeca/actions/runs/52772538830/artifacts/18250755592), com expiração em 06/01/2027. A captura móvel foi inspecionada: o texto do painel “Nossa escola” agora tem contraste legível e o teste Chromium verifica o valor de cor.
- Lighthouse (runner CI sintético): desempenho 97, acessibilidade 91, boas práticas 100, SEO 100. Os scores são referência de laboratório, não medição de produção.
- A regressão de WhatsApp isolada (`52772538753`) passou com dados e MySQL do runner, sem tocar produção.
- A integração (`52772538825`) bloqueou exclusivamente no `pip-audit`: Pillow 13.0.0 / CVE-2026-137940. Após autorização explícita do usuário para seguir com o risco residual, a PR foi mesclada e implantada. O finding não foi suprimido; a versão indicada pelo advisory upstream ainda não estava disponível no índice acessível.

### Implantação validada — 30/12/2026

- A imagem foi construída do commit mesclado limpo com `git archive`, sem usar o checkout principal sujo nem copiar arquivos locais de screenshots. A imagem em execução tem ID `sha256:7d8b7cfa4a5d574f65cbab938f0a644ddcd57db34ea12812330a7a1cba2d49f0`.
- Antes de substituir a tag, a imagem anterior recebeu a etiqueta local `emeca-web:pre-portal-pr88-20261230` para rollback. O container `emeca-web-1` está `running`, restart count zero; o volume escolar `emeca_emeca_data` continuou montado em `/data`.
- `python manage.py check`: sem problemas. `python manage.py migrate --check --noinput`: nenhuma migração pendente. A PR não adicionou migrations nem alterou registros escolares.
- Smoke test externo: `/`, `/robots.txt`, `/sitemap.xml` e `/matricula-online/` retornaram 200; CSS público com a correção de contraste retornou 200; 404 customizado retornou 404 com texto institucional. `/contato/` e `/boletim/` continuam 404 conforme o estado administrativo, sem reativação.
- EMECA, WA-AKG, bancos, Guardian e Núcleo Concursos estavam ativos após a atualização. Somente o serviço EMECA `web` foi recriado.
- Espaço livre observado depois do build: 20 GB no volume raiz. A exclusão automática e todos os dados do WhatsApp permaneceram intocados.

## Portal público — acessibilidade e implantação final, 30/12/2026

A [PR #90](https://github.com/Paulo-Andre/emeca/pull/90) foi integrada por squash na revisão `1de166e97b84d0125db977ee5164689395fa6b97` e implantada no serviço EMECA `web`.

- A rodada Chromium/Lighthouse do commit final (`52778152527`) e a regressão de API (`52778152296`) passaram. O artefato visual `qa-telas-emeca-sinteticas` (`18253040963`) permanece disponível até 06/01/2027. A integração geral (`52778152326`) continuou apontando somente o finding conhecido do Pillow 13.0.0/CVE-2026-137940; houve autorização explícita para prosseguir, sem supressão no CI.
- Ajustes de acessibilidade: contraste de textos teal, nome acessível da marca alinhado ao texto visível, rótulos dos links de imagem incluindo o conteúdo textual sobreposto e contraste da abreviação do mês de eventos. Testes Chromium cobrem esses casos.
- A imagem implantada é `sha256:662bd8d0b812f5b9c0c1bc778a0f0762fc46f9d77b72ffc2820ce0974d6d1cb5`. Rollback anterior preservado em `emeca-web:pre-portal-a11y-pr90-20261230` (`sha256:7d8b7cfa4a5d574f65cbab938f0a644ddcd57db34ea12812330a7a1cba2d49f0`).
- `manage.py check` passou; `migrate --check --noinput` terminou com código zero. `/`, `/robots.txt`, `/sitemap.xml` e `/matricula-online/` responderam HTTP 200. O container `emeca-web-1` permaneceu ativo, com o volume `emeca_emeca_data` montado em `/data`.
- EMECA Guardian, worker WhatsApp, WA-AKG, bancos e serviços do Núcleo Concursos continuaram ativos. Não houve alteração de dados escolares nem implantação nesses projetos. O filesystem informou 20 GiB livres (79% usado).
