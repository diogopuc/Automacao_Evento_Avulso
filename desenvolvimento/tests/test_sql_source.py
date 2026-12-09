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
    assert ") AS [agenda] WHERE ([matricula] IN (?)" in query
    assert parameters == ("001234", day, day + timedelta(days=1))
    assert records[0].matricula == "001234"


def test_sql_file_rejects_multiple_statements_before_connecting(tmp_path):
    query_file = tmp_path / "agenda.sql"
    query_file.write_text("-- consulta: agenda\nSELECT 1; DELETE FROM dbo.Agenda;", encoding="utf-8")
    with pytest.raises(sql_source.SqlSourceError, match="um único SELECT"):
        sql_source.inspect_sql_sources({"query_file": str(query_file)})
