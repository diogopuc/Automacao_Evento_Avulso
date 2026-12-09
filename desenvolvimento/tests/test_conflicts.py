from datetime import date, time

from app.conflicts import check_conflicts
from app.models import Coverage, DwActivity, RequestRecord


def request(start: time, end: time) -> RequestRecord:
    return RequestRecord({}, "0001", date(2026, 10, 28), start, end, "r")


def test_overlapping_activity_is_reported_as_conflict():
    record = request(time(8), time(9))
    activity = DwActivity("0001", date(2026, 10, 28), time(8), time(8, 45), "Letiva", "Aula")
    details = check_conflicts([record], [activity], Coverage())
    assert record.result_message.startswith("Conflito")
    assert len(details) == 1


def test_consecutive_intervals_are_not_conflicts():
    record = request(time(8, 45), time(9, 30))
    activity = DwActivity("0001", date(2026, 10, 28), time(8), time(8, 45), "Letiva", "Aula")
    check_conflicts([record], [activity], Coverage(True, date(2026, 10, 1), date(2026, 10, 31)))
    assert record.result_message == "Sem conflito."


def test_unconfirmed_coverage_never_claims_no_conflict():
    record = request(time(8), time(9))
    check_conflicts([record], [], Coverage())
    assert record.result_message.startswith("Não verificado")


def test_overlapping_requests_conflict_even_without_base_coverage():
    first = request(time(8), time(10))
    second = request(time(9), time(11))
    second.record_id = "outro"
    details = check_conflicts([first, second], [], Coverage())
    assert first.result_message.startswith("Conflito")
    assert second.result_message.startswith("Conflito")
    assert len(details) == 2


def test_failed_agenda_preserves_internal_conflicts_without_confirming_absence():
    first = request(time(8), time(10))
    second = request(time(9), time(11))
    unrelated = request(time(11), time(12))
    details = check_conflicts([first, second, unrelated], None, None, "agenda indisponível")
    assert len(details) == 2
    assert first.result_type == second.result_type == "Evento avulso"
    assert unrelated.result_message == "Não verificado - agenda indisponível."


def test_invalid_requests_do_not_block_unrelated_conflict_checks():
    item = request(time(8), time(9))
    unknown = request(time(8), time(9))
    unknown.matricula = None
    unknown.issues.append("Matrícula ausente")
    other_day = request(time(9), time(8))
    other_day.activity_date = date(2026, 10, 29)
    other_day.issues.append("Horário inválido")
    check_conflicts([item, unknown, other_day], [], Coverage(True, date(2026, 10, 1), date(2026, 10, 31)))
    assert item.result_message == "Sem conflito."
    assert unknown.result_message == "Não verificado - Matrícula ausente."
