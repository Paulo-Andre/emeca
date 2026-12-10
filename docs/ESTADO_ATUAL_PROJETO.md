# Estado atual do EMECA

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
