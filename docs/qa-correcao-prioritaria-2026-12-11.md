# Correção prioritária do EMECA

## Interface

- O Chromium revelou que o modal de contas começava em `(0, 0)`. Os estilos globais de formulário davam aos seletores nativos larguras de até 231 px no modal e 319 px na importação de declarações.
- O modal agora usa posição fixa centralizada, rodapé visível e área interna rolável. Os módulos usam cards com seletores de 17 px. A lista e o modal exibem endereços longos em telas pequenas.
- A importação mantém o fluxo do servidor e exibe o modo selecionado, a extensão aceita para aquele modo e o nome completo do arquivo.
- O título da escola usa a cor clara do menu compartilhado. A regra anterior deixava o texto azul escuro sobre o fundo azul do menu.
- O gerenciamento do WhatsApp organiza conexão, sincronização, armazenamento, retenção e limpeza local em áreas com títulos próprios. O estoque anterior e as últimas 24 horas são exibidos separadamente.

## Autorização e WhatsApp

- A edição rotineira usa a sessão autenticada e a autorização por módulo no servidor. A confirmação das operações críticas vale por cinco minutos na sessão de origem. Ela contém o identificador do operador e o horário de expiração. CSRF, auditoria e proteção das contas existentes continuam ativos.
- A pausa preserva o vínculo. A desvinculação exige confirmação e valida o estado atual e a revogação das credenciais no WA-AKG. A limpeza local permanece uma operação explícita e restrita à sessão autorizada. Conectar outro número cria um identificador independente.
- O socket anterior solicitava histórico completo e o gravador persistia todo o histórico entregue. A nova política recusa sincronização integral, conserva os eventos necessários aos contatos e limita a gravação de mensagens dos lotes iniciais e recentes a 24 horas. O fluxo ao vivo continua aceitando mensagens atrasadas. A recuperação sob demanda depende da resposta do aparelho e aceita até 50 mensagens por lote.
- Anexos recebidos são registrados por descritor. O arquivo é baixado quando solicitado, com a política existente de cache de 15 minutos. A disponibilidade de histórico e anexos antigos depende dos dados fornecidos pelo WhatsApp.
- A exclusão automática permanece desativada. A conferência de retenção contabiliza registros antigos sem os excluir.

## Verificação

As capturas de antes e depois foram feitas com o Chromium sobre o código da produção anterior e o código candidato, usando SQLite temporário, contas fictícias e respostas simuladas do WA-AKG. Foram exercitadas as larguras de 1920, 1366, 1024, 768 e 390 px, com as alturas de 1080, 768, 768, 1024 e 844 px, respectivamente. A regressão visual do repositório usa as mesmas resoluções e inclui verificações da geometria, da exibição do arquivo e dos indicadores.
