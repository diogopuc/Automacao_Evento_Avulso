from contextlib import contextmanager
from datetime import date, time, timedelta
from unittest.mock import Mock

import pytest

from app import sql_source
from app.models import CancellationToken


STATEMENT = "SELECT matricula, data, inicio, fim, tipo, descricao FROM dbo.{}"


@pytest.fixture
def settings(tmp_path):
    files = []
    for name, view in (("agenda", "Agenda"), ("agenda_complementar", "AgendaComplementar")):
        path = tmp_path / f"{name}.sql"
        path.write_text(f"-- consulta: {name}\n{STATEMENT.format(view)}\n", encoding="utf-8")
        files.append(str(path))
    return {"query_files": files}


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
            if self.fail_view and "AgendaComplementar" in query:
                raise RuntimeError("erro de driver")
            return
        self.queries.append((query, parameters))
        teachers, (start, end) = parameters[:-2], parameters[-2:]
        days = [start + timedelta(days=offset) for offset in range((end - start).days)]
        self.rows = [(teacher, day, time(8), "09:00:00", None, None) for teacher in teachers for day in days]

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


def test_queries_use_bound_ids_and_dates_and_combine_views(monkeypatch, settings):
    cursor = FakeCursor()
    configure_fake(monkeypatch, cursor)
    day = date(2026, 12, 9)
    result = sql_source.load_sql_activities(settings, {("001234", day)}, CancellationToken(), lambda *_: None)
    assert len(result) == 1
    assert result[0].matricula == "001234"
    assert result[0].end_time == time(9)
    assert all("1234" not in query and params == ("1234", day, day + timedelta(days=1)) for query, params in cursor.queries)
    assert len(cursor.queries) == 2 and cursor.closed


def test_window_reads_each_source_once_and_keeps_only_requested_days(monkeypatch, settings):
    cursor = FakeCursor()
    configure_fake(monkeypatch, cursor)
    day = date(2026, 12, 9)
    keys = {("1", day), ("1", day + timedelta(days=5)), ("2", day + timedelta(days=9))}
    progress = []
    result = sql_source.load_sql_activities(settings, keys, CancellationToken(), lambda done, total: progress.append((done, total)))
    assert [parameters for _, parameters in cursor.queries] == [("1", "2", day, day + timedelta(days=10))] * 2
    assert "WHERE ([matricula_filtro].[chave] IN (?, ?)" in cursor.queries[0][0]
    assert "JOIN" not in cursor.queries[0][0]
    assert progress == [(1, 2), (2, 2)]
    assert {(item.matricula, item.activity_date) for item in result} == keys


def test_many_teachers_are_read_once_by_date_and_filtered_locally(monkeypatch, settings):
    monkeypatch.setattr(sql_source, "TEACHERS_PER_QUERY", 2)

    class WholeViewCursor(FakeCursor):
        def execute(self, query, *parameters):
            super().execute(query, *parameters)
            if self.queries and self.queries[-1][0] == query:
                start, _ = parameters
                self.rows = [(teacher, start, time(8), time(9), None, None) for teacher in ("0001", "2", "3", "99")]
                self.rows.append(("4", None, None, None, None, None))
                self.rows.append(("98", None, None, None, None, None))

        def fetchmany(self, _size):
            rows, self.rows = self.rows, []
            return rows

    cursor = WholeViewCursor()
    configure_fake(monkeypatch, cursor)
    day = date(2026, 12, 9)
    keys = {(str(teacher), day) for teacher in range(1, 5)}
    result = sql_source.load_sql_activities(settings, keys, CancellationToken(), lambda *_: None)
    assert [parameters for _, parameters in cursor.queries] == [(day, day + timedelta(days=1))] * 2
    assert all("IN (" not in query and "OR [agenda].[data] IS NULL" in query for query, _ in cursor.queries)
    assert {(item.matricula, item.activity_date) for item in result} == {("1", day), ("2", day), ("3", day), ("4", None)}


def test_batches_use_windows_of_up_to_31_days_and_skip_gaps():
    day = date(2027, 1, 1)
    keys = {("1", day), ("2", day + timedelta(days=30)), ("1", day + timedelta(days=31)), ("3", day + timedelta(days=90))}
    assert sql_source._agenda_batches(keys) == [
        (day, day + timedelta(days=31), ["1", "2"]),
        (day + timedelta(days=31), day + timedelta(days=32), ["1"]),
        (day + timedelta(days=90), day + timedelta(days=91), ["3"]),
    ]


def test_sql_rejects_dates_outside_the_requested_periods(monkeypatch, settings):
    class OutsideCursor(FakeCursor):
        def execute(self, query, *parameters):
            super().execute(query, *parameters)
            if self.rows:
                self.rows = [("1", date(2027, 2, 1), time(8), time(9), None, None)]

    configure_fake(monkeypatch, OutsideCursor())
    with pytest.raises(sql_source.SqlSourceError, match="data fora do período"):
        sql_source.load_sql_activities(settings, {("1", date(2026, 12, 9))}, CancellationToken(), lambda *_: None)


def test_failed_view_does_not_return_an_incomplete_agenda(monkeypatch, settings):
    cursor = FakeCursor(fail_view=True)
    configure_fake(monkeypatch, cursor)
    with pytest.raises(sql_source.SqlSourceError, match="agenda_complementar"):
        sql_source.load_sql_activities(settings, {("001234", date(2026, 12, 9))}, CancellationToken(), lambda *_: None)
    assert cursor.closed


def test_sql_timeout_reports_view_and_lot_without_driver_message(monkeypatch, settings):
    class TimeoutCursor(FakeCursor):
        def fetchmany(self, _size):
            raise RuntimeError("HYT00", "driver details")

    configure_fake(monkeypatch, TimeoutCursor())
    with pytest.raises(sql_source.SqlSourceError, match="Tempo limite.*agenda, lote 1/2.*09/12/2026 a 09/12/2026.*180 s"):
        sql_source.load_sql_activities(settings, {("1", date(2026, 12, 9))}, CancellationToken(), lambda *_: None)


def test_sql_file_is_reloaded_and_its_queries_receive_agenda_filters(tmp_path, monkeypatch):
    query_file = tmp_path / "agenda.sql"
    statement = "SELECT matricula, data, inicio, fim, tipo, descricao FROM dbo.Agenda"
    query_file.write_text(f"-- consulta: atividades_docente\n{statement}; -- comentário final\n", encoding="utf-8-sig")
    cursor = FakeCursor()
    configure_fake(monkeypatch, cursor)
    config = {"query_files": [str(query_file)]}
    assert sql_source.inspect_sql_sources(config) == ["atividades_docente"]

    query_file.write_text(f"-- consulta: complemento\n{statement}Complementar;\n", encoding="utf-8")
    day = date(2026, 12, 9)
    records = sql_source.load_sql_activities(config, {("001234", day)}, CancellationToken(), lambda *_: None)
    query, parameters = cursor.queries[0]
    assert "FROM dbo.AgendaComplementar" in query
    assert "WHERE ([matricula_filtro].[chave] IN (?)" in query
    assert parameters == ("1234", day, day + timedelta(days=1))
    assert records[0].matricula == "001234"


def test_sql_invalid_date_is_attributed_to_requested_teacher(monkeypatch, settings):
    class InvalidDateCursor(FakeCursor):
        def execute(self, query, *parameters):
            super().execute(query, *parameters)
            if self.rows:
                self.rows.append((1234, None, None, None, None, None))

    configure_fake(monkeypatch, InvalidDateCursor())
    day = date(2026, 12, 9)
    activities = sql_source.load_sql_activities(settings, {("001234", day)}, CancellationToken(), lambda *_: None)
    assert {item.matricula for item in activities} == {"001234"}
    assert any(item.activity_date is None and item.issues for item in activities)


def test_sql_refuses_ambiguous_numeric_teacher_ids(settings):
    day = date(2026, 12, 9)
    with pytest.raises(sql_source.SqlSourceError, match="zeros iniciais"):
        sql_source.load_sql_activities(settings, {("001234", day), ("1234", day)}, CancellationToken(), lambda *_: None)


def test_sql_file_rejects_multiple_statements_before_connecting(tmp_path):
    query_file = tmp_path / "agenda.sql"
    query_file.write_text("-- consulta: agenda\nSELECT 1; DELETE FROM dbo.Agenda;", encoding="utf-8")
    with pytest.raises(sql_source.SqlSourceError, match="um único SELECT"):
        sql_source.inspect_sql_sources({"query_files": [str(query_file)]})


@pytest.mark.parametrize("legacy", [{"query_file": "dados/agenda.sql"}, {"views": [{"name": "Agenda"}]}])
def test_legacy_sql_settings_are_rejected_with_guidance(legacy):
    with pytest.raises(sql_source.SqlSourceError, match="query_files"):
        sql_source.inspect_sql_sources({"query_files": ["dados/atividade_do_docente.sql"], **legacy})


def test_query_file_falls_back_to_the_copy_bundled_in_the_executable(tmp_path, monkeypatch):
    bundled = tmp_path / "bundle"
    (bundled / "dados").mkdir(parents=True)
    (bundled / "dados" / "agenda.sql").write_text("-- consulta: embutida\nSELECT 1 AS matricula\n", encoding="utf-8")
    monkeypatch.setattr(sql_source, "application_root", lambda: tmp_path / "exe")
    monkeypatch.setattr(sql_source, "resource_root", lambda: bundled)
    assert [query.name for query in sql_source._sources({"query_files": ["dados/agenda.sql"]})] == ["embutida"]
    local = tmp_path / "exe" / "dados"
    local.mkdir(parents=True)
    (local / "agenda.sql").write_text("-- consulta: local\nSELECT 1 AS matricula\n", encoding="utf-8")
    assert [query.name for query in sql_source._sources({"query_files": ["dados/agenda.sql"]})] == ["local"]


def test_project_query_files_follow_the_contract():
    import json

    from app.config import application_root

    example = json.loads((application_root() / "config" / "config.example.json").read_text(encoding="utf-8"))
    queries = sql_source._all_queries(example["sql_server"])
    assert [query.name for query in queries] == ["atividades_docente", "pos_graduacao"]
    for query in queries:
        projection = query.statement.split("FROM", 1)[0]
        assert all(f"AS [{field}]" in projection for field in sql_source.FIELDS), query.name
        assert "WHERE" not in query.statement.upper().split("FROM", 1)[1], query.name


def pos_settings(tmp_path):
    path = tmp_path / "pos.sql"
    path.write_text("-- consulta: pos_graduacao\nSELECT m AS matricula, d AS data, i AS inicio, f AS fim, t AS tipo, x AS descricao, p AS Professor FROM dbo.Pos\n", encoding="utf-8")
    return {"query_files": [], "pos_graduacao_file": str(path)}


def test_postgraduate_period_is_read_in_windows_with_every_column(tmp_path, monkeypatch):
    class PeriodCursor(FakeCursor):
        def execute(self, query, *parameters):
            if query.startswith("SELECT TOP (0)"):
                return
            self.queries.append((query, parameters))
            start, _ = parameters
            self.description = [(name, object) for name in ("matricula", "data", "inicio", "fim", "tipo", "descricao", "Professor")]
            self.rows = [("1", start, time(8), time(9), "Pós", "Aula", "Docente")]

    cursor = PeriodCursor()
    configure_fake(monkeypatch, cursor)
    start = date(2026, 12, 1)
    rows = sql_source.load_sql_period(pos_settings(tmp_path), start, date(2027, 1, 15), CancellationToken(), lambda *_: None)
    assert [parameters for _, parameters in cursor.queries] == [(start, date(2027, 1, 1)), (date(2027, 1, 1), date(2027, 1, 16))]
    assert cursor.queries[0][0].startswith("SELECT [agenda].* FROM (")
    assert rows[0] == {"matricula": "1", "data": start, "inicio": time(8), "fim": time(9), "tipo": "Pós", "descricao": "Aula", "Professor": "Docente"}


def test_postgraduate_query_is_also_an_agenda_source_tagged_by_name(tmp_path, monkeypatch):
    cursor = FakeCursor()
    configure_fake(monkeypatch, cursor)
    day = date(2026, 12, 9)
    activities = sql_source.load_sql_activities(pos_settings(tmp_path), {("1", day)}, CancellationToken(), lambda *_: None)
    assert [item.source for item in activities] == ["pos_graduacao"]
    assert sql_source.inspect_sql_sources(pos_settings(tmp_path)) == ["pos_graduacao"]


def test_postgraduate_file_cannot_also_be_an_agenda_file(tmp_path):
    settings = pos_settings(tmp_path)
    settings["query_files"] = [settings["pos_graduacao_file"]]
    with pytest.raises(sql_source.SqlSourceError, match="pos_graduacao_file"):
        sql_source.inspect_sql_sources(settings)
