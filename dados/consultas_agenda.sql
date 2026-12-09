-- Agenda Docente: a consulta abaixo usa a view institucional de atividades.
-- Cada bloco começa com "-- consulta: nome_unico" e contém um SELECT.
-- Para incluir outra fonte da agenda, duplique o bloco com outro nome.
-- Mantenha os seis aliases. Use NULL para tipo ou descricao quando necessário.
-- A automação aplica os filtros de matrícula e data ao resultado de cada bloco,
-- incluindo os dias vizinhos para interjornada. Mantenha o período sem recorte fixo.
-- A coluna data deve retornar um valor SQL date ou datetime.
-- Use SELECT e JOIN (ou UNION ALL). Evite GO, CTE no início e ORDER BY externo.

-- consulta: atividades_docente
SELECT
    [MATRICULA_ADP] AS [matricula],
    [DATA] AS [data],
    [HORARIO_INICIO HR Relogio] AS [inicio],
    [HORARIO_FIM HR Relogio] AS [fim],
    [TIPO_ATIVIDADE] AS [tipo],
    [DISCIPLINA_ATIVIDADE_NOME] AS [descricao]
FROM [ANALYTICS_AT].[Relatório de Atividades do Docente];
