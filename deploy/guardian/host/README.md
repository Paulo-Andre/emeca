# Guardian do host

A supervisão systemd funciona mesmo se Docker ou Django estiverem fora do ar.
O coletor da PR 69 continua isolado e fornece o painel. A execução do supervisor
não depende desse painel. Não montar o socket Docker no portal.

## Validação e instalação

Com Python 3.11 ou posterior, execute na raiz do checkout revisado.

```sh
python3 -B -m unittest discover -s deploy/guardian/host -v
python3 -B deploy/guardian/host/install.py user
python3 -B deploy/guardian/host/install.py system
```

Sem `--apply` o instalador apenas verifica as unidades. Para instalar uma única vez
no gerenciador de usuário, use `python3 -B deploy/guardian/host/install.py user --apply --docker-power`.
O diretório de configuração é `~/.config/emeca-guardian`. O gerenciador de
usuário precisa de uma sessão ativa ou de linger autorizado no servidor. Não
habilitar linger sem revisar os demais serviços da conta.

O escopo de sistema usa código copiado para `/usr/local/lib/emeca-guardian` e
configuração local em `/etc/emeca-guardian`. Instalar somente após revisão
administrativa do código e das ações autorizadas, a partir de uma cópia
confiável. O comando `sudo python3 -BEs deploy/guardian/host/install.py system --apply --cpu --recover`
autoriza limites de CPU e recuperação de unidades em estado failed. Omitir as
opções de atuação para permanecer passivo. Não depender de um checkout gravável
por terceiros para rodar um processo privilegiado. O instalador recusa sobrescrita.

## Comportamento

- O timer executa uma passagem a cada minuto. O segundo verifica a validade
  das otimizações e as reverte se faltar estado recente. O serviço reinicia em
  caso de falha própria, com limite de tentativas. Logs operacionais pelo journal.
- `options.json` contém a lista explícita `recover`. Vazia por padrão. No
  usuário, a opção de instalação `--recover` inclui somente web, worker e
  coletor do projeto EMECA. O gateway e o banco estão fora da recuperação automática.
  Uma partida só é considerada após três observações da mesma saída com erro,
  nova conferência de identidade e estado, intervalo mínimo de 15 minutos e
  máximo de duas tentativas por hora. Não usar códigos de saída como única
  evidência de intenção durante intervenções. Criar o marcador `maintenance`
  na pasta de configuração de cada escopo antes de manutenção planejada.
- O serviço do sistema só solicita a partida de unidades autorizadas em falha.
  O SSH passa por validação de configuração. A renovação de DHCP depende de
  ausência de rota, placa com link e concessão conhecida. Adaptar a interface,
  disco, porta local de readiness do túnel e rótulos Compose em outros hosts.
  O supervisor não reinicia o host, o daemon Docker nem serviços ativos.
- ECO após três amostras abaixo de 20% de CPU ou em bateria. PERFORMANCE sob
  carga a partir de 65%. BALANCED é o perfil intermediário. O teto por policy
  em schedutil respeita a frequência mínima e o máximo inicial. ECO e BALANCED
  usam 70% e 90% do teto, arredondados para baixo em passos de 100 MHz.
  PERFORMANCE respeita o teto original. A partir de 70 °C o perfil é ECO,
  a partir de 80 °C a configuração original é restaurada. Falhas suspendem
  otimizações por dez minutos. O modo Docker altera exclusivamente o teto de
  CPU do coletor, sem interromper a aplicação, entre 0,05 e 0,10 CPU.
- O controle de energia de periféricos exige uma lista `usb` de pares
  VID:PID de câmeras UVC sem outras interfaces. Não incluir hubs ou adaptadores.
  A política SATA exige aprovação específica e prazo Unix `sata_until` de até
  24 horas, somente após conferir a saúde do SSD. Não autorizar em disco suspeito.
- Backup a cada 24 h no volume de backups da escola. Usa snapshot SQLite em
  RAM e verificação de chaves e integridade, manifesto de hashes, cópias por
  conteúdo e hard links entre arquivos idênticos. Guardar uma cópia externa
  independente. Nunca editar um arquivo com hard links. Limites de 48 MiB de
  SQLite, 32 MiB de mídia, 32 diretórios, 512 MiB de orçamento e reserva de
  5 GiB. Ao atingir limites, revisar e arquivar externamente. Não há expurgo.
- O arquivo opcional `webhook` deve ser privado, modo 0600, com endpoint
  HTTPS autorizado. A fila local guarda até 32 transições e entrega apenas
  códigos operacionais e instante, sem redirecionar. Não versionar o endpoint.
  Para NUT, configurar o dispositivo local como `ups@localhost` e habilitar
  `ups` somente após validar `upsc`. Em bateria, tenta uma cópia verificada
  e limita potência. Em bateria crítica, evita novas escritas de backup.
  Nenhum comando de desligamento é emitido.

## Inicialização e reversão

A recuperação em um Ubuntu já iniciado não resolve falta de energia ou falha
anterior ao carregamento do sistema. O utilitário `boot.py` é exclusivo para
um administrador no host com /boot EXT4 separado e GRUB padrão do Ubuntu.
`record` registra uma única referência do par do kernel em execução após boot
saudável. `check` exige a mesma referência, integridade do par e uma entrada
única no GRUB. O modo manual `arm-once` usa grub-reboot para selecionar esse
kernel no próximo boot e exige autorização específica, backup independente e
acesso físico de contingência. Não dispara reboot. Não use com SSD suspeito.
Não automatizar reparo do EXT4 montado.

Conferir `systemctl --user list-timers emeca-guardian\*` e o estado em
`$XDG_RUNTIME_DIR/emeca-guardian/state.json`. Para retornar às condições
originais, criar o marcador de manutenção, desabilitar os dois timers do
respectivo escopo, aguardar a passagem atual e executar o script instalado
`guardian.py restore` com a mesma identidade. Verificar cotas e frequências.
No escopo de sistema usar systemctl sem --user e verificar /run/emeca-guardian.
A desativação não elimina backups, registros ou configurações.

## Atualização com delegação de perfil

A unidade administrativa usa ProtectSystem=strict. Para evitar confundir a
proteção da unidade com uma remontagem do host, o supervisor confere o ponto
de montagem raiz do PID 1, o dispositivo, o EXT4 e as duas listas de flags.
Se a leitura falhar ou a identidade divergir, mantém o bloqueio de segurança.

Para uma instalação administrativa anterior compatível, após validar a revisão,
execute como operador autorizado a partir da raiz do projeto:

```sh
sudo /usr/bin/python3 -IB deploy/guardian/host/upgrade.py --delegate "$(id -un)"
```

O atualizador confere os hashes do código e guarda cópias privadas. Não altera
sudoers. O comando de reversão usa os mesmos argumentos mais `--rollback`.
Não executar o instalador inicial sobre a instalação existente. A mudança
entra em vigor no ciclo seguinte. Um bloqueio de segurança anterior ainda
pode manter RESTORE por dez minutos.

A delegação só reconhece o UID autorizado. Um pedido consiste em um arquivo
regular vazio 0600, sem links adicionais, em /run/lock. O serviço faz lstat
apenas de nomes fixos. Não lê conteúdo, não invoca comandos do operador e não
grava no diretório de pedidos. O pedido mais recente expira em 180 segundos.
Exemplo de uso pelo operador sem sudo:

```sh
python3 -B deploy/guardian/host/delegate.py BALANCED
```

Opções aceitas: AUTO, RESTORE, ECO, BALANCED e PERFORMANCE. O limite térmico,
o estado da bateria, a manutenção e a suspensão por instabilidade prevalecem.
O retorno à política automática ocorre após o prazo ou com AUTO. A delegação
não concede partidas, comandos Docker, edição de configuração ou gestão de
usuários. Não instalar credenciais no diretório de pedidos.

As partidas automáticas do escopo de usuário ficam limitadas ao projeto
Compose emeca. Nem gateway nem MySQL podem ser incluídos por lista. A saída
precisa de evidência recente de falha no histórico de eventos do Docker.
Ausência de evidência, saída voluntária, OOM, stop, kill ou troca de
identidade impedem a partida. Para manutenção planejada continue usando o
marcador maintenance. O status é conferido novamente depois da partida.

## Operação local com permissões do usuário

O operador pode usar a cópia privada instalada em
`~/.local/lib/emeca-guardian/ops.py` ou o atalho `~/.local/bin/emeca-guardian`
quando disponível. Não instalar como setuid nem conceder regras sudo.
A ferramenta usa a identidade existente do operador local com acesso ao Docker.
Não conceder o grupo docker a outros usuários para executar esses comandos.

- `status` mostra o pedido de perfil, limites e frequências atuais dos núcleos,
  perfil do coletor, alertas locais e a lista de contêineres recuperáveis.
  Um pedido de perfil não comprova que foi aplicado. Conferir os tetos reais.
- `profile ECO`, `profile BALANCED`, `profile PERFORMANCE`, `profile RESTORE` e
  `profile AUTO` usam o mecanismo temporário da PR 73. O serviço administrativo
  continua responsável pela validação. Perfis de operação exigem leitura
  recente sem alertas locais. AUTO e RESTORE continuam acessíveis para recuo.
- `verify` verifica a cópia concluída criada mais recentemente. Valida o hash
  do manifesto, o banco, as mídias e reabre a cópia em memória para testar
  integridade e chaves estrangeiras. Não abre o banco ativo.
- `backup` cria ou revalida uma cópia por conteúdo, sem executar as funções
  de recuperação ou de energia. Não muda a programação do backup automático.

A verificação local não substitui uma cópia em mídia independente. Não há
ações para restaurar sobre a escola, excluir arquivos ou reiniciar serviços.

## Confirmação dos limites físicos

Em um supervisor já atualizado para a PR 73, o próprio delegado pode aplicar
a correção pontual com autenticação administrativa, a partir da raiz da versão
validada. Não criar uma regra de sudo para scripts em diretórios do usuário.

```sh
git diff --quiet HEAD -- deploy/guardian/host && sudo /usr/bin/python3 -IB deploy/guardian/host/upgrade_cpu.py
```

O instalador confere os hashes, preserva as opções, serializa pelo lock do
supervisor e troca somente energy.py. Para reversão usar o mesmo comando com
`--rollback`. O timer aplica o código na próxima passagem, sem reiniciar o host.

A confirmação aguarda o kernel por até um segundo por controle e verifica duas
leituras. O diário diferencia as etapas de leitura, gravação, confirmação e
reversão por nome e errno. Em caso de valor de terceiros, o Guardian interrompe
a alteração. Na validação, cruzar o perfil no diário de emeca-guardian.service
com os limites de todos os núcleos em `emeca-guardian status`. A frequência
instantânea pode ficar abaixo do limite. Não deduzir consumo em watts desse
valor. Respeitar a janela de segurança após alarmes e encerrar com AUTO.
