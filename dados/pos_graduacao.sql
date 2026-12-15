-- Pós-graduação: aulas da view de pagamento de professores do GPCA.
-- As atividades desta consulta são somadas às de atividade_do_docente.sql antes das
-- verificações de conflito, intrajornada e interjornada.
-- Mantenha os seis aliases e o período sem recorte fixo: a automação aplica os filtros
-- de matrícula e data, incluindo os dias vizinhos para interjornada.
-- A coluna data deve retornar um valor SQL date ou datetime.

-- consulta: pos_graduacao
SELECT
    [CODIGO_PROFESSOR_NO_RH] AS [matricula],
    COALESCE(
        TRY_CONVERT(date, [data_texto], 126), -- ISO, com ou sem horário
        TRY_CONVERT(date, [data_texto], 112), -- AAAAMMDD
        TRY_CONVERT(date, [data_texto], 103)  -- DD/MM/AAAA
    ) AS [data],
    [HORA_INICIO_AULA] AS [inicio],
    [HORA_FIM_AULA] AS [fim],
    CONCAT(N'Pós-graduação', N' - ' + NULLIF(LTRIM(RTRIM(CONVERT(nvarchar(200), [MODALIDADE_AULA]))), N'')) AS [tipo],
    CONCAT(
        [NOME_DISC],
        N' · Turma ' + NULLIF(LTRIM(RTRIM(CONVERT(nvarchar(200), [NOME_TURMA]))), N''),
        N' · ' + NULLIF(LTRIM(RTRIM(CONVERT(nvarchar(400), [CRSO_NOME]))), N'')
    ) AS [descricao]
FROM [DM_GPCA].[VW_PAGAMENTO_PROFESSORES_GPCA]
CROSS APPLY (VALUES (NULLIF(LTRIM(RTRIM(CONVERT(nvarchar(100), [DATA_AULA], 126))), N'')))
    AS [origem] ([data_texto]);
