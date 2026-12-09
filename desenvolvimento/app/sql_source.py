from __future__ import annotations

import os
import re
from collections import defaultdict
from contextlib import closing, contextmanager
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from typing import Callable

from .models import CancelledError, CancellationToken, DwActivity
from .normalize import normalize_id, parse_date, parse_time

DRIVER = "ODBC Driver 18 for SQL Server"
BATCH_SIZE = 500
FIELDS = ("matricula", "data", "inicio", "fim", "tipo", "descricao")


class SqlSourceError(RuntimeError):
    pass


def _identifier(name: object) -> str:
    if not isinstance(name, str) or not name.strip() or len(name) > 128 or any(ord(char) < 32 for char in name):
        raise SqlSourceError("Informe nomes válidos para o esquema, a view e as colunas em sql_server.views.")
    return "[" + name.replace("]", "]]") + "]"


@dataclass(frozen=True)
class AgendaView:
    schema: str
    name: str
    columns: dict[str, str | None]

    @property
    def qualified(self) -> str:
        return f"{_identifier(self.schema)}.{_identifier(self.name)}"

    @property
    def projection(self) -> str:
        return ", ".join(_identifier(self.columns[field]) if self.columns.get(field) is not None else "NULL" for field in FIELDS)


def _views(settings: dict) -> list[AgendaView]:
    if not isinstance(settings, dict):
        raise SqlSourceError("A seção sql_server deve ser um objeto no arquivo config/config.json.")
    views = settings.get("views")
    if not isinstance(views, list) or not views:
        raise SqlSourceError("Cadastre pelo menos uma view em sql_server.views no arquivo config/config.json.")
    result = []
    names = set()
    for item in views:
        if not isinstance(item, dict) or not isinstance(item.get("columns"), dict):
            raise SqlSourceError("Cada view SQL precisa de schema, name e columns.")
        view = AgendaView(item.get("schema", "dbo"), item.get("name"), item["columns"])
        key = view.qualified.casefold()
        if key in names:
            raise SqlSourceError(f"View cadastrada mais de uma vez: {view.qualified}.")
        names.add(key)
        for field in FIELDS:
            if field in FIELDS[:4] or view.columns.get(field) is not None:
                _identifier(view.columns.get(field))
        result.append(view)
    return result


def _odbc_value(value: str) -> str:
    return "{" + value.replace("}", "}}") + "}"


@contextmanager
def _connect(settings: dict):
    server, database = settings.get("server"), settings.get("database")
    if not all(isinstance(value, str) and value.strip() for value in (server, database)):
        raise SqlSourceError("Preencha servidor e banco em sql_server no arquivo config/config.json.")
    auth = settings.get("authentication", "windows")
    options = {"Driver": DRIVER, "Server": server, "Database": database, "Encrypt": "yes", "TrustServerCertificate": "no"}
    if auth == "windows":
        options["Trusted_Connection"] = "yes"
    elif auth == "sql":
        user, password = os.getenv("EVENTOS_SQL_USER"), os.getenv("EVENTOS_SQL_PASSWORD")
        if not user or not password:
            raise SqlSourceError("Defina EVENTOS_SQL_USER e EVENTOS_SQL_PASSWORD para usar autenticação SQL.")
        options.update(Authentication="SqlPassword", UID=user, PWD=password)
    else:
        raise SqlSourceError("Use 'windows' ou 'sql' no campo sql_server.authentication.")
    try:
        import pyodbc
    except ImportError:
        raise SqlSourceError("A biblioteca pyodbc não está disponível nesta instalação.") from None
    if DRIVER not in pyodbc.drivers():
        raise SqlSourceError(f"Instale o {DRIVER} para usar a fonte SQL Server.")
    connection_string = ";".join(f"{key}={_odbc_value(value)}" for key, value in options.items())
    try:
        connection = pyodbc.connect(connection_string, timeout=10, autocommit=True)
    except pyodbc.Error as exc:
        state = exc.args[0] if exc.args and isinstance(exc.args[0], str) else ""
        code = f" SQLSTATE {state}." if re.fullmatch(r"[0-9A-Z]{5}", state) else ""
        raise SqlSourceError("Não foi possível conectar ao SQL Server. Confira rede, autenticação e certificado." + code) from None
    with closing(connection):
        try:
            connection.timeout = 60
        except pyodbc.Error:
            raise SqlSourceError("Não foi possível configurar o tempo limite de consulta do SQL Server.") from None
        yield connection


def _validate_view(cursor, view: AgendaView) -> None:
    cursor.execute("SELECT OBJECT_ID(?, 'V')", view.qualified)
    if cursor.fetchone()[0] is None:
        raise SqlSourceError(f"View {view.qualified} não encontrada ou sem permissão de leitura.")
    cursor.execute(f"SELECT TOP (0) {view.projection} FROM {view.qualified}")
    if cursor.description[1][1] not in (date, datetime):
        raise SqlSourceError(f"A coluna de data de {view.qualified} deve ser do tipo date ou datetime no SQL Server.")


def _sql_time(value: object) -> time | None:
    if isinstance(value, str):
        try:
            parsed = time.fromisoformat(value.strip())
            if parsed.tzinfo is None:
                return parsed
        except ValueError:
            pass
    if isinstance(value, (datetime, time)) and value.tzinfo is None:
        return value.time() if isinstance(value, datetime) else value
    return parse_time(value) if isinstance(value, str) else None


def _read_day(cursor, view: AgendaView, day: date, teachers: list[str], token: CancellationToken):
    matricula = _identifier(view.columns["matricula"])
    activity_date = _identifier(view.columns["data"])
    parameters = ", ".join("?" for _ in teachers)
    sql = (
        f"SELECT {view.projection} FROM {view.qualified} "
        f"WHERE ({matricula} IN ({parameters}) OR {matricula} IS NULL) "
        f"AND (({activity_date} >= ? AND {activity_date} < ?) OR {activity_date} IS NULL)"
    )
    cursor.execute(sql, *teachers, day, day + timedelta(days=1))
    wanted = set(teachers)
    while rows := cursor.fetchmany(500):
        token.raise_if_cancelled()
        for raw_id, raw_date, raw_start, raw_end, raw_type, raw_description in rows:
            teacher, scheduled_day = normalize_id(raw_id), parse_date(raw_date)
            if teacher not in wanted or scheduled_day != day:
                raise SqlSourceError(f"{view.qualified} retornou matrícula ou data incompatível com o filtro. Confira o mapeamento e o formato das matrículas.")
            start, end = _sql_time(raw_start), _sql_time(raw_end)
            issues = () if start is not None and end is not None and end > start else ("Intervalo inválido na view",)
            yield DwActivity(teacher, scheduled_day, start, end, str(raw_type or ""), str(raw_description or ""), issues)


def inspect_sql_views(settings: dict) -> list[str]:
    views = _views(settings)
    with _connect(settings) as connection, closing(connection.cursor()) as cursor:
        for view in views:
            try:
                _validate_view(cursor, view)
            except SqlSourceError:
                raise
            except Exception:
                raise SqlSourceError(f"Não foi possível validar {view.qualified}. Confira as permissões e os nomes das colunas.") from None
    return [view.qualified for view in views]


def load_sql_activities(
    settings: dict,
    wanted_keys: set[tuple[str, date]],
    token: CancellationToken,
    on_progress: Callable[[int, int], None],
) -> list[DwActivity]:
    views = _views(settings)
    grouped = defaultdict(list)
    for teacher, day in sorted(wanted_keys):
        grouped[day].append(teacher)
    batches = [(day, teachers[offset:offset + BATCH_SIZE]) for day, teachers in sorted(grouped.items()) for offset in range(0, len(teachers), BATCH_SIZE)]
    activities: dict[DwActivity, None] = {}
    processed = 0
    token.raise_if_cancelled()
    with _connect(settings) as connection, closing(connection.cursor()) as cursor:
        for view in views:
            token.raise_if_cancelled()
            try:
                _validate_view(cursor, view)
                for day, teachers in batches:
                    token.raise_if_cancelled()
                    activities.update(dict.fromkeys(_read_day(cursor, view, day, teachers, token)))
                    processed += 1
                    on_progress(processed, len(views) * len(batches))
            except (SqlSourceError, CancelledError):
                raise
            except Exception:
                raise SqlSourceError(f"Falha na consulta de {view.qualified}. Confira permissões, colunas e conectividade.") from None
    token.raise_if_cancelled()
    return list(activities)
