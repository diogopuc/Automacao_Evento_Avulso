from datetime import date, time
from pathlib import Path
from zipfile import ZipFile

from openpyxl import Workbook
import pytest

from app.models import CancellationToken, Profile
from app.reader import read_requests


def profile() -> Profile:
    return Profile("p", "Teste", ["Solicitações"], 1, 2, {
        "matricula": {"column": "B", "aliases": ["Matrícula"]},
        "data": {"column": "F", "aliases": ["Data"]},
        "inicio": {"column": "W", "aliases": ["Início"]},
        "fim": {"column": "X", "aliases": ["Término"]},
    })


def test_reader_reads_schedule_from_configured_columns(tmp_path: Path):
    file = tmp_path / "solicitacoes.xlsx"
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Solicitações"
    headers = [""] * 24
    headers[1], headers[5], headers[22], headers[23] = "Matrícula", "Data", "Início", "Término"
    sheet.append(headers)
    row = [""] * 24
    row[1], row[5], row[22], row[23] = "000123", date(2026, 10, 28), time(8), time(9)
    sheet.append(row)
    workbook.save(file)

    records, warnings = read_requests(file, profile(), CancellationToken())

    assert not warnings
    assert records[0].matricula == "000123"
    assert records[0].start_time == time(8)
    assert not records[0].issues


def test_ambiguous_duplicate_header_is_rejected(tmp_path: Path):
    file = tmp_path / "ambiguo.xlsx"
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Solicitações"
    sheet.append(["Matrícula", "Matrícula", "", "", "", "Data"])
    workbook.save(file)
    with pytest.raises(ValueError, match="não reconheceu"):
        read_requests(file, profile(), CancellationToken())


def test_reader_uses_values_calculated_by_formulas(tmp_path: Path):
    file = tmp_path / "formulas.xlsx"
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Solicitações"
    headers = [""] * 24
    headers[1], headers[5], headers[22], headers[23] = "Matrícula", "Data", "Início", "Término"
    sheet.append(headers)
    row = [""] * 24
    row[1], row[5], row[22], row[23] = "000123", "=DATE(2026,10,28)", time(8), time(9)
    sheet.append(row)
    sheet["F2"].number_format = "DD/MM/YYYY"
    workbook.save(file)
    # O openpyxl não grava o valor calculado; simula o arquivo salvo pelo Excel.
    with ZipFile(file) as archive:
        parts = {name: archive.read(name) for name in archive.namelist()}
    sheet_xml = parts["xl/worksheets/sheet1.xml"].decode()
    assert "<f>DATE(2026,10,28)</f><v></v>" in sheet_xml
    parts["xl/worksheets/sheet1.xml"] = sheet_xml.replace("<f>DATE(2026,10,28)</f><v></v>", "<f>DATE(2026,10,28)</f><v>46323</v>").encode()
    with ZipFile(file, "w") as archive:
        for name, data in parts.items():
            archive.writestr(name, data)

    records, _ = read_requests(file, profile(), CancellationToken())

    assert records[0].activity_date == date(2026, 10, 28)
    assert not records[0].issues
