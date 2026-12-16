from __future__ import annotations

import os
import re
import shutil
from datetime import date, datetime, time
from pathlib import Path
from uuid import uuid4

from openpyxl import Workbook, load_workbook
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


def _write_sheet(workbook: Workbook, title: str, records: list[RequestRecord]) -> None:
    ws = workbook.create_sheet(title)
    data_headers: list[str] = []
    for record in records:
        for header in record.values:
            if header not in data_headers:
                data_headers.append(header)
    headers = data_headers + [RESULT_TYPE, RESULT_MESSAGE, INTRAJORNADA, INTERJORNADA]
    ws.append(headers)
    for cell in ws[1]:
        cell.fill = HEADER
        cell.font = WHITE
    for record in records:
        values = [record.values.get(header, "") for header in data_headers]
        values.extend((record.result_type, record.result_message, record.intrajornada_message, record.interjornada_message))
        ws.append([safe_text(value) for value in values])
    ws.freeze_panes = "A2"
    for row in range(2, ws.max_row + 1):
        for header in (RESULT_TYPE, RESULT_MESSAGE, INTRAJORNADA, INTERJORNADA):
            ws.cell(row, headers.index(header) + 1).alignment = Alignment(wrap_text=True, vertical="top")
        for header in (RESULT_MESSAGE, INTRAJORNADA, INTERJORNADA):
            cell = ws.cell(row, headers.index(header) + 1)
            if str(cell.value or "").startswith(("Conflito", "Não conforme")):
                cell.fill = RED
                cell.font = Font(color="FFFFFF")
    for index, header in enumerate(headers, 1):
        lengths = [len(str(header))] + [len(str(ws.cell(row, index).value or "")) for row in range(2, min(ws.max_row, 100) + 1)]
        ws.column_dimensions[get_column_letter(index)].width = min(max(max(lengths) + 2, 12), 55)
    for row in ws.iter_rows(min_row=2):
        for cell in row:
            if isinstance(cell.value, datetime):
                cell.number_format = "DD/MM/YYYY HH:MM"
            elif isinstance(cell.value, date):
                cell.number_format = "DD/MM/YYYY"
            elif isinstance(cell.value, time):
                cell.number_format = "HH:MM"
    if ws.max_row > 1:
        table = Table(displayName="Tabela" + re.sub(r"[^A-Za-z0-9]", "", normalized_header(title).title()), ref=ws.dimensions)
        table.tableStyleInfo = TableStyleInfo(name=None, showRowStripes=False, showColumnStripes=False)
        ws.add_table(table)
    else:
        ws.auto_filter.ref = ws.dimensions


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
    for row in rows:
        ws.append(row)
    ws["A1"].fill = HEADER
    ws["A1"].font = WHITE
    ws.column_dimensions["A"].width = 32
    ws.column_dimensions["B"].width = 80


def _simple_table(workbook: Workbook, title: str, headers: list[str], rows: list[list[object]]) -> None:
    ws = workbook.create_sheet(title)
    ws.append(headers)
    for cell in ws[1]:
        cell.fill = HEADER
        cell.font = WHITE
    for row in rows:
        ws.append([safe_text(value) for value in row])
    ws.freeze_panes = "A2"
    ws.auto_filter.ref = ws.dimensions
    for index, header in enumerate(headers, 1):
        ws.column_dimensions[get_column_letter(index)].width = min(max(len(header) + 2, 16), 55)


def _prune_versions(versions: Path, stem: str, keep: int) -> None:
    archives = sorted(versions.glob(f"{stem}_*.xlsx"), key=lambda path: path.name, reverse=True)
    for old in archives[keep:]:
        old.unlink(missing_ok=True)


def export_report(output_dir: Path, summary: RunSummary, records: list[RequestRecord], details: list[ConflictDetail], file_rows: list[list[object]], issues: list[list[object]], *, pos_records: list[RequestRecord] | None = None, keep_versions: int = DEFAULT_KEEP_VERSIONS) -> Path:
    output_dir.mkdir(parents=True, exist_ok=True)
    workbook = Workbook()
    workbook.remove(workbook.active)
    _write_sheet(workbook, "Letivas", records)
    if pos_records is not None:
        _write_sheet(workbook, "Pós-graduação", pos_records)
    technical = Workbook()
    technical.remove(technical.active)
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
        load_workbook(temporary, read_only=True).close()
        load_workbook(technical_temporary, read_only=True).close()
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
