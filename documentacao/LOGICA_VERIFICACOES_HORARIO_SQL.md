# Verificações de horário com o SQL Server

Use este guia para incluir uma view da agenda docente e mapear as colunas que alimentam as verificações de Eventos Avulsos. O SQL Server fornece as atividades da agenda. A automação cruza essas atividades com as solicitações letivas e calcula as regras de horário.

## 1. Contrato de cada consulta

Salve uma consulta por arquivo `.sql` em `dados/`. Use um cabeçalho `-- consulta: nome_unico`, um único comando `SELECT` e os seis aliases abaixo. Use nomes de consulta diferentes entre os arquivos. A aplicação inclui o SELECT como uma subconsulta e passa os filtros por parâmetros. Mantenha o período sem recorte fixo e deixe `GO`, `INTO`, parâmetros manuais, CTE inicial e `ORDER BY` externo fora do arquivo. Use uma linha por atividade e por dia de realização.

| Alias | Coluna a identificar em cada view | Tipo e significado | Origem em `atividade_do_docente.sql` |
| --- | --- | --- | --- |
| `matricula` | Identificador do docente | Matrícula comparável à das letivas. Preserve o identificador de origem. | `MATRICULA_ADP` |
| `data` | Dia em que a atividade ocorre | SQL `date` ou `datetime`. Use a data efetiva da atividade. | `DATA`, convertida para `date` |
| `inicio` | Horário de início | Preferencialmente SQL `time` ou texto no formato `HH:mm:ss`, no horário local da agenda. | `HORARIO_INICIO HR Relogio` |
| `fim` | Horário de término | Mesmo padrão de `inicio`. Deve ser posterior ao início no mesmo dia. | `HORARIO_FIM HR Relogio` |
| `tipo` | Classificação da atividade | Texto para o relatório. Use `NULL AS [tipo]` se a view não tiver esse campo. | `TIPO_ATIVIDADE` |
| `descricao` | Nome da disciplina ou da atividade | Texto para o relatório. Use `NULL AS [descricao]` se a view não tiver esse campo. | `DISCIPLINA_ATIVIDADE_NOME` |

### Fonte de pós-graduação

A consulta [`pos_graduacao.sql`](../dados/pos_graduacao.sql), cadastrada em `sql_server.pos_graduacao_file`, usa a view `[DM_GPCA].[VW_PAGAMENTO_PROFESSORES_GPCA]`, com uma linha por aula. Além dos seis aliases, ela retorna colunas para a aba **Pós-graduação**: professor, estabelecimento, escola, curso, turma, disciplina e modalidade.

| Alias | Origem em `pos_graduacao.sql` |
| --- | --- |
| `matricula` | `MATR_FUNC`, comparável à `MATRICULA_ADP` e às matrículas das letivas |
| `data` | `DATA_AULA`, convertida para `date` |
| `inicio` | `HORA_INICIO_AULA` |
| `fim` | `HORA_FIM_AULA` |
| `tipo` | `Pós-graduação`, seguido de `MODALIDADE_AULA` quando informada |
| `descricao` | `NOME_DISC`, com `NOME_TURMA` e `CRSO_NOME` quando informados |

As aulas de pós-graduação são verificadas como as letivas:

1. Com o período informado na tela, todas as aulas do período são lidas, sem filtro de matrícula, e formam a aba **Pós-graduação**. Linhas idênticas nos seis aliases contam como uma aula.
2. A agenda é consultada para as letivas e para as aulas do período, incluindo os dias vizinhos. Nesses dias, as aulas de pós fora do período também participam da comparação, mas não aparecem na aba.
3. Cada aula é comparada com as outras aulas de pós, com as letivas e com a agenda docente, pela mesma regra de sobreposição. Recebe também as validações de intrajornada e interjornada, calculadas sobre todas as atividades do docente.
4. Uma atividade da agenda com a mesma matrícula, data, início e fim de uma aula de pós é tratada como a mesma aula, listada pelas duas fontes, e não gera conflito.
5. Matrículas numéricas da pós que diferem das letivas apenas por zeros à esquerda recebem a grafia da letiva.

Sem o período, as aulas de pós entram somente nas comparações dos dias das letivas.

Use datas tipadas diretamente. Para uma coluna textual, converta com `TRY_CONVERT` e o estilo que corresponde ao formato de origem. A consulta atual trata ISO, `AAAAMMDD` e `DD/MM/AAAA`. Preserve datas vazias ou inválidas como `NULL` para que a automação consiga sinalizar a pendência. Evite substituir horários ausentes por meia-noite. Se a fonte tiver uma atividade que cruza a meia-noite, defina com o responsável pela view como ela será representada em intervalos por dia. O verificador atual trata término igual ou anterior ao início como intervalo inválido.

Para registrar a fonte, adicione o caminho a `sql_server.query_files` em `config/config.json`. Os arquivos precisam estar acessíveis com a mesma conexão configurada.

```json
{
  "query_files": [
    "dados/atividade_do_docente.sql",
    "dados/outra_atividade.sql"
  ]
}
```

Exemplo de consulta para uma view com data do tipo `date`. Substitua os nomes entre colchetes pelos campos reais da fonte.

```sql
-- consulta: outra_atividade
SELECT
    [CodigoDocente] AS [matricula],
    [DiaAtividade] AS [data],
    [HoraInicio] AS [inicio],
    [HoraFim] AS [fim],
    [Categoria] AS [tipo],
    [NomeAtividade] AS [descricao]
FROM [esquema].[NomeDaView];
```

## 2. Como as atividades são carregadas

1. A automação lê os arquivos configurados, valida a projeção de cada consulta e exige um tipo de data compatível no driver.
2. Para cada letiva válida, identifica a matrícula e a data da atividade. No perfil atual de novo template, a data corresponde a **Data Inicio - Realização**.
3. Busca a agenda dessa matrícula no dia da letiva, no dia anterior e no dia seguinte. Divide os dias solicitados em janelas de até 31 dias, com início inclusivo e fim exclusivo, e pula os intervalos sem solicitações. Cada fonte recebe um comando por janela. Com até 500 matrículas, o comando usa o filtro `matrícula IN (...)` e uma faixa fixa de datas. Com mais matrículas, usa somente a faixa de datas e a aplicação descarta as matrículas não solicitadas. O custo de cada comando é praticamente o de uma leitura completa da view: em 15/12/2026, foram cerca de 3,5 s no Relatório de Atividades do Docente e 22 s na view de pós-graduação, independentemente do número de matrículas. Os dias da janela que não foram solicitados para o docente são descartados na leitura. Não una a consulta a uma tabela de períodos: esse formato excedeu o tempo limite na view institucional. As atividades sem data dos docentes do lote também são lidas, para sinalizar a pendência.
4. Para matrículas formadas só por dígitos, a busca SQL equipara códigos com e sem zeros à esquerda, preservando no cruzamento a matrícula da letiva. A execução sinaliza ambiguidade se as solicitações trouxerem duas matrículas distintas que diferem apenas pelos zeros iniciais. Os demais códigos mantêm o conteúdo textual.
5. Reúne os resultados das fontes e elimina registros de agenda idênticos nos campos mapeados. A cobertura SQL é considerada confirmada após a leitura bem-sucedida de todas as fontes configuradas para os períodos solicitados. Por isso, verifique se cada view cobre o período operacional e inclua todas as atividades que ocupam a agenda.

## 3. Regras aplicadas

| Verificação | Entradas | Regra | Resultado |
| --- | --- | --- | --- |
| **Conflito com a agenda** | Letiva e atividade das views | Para a mesma matrícula e data, há conflito se `inicio_atividade < fim_letiva` e `fim_atividade > inicio_letiva`. | **Conflito** na letiva sobreposta. |
| **Conflito entre letivas** | Duas solicitações letivas distintas | Usa a mesma regra de sobreposição, inclusive entre linhas do mesmo arquivo. | **Conflito** nas duas solicitações. |
| **Intrajornada** | Letivas e agenda do docente no mesmo dia | Une intervalos que se sobrepõem ou se encostam. Soma a duração dos intervalos unidos e compara a maior pausa entre eles com o mínimo da faixa de jornada. | **Conforme**, **Não conforme** ou **Não verificado**. |
| **Interjornada** | Letivas e agenda do docente no dia e nos dias imediatamente vizinhos | Compara o último término do dia anterior com o primeiro início do dia da letiva. Também compara o último término do dia da letiva com o primeiro início do dia seguinte. Exige pelo menos **11 horas** em cada par de dias com atividades. | Descanso inferior a 11 horas em qualquer lado gera **Não conforme**. Sem atividade no dia vizinho coberto, aquele lado não restringe a jornada. |

Horários consecutivos, como `08:00–09:00` e `09:00–10:00`, não se sobrepõem. Para intrajornada, eles formam um único bloco sem pausa.

| Horas efetivamente trabalhadas no dia | Regra de intrajornada |
| --- | --- |
| Menos de 5h | Pausa mínima inaplicável. |
| De 5h até menos de 7h | Pelo menos uma pausa de 15 minutos. |
| De 7h até 8h, inclusive | Pelo menos uma pausa de 1 hora. |
| Acima de 8h | **Não conforme**, independentemente da pausa. |

### Dados inválidos e cobertura

- Uma letiva inválida recebe **Não verificado** com o motivo na própria linha. Se há matrícula identificada e data válida, um intervalo inválido restringe as conclusões para aquele docente e dia, incluindo a verificação de interjornada dos dias vizinhos. Sem data válida, a pendência afeta os períodos analisados daquele docente. Uma letiva sem matrícula fica pendente na própria linha.
- Atividades sem matrícula são excluídas, tanto no SQL quanto na base Excel. Uma atividade com matrícula identificada e data inválida restringe as conclusões daquele docente, em qualquer período, e o docente é listado na aba **Pendências** do relatório técnico para correção na fonte. Horários ausentes ou intervalos inválidos na agenda restringem o docente no dia correspondente.
- **Sem conflito** exige cobertura confirmada e dados suficientes. Sem cobertura, com falha em uma fonte ou com dados inválidos relevantes, a conclusão fica **Não verificado**. Conflitos internos já identificados continuam no relatório se uma consulta da agenda falhar.
- A intrajornada exige cobertura do dia da letiva. A interjornada exige cobertura do dia e dos dois dias vizinhos.

## 4. Como conferir uma nova view

| Cenário de teste | Esperado |
| --- | --- |
| Letiva `08:00–10:00` e agenda `09:00–11:00`, mesma matrícula e data | **Conflito**. |
| Letiva `08:00–09:00` e agenda `09:00–10:00`, sem outras atividades ou pendências | **Sem conflito**. |
| Jornada de 6h com maior pausa de 10 min, depois com 15 min | Intrajornada **Não conforme**, depois **Conforme**. |
| Jornada de 7h com maior pausa de 30 min, depois com 1h | Intrajornada **Não conforme**, depois **Conforme**. |
| Último término às 22h e primeira atividade do dia seguinte às 8h, depois às 9h | Interjornada **Não conforme**, depois **Conforme**. |

Na interface web, use **Testar conexão e consultas** para validar a estrutura e as permissões. Em seguida, execute a verificação com letivas de teste para conferir os horários retornados e o cruzamento. A aba **Letivas** reúne **Resultado da verificação**, **Validação intrajornada** e **Validação interjornada**. O relatório técnico registra **Detalhamento de conflitos** quando há ocorrências.

## 5. Texto para pedir o mapeamento de outra view

> Adapte a view `[esquema].[view]` para o contrato SQL de Eventos Avulsos. Gere um único SELECT em um arquivo .sql separado, com o cabeçalho `-- consulta: nome_unico` e os aliases `matricula`, `data`, `inicio`, `fim`, `tipo` e `descricao`. Use a matrícula do docente, a data efetiva da atividade como SQL date ou datetime e os horários de relógio de início e término. Preserve dados ausentes como NULL. Identifique os campos de origem escolhidos e informe qualquer dúvida sobre o significado da coluna ou sobre atividades que cruzam a meia-noite. Mantenha o período sem recorte fixo para que a aplicação aplique os filtros e as regras deste guia.

## Referências no projeto

- [Consulta atual do Agenda Docente](../dados/atividade_do_docente.sql)
- [Leitura SQL e filtros](../desenvolvimento/app/sql_source.py)
- [Fluxo de verificação e cobertura](../desenvolvimento/app/orchestrator.py)
- [Conflitos de horário](../desenvolvimento/app/conflicts.py)
- [Intrajornada e interjornada](../desenvolvimento/app/rest_rules.py)
