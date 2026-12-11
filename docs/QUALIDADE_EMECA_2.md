# Qualidade EMECA 2.0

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
