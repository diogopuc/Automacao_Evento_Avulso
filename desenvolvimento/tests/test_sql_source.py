from contextlib import contextmanager
from datetime import date, time, timedelta
from unittest.mock import Mock

import pytest

from app import sql_source
from app.models import CancellationToken


def settings():
    columns = {"matricula": "Matrícula", "data": "Data", "inicio": "Início", "fim": "Fim"}
    return {"views": [
        {"name": "Agenda", "columns": columns},
        {"name": "Agenda complementar", "columns": columns},
    ]}


def test_connection_explains_windows_authentication_rejection(monkeypatch):
    import pyodbc

    def reject(*args, **kwargs):
        raise pyodbc.Error("HY000", "Windows logins are not supported (40607)")

    monkeypatch.setattr(pyodbc, "drivers", lambda: [sql_source.DRIVER])
    monkeypatch.setattr(pyodbc, "connect", reject)
    config = {"server": "servidor", "database": "base", "authentication": "windows"}
    with pytest.raises(sql_source.SqlSourceError, match="não aceita autenticação integrada.*40607"):
        with sql_source._connect(config):
            pytest.fail("A conexão deveria ter sido rejeitada.")


def test_entra_connection_uses_email_and_interactive_login(monkeypatch):
    import pyodbc

    connection = Mock()
    connect = Mock(return_value=connection)
    monkeypatch.setattr(pyodbc, "drivers", lambda: [sql_source.DRIVER])
    monkeypatch.setattr(pyodbc, "connect", connect)
    config = {"server": "servidor", "database": "base", "authentication": "entra"}
    with pytest.raises(ValueError, match="e-mail corporativo"):
        with sql_source._connect(config):
            pytest.fail("A conexão exige o e-mail.")
    connect.assert_not_called()
    with sql_source._connect({**config, "email": " docente@example.org "}) as result:
        assert result is connection
    connection_string = connect.call_args.args[0]
    assert "Authentication={ActiveDirectoryInteractive}" in connection_string
    assert "UID={docente@example.org}" in connection_string
    assert "PWD=" not in connection_string
    assert connect.call_args.kwargs["timeout"] == 120


def test_web_sql_session_reuses_connection_and_reconnects_after_disconnect(monkeypatch):
    import pyodbc

    connections = [Mock(), Mock(), Mock()]
    connect = Mock(side_effect=connections)
    monkeypatch.setattr(pyodbc, "drivers", lambda: [sql_source.DRIVER])
    monkeypatch.setattr(pyodbc, "connect", connect)
    session = sql_source.InteractiveSqlSession()
    config = {"server": "servidor", "database": "base", "authentication": "entra", "email": "docente@example.org"}
    try:
        with session.connection(config) as initial:
            assert initial is connections[0]
        with session.connection(config) as reused:
            assert reused is initial
        connect.assert_called_once()
        initial.cursor.return_value.execute.side_effect = pyodbc.Error("08S01", "conexão encerrada")
        with session.connection(config) as reopened:
            assert reopened is connections[1]
        initial.close.assert_called_once()
        with session.connection({**config, "email": "outra@example.org"}) as different:
            assert different is connections[2]
        reopened.close.assert_called_once()
    finally:
        session.close()
    connections[2].close.assert_called_once()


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
    assert all("1234" not in query and params == ("1234", day, day + timedelta(days=1)) for query, params in cursor.queries)
    assert all("OR [Matrícula] IS NULL" not in query for query, _ in cursor.queries)
    assert len(cursor.queries) == 2 and cursor.closed


def test_failed_view_does_not_return_an_incomplete_agenda(monkeypatch):
    cursor = FakeCursor(fail_view=True)
    configure_fake(monkeypatch, cursor)
    with pytest.raises(sql_source.SqlSourceError, match="Agenda complementar"):
        sql_source.load_sql_activities(settings(), {("001234", date(2026, 12, 9))}, CancellationToken(), lambda *_: None)
    assert cursor.closed


def test_sql_batches_group_consecutive_dates_without_including_gaps():
    day = date(2026, 12, 9)
    assert sql_source._agenda_batches({
        ("1", day), ("1", day + timedelta(days=1)), ("1", day + timedelta(days=3)),
        ("2", day), ("2", day + timedelta(days=1)),
    }) == [
        (day, day + timedelta(days=2), ["1", "2"]),
        (day + timedelta(days=3), day + timedelta(days=4), ["1"]),
    ]


def test_sql_timeout_reports_view_and_lot_without_driver_message(monkeypatch):
    class TimeoutCursor(FakeCursor):
        def fetchmany(self, _size):
            raise RuntimeError("HYT00", "driver details")

    configure_fake(monkeypatch, TimeoutCursor())
    with pytest.raises(sql_source.SqlSourceError, match="Tempo limite.*Agenda.*lote 1/2.*180 s"):
        sql_source.load_sql_activities(settings(), {("1", date(2026, 12, 9))}, CancellationToken(), lambda *_: None)


def test_sql_file_is_reloaded_and_its_queries_receive_agenda_filters(tmp_path, monkeypatch):
    query_file = tmp_path / "agenda.sql"
    statement = "SELECT matricula, data, inicio, fim, tipo, descricao FROM dbo.Agenda"
    query_file.write_text(f"-- consulta: atividades_docente\n{statement}; -- comentário final\n", encoding="utf-8-sig")
    cursor = FakeCursor()
    configure_fake(monkeypatch, cursor)
    config = {"query_file": str(query_file)}
    assert sql_source.inspect_sql_sources(config) == ["atividades_docente"]

    query_file.write_text(f"-- consulta: complemento\n{statement}Complementar;\n", encoding="utf-8")
    day = date(2026, 12, 9)
    records = sql_source.load_sql_activities(config, {("001234", day)}, CancellationToken(), lambda *_: None)
    query, parameters = cursor.queries[0]
    assert "FROM dbo.AgendaComplementar" in query
    assert "WHERE ([chave] IN (?)" in query
    assert parameters == ("1234", day, day + timedelta(days=1))
    assert records[0].matricula == "001234"


def test_sql_invalid_date_is_attributed_to_requested_teacher(monkeypatch):
    class InvalidDateCursor(FakeCursor):
        def execute(self, query, *parameters):
            super().execute(query, *parameters)
            if self.rows:
                self.rows.append((1234, None, None, None, None, None))

    configure_fake(monkeypatch, InvalidDateCursor())
    day = date(2026, 12, 9)
    activities = sql_source.load_sql_activities(settings(), {("001234", day)}, CancellationToken(), lambda *_: None)
    assert {item.matricula for item in activities} == {"001234"}
    assert any(item.activity_date is None and item.issues for item in activities)


def test_sql_refuses_ambiguous_numeric_teacher_ids():
    day = date(2026, 12, 9)
    with pytest.raises(sql_source.SqlSourceError, match="zeros iniciais"):
        sql_source.load_sql_activities(settings(), {("001234", day), ("1234", day)}, CancellationToken(), lambda *_: None)


def test_sql_file_rejects_multiple_statements_before_connecting(tmp_path):
    query_file = tmp_path / "agenda.sql"
    query_file.write_text("-- consulta: agenda\nSELECT 1; DELETE FROM dbo.Agenda;", encoding="utf-8")
    with pytest.raises(sql_source.SqlSourceError, match="um único SELECT"):
        sql_source.inspect_sql_sources({"query_file": str(query_file)})
