# Eventos Avulsos

Aplicação desktop para consolidar solicitações letivas de Eventos Avulsos e verificar conflitos e descansos com a agenda docente. A fonte da agenda pode ser uma planilha Excel local para testes ou views consultadas diretamente no SQL Server.

Consulte [CHANGELOG.md](CHANGELOG.md) para o histórico de versões e [PADRAO_VISUAL.md](PADRAO_VISUAL.md) para o padrão de interface compartilhado com os projetos da PUCPR.

## Instalação no Windows

### Interface web local

No menu lateral, use **Verificação** para configurar e iniciar o processamento, **Acompanhamento** para consultar o progresso e os logs, **Relatórios** para baixar as planilhas da última execução salva e **Pastas do projeto** para consultar e abrir os diretórios da automação.

Com Python 3.11+ e as dependências de `desenvolvimento/requirements.txt` instaladas, abra `iniciar_web.cmd` na raiz. O navegador abre em `http://127.0.0.1:8080`. Mantenha o terminal aberto durante o uso. Para trocar a porta, execute `.\iniciar_web.cmd --port 8090`. As portas 3000 e 3001 são reservadas para outros projetos.

Também é possível iniciar pela pasta `desenvolvimento` com `python -m app.web --port 8080 --open`. O servidor aceita conexões do próprio computador. A página usa os diretórios cadastrados no `config/config.json` e permite escolher Excel ou SQL Server, acompanhar ou cancelar a execução e baixar os relatórios. Use **Conferir solicitações** para ver a quantidade de planilhas e a prévia do mapeamento do primeiro arquivo. No modo Excel, clique em **Selecionar arquivo** para escolher a planilha no Explorador ou cole o caminho no campo. Para SQL Server, configure o banco e as consultas como descrito abaixo.

### Executável para usuários

Copie `EventosAvulsos.exe` para uma pasta em que seu usuário possa gravar arquivos e abra-o com dois cliques. Python e as bibliotecas do aplicativo estão incluídos. Para usar SQL Server, o Windows também precisa do [Microsoft ODBC Driver 18 para SQL Server](https://learn.microsoft.com/pt-br/sql/connect/odbc/download-odbc-driver-for-sql-server). Coloque a pasta `1. LETIVA` junto ao executável ou selecione o diretório na tela. Para testar com Excel, coloque a base em `dados/base_dw.xlsx` ou selecione o arquivo na tela. A configuração fica em `config/config.json` e os relatórios em `resultados`.

### Execução pelo código-fonte

1. Instale Python 3.11+ e marque **Add Python to PATH**.
2. No PowerShell, na pasta `desenvolvimento`, crie e ative um ambiente virtual e execute `pip install -r requirements.txt`.
3. Ajuste `config/config.json`, se necessário, usando `config/config.example.json` como referência.
4. Selecione uma fonte para a agenda conforme as instruções de uso.
5. Na pasta `desenvolvimento`, execute `python main.py`.

Para gerar novamente o executável em Windows, execute na pasta `desenvolvimento`: `python -m PyInstaller --noconfirm --onefile --windowed --name EventosAvulsos --add-data "../config/config.example.json;." main.py`. O arquivo será criado em `desenvolvimento/dist` e deverá ser copiado para a raiz do projeto.

## Uso

1. Selecione o diretório que contém `1. LETIVA` e, se aplicável, a pasta histórica letiva configurada.
2. Escolha o perfil e use **Prévia do mapeamento** para confirmar a aba reconhecida.
3. Em **Fonte da agenda**, escolha **Excel (testes)** ou **SQL Server (operação)**.
4. No modo Excel, selecione a base exportada e clique em **Validar base**. A planilha precisa ter as colunas `MATRICULA_ADP`, `DATA`, `HORARIO_INICIO HR Relogio`, `HORARIO_FIM HR Relogio`, `TIPO_ATIVIDADE` e `DISCIPLINA_ATIVIDADE_NOME`. Informe a cobertura confirmada, incluindo os dias vizinhos para interjornada. No modo SQL, configure o banco e as consultas conforme a seção abaixo e clique em **Testar conexão e consultas**.
5. Clique em **Executar**.

O relatório principal é salvo em `resultados/irregularidades_let_ev.xlsx` e contém somente a aba `Letivas`. As demais informações ficam em `resultados/detalhes_irregularidades_EV.xlsx`. Antes de cada substituição, as versões anteriores são copiadas para `resultados/versionamento`.

A aba **Letivas** traz o resultado por registro: `Conflito`, `Sem conflito` ou `Não verificado`. Os detalhes de cada conflito ficam na aba **Detalhamento de conflitos** quando houver ocorrências.

A aba **Rastreabilidade** relaciona o identificador de cada registro ao arquivo, à aba e à linha de origem. Solicitações avulsas sobrepostas também são apontadas como conflitos.

Na interface web, escolha **Excel** ou **SQL Server** como fonte da agenda. Cada execução compara as letivas entre si e com a agenda docente. A coluna **Resultado da verificação** da aba **Letivas** reúne as ocorrências de ambas as origens, inclusive quando uma solicitação apresenta os dois tipos de conflito. A comparação usa matrícula, data e sobreposição de horários, incluindo linhas da mesma planilha e de arquivos diferentes. Horários consecutivos ficam fora da regra de conflito.

## Agenda via SQL Server

Consulte a [lógica de verificações de horário e o mapeamento de views](LOGICA_VERIFICACOES_HORARIO_SQL.md) para cadastrar uma nova fonte da agenda.

Na interface web, selecione **SQL Server**, informe o **E-mail corporativo** e clique em **Testar conexão e consultas** ou **Executar verificação**. O driver ODBC 18 usa o login interativo Microsoft Entra no Windows e pode solicitar autenticação multifator. A conta precisa ter acesso ao banco e às views. A conexão ativa é reaproveitada em testes e execuções com a mesma conta, servidor e banco. Uma nova autenticação pode ser solicitada após desconexão ou reinício.

Use uma conta com acesso de leitura às views da agenda. Preencha a seção `sql_server` em `config/config.json`, mantendo as demais configurações.

```json
{
  "server": "servidor.exemplo",
  "database": "nome_do_banco",
  "authentication": "windows",
  "query_files": ["dados/atividade_do_docente.sql"]
}
```

Use `windows` para autenticação integrada. Para usuário e senha do banco, use `sql` e disponibilize `EVENTOS_SQL_USER` e `EVENTOS_SQL_PASSWORD` no ambiente do processo que inicia o aplicativo. A conexão é criptografada e exige um certificado confiável no Windows. As credenciais não devem ser incluídas em `config.json`.

O arquivo [`dados/atividade_do_docente.sql`](../dados/atividade_do_docente.sql) usa a view `[ANALYTICS_AT].[Relatório de Atividades do Docente]`. Cada arquivo inicia a consulta com `-- consulta: nome_unico` e contém um `SELECT` com os aliases `matricula`, `data`, `inicio`, `fim`, `tipo` e `descricao`. Use `NULL AS tipo` ou `NULL AS descricao` quando necessário. A data deve ter tipo SQL `date` ou `datetime`.

Para acrescentar uma fonte complementar, salve sua consulta em outro arquivo `.sql` na pasta `dados`, dê a ela um nome único no cabeçalho e adicione o caminho à lista `sql_server.query_files`. O aplicativo relê os arquivos a cada teste ou execução, aplica automaticamente os filtros de matrícula e data e inclui os dias vizinhos. Todas as consultas cadastradas precisam funcionar para que a agenda seja considerada completa.

Por linha de comando, use `python -m app.cli --entrada .. --saida ../resultados --fonte sql` a partir de `desenvolvimento`.

## Descansos entre jornadas

Além dos conflitos com a base, o relatório calcula duas validações para cada solicitação válida, usando os horários da base e dos Eventos Avulsos do mesmo professor:

- **Intrajornada:** jornada de 5h a menos de 7h requer pausa mínima de 15 minutos; jornada de 7h até 8h requer pausa mínima de 1h; jornada acima de 8h é marcada como não conforme.
- **Interjornada:** são exigidas 11h entre o término da última atividade de um dia e o início da primeira atividade do dia seguinte.

Os resultados ficam nas colunas **Validação intrajornada** e **Validação interjornada** da aba **Letivas**.

## Demonstração e testes

Execute `python exemplos/gerar_dados_ficticios.py` e escolha `exemplos/dados_ficticios` como entrada. Execute os testes com `pytest`.
