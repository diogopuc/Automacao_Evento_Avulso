from datetime import date, time

from openpyxl import Workbook

from app.dw import inspect_dw_export, load_dw_export
from app.models import CancellationToken


def test_dw_export_is_validated_and_filtered(tmp_path):
    file = tmp_path / "base_dw.xlsx"
    workbook = Workbook()
    sheet = workbook.active
    sheet.append(["MATRICULA_ADP", "DATA", "HORARIO_INICIO HR Relogio", "HORARIO_FIM HR Relogio", "TIPO_ATIVIDADE", "DISCIPLINA_ATIVIDADE_NOME"])
    sheet.append(["000123", date(2026, 10, 28), time(8), time(8, 45), "Letiva", "Manter"])
    sheet.append(["000999", date(2026, 10, 28), time(8), time(8, 45), "Letiva", "Ignorar"])
    workbook.save(file)

    assert inspect_dw_export(file) == ("Planilha 1", 2)
    records = load_dw_export(file, CancellationToken(), wanted_keys={("000123", date(2026, 10, 28))})
    assert len(records) == 1
    assert records[0].description == "Manter"
    assert records[0].start_time == time(8)


def test_invalid_rows_only_restrict_their_own_teacher(tmp_path):
    file = tmp_path / "base.xlsx"
    workbook = Workbook()
    sheet = workbook.active
    sheet.append(["MATRICULA_ADP", "DATA", "HORARIO_INICIO HR Relogio", "HORARIO_FIM HR Relogio", "TIPO_ATIVIDADE", "DISCIPLINA_ATIVIDADE_NOME"])
    sheet.append(["000123", "inválida", time(8), time(9), "Letiva", "Aula"])
    sheet.append([None, date(2026, 10, 28), time(8), time(9), "Letiva", "Sem docente"])
    sheet.append(["000999", "inválida", time(8), time(9), "Letiva", "Outro docente"])
    sheet.append(["000456", date(2026, 10, 28), time(10), time(9), "Letiva", "Intervalo invertido"])
    workbook.save(file)
    wanted = {("000123", date(2026, 10, 28)), ("000456", date(2026, 10, 28))}
    records = load_dw_export(file, wanted_keys=wanted)
    assert [(item.matricula, item.activity_date, bool(item.issues)) for item in records] == [
        ("000123", None, True),
        ("000456", date(2026, 10, 28), True),
    ]
