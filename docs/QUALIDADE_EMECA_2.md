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

As próximas etapas abrangem testes de cada operação interna de importação, exportação e edição, idempotência persistente da matrícula pública, auditoria completa das integrações e adequação visual da aplicação React pública. A exclusão automática de mensagens permanece desativada, a conta pessoal continua protegida e o SSH exclusivo segue adiado.
