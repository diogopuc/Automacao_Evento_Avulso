from contextlib import contextmanager
from datetime import date, time, timedelta

import pytest

from app import sql_source
from app.models import CancellationToken


def settings():
    columns = {"matricula": "Matrícula", "data": "Data", "inicio": "Início", "fim": "Fim"}
    return {"views": [
        {"name": "Agenda", "columns": columns},
        {"name": "Agenda complementar", "columns": columns},
    ]}


class FakeCursor:
    def __init__(self, fail_view=False):
        self.fail_view = fail_view
        self.queries = []
        self.description = [("Matrícula", str), ("Data", date)]
        self.rows = []
        self.closed = False

    def execute(self, query, *parameters):
        if query.startswith("SELECT OBJECT_ID"):
            return
        if query.startswith("SELECT TOP (0)"):
            if self.fail_view and "[Agenda complementar]" in query:
                raise RuntimeError("erro de driver")
            return
        self.queries.append((query, parameters))
        teacher, day, _ = parameters
        self.rows = [(teacher, day, time(8), "09:00:00", None, None)]

    def fetchone(self):
        return (1,)

    def fetchmany(self, _size):
        rows, self.rows = self.rows, []
        return rows

    def close(self):
        self.closed = True


def configure_fake(monkeypatch, cursor):
    class Connection:
        def cursor(self):
            return cursor

    @contextmanager
    def connect(_settings):
        yield Connection()

    monkeypatch.setattr(sql_source, "_connect", connect)


def test_queries_use_bound_ids_and_dates_and_combine_views(monkeypatch):
    cursor = FakeCursor()
    configure_fake(monkeypatch, cursor)
    day = date(2026, 12, 9)
    result = sql_source.load_sql_activities(settings(), {("001234", day)}, CancellationToken(), lambda *_: None)
    assert len(result) == 1
    assert result[0].matricula == "001234"
    assert result[0].end_time == time(9)
    assert all("001234" not in query and params == ("001234", day, day + timedelta(days=1)) for query, params in cursor.queries)
    assert len(cursor.queries) == 2 and cursor.closed


def test_failed_view_does_not_return_an_incomplete_agenda(monkeypatch):
    cursor = FakeCursor(fail_view=True)
    configure_fake(monkeypatch, cursor)
    with pytest.raises(sql_source.SqlSourceError, match="Agenda complementar"):
        sql_source.load_sql_activities(settings(), {("001234", date(2026, 12, 9))}, CancellationToken(), lambda *_: None)
    assert cursor.closed
