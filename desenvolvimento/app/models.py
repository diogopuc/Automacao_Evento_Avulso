from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, time
from threading import Event
from typing import Any


@dataclass(frozen=True)
class SourceFolder:
    name: str
    enabled: bool = True


@dataclass
class Profile:
    id: str
    name: str
    sheet_names: list[str]
    header_row: int
    first_data_row: int
    fields: dict[str, dict[str, Any]]


@dataclass
class RequestRecord:
    values: dict[str, Any]
    matricula: str | None
    activity_date: date | None
    start_time: time | None
    end_time: time | None
    record_id: str
    source_file: str = ""
    source_sheet: str = ""
    source_row: int = 0
    issues: list[str] = field(default_factory=list)
    result_type: str = ""
    result_message: str = ""
    intrajornada_message: str = ""
    interjornada_message: str = ""
    # "letiva" para as solicitações de Evento Avulso; "pos" para as aulas de pós-graduação.
    kind: str = "letiva"
    # Aulas de pós fora do período verificado participam das comparações, mas não do relatório.
    report: bool = True
    activity_type: str = ""
    description: str = ""


@dataclass(frozen=True)
class DwActivity:
    matricula: str | None
    activity_date: date | None
    start_time: time | None
    end_time: time | None
    activity_type: str | None
    description: str | None
    issues: tuple[str, ...] = ()
    source: str = field(default="", compare=False)


def invalid_request_schedules(records: list[RequestRecord]) -> tuple[set[tuple[str, date]], set[str]]:
    invalid_days: set[tuple[str, date]] = set()
    unknown_dates: set[str] = set()
    for record in records:
        if not record.issues or not record.matricula:
            continue
        if record.activity_date:
            invalid_days.add((record.matricula, record.activity_date))
        else:
            unknown_dates.add(record.matricula)
    return invalid_days, unknown_dates


@dataclass(frozen=True)
class ConflictDetail:
    request_id: str
    matricula: str
    activity_date: date
    event_start: time
    event_end: time
    dw_start: time
    dw_end: time
    dw_type: str
    dw_description: str


@dataclass
class Coverage:
    confirmed: bool = False
    start: date | None = None
    end: date | None = None

    def contains(self, value: date | None) -> bool:
        return bool(self.confirmed and value and self.start and self.end and self.start <= value <= self.end)


@dataclass
class RunSummary:
    execution_id: str
    started_at: str
    source_label: str
    status: str = "Concluído"
    files_found: int = 0
    files_processed: int = 0
    files_with_error: int = 0
    letivas: int = 0
    conflicts: int = 0
    no_conflicts: int = 0
    not_verified: int = 0
    conflict_occurrences: int = 0
    intra_irregular: int = 0
    inter_irregular: int = 0
    rest_not_verified: int = 0
    pos_aulas: int = 0
    pos_conflicts: int = 0
    pos_no_conflicts: int = 0
    pos_not_verified: int = 0
    pos_intra_irregular: int = 0
    pos_inter_irregular: int = 0


class CancelledError(Exception):
    pass


class CancellationToken:
    def __init__(self) -> None:
        self._event = Event()

    def cancel(self) -> None:
        self._event.set()

    @property
    def is_cancelled(self) -> bool:
        return self._event.is_set()

    def raise_if_cancelled(self) -> None:
        if self._event.is_set():
            raise CancelledError("Execução cancelada pelo usuário.")
