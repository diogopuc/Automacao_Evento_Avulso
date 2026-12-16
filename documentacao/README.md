# Eventos Avulsos

Aplicação local para consolidar as solicitações letivas de Eventos Avulsos e verificar conflitos de horário e descansos com a agenda docente. A agenda pode vir de uma planilha Excel exportada, para testes, ou das consultas cadastradas no SQL Server, para operação.

Consulte o [CHANGELOG.md](CHANGELOG.md) para o histórico de versões, a [lógica das verificações e o mapeamento de views](LOGICA_VERIFICACOES_HORARIO_SQL.md) para as regras e o [PADRAO_VISUAL.md](PADRAO_VISUAL.md) para o padrão de interface compartilhado com os projetos da PUCPR.

## Como iniciar

A aplicação roda como um servidor local e é usada pelo navegador em `http://127.0.0.1:8080`. Mantenha a janela do terminal aberta durante o uso. Para usar outra porta, informe `--port 8090`. As portas 3000 e 3001 ficam reservadas para outros projetos.

### Executável

Copie `EventosAvulsos.exe` para uma pasta em que seu usuário possa gravar arquivos e abra-o com dois cliques. O navegador abre automaticamente. Python, as bibliotecas, a interface e a consulta SQL padrão estão incluídos no executável.

Coloque junto ao executável a pasta `1. LETIVA` e, se for usar, a pasta histórica configurada. Na primeira execução, a configuração padrão é usada. Para personalizar, crie `config/config.json` a partir de `config/config.example.json`. Os relatórios são gravados em `resultados`. Para usar SQL Server, instale o [Microsoft ODBC Driver 18 para SQL Server](https://learn.microsoft.com/pt-br/sql/connect/odbc/download-odbc-driver-for-sql-server).

### Código-fonte

1. Instale Python 3.11 ou superior e marque **Add Python to PATH**.
2. Na pasta `desenvolvimento`, crie um ambiente virtual em `.venv` e execute `pip install -r requirements.txt`.
3. Copie `config/config.example.json` para `config/config.json` e ajuste os campos necessários. O `config.json` é pessoal e não é versionado.
4. Abra `iniciar_web.cmd` na raiz ou execute `python -m app.web --open` na pasta `desenvolvimento`.

### Gerar o executável

Na pasta `desenvolvimento`, execute:

```powershell
python -m PyInstaller --noconfirm --onefile --name EventosAvulsos `
  --add-data "../config/config.example.json;config" `
  --add-data "../frontend;frontend" `
  --add-data "../assets/logoPUCPRBranca.png;assets" `
  --add-data "../assets/favicon.png;assets" `
  --add-data "../dados/atividade_do_docente.sql;dados" `
  --add-data "../dados/pos_graduacao.sql;dados" `
  main.py
```

O arquivo é criado em `desenvolvimento/dist`. Copie-o para a raiz do projeto ou para a pasta de distribuição. As pastas `build` e `dist` não são versionadas.

## Uso

No menu lateral, use **Verificação** para configurar e iniciar o processamento, **Acompanhamento** para consultar o progresso e os logs, **Relatórios** para baixar as planilhas da última execução e **Pastas do projeto** para abrir os diretórios da automação.

1. Escolha o **Perfil de template** e use **Conferir solicitações** para ver a quantidade de planilhas e o mapeamento das colunas do primeiro arquivo.
2. Em **Fonte da agenda docente**, escolha **Excel** ou **SQL Server**.
3. No modo Excel, clique em **Selecionar arquivo** ou cole o caminho da base. A planilha precisa ter as colunas `MATRICULA_ADP`, `DATA`, `HORARIO_INICIO HR Relogio`, `HORARIO_FIM HR Relogio`, `TIPO_ATIVIDADE` e `DISCIPLINA_ATIVIDADE_NOME`. Informe a cobertura da exportação, incluindo os dias vizinhos usados na interjornada, e clique em **Validar base**.
4. No modo SQL Server, informe o **E-mail corporativo** e clique em **Testar conexão e consultas**. Para verificar também as aulas de pós-graduação, informe o início e o fim em **Aulas de pós-graduação**, com até 366 dias.
5. Clique em **Executar verificação** e acompanhe a execução.

As pastas de entrada são definidas em `input_directory` e `source_folders` no `config/config.json`. Somente as planilhas `.xlsx` e `.xlsm` no primeiro nível de cada pasta são lidas. Uma pasta habilitada sem planilhas fica registrada no log, sem gerar pendência. Quando uma célula do template contém fórmula, é usado o valor calculado salvo pelo Excel.

## Relatórios

O relatório principal é salvo em `resultados/irregularidades_let_ev.xlsx`. A aba **Letivas** traz uma linha por solicitação. Quando o período da pós-graduação é informado, a aba **Pós-graduação** traz uma linha por aula do período, com professor, estabelecimento, escola, curso, turma, disciplina e modalidade. As duas abas trazem:

- **Resultado da verificação**: `Conflito`, `Sem conflito` ou `Não verificado`. Reúne os conflitos com a agenda docente, com as solicitações letivas e com as aulas de pós-graduação, inclusive entre linhas da mesma aba.
- **Validação intrajornada** e **Validação interjornada**.

O arquivo `resultados/detalhes_irregularidades_EV.xlsx` contém **Resumo**, **Pendências**, **Arquivos processados**, **Rastreabilidade** e, quando houver ocorrências, **Detalhamento de conflitos**. A aba **Pendências** também lista os docentes com atividade sem data válida na agenda, porque essas atividades impedem conclusões sobre o docente.

Antes de cada substituição, as versões anteriores são copiadas para `resultados/versionamento`. São mantidas as cópias mais recentes de cada relatório, conforme `versionamento_manter` no `config.json` (padrão: 20). As mais antigas são removidas automaticamente.

## Agenda via SQL Server

Na interface web, o driver ODBC 18 usa o login interativo Microsoft Entra com o e-mail informado e pode solicitar autenticação multifator. A conta precisa ter permissão de leitura no banco e nas views. A conexão ativa é reaproveitada em testes e execuções com a mesma conta, servidor e banco.

Preencha a seção `sql_server` em `config/config.json`:

```json
{
  "server": "servidor.database.windows.net",
  "database": "nome_do_banco",
  "authentication": "entra",
  "email": "",
  "query_files": ["dados/atividade_do_docente.sql"],
  "pos_graduacao_file": "dados/pos_graduacao.sql"
}
```

A interface web sempre usa `entra` com o e-mail digitado na tela. Os campos `authentication` e `email` valem para a linha de comando:

- `entra`: login Microsoft Entra com o e-mail informado em `email`.
- `windows`: autenticação integrada do Windows. O Azure SQL Database (`*.database.windows.net`) não aceita essa opção e retorna o erro 40607.
- `sql`: usuário e senha do banco, lidos das variáveis de ambiente `EVENTOS_SQL_USER` e `EVENTOS_SQL_PASSWORD`.

A conexão é criptografada e exige um certificado confiável. Não inclua credenciais no `config.json`.

Cada arquivo de `query_files` contém uma consulta com o cabeçalho `-- consulta: nome_unico` e um `SELECT` com os aliases `matricula`, `data`, `inicio`, `fim`, `tipo` e `descricao`. - `query_files` lista as fontes da agenda docente. Hoje: [`dados/atividade_do_docente.sql`](../dados/atividade_do_docente.sql), da view `[ANALYTICS_AT].[Relatório de Atividades do Docente]`.
- `pos_graduacao_file` indica a consulta das aulas de pós-graduação: [`dados/pos_graduacao.sql`](../dados/pos_graduacao.sql), da view `[DM_GPCA].[VW_PAGAMENTO_PROFESSORES_GPCA]`. Nos dias das letivas, as aulas entram na comparação. Com o período informado, as aulas do período também formam a aba **Pós-graduação**. Colunas além dos seis aliases aparecem somente nessa aba. Não repita esse arquivo em `query_files`.

Para acrescentar uma fonte, salve outra consulta em um arquivo `.sql` na pasta `dados` e adicione o caminho à lista. Os arquivos são relidos a cada teste ou execução. Todas as consultas precisam funcionar para que a agenda seja considerada completa.

A aplicação filtra a agenda pela matrícula e pelos dias necessários, incluindo os vizinhos. Cada fonte é consultada uma vez por janela de até 31 dias. Até 500 docentes, o filtro de matrícula é aplicado no servidor. Acima disso, a janela é lida inteira por data e as matrículas são filtradas na aplicação, porque cada consulta custa uma leitura completa da view, qualquer que seja o número de docentes.

## Linha de comando

Na pasta `desenvolvimento`:

```powershell
python -m app.cli --entrada .. --saida ../resultados --fonte sql
python -m app.cli --entrada .. --saida ../resultados --fonte sql --pos-inicio 01/12/2026 --pos-fim 31/12/2026
python -m app.cli --entrada .. --saida ../resultados --fonte excel --arquivo-dw ../dados/base_dw.xlsx --cobertura-inicio 01/11/2026 --cobertura-fim 30/11/2026
```

## Descansos entre jornadas

Além dos conflitos, o relatório calcula duas validações para cada solicitação válida, usando os horários da agenda e das solicitações do mesmo docente:

- **Intrajornada:** jornada abaixo de 5h dispensa pausa; de 5h a menos de 7h requer pausa mínima de 15 minutos; de 7h até 8h, inclusive, requer pausa mínima de 1h; acima de 8h é marcada como não conforme.
- **Interjornada:** são exigidas 11h entre o término da última atividade de um dia e o início da primeira atividade do dia seguinte.

## Demonstração e testes

Na pasta `desenvolvimento`, execute `python exemplos/gerar_dados_ficticios.py` para criar dados em `exemplos/dados_ficticios`. Execute os testes com `python -m pytest`.
