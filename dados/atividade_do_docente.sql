-- Agenda Docente: a consulta abaixo usa a view institucional de atividades.
-- Cada arquivo contém uma consulta com o cabeçalho "-- consulta: nome_unico".
-- Cadastre os arquivos das fontes complementares em sql_server.query_files.
-- Mantenha os seis aliases. Use NULL para tipo ou descricao quando necessário.
-- A automação aplica os filtros de matrícula e data ao resultado de cada bloco,
-- incluindo os dias vizinhos para interjornada. Mantenha o período sem recorte fixo.
-- A coluna data deve retornar um valor SQL date ou datetime.
-- Use SELECT e JOIN (ou UNION ALL). Evite GO, CTE no início e ORDER BY externo.

-- consulta: atividades_docente
SELECT
    [MATRICULA_ADP] AS [matricula],
    COALESCE(
        TRY_CONVERT(date, [data_texto], 126), -- ISO, com ou sem horário
        TRY_CONVERT(date, [data_texto], 112), -- AAAAMMDD
        TRY_CONVERT(date, [data_texto], 103)  -- DD/MM/AAAA
    ) AS [data],
    [HORARIO_INICIO HR Relogio] AS [inicio],
    [HORARIO_FIM HR Relogio] AS [fim],
    [TIPO_ATIVIDADE] AS [tipo],
    [DISCIPLINA_ATIVIDADE_NOME] AS [descricao]
FROM [ANALYTICS_AT].[Relatório de Atividades do Docente]
CROSS APPLY (VALUES (NULLIF(LTRIM(RTRIM(CONVERT(nvarchar(100), [DATA], 126))), N'')))
    AS [origem] ([data_texto]);
