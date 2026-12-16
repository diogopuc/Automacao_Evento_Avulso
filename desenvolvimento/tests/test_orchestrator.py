import logging
from contextlib import nullcontext
from datetime import date, time, timedelta

import pytest
from openpyxl import Workbook, load_workbook

from app.models import CancellationToken, Coverage, DwActivity, Profile
from app.orchestrator import Processor


@pytest.fixture(autouse=True)
def fake_sql_connection(monkeypatch):
    monkeypatch.setattr("app.orchestrator.sql_connection", lambda _settings: nullcontext(object()))


@pytest.mark.parametrize("source", ["excel", "sql", "sql_failure"])
def test_complete_run_reports_conflicts_and_traceability(tmp_path, monkeypatch, source):
    folder = tmp_path / "1. LETIVA"
    folder.mkdir()
    workbook = Workbook()
    sheet = workbook.active
    sheet.append(["Matrícula", "Data", "Início", "Término"])
    sheet.append(["123", date(2026, 11, 17), time(8), time(10)])
    sheet.append(["123", date(2026, 11, 17), time(9), time(11)])
    sheet.append(["456", date(2026, 11, 17), time(9), time(11)])
    workbook.save(folder / "eventos.xlsx")
    base = tmp_path / "base.xlsx"
    workbook = Workbook()
    workbook.active.append(["MATRICULA_ADP", "DATA", "HORARIO_INICIO HR Relogio", "HORARIO_FIM HR Relogio", "TIPO_ATIVIDADE", "DISCIPLINA_ATIVIDADE_NOME"])
    workbook.save(base)
    profile = Profile("p", "Teste", [], 1, 2, {
        "matricula": {"column": "A", "aliases": ["Matrícula"]},
        "data": {"column": "B", "aliases": ["Data"]},
        "inicio": {"column": "C", "aliases": ["Início"]},
        "fim": {"column": "D", "aliases": ["Término"]},
    })
    processor = Processor({"source_folders": [{"name": "1. LETIVA", "enabled": True}]}, logging.getLogger("test"))
    def read_sql(_settings, keys, _token, _progress, _connection=None):
        day = date(2026, 11, 17)
        assert keys == {(teacher, day + timedelta(days=offset)) for teacher in ("123", "456") for offset in (-1, 0, 1)}
        if source == "sql_failure":
            raise RuntimeError("view indisponível")
        return []

    monkeypatch.setattr("app.orchestrator.load_sql_activities", read_sql)
    if source == "excel":
        result = processor.run(tmp_path, tmp_path / "saida", profile, base, Coverage(True, date(2026, 11, 16), date(2026, 11, 18)), CancellationToken())
    else:
        result = processor.run(tmp_path, tmp_path / "saida", profile, None, None, CancellationToken(), source="sql")
    assert processor.last_summary.conflicts == 2
    assert processor.last_summary.no_conflicts == (0 if source == "sql_failure" else 1)
    assert processor.last_summary.not_verified == (1 if source == "sql_failure" else 0)
    assert processor.last_summary.rest_not_verified == (3 if source == "sql_failure" else 0)
    principal = load_workbook(result, data_only=True)
    assert principal.sheetnames == ["Letivas"]
    principal.close()
    report = load_workbook(result.parent / "detalhes_irregularidades_EV.xlsx", data_only=True)
    assert report["Rastreabilidade"].max_row == 4
    if source == "sql_failure":
        assert "view indisponível" in report["Pendências"]["C2"].value
    assert report["Detalhamento de conflitos"].max_row == 3
    assert report["Rastreabilidade"]["D2"].value == 2
    report.close()


def test_empty_folder_is_not_a_pending_issue_and_undated_agenda_is_reported(tmp_path, monkeypatch):
    folder = tmp_path / "1. LETIVA"
    folder.mkdir()
    (tmp_path / "3. LETIVA - Anterior").mkdir()
    workbook = Workbook()
    workbook.active.append(["Matrícula", "Data", "Início", "Término"])
    workbook.active.append(["123", date(2026, 11, 17), time(8), time(9)])
    workbook.active.append(["456", date(2026, 11, 17), time(8), time(9)])
    workbook.save(folder / "eventos.xlsx")
    profile = Profile("p", "Teste", [], 1, 2, {
        "matricula": {"column": "A"}, "data": {"column": "B"}, "inicio": {"column": "C"}, "fim": {"column": "D"},
    })
    config = {"source_folders": [{"name": "1. LETIVA"}, {"name": "3. LETIVA - Anterior"}]}
    monkeypatch.setattr("app.orchestrator.load_sql_activities", lambda *_: [DwActivity("456", None, None, None, None, None, ("Data vazia",))])
    processor = Processor(config, logging.getLogger("test"))
    result = processor.run(tmp_path, tmp_path / "saida", profile, None, None, CancellationToken(), source="sql")
    assert processor.last_summary.no_conflicts == 1
    report = load_workbook(result.parent / "detalhes_irregularidades_EV.xlsx", data_only=True)
    pending = [row for row in report["Pendências"].iter_rows(min_row=2, values_only=True)]
    report.close()
    assert pending == [("Agenda sem data", "456", "A agenda tem atividade sem data válida para o docente; as verificações dele ficaram como Não verificado. Corrija a data na fonte da agenda.")]


@pytest.mark.parametrize("keep", [0, "5", True])
def test_invalid_version_retention_is_rejected(tmp_path, keep):
    processor = Processor({"versionamento_manter": keep}, logging.getLogger("test"))
    with pytest.raises(ValueError, match="versionamento_manter"):
        processor.run(tmp_path, tmp_path / "saida", None, None, None, CancellationToken(), source="sql")


def test_removed_letivas_mode_is_rejected(tmp_path):
    with pytest.raises(ValueError, match="Excel ou SQL Server"):
        Processor({}, logging.getLogger("test")).run(tmp_path, tmp_path / "saida", None, None, None, CancellationToken(), source="letivas")


def test_postgraduate_classes_get_their_own_sheet_and_are_checked_against_everything(tmp_path, monkeypatch):
    folder = tmp_path / "1. LETIVA"
    folder.mkdir()
    day = date(2026, 12, 9)
    workbook = Workbook()
    workbook.active.append(["Matrícula", "Data", "Início", "Término"])
    workbook.active.append(["000123", day, time(19), time(20)])
    workbook.save(folder / "eventos.xlsx")
    profile = Profile("p", "Teste", [], 1, 2, {
        "matricula": {"column": "A"}, "data": {"column": "B"}, "inicio": {"column": "C"}, "fim": {"column": "D"},
    })

    def pos_row(teacher, when, start, end, discipline):
        return {"matricula": teacher, "data": when, "inicio": start, "fim": end, "tipo": "Pós-graduação - Presencial",
                "descricao": discipline, "Professor": "Docente", "Disciplina": discipline}

    rows = [
        pos_row("123", day, time(18, 30), time(19, 30), "Conflita com a letiva"),
        pos_row("123", day, time(18, 30), time(19, 30), "Conflita com a letiva"),  # linha repetida pela view
        pos_row("777", day, time(8), time(10), "Aula A"),
        pos_row("777", day, time(9), time(11), "Aula B sobreposta"),
        pos_row("888", day, time(14), time(15), "Igual à agenda"),
        pos_row("999", day, time(21), time(22), "Livre"),
    ]
    requested = {}

    def read_activities(_settings, keys, _token, _progress, _connection=None):
        requested["keys"] = keys
        return [
            DwActivity("888", day, time(14), time(15), "Pós", "Cópia na agenda", source="atividades_docente"),
            DwActivity("999", day + timedelta(days=1), time(5), time(6), "Aula", "Cedo", source="atividades_docente"),
            DwActivity("000123", day + timedelta(days=1), time(6), time(7), "Pós-graduação", "Fora do período", source="pos_graduacao"),
        ]

    monkeypatch.setattr("app.orchestrator.load_sql_period", lambda _s, start, end, *_: rows if (start, end) == (day, day) else [])
    monkeypatch.setattr("app.orchestrator.load_sql_activities", read_activities)
    monkeypatch.setattr("app.orchestrator.pos_query", lambda _settings: type("Q", (), {"name": "pos_graduacao"})())
    processor = Processor({"source_folders": [{"name": "1. LETIVA"}]}, logging.getLogger("test"))
    result = processor.run(tmp_path, tmp_path / "saida", profile, None, None, CancellationToken(), source="sql", pos_period=(day, day))

    assert ("000123", day) in requested["keys"] and ("777", day + timedelta(days=1)) in requested["keys"]
    summary = processor.last_summary
    assert (summary.letivas, summary.conflicts) == (1, 1)
    assert (summary.pos_aulas, summary.pos_conflicts, summary.pos_no_conflicts) == (5, 3, 2)
    assert summary.pos_inter_irregular == 2
    assert summary.inter_irregular == 1
    workbook = load_workbook(result, data_only=True)
    assert workbook.sheetnames == ["Letivas", "Pós-graduação"]
    columns, *letivas = workbook["Letivas"].values
    message = letivas[0][columns.index("Resultado da verificação")]
    assert message.startswith("Conflito com aula de pós-graduação em 09/12/2026, das 18:30 às 19:30 - Conflita com a letiva.")
    columns, *pos = workbook["Pós-graduação"].values
    assert columns[:4] == ("Matrícula", "Professor", "Disciplina", "Data")
    results = {row[columns.index("Disciplina")]: row[columns.index("Resultado da verificação")] for row in pos}
    assert results["Conflita com a letiva"].startswith("Conflito com outra solicitação avulsa")
    assert "Aula de pós-graduação" not in results["Conflita com a letiva"]
    assert results["Aula A"].startswith("Conflito com aula de pós-graduação em 09/12/2026, das 09:00 às 11:00 - Aula B sobreposta.")
    assert results["Aula B sobreposta"].startswith("Conflito com aula de pós-graduação")
    assert results["Igual à agenda"] == "Sem conflito."
    assert results["Livre"] == "Sem conflito."
    inter = {row[columns.index("Disciplina")]: row[columns.index("Validação interjornada")] for row in pos}
    assert inter["Livre"].startswith("Não conforme")
    assert inter["Conflita com a letiva"].startswith("Não conforme")
    workbook.close()
    report = load_workbook(result.parent / "detalhes_irregularidades_EV.xlsx", data_only=True)
    resumo = {row[0]: row[1] for row in report["Resumo"].values}
    assert resumo["Aulas de pós com conflito"] == 3
    assert report["Rastreabilidade"].max_row == 1 + 1 + 5
    report.close()


def test_postgraduate_period_requires_sql(tmp_path):
    with pytest.raises(ValueError, match="somente com a fonte SQL Server"):
        Processor({}, logging.getLogger("test")).run(
            tmp_path, tmp_path / "saida", None, tmp_path / "base.xlsx", None, CancellationToken(),
            source="excel", pos_period=(date(2026, 12, 1), date(2026, 12, 31)),
        )
