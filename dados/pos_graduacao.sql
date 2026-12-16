-- Pós-graduação: aulas da view de pagamento de professores do GPCA.
-- A consulta tem dois usos:
--   1. As aulas do período informado na tela formam a aba "Pós-graduação" do relatório,
--      verificadas entre si, com as letivas e com a agenda (atividade_do_docente.sql).
--   2. Nos dias das letivas, as aulas entram na comparação como atividades do docente.
-- Mantenha os seis aliases do contrato e o período sem recorte fixo: a automação aplica
-- os filtros de matrícula e data. As demais colunas aparecem somente na aba "Pós-graduação".
-- A coluna data deve retornar um valor SQL date ou datetime.

-- consulta: pos_graduacao
SELECT
    [MATR_FUNC] AS [matricula],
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
    ) AS [descricao],
    [NOME_PROF] AS [Professor],
    [ESTABELECIMENTO] AS [Estabelecimento],
    [ESCOLA] AS [Escola],
    [CRSO_NOME] AS [Curso],
    [NOME_TURMA] AS [Turma],
    [NOME_DISC] AS [Disciplina],
    [MODALIDADE_AULA] AS [Modalidade da aula]
FROM [DM_GPCA].[VW_PAGAMENTO_PROFESSORES_GPCA]
CROSS APPLY (VALUES (NULLIF(LTRIM(RTRIM(CONVERT(nvarchar(100), [DATA_AULA], 126))), N'')))
    AS [origem] ([data_texto]);
