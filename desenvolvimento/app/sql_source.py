from __future__ import annotations

import os
import re
from collections import defaultdict
from contextlib import ExitStack, closing, contextmanager
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from pathlib import Path
from threading import Lock
from typing import Callable

from .config import application_root, resource_root
from .models import CancelledError, CancellationToken, DwActivity
from .normalize import normalize_id, parse_date, parse_time

DRIVER = "ODBC Driver 18 for SQL Server"
# Mesmo tamanho de lote medido na view institucional (cerca de 2,5 s por consulta).
# O SQL Server aceita até 2100 parâmetros por comando: matrículas + início e fim da janela.
TEACHERS_PER_QUERY = 500
# Cada consulta cobre no máximo esta quantidade de dias; os dias não solicitados são descartados ao ler.
DAYS_PER_QUERY = 31
QUERY_TIMEOUT_SECONDS = 180
FIELDS = ("matricula", "data", "inicio", "fim", "tipo", "descricao")
QUERY_HEADER = re.compile(r"^\s*--\s*consulta:\s*([\w.-]+)\s*$", re.IGNORECASE)
SQL_TOKEN = re.compile(r"--[^\n]*|/\*[\s\S]*?\*/|'(?:''|[^'])*'|\[(?:\]\]|[^\]])*\]|\"(?:\"\"|[^\"])*\"|;|\w+|[^\s]")


class SqlSourceError(RuntimeError):
    pass


def _identifier(name: str) -> str:
    return "[" + name.replace("]", "]]") + "]"


PROJECTION = ", ".join(f"[agenda].{_identifier(field)}" for field in FIELDS)


@dataclass(frozen=True)
class AgendaQuery:
    name: str
    statement: str

    @property
    def relation(self) -> str:
        return f"(\n{self.statement}\n) AS [agenda]"


def _query_statement(name: str, lines: list[str]) -> str:
    sql = "\n".join(lines).strip()
    tokens = [match for match in SQL_TOKEN.finditer(sql) if not match[0].startswith(("--", "/*"))]
    if not tokens or tokens[0][0].casefold() != "select":
        raise SqlSourceError(f"A consulta {name} deve conter um SELECT.")
    if tokens[-1][0] == ";":
        sql = sql[:tokens[-1].start()] + sql[tokens[-1].end():]
        tokens.pop()
    if any(match[0] in (";", "?") or match[0].casefold() in ("go", "into") for match in tokens):
        raise SqlSourceError(f"A consulta {name} deve ter um único SELECT, sem GO, INTO ou parâmetros manuais.")
    depth = 0
    for token in tokens:
        if token[0] == "(":
            depth += 1
        elif token[0] == ")":
            depth -= 1
            if depth < 0:
                break
    if depth:
        raise SqlSourceError(f"Confira os parênteses da consulta {name}.")
    return sql


def _queries(path: Path) -> list[AgendaQuery]:
    try:
        lines = path.read_text(encoding="utf-8-sig").splitlines()
    except (OSError, UnicodeError):
        raise SqlSourceError(f"Não foi possível ler o arquivo de consultas {path}. Confira o caminho e a codificação UTF-8.") from None
    blocks: dict[str, list[str]] = {}
    current = None
    for line in lines:
        header = QUERY_HEADER.fullmatch(line)
        if header:
            name = header[1].casefold()
            if name in blocks:
                raise SqlSourceError(f"A consulta {name} está repetida em {path.name}.")
            current = blocks[name] = []
        elif current is not None:
            current.append(line)
        elif line.strip() and not line.lstrip().startswith("--"):
            raise SqlSourceError(f"Adicione um cabeçalho '-- consulta: nome' antes de cada SELECT em {path.name}.")
    if not blocks:
        raise SqlSourceError(f"Nenhuma consulta cadastrada em {path.name}.")
    return [AgendaQuery(name, _query_statement(name, body)) for name, body in blocks.items()]


def _query_path(file: str) -> Path:
    path = application_root() / file
    bundled = resource_root() / file
    return path if path.exists() or not bundled.exists() else bundled


def _sources(settings: dict) -> list[AgendaQuery]:
    if not isinstance(settings, dict):
        raise SqlSourceError("A seção sql_server deve ser um objeto no arquivo config/config.json.")
    if "query_file" in settings or "views" in settings:
        raise SqlSourceError("Cadastre as consultas em sql_server.query_files e remova query_file e views da configuração.")
    files = settings.get("query_files")
    if not isinstance(files, list) or not files or any(
        not isinstance(file, str) or not file.strip() or Path(file).suffix.lower() != ".sql" for file in files
    ):
        raise SqlSourceError("Informe uma lista de arquivos .sql em sql_server.query_files.")
    queries: dict[str, AgendaQuery] = {}
    for file in files:
        path = _query_path(file)
        loaded = _queries(path)
        if len(loaded) != 1:
            raise SqlSourceError(f"O arquivo {path.name} deve conter exatamente uma consulta.")
        query = loaded[0]
        if query.name in queries:
            raise SqlSourceError(f"A consulta {query.name} está repetida nos arquivos SQL.")
        queries[query.name] = query
    return list(queries.values())


def _odbc_value(value: str) -> str:
    return "{" + value.replace("}", "}}") + "}"


def validate_sql_email(value: object) -> str:
    email = value.strip() if isinstance(value, str) else ""
    if len(email) > 254 or not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", email):
        raise ValueError("Informe um e-mail corporativo válido para conectar ao SQL Server.")
    return email


@contextmanager
def _connect(settings: dict):
    server, database = settings.get("server"), settings.get("database")
    if not all(isinstance(value, str) and value.strip() for value in (server, database)):
        raise SqlSourceError("Preencha servidor e banco em sql_server no arquivo config/config.json.")
    auth = settings.get("authentication", "windows")
    options = {"Driver": DRIVER, "Server": server, "Database": database, "Encrypt": "yes", "TrustServerCertificate": "no"}
    if auth == "entra":
        options.update(Authentication="ActiveDirectoryInteractive", UID=validate_sql_email(settings.get("email")))
    elif auth == "windows":
        options["Trusted_Connection"] = "yes"
    elif auth == "sql":
        user, password = os.getenv("EVENTOS_SQL_USER"), os.getenv("EVENTOS_SQL_PASSWORD")
        if not user or not password:
            raise SqlSourceError("Defina EVENTOS_SQL_USER e EVENTOS_SQL_PASSWORD para usar autenticação SQL.")
        options.update(Authentication="SqlPassword", UID=user, PWD=password)
    else:
        raise SqlSourceError("Use 'entra', 'windows' ou 'sql' no campo sql_server.authentication.")
    try:
        import pyodbc
    except ImportError:
        raise SqlSourceError("A biblioteca pyodbc não está disponível nesta instalação.") from None
    if DRIVER not in pyodbc.drivers():
        raise SqlSourceError(f"Instale o {DRIVER} para usar a fonte SQL Server.")
    connection_string = ";".join(f"{key}={_odbc_value(value)}" for key, value in options.items())
    try:
        connection = pyodbc.connect(connection_string, timeout=120 if auth == "entra" else 10, autocommit=True)
    except pyodbc.Error as exc:
        state = exc.args[0] if exc.args and isinstance(exc.args[0], str) else ""
        code = f" SQLSTATE {state}." if re.fullmatch(r"[0-9A-Z]{5}", state) else ""
        if auth == "windows" and any(re.search(r"\(40607\)", str(arg)) for arg in exc.args[1:]):
            raise SqlSourceError(
                "O servidor não aceita autenticação integrada do Windows (40607). "
                "Use uma conta SQL autorizada e configure sql_server.authentication como 'sql'."
                + code
            ) from None
        if auth == "entra":
            raise SqlSourceError("Não foi possível concluir o login Microsoft Entra. Confira se a entrada foi concluída e se a conta tem acesso ao banco." + code) from None
        raise SqlSourceError("Não foi possível conectar ao SQL Server. Confira rede, autenticação e certificado." + code) from None
    with closing(connection):
        try:
            connection.timeout = QUERY_TIMEOUT_SECONDS
        except pyodbc.Error:
            raise SqlSourceError("Não foi possível configurar o tempo limite de consulta do SQL Server.") from None
        yield connection


def _validate_source(cursor, query: AgendaQuery) -> None:
    cursor.execute(f"SELECT TOP (0) {PROJECTION} FROM {query.relation}")
    if cursor.description[1][1] not in (date, datetime):
        raise SqlSourceError(f"A coluna de data de {query.name} deve ser do tipo date ou datetime no SQL Server.")


class InteractiveSqlSession:
    """Keep one authorized connection for the local web server."""

    def __init__(self):
        self._lock = Lock()
        self._stack = ExitStack()
        self._connection = None
        self._key = None

    def _disconnect(self) -> None:
        self._connection = None
        self._key = None
        self._stack.close()

    def close(self) -> None:
        with self._lock:
            self._disconnect()

    @contextmanager
    def connection(self, settings: dict):
        key = (settings.get("server"), settings.get("database"), validate_sql_email(settings.get("email")))
        with self._lock:
            if self._connection is not None and self._key != key:
                self._disconnect()
            if self._connection is not None:
                import pyodbc

                try:
                    with closing(self._connection.cursor()) as cursor:
                        cursor.execute("SELECT 1")
                        cursor.fetchone()
                except pyodbc.Error:
                    self._disconnect()
            if self._connection is None:
                self._connection = self._stack.enter_context(_connect(settings))
                self._key = key
            yield self._connection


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


def _sql_teacher_key(value: str) -> str:
    if re.fullmatch(r"[0-9]{1,38}", value):
        return value.lstrip("0") or "0"
    return value


def _read_batch(
    cursor,
    query: AgendaQuery,
    start_day: date,
    end_exclusive: date,
    teachers: list[str],
    wanted_keys: set[tuple[str, date]],
    token: CancellationToken,
):
    """Read one date window for a group of teachers.

    The filter keeps the shape `chave IN (...)` with a single date range, which the server
    resolves in a few seconds even on the institutional view. A JOIN with a table of periods
    exceeded the time limit on the same view.
    """
    parameters = ", ".join("?" for _ in teachers)
    sql = (
        f"SELECT {PROJECTION} FROM {query.relation} "
        "CROSS APPLY (VALUES (LTRIM(RTRIM(CONVERT(nvarchar(4000), [agenda].[matricula]))) COLLATE Latin1_General_100_BIN2)) AS [matricula_origem] ([texto]) "
        "CROSS APPLY (VALUES (CASE WHEN LEN([texto]) BETWEEN 1 AND 38 AND [texto] NOT LIKE N'%[^0-9]%' "
        "THEN CONVERT(nvarchar(38), TRY_CONVERT(decimal(38,0), [texto])) ELSE [texto] END)) AS [matricula_filtro] ([chave]) "
        f"WHERE ([matricula_filtro].[chave] IN ({parameters}) AND [matricula_filtro].[chave] <> N'') "
        "AND (([agenda].[data] >= ? AND [agenda].[data] < ?) OR [agenda].[data] IS NULL)"
    )
    wanted = {_sql_teacher_key(teacher): teacher for teacher in teachers}
    cursor.execute(sql, *wanted, start_day, end_exclusive)
    while rows := cursor.fetchmany(500):
        token.raise_if_cancelled()
        for raw_id, raw_date, raw_start, raw_end, raw_type, raw_description in rows:
            teacher = wanted.get(_sql_teacher_key(normalize_id(raw_id) or ""))
            scheduled_day = parse_date(raw_date)
            if teacher is None:
                raise SqlSourceError(f"{query.name} retornou uma matrícula fora do filtro. Confira o mapeamento das matrículas.")
            if scheduled_day is None:
                yield DwActivity(teacher, None, None, None, None, None, ("Data vazia ou inválida na view",))
                continue
            if not start_day <= scheduled_day < end_exclusive:
                raise SqlSourceError(f"{query.name} retornou uma data fora do período consultado. Confira o mapeamento da coluna data.")
            if (teacher, scheduled_day) not in wanted_keys:
                continue
            start, end = _sql_time(raw_start), _sql_time(raw_end)
            issues = () if start is not None and end is not None and end > start else ("Intervalo inválido na view",)
            yield DwActivity(teacher, scheduled_day, start, end, str(raw_type or ""), str(raw_description or ""), issues)


def inspect_sql_sources(settings: dict) -> list[str]:
    queries = _sources(settings)
    session = settings.get("_interactive_session")
    connect = session.connection if session else _connect
    with connect(settings) as connection, closing(connection.cursor()) as cursor:
        for query in queries:
            try:
                _validate_source(cursor, query)
            except SqlSourceError:
                raise
            except Exception:
                raise SqlSourceError(f"Não foi possível validar {query.name}. Confira o SQL, as colunas e as permissões.") from None
    return [query.name for query in queries]


def _agenda_batches(wanted_keys: set[tuple[str, date]]) -> list[tuple[date, date, list[str]]]:
    """Split the requested days into windows of up to DAYS_PER_QUERY days.

    Each window starts at a requested day, so gaps without requests are skipped, and ends
    right after its last requested day. Teachers with requests in the window share queries.
    """
    teachers_by_day: dict[date, set[str]] = defaultdict(set)
    for teacher, day in wanted_keys:
        teachers_by_day[day].add(teacher)
    days = sorted(teachers_by_day)
    batches: list[tuple[date, date, list[str]]] = []
    index = 0
    while index < len(days):
        start = days[index]
        limit = start + timedelta(days=DAYS_PER_QUERY)
        teachers: set[str] = set()
        while index < len(days) and days[index] < limit:
            teachers |= teachers_by_day[days[index]]
            index += 1
        end = days[index - 1] + timedelta(days=1)
        ordered = sorted(teachers)
        batches.extend((start, end, ordered[offset:offset + TEACHERS_PER_QUERY]) for offset in range(0, len(ordered), TEACHERS_PER_QUERY))
    return batches


def load_sql_activities(
    settings: dict,
    wanted_keys: set[tuple[str, date]],
    token: CancellationToken,
    on_progress: Callable[[int, int], None],
) -> list[DwActivity]:
    queries = _sources(settings)
    teacher_ids = {teacher for teacher, _ in wanted_keys}
    if len({_sql_teacher_key(teacher) for teacher in teacher_ids}) != len(teacher_ids):
        raise SqlSourceError("As solicitações têm matrículas que diferem apenas pelos zeros iniciais. Padronize esses códigos antes de consultar a agenda.")
    batches = _agenda_batches(wanted_keys)
    total = len(queries) * len(batches)
    activities: dict[DwActivity, None] = {}
    processed = 0
    token.raise_if_cancelled()
    session = settings.get("_interactive_session")
    connect = session.connection if session else _connect
    with connect(settings) as connection, closing(connection.cursor()) as cursor:
        for query in queries:
            token.raise_if_cancelled()
            try:
                _validate_source(cursor, query)
            except (SqlSourceError, CancelledError):
                raise
            except Exception:
                raise SqlSourceError(f"Não foi possível validar a estrutura de {query.name}. Confira o SQL e as permissões.") from None
            for start, end, teachers in batches:
                token.raise_if_cancelled()
                try:
                    activities.update(dict.fromkeys(_read_batch(cursor, query, start, end, teachers, wanted_keys, token)))
                except (SqlSourceError, CancelledError):
                    raise
                except Exception as exc:
                    token.raise_if_cancelled()
                    state = exc.args[0] if exc.args and isinstance(exc.args[0], str) else ""
                    context = f"{query.name}, lote {processed + 1}/{total}, período {start:%d/%m/%Y} a {end - timedelta(days=1):%d/%m/%Y}"
                    if state in ("HYT00", "HYT01") or any("query timeout expired" in str(arg).lower() for arg in exc.args[1:]):
                        raise SqlSourceError(f"Tempo limite de consulta excedido em {context} (limite por consulta: {QUERY_TIMEOUT_SECONDS} s).") from None
                    code = f" SQLSTATE {state}." if re.fullmatch(r"[0-9A-Z]{5}", state) else ""
                    raise SqlSourceError(f"Falha na consulta de {context}.{code}") from None
                processed += 1
                on_progress(processed, total)
    token.raise_if_cancelled()
    return list(activities)
