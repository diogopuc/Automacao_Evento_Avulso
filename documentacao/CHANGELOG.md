# Histórico de versões

Este arquivo concentra as alterações funcionais do projeto. O lançamento da interface web marca o início da série `v2.x.x`. O projeto usa o formato `vMAJOR.MINOR.PATCH`.

- incremente o segundo número para novas funcionalidades compatíveis;
- incremente o terceiro número para correções e ajustes sem mudança de escopo;
- registre a versão mais recente no topo, com uma frase clara sobre o impacto da alteração.

## v2.9.1 - 2026-12-16

### Corrigido

- Cada fonte SQL passa a ser consultada uma vez por janela de datas. Com mais de 500 docentes na janela, a consulta usa apenas o filtro de datas e as matrículas são filtradas na aplicação, em vez de uma consulta por grupo de 500 docentes. Na execução de 15/12/2026, a consulta levou 66 minutos em 248 comandos; com as mesmas solicitações, passam a ser 2 comandos.
- O relatório é gravado em modo de fluxo, linha a linha, e a conferência do arquivo gravado deixa de reler todas as linhas. Com 100 mil solicitações, a geração caiu de cerca de 40 para 25 segundos.

## v2.9.0 - 2026-12-16

### Adicionado

- Aba **Pós-graduação** no relatório `irregularidades_let_ev.xlsx`, gerada quando o período das aulas é informado no modo SQL Server. Cada aula é verificada com as outras aulas de pós, com as letivas e com a agenda docente, e recebe as validações de intrajornada e interjornada.
- Indicadores de aulas de pós-graduação no Acompanhamento e no Resumo, e opções `--pos-inicio` e `--pos-fim` na linha de comando.

### Alterado

- A consulta de pós-graduação passa a ser indicada em `sql_server.pos_graduacao_file`, fora de `query_files`, e usa `MATR_FUNC` como matrícula.
- Uma atividade da agenda com a mesma matrícula, data e horários de uma aula de pós-graduação é tratada como a mesma aula.

## v2.8.0 - 2026-12-15

### Adicionado

- Fonte de pós-graduação em `dados/pos_graduacao.sql`, a partir da view `[DM_GPCA].[VW_PAGAMENTO_PROFESSORES_GPCA]`. As aulas entram, junto com o Relatório de Atividades do Docente, nas verificações de conflito, intrajornada e interjornada.

## v2.7.1 - 2026-12-15

### Corrigido

- A consulta SQL volta a filtrar a agenda com `matrícula IN (...)` e uma faixa fixa de datas. A tabela de períodos unida à view, adotada na v2.7.0, excedia o tempo limite de 180 segundos no primeiro lote. As datas solicitadas passam a ser agrupadas em janelas de até 31 dias, com até 500 docentes por consulta.
- O terminal do servidor web registra somente as requisições com erro. As consultas de progresso feitas pela página a cada segundo deixam de aparecer.

## v2.7.0 - 2026-12-15

### Alterado

- A consulta SQL envia os períodos de vários docentes em um único comando, unidos à fonte por uma tabela de parâmetros. Cada fonte é lida uma vez por lote de até 600 períodos, em vez de uma vez por período distinto.
- O executável inicia a interface web e abre o navegador. A interface, os logotipos e a consulta SQL padrão ficam incluídos no executável.
- A configuração de exemplo usa a autenticação Microsoft Entra, aceita pelo Azure SQL Database.
- O versionamento mantém as 20 cópias mais recentes de cada relatório, valor ajustável em `versionamento_manter`.
- Docentes com atividade sem data válida na agenda passam a constar na aba **Pendências** do relatório técnico.
- Uma pasta de origem habilitada e sem planilhas fica registrada no log, sem marcar a execução como concluída com pendências.

### Corrigido

- Uma linha da base Excel sem matrícula ou com data inválida deixa de rejeitar a base inteira. A regra passa a ser a mesma da fonte SQL: sem matrícula, a linha é ignorada; com data inválida, somente o docente correspondente fica como **Não verificado**.
- As planilhas de solicitações usam o valor calculado das fórmulas, e não o texto da fórmula, e são fechadas após a leitura.

### Removido

- Interface desktop em Tkinter, substituída pela interface web.
- Modo **Somente letivas** na linha de comando e no servidor web, já ausente da interface desde a v2.4.3.
- Configurações `sql_server.views` e `sql_server.query_file`, substituídas por `sql_server.query_files` na v2.6.0.
- Builds e executáveis antigos, planilhas de solicitações, logs, a configuração pessoal e arquivos de outro projeto deixam de ser versionados.

## v2.6.0 - 2026-12-15

### Alterado

- A configuração SQL aceita uma lista de arquivos com uma consulta por arquivo. A consulta principal passa a ficar em `dados/atividade_do_docente.sql`.

## v2.5.4 - 2026-12-09

### Alterado

- O teste de conexão e as verificações reaproveitam a conexão Microsoft Entra enquanto ela estiver ativa para a mesma conta, servidor e banco.

## v2.5.3 - 2026-12-09

### Corrigido

- A consulta SQL agrupa dias consecutivos do mesmo docente para reduzir releituras da view, com limite de 180 segundos por consulta e diagnóstico do lote e período em caso de timeout.

## v2.5.2 - 2026-12-09

### Corrigido

- A consulta SQL concilia matrículas numéricas com zeros à esquerda, preserva a matrícula original da solicitação e sinaliza códigos ambíguos. Atividades da agenda com data inválida afetam somente o docente associado.

## v2.5.1 - 2026-12-09

### Corrigido

- A consulta do Agenda Docente converte a coluna `DATA` da view para o tipo SQL `date` antes de aplicar o filtro. Datas vazias ou inválidas recebem uma mensagem específica.

## v2.5.0 - 2026-12-09

### Adicionado

- Login interativo Microsoft Entra com e-mail corporativo ao testar ou executar a opção SQL Server na interface web.

## v2.4.4 - 2026-12-09

### Corrigido

- A falha de conexão SQL Server 40607 identifica a rejeição da autenticação integrada do Windows e indica a configuração necessária para uma conta SQL autorizada.

## v2.4.3 - 2026-12-09

### Alterado

- A interface web apresenta uma única execução da verificação. A aba **Letivas** reúne os conflitos entre solicitações e os conflitos com a agenda docente, seja a fonte Excel ou SQL Server.

## v2.4.2 - 2026-12-09

### Corrigido

- Solicitações sem matrícula ficam como **Não verificado** na própria linha. Outros dados inválidos afetam somente o docente identificado e o período relacionado.
- A intrajornada considera o dia da atividade. A interjornada considera também os dias vizinhos. As mensagens distinguem problemas nas solicitações de problemas na agenda.

## v2.4.1 - 2026-12-09

### Removido

- A prévia e os filtros do relatório no navegador foram retirados para evitar travamentos com planilhas grandes. Os arquivos Excel continuam disponíveis para download.

## v2.4.0 - 2026-12-09

### Adicionado

- Modo **Somente letivas** para identificar sobreposições de horários nas solicitações do mesmo docente e data, inclusive entre linhas da mesma planilha.

### Corrigido

- Conflitos confirmados entre solicitações continuam no relatório quando a agenda docente está indisponível. O resultado identifica o arquivo, a aba e a linha da outra solicitação.

## v2.3.2 - 2026-12-09

### Alterado

- Filtros do relatório em uma faixa compacta, com as validações em uma seção recolhível e indicação de filtros ativos.

## v2.3.1 - 2026-12-09

### Alterado

- A barra de rolagem horizontal da tabela de Relatórios fica na base da tabela.

## v2.3.0 - 2026-12-09

### Adicionado

- Filtros combináveis na prévia de Relatórios por campus, docente, atividade ou disciplina, solicitante, resultado da verificação, intrajornada e interjornada, com contagem de registros visíveis e opção para limpar todos.

## v2.2.1 - 2026-12-09

### Alterado

- A prévia exibe todas as solicitações em uma tabela com rolagem vertical, cabeçalho fixo e barras horizontais sincronizadas no topo e na base.

## v2.2.0 - 2026-12-09

### Adicionado

- Páginas de Verificação, Acompanhamento, Relatórios e Pastas do projeto, acessíveis pelo menu lateral e por seus próprios endereços.
- Prévia paginada da aba `Letivas` no navegador e atalhos para abrir as pastas do projeto no Explorador.

## v2.1.1 - 2026-12-09

### Corrigido

- O modo Excel permite escolher a base `.xlsx` ou `.xlsm` pelo seletor de arquivos, com preenchimento automático do caminho.

## v2.1.0 - 2026-12-09

### Alterado

- Interface web alinhada ao padrão do Portal de Pendências Docentes da PUCPR, com cabeçalho bordô, navegação lateral recolhível, ações rápidas e relatórios em tabela.
- Padrão visual registrado em `documentacao/PADRAO_VISUAL.md` para reutilização em outros projetos.

## v2.0.1 - 2026-12-09

### Corrigido

- O navegador abre após a primeira resposta HTTP do servidor local. Falhas na escrita do log no terminal deixam de interromper as respostas da página.

## v2.0.0 - 2026-12-09

### Adicionado

- Interface web local com identidade visual PUCPR, configuração da fonte da agenda, acompanhamento da execução e download dos relatórios.
- Inicializador web para Windows com porta padrão 8080 e opção de usar outra porta livre fora de 3000 e 3001.

## v1.15.1 - 2026-12-09

### Alterado

- Configurada a view `[ANALYTICS_AT].[Relatório de Atividades do Docente]` para a consulta de agenda com filtro de datas por execução.

## v1.15.0 - 2026-12-09

### Adicionado

- O modo SQL Server lê consultas da agenda cadastradas em `dados/consultas_agenda.sql` a cada execução.

## v1.14.0 - 2026-12-09

### Adicionado

- Seleção entre Excel para testes e SQL Server para consultar a agenda em operação.
- Cadastro de múltiplas views do Agenda Docente, com mapeamento de colunas por view e autenticação sem guardar senhas no projeto.
- Consulta por matrícula e data, incluindo os dias vizinhos para verificar interjornada.

## v1.13.1 - 2026-11-17

### Alterado

- Renomeado o relatório principal para `irregularidades_let_ev.xlsx`.

## v1.13.0 - 2026-11-17

### Alterado

- O arquivo `irregularidades_EV.xlsx` contém somente a aba `Letivas`.
- Resumo, pendências, arquivos processados, rastreabilidade e detalhes de conflitos passaram para `detalhes_irregularidades_EV.xlsx`, com preservação das versões anteriores.

## v1.12.0 - 2026-11-17

### Corrigido

- Ausência de cobertura confirmada e dados inválidos não produzem mais resultados de ausência de conflito ou descanso conforme.
- Adicionada detecção de conflitos entre solicitações avulsas e validação de datas de cobertura.
- Cabeçalhos ambíguos ou incompatíveis deixam de ser aceitos silenciosamente.
- Incluídos os totais de descansos irregulares no resumo e uma aba de rastreabilidade por registro.

## v1.11.0 - 2026-11-17

### Alterado

- Interface reorganizada conforme o guia visual PUCPR, com paleta institucional, tipografia adaptável e seções de configuração e acompanhamento.

## v1.10.0 - 2026-11-17

### Alterado

- Organizada a raiz do projeto com o executável e pastas para dados, configuração, desenvolvimento e documentação.
- A base padrão passou para `dados/base_dw.xlsx` e a configuração pessoal para `config/config.json`.

## v1.9.0 - 2026-11-17

### Adicionado

- Executável Windows com Python, bibliotecas e configuração padrão incorporados, sem instalação de dependências pelo usuário.
- Instruções para distribuição e execução sem privilégios de administrador.

## v1.8.2 - 2026-11-17

### Alterado

- Ajustada a cor do cabeçalho do relatório para `#8A0538`.
- Removida a coloração das linhas; somente as células de resultado com conflito ou não conformidade recebem destaque vermelho.

## v1.8.1 - 2026-11-17

### Alterado

- Removidos atributos de rastreabilidade e contagem que eram preenchidos, mas não eram utilizados no processamento ou nos relatórios.
- Removidas importações e regra de arquivo ignorado duplicada.

## v1.8.0 - 2026-11-17

### Alterado

- O relatório atual passou a ser salvo como `irregularidades_EV.xlsx`.
- Antes de substituir o relatório atual, uma cópia identificada por data e hora é preservada na pasta `resultados/versionamento`.

## v1.7.0 - 2026-11-11

### Adicionado

- Criadas as colunas `Validação intrajornada` e `Validação interjornada` na aba `Letivas`.
- Implementada a validação intrajornada: pausa mínima de 15 minutos para jornadas de 5h a menos de 7h e de 1h para jornadas de 7h até 8h.
- Jornadas superiores a 8h passam a ser marcadas como não conformes.
- Implementada a validação interjornada de 11h entre a última atividade de um dia e a primeira atividade do dia seguinte.
- A leitura da `base_dw.xlsx` agora inclui o dia anterior e o seguinte de cada solicitação para calcular a interjornada.

## v1.6.0 - 2026-11-11

### Alterado

- Removido todo o fluxo de solicitações não letivas.
- A configuração aceita somente as pastas `1. LETIVA` e, quando habilitada, `3. LETIVA - Anterior_Maio.25`.
- O relatório passou a gerar somente a aba `Letivas`; a aba de não letivas e seus totais foram removidos.
- Simplificados o modelo de dados, a leitura dos arquivos, o resumo, os exemplos, os testes e a documentação para considerar apenas solicitações letivas.

## v1.5.0 - 2026-11-11

### Alterado

- Restaurada a verificação de conflito de horários contra o arquivo local `base_dw.xlsx`.
- Mantida a remoção de conexões diretas com SQL Server, credenciais, consultas e dependências de banco de dados.
- Adicionada validação estrutural da base da view pela interface e pela linha de comando.
- A cobertura da base passou a ser opcional; quando omitida, solicitações válidas são comparadas normalmente.

### Corrigido

- O progresso da leitura da base mostra a quantidade processada quando o arquivo não informa o total de linhas.

## v1.4.0 - 2026-10-28

### Alterado

- Removidas do consolidado as colunas técnicas de rastreabilidade solicitadas para uso interno.
- Criada a aba opcional `Detalhamento de conflitos` para apresentar cada sobreposição encontrada.

### Corrigido

- Eliminados filtros duplicados das abas de dados para evitar o aviso de reparo ao abrir o relatório no Excel.

## v1.3.0 - 2026-10-28

### Adicionado

- Exibição de etapas, registro em tempo real, tempo decorrido e cancelamento na interface gráfica.
- Prévia do mapeamento dos templates antes da execução.

### Alterado

- Permitida a consolidação de templates antigos sem horários, com marcação de `Não verificado` quando a comparação não puder ser executada.

## v1.2.0 - 2026-10-28

### Alterado

- Substituída a dependência de consulta direta ao DW pela leitura de uma exportação local da view em Excel.
- Implementada leitura progressiva da base, filtrando apenas matrículas e datas necessárias para a comparação.

## v1.1.0 - 2026-10-28

### Adicionado

- Perfis configuráveis para reconhecimento de abas e colunas de templates novos e legados.
- Validação de arquivos de origem, descoberta não recursiva e registro de pendências por arquivo.
- Relatório consolidado com resumo, solicitações, pendências e arquivos processados.

## v1.0.0 - 2026-10-28

### Adicionado

- Aplicação desktop para consolidar solicitações de Evento Avulso.
- Leitura de arquivos Excel e geração de relatório em `resultados`.
- Verificação de sobreposição de horários por matrícula e data.
