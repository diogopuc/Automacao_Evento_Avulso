from __future__ import annotations

import os
import re
import shutil
import warnings
from datetime import date, datetime, time
from pathlib import Path
from uuid import uuid4
from zipfile import ZipFile

from openpyxl import Workbook
from openpyxl.cell import WriteOnlyCell
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.table import Table, TableStyleInfo

from .models import ConflictDetail, RequestRecord, RunSummary
from .normalize import normalized_header, safe_text

HEADER = PatternFill("solid", fgColor="8A0538")
WHITE = Font(color="FFFFFF", bold=True)
RED = PatternFill("solid", fgColor="FF0000")
RESULT_TYPE = "Tipo da atividade em conflito"
RESULT_MESSAGE = "Resultado da verificação"
INTRAJORNADA = "Validação intrajornada"
INTERJORNADA = "Validação interjornada"
DEFAULT_KEEP_VERSIONS = 20


WRAP = Alignment(wrap_text=True, vertical="top")
HIGHLIGHT_FONT = Font(color="FFFFFF")
# datetime antes de date, porque datetime é subclasse de date.
NUMBER_FORMATS = ((datetime, "DD/MM/YYYY HH:MM"), (date, "DD/MM/YYYY"), (time, "HH:MM"))


def _header_cells(ws, headers: list[str]) -> list[WriteOnlyCell]:
    cells = []
    for header in headers:
        cell = WriteOnlyCell(ws, value=header)
        cell.fill = HEADER
        cell.font = WHITE
        cells.append(cell)
    return cells


def _cell(ws, value, *, wrap: bool = False, highlight: bool = False):
    """Plain values go straight to the row; a styled cell is built only when needed."""
    value = safe_text(value)
    number_format = next((pattern for kind, pattern in NUMBER_FORMATS if isinstance(value, kind)), None)
    if not wrap and number_format is None:
        return value
    cell = WriteOnlyCell(ws, value=value)
    if number_format:
        cell.number_format = number_format
    if wrap:
        cell.alignment = WRAP
    if highlight:
        cell.fill = RED
        cell.font = HIGHLIGHT_FONT
    return cell


def _write_sheet(workbook: Workbook, title: str, records: list[RequestRecord]) -> None:
    """Stream one row per record; the workbook is write-only, so rows are never kept in memory."""
    ws = workbook.create_sheet(title)
    data_headers: list[str] = []
    seen: set[str] = set()
    for record in records:
        for header in record.values:
            if header not in seen:
                seen.add(header)
                data_headers.append(header)
    headers = data_headers + [RESULT_TYPE, RESULT_MESSAGE, INTRAJORNADA, INTERJORNADA]

    def row_values(record: RequestRecord) -> list[object]:
        values = [record.values.get(header, "") for header in data_headers]
        return values + [record.result_type, record.result_message, record.intrajornada_message, record.interjornada_message]

    sample = [row_values(record) for record in records[:99]]
    for index, header in enumerate(headers):
        lengths = [len(str(header))] + [len(str(safe_text(row[index]) or "")) for row in sample]
        ws.column_dimensions[get_column_letter(index + 1)].width = min(max(max(lengths) + 2, 12), 55)
    ws.freeze_panes = "A2"
    last_column = get_column_letter(len(headers))
    if records:
        table = Table(displayName="Tabela" + re.sub(r"[^A-Za-z0-9]", "", normalized_header(title).title()), ref=f"A1:{last_column}{len(records) + 1}")
        table.tableStyleInfo = TableStyleInfo(name=None, showRowStripes=False, showColumnStripes=False)
        table._initialise_columns()
        for column, header in zip(table.tableColumns, headers):
            column.name = str(header)
        with warnings.catch_warnings():
            # Aviso fixo do modo write-only; as colunas já foram nomeadas acima.
            warnings.filterwarnings("ignore", "In write-only mode you must add table columns manually")
            ws.add_table(table)
    else:
        ws.auto_filter.ref = f"A1:{last_column}1"
    ws.append(_header_cells(ws, headers))
    data_count = len(data_headers)
    for record in records:
        values = row_values(record)
        row = [_cell(ws, value) for value in values[:data_count]]
        row.append(_cell(ws, values[data_count], wrap=True))
        for message in values[data_count + 1:]:
            row.append(_cell(ws, message, wrap=True, highlight=str(message or "").startswith(("Conflito", "Não conforme"))))
        ws.append(row)


def _summary_sheet(workbook: Workbook, summary: RunSummary) -> None:
    ws = workbook.create_sheet("Resumo")
    rows = [
        ("Identificador da execução", summary.execution_id),
        ("Início", summary.started_at),
        ("Fonte utilizada", summary.source_label),
        ("Status", summary.status),
        ("Arquivos encontrados", summary.files_found),
        ("Arquivos processados", summary.files_processed),
        ("Arquivos com erro", summary.files_with_error),
        ("Solicitações letivas", summary.letivas),
        ("Eventos com conflito", summary.conflicts),
        ("Eventos sem conflito", summary.no_conflicts),
        ("Eventos não verificados", summary.not_verified),
        ("Ocorrências de conflito", summary.conflict_occurrences),
        ("Intrajornadas não conformes", summary.intra_irregular),
        ("Interjornadas não conformes", summary.inter_irregular),
        ("Descansos não verificados", summary.rest_not_verified),
        ("Aulas de pós-graduação", summary.pos_aulas),
        ("Aulas de pós com conflito", summary.pos_conflicts),
        ("Aulas de pós sem conflito", summary.pos_no_conflicts),
        ("Aulas de pós não verificadas", summary.pos_not_verified),
        ("Intrajornadas não conformes na pós", summary.pos_intra_irregular),
        ("Interjornadas não conformes na pós", summary.pos_inter_irregular),
    ]
    ws.column_dimensions["A"].width = 32
    ws.column_dimensions["B"].width = 80
    first = WriteOnlyCell(ws, value=rows[0][0])
    first.fill = HEADER
    first.font = WHITE
    ws.append([first, rows[0][1]])
    for row in rows[1:]:
        ws.append(row)


def _simple_table(workbook: Workbook, title: str, headers: list[str], rows: list[list[object]]) -> None:
    ws = workbook.create_sheet(title)
    for index, header in enumerate(headers, 1):
        ws.column_dimensions[get_column_letter(index)].width = min(max(len(header) + 2, 16), 55)
    ws.freeze_panes = "A2"
    ws.auto_filter.ref = f"A1:{get_column_letter(len(headers))}{len(rows) + 1}"
    ws.append(_header_cells(ws, headers))
    for row in rows:
        ws.append([_cell(ws, value) for value in row])


def _check_saved(path: Path) -> None:
    """Confirm the saved file is intact before it replaces the current report.

    Checking the zip entries is enough to catch a truncated or corrupted write; opening
    the workbook would rescan every row of the large sheets.
    """
    with ZipFile(path) as archive:
        if archive.testzip() is not None or "xl/workbook.xml" not in archive.namelist():
            raise OSError(f"O relatório {path.name} não foi gravado corretamente.")


def _prune_versions(versions: Path, stem: str, keep: int) -> None:
    archives = sorted(versions.glob(f"{stem}_*.xlsx"), key=lambda path: path.name, reverse=True)
    for old in archives[keep:]:
        old.unlink(missing_ok=True)


def export_report(output_dir: Path, summary: RunSummary, records: list[RequestRecord], details: list[ConflictDetail], file_rows: list[list[object]], issues: list[list[object]], *, pos_records: list[RequestRecord] | None = None, keep_versions: int = DEFAULT_KEEP_VERSIONS) -> Path:
    output_dir.mkdir(parents=True, exist_ok=True)
    workbook = Workbook(write_only=True)
    _write_sheet(workbook, "Letivas", records)
    if pos_records is not None:
        _write_sheet(workbook, "Pós-graduação", pos_records)
    technical = Workbook(write_only=True)
    _summary_sheet(technical, summary)
    _simple_table(technical, "Pendências", ["Categoria", "Origem", "Mensagem"], issues)
    _simple_table(technical, "Arquivos processados", ["Pasta", "Arquivo", "Status", "Mensagem"], file_rows)
    _simple_table(technical, "Rastreabilidade", ["ID do registro", "Arquivo de origem", "Aba de origem", "Linha de origem"], [[record.record_id, safe_text(record.source_file), safe_text(record.source_sheet), record.source_row or None] for record in records + (pos_records or [])])
    if details:
        _simple_table(technical, "Detalhamento de conflitos", ["ID do registro", "Matrícula", "Data", "Início Evento", "Fim Evento", "Início DW", "Fim DW", "Tipo DW", "Atividade DW"], [[detail.request_id, detail.matricula, detail.activity_date, detail.event_start, detail.event_end, detail.dw_start, detail.dw_end, detail.dw_type, detail.dw_description] for detail in details])
    target = output_dir / "irregularidades_let_ev.xlsx"
    technical_target = output_dir / "detalhes_irregularidades_EV.xlsx"
    temporary = output_dir / f".irregularidades_let_ev_{uuid4().hex}.tmp.xlsx"
    technical_temporary = output_dir / f".detalhes_irregularidades_EV_{uuid4().hex}.tmp.xlsx"
    try:
        workbook.save(temporary)
        technical.save(technical_temporary)
        _check_saved(temporary)
        _check_saved(technical_temporary)
        for existing in (target, technical_target):
            if existing.exists():
                versions = output_dir / "versionamento"
                versions.mkdir(exist_ok=True)
                archive = versions / f"{existing.stem}_{datetime.now():%Y%m%d_%H%M%S}_{uuid4().hex[:8]}.xlsx"
                shutil.copy2(existing, archive)
                _prune_versions(versions, existing.stem, keep_versions)
        os.replace(technical_temporary, technical_target)
        os.replace(temporary, target)
    finally:
        temporary.unlink(missing_ok=True)
        technical_temporary.unlink(missing_ok=True)
    return target
