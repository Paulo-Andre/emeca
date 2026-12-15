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
  coletor do projeto EMECA. O gateway e o banco requerem inclusão separada.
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
