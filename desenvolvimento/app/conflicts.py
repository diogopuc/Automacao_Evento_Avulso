from __future__ import annotations

from collections import defaultdict
from datetime import date, time
from pathlib import Path

from .models import ConflictDetail, Coverage, DwActivity, RequestRecord, invalid_request_schedules
from .normalize import unique_preserve


def _format_time(value: time) -> str:
    return value.strftime("%H:%M")


def _format_date(value: date) -> str:
    return value.strftime("%d/%m/%Y")


POS_TYPE = "Pós-graduação"


def _subject(record: RequestRecord) -> str:
    return "Aula de pós-graduação" if record.kind == "pos" else "Evento Avulso"


def _other_type(record: RequestRecord) -> str:
    return (record.activity_type.strip() or POS_TYPE) if record.kind == "pos" else "Evento avulso"


def check_conflicts(records: list[RequestRecord], activities: list[DwActivity] | None, coverage: Coverage | None, source_failed: str | None = None) -> list[ConflictDetail]:
    details: list[ConflictDetail] = []
    indexed: dict[tuple[str, date], list[DwActivity]] = defaultdict(list)
    requests_by_key: dict[tuple[str, date], list[RequestRecord]] = defaultdict(list)
    invalid_requests, unknown_dates = invalid_request_schedules(records)
    for request in records:
        if not request.issues and request.matricula and request.activity_date:
            requests_by_key[(request.matricula, request.activity_date)].append(request)
    invalid_keys: set[tuple[str, date]] = set()
    agenda_unknown_dates: set[str] = set()
    for activity in activities or ():
        if activity.matricula and activity.activity_date is None:
            agenda_unknown_dates.add(activity.matricula)
        if activity.matricula and activity.activity_date:
            if activity.issues:
                invalid_keys.add((activity.matricula, activity.activity_date))
            else:
                indexed[(activity.matricula, activity.activity_date)].append(activity)
    for record in records:
        if record.issues:
            record.result_message = "Não verificado - " + "; ".join(record.issues) + "."
            continue
        key = (record.matricula, record.activity_date)
        hits = [activity for activity in indexed.get(key, []) if activity.start_time < record.end_time and activity.end_time > record.start_time]
        avulsos = [other for other in requests_by_key.get(key, []) if other is not record and other.start_time < record.end_time and other.end_time > record.start_time]
        if not hits and not avulsos:
            if source_failed:
                record.result_message = f"Não verificado - {source_failed}."
            elif key in invalid_requests or record.matricula in unknown_dates:
                record.result_message = "Não verificado - há solicitação letiva ou aula de pós-graduação com dados inválidos para o docente na comparação."
            elif key in invalid_keys or record.matricula in agenda_unknown_dates:
                record.result_message = "Não verificado - há atividade da agenda com dados inválidos para o docente no período analisado."
            elif activities is None:
                record.result_message = "Não verificado - fonte da agenda indisponível."
            elif not coverage or not coverage.contains(record.activity_date):
                record.result_message = "Não verificado - cobertura da base não confirmada para a data."
            else:
                record.result_message = "Sem conflito."
            continue
        types = unique_preserve(
            [activity.activity_type.strip() if activity.activity_type else "Não informado" for activity in hits]
            + [_other_type(other) for other in avulsos]
        )
        record.result_type = "; ".join(types)
        subject = f"{_subject(record)} em {_format_date(record.activity_date)}, das {_format_time(record.start_time)} às {_format_time(record.end_time)}"
        lines: list[str] = []
        for activity in hits:
            activity_type = activity.activity_type.strip() if activity.activity_type else "Não informado"
            description = activity.description.strip() if activity.description else "Não informada"
            lines.append(f"Conflito com atividade do Agenda em {_format_date(activity.activity_date)}, das {_format_time(activity.start_time)} às {_format_time(activity.end_time)} - tipo: {activity_type}; atividade: {description}. {subject}.")
            details.append(ConflictDetail(record.record_id, record.matricula, record.activity_date, record.start_time, record.end_time, activity.start_time, activity.end_time, activity_type, description))
        for other in avulsos:
            period = f"em {_format_date(other.activity_date)}, das {_format_time(other.start_time)} às {_format_time(other.end_time)}"
            if other.kind == "pos":
                description = other.description.strip() or "Não informada"
                lines.append(f"Conflito com aula de pós-graduação {period} - {description}.")
                details.append(ConflictDetail(record.record_id, record.matricula, record.activity_date, record.start_time, record.end_time, other.start_time, other.end_time, _other_type(other), f"{description} · ID {other.record_id}"))
                continue
            origin = f"{Path(other.source_file).name}, aba {other.source_sheet}, linha {other.source_row}" if other.source_file else f"registro {other.record_id}"
            lines.append(f"Conflito com outra solicitação avulsa {period} ({origin}).")
            details.append(ConflictDetail(record.record_id, record.matricula, record.activity_date, record.start_time, record.end_time, other.start_time, other.end_time, "Evento avulso", f"{origin} · ID {other.record_id}"))
        message = "\n".join(lines)
        record.result_message = message if len(message) <= 32000 else f"Conflito - {len(lines)} ocorrências. Consulte a aba Detalhamento de conflitos."
    return details
