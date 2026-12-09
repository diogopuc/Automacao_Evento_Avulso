import logging
from datetime import date, time, timedelta

import pytest
from openpyxl import Workbook, load_workbook

from app.models import CancellationToken, Coverage, Profile
from app.orchestrator import Processor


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
    def read_sql(_settings, keys, _token, _progress):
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
