from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
import threading
import webbrowser
from collections import deque
from contextlib import suppress
from dataclasses import asdict
from datetime import date, datetime, time, timedelta
from http import HTTPStatus
from http.client import HTTPConnection, HTTPException
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit
from zipfile import BadZipFile
from uuid import uuid4

from openpyxl import load_workbook

from .config import application_root, load_config, profiles, source_folders
from .discovery import discover_excel_files, validate_input_directory
from .dw import inspect_dw_export
from .logging_config import configure_logging
from .models import CancelledError, CancellationToken, Coverage, Profile
from .normalize import parse_date
from .orchestrator import Processor
from .reader import preview_mapping
from .sql_source import inspect_sql_sources

ROOT = application_root()
FRONTEND = ROOT / "frontend"
PAGES = {"/", "/verificacao", "/acompanhamento", "/relatorios", "/pastas"}
REPORTS = {
    "letivas": "irregularidades_let_ev.xlsx",
    "detalhes": "detalhes_irregularidades_EV.xlsx",
}
STATIC = {
    "/": (FRONTEND / "index.html", "text/html; charset=utf-8"),
    "/style.css": (FRONTEND / "style.css", "text/css; charset=utf-8"),
    "/app.js": (FRONTEND / "app.js", "text/javascript; charset=utf-8"),
    **{f"/assets/{name}": (ROOT / "assets" / name, "image/png") for name in (
        "logoPUCPRBranca.png", "favicon.png",
    )},
}
EXCEL_DIALOG = threading.Lock()


def directories(config: dict) -> tuple[Path, Path]:
    return (
        ROOT / (config.get("input_directory") or "."),
        ROOT / (config.get("output_directory") or "resultados"),
    )


def project_folders(config: dict) -> dict[str, Path]:
    inputs, output = directories(config)
    return {"input": inputs, "data": ROOT / "dados", "output": output,
            "versions": output / "versionamento", "logs": output / "logs"}


def report_cell(value):
    if isinstance(value, datetime):
        return value.strftime("%d/%m/%Y %H:%M")
    if isinstance(value, date):
        return value.strftime("%d/%m/%Y")
    if isinstance(value, time):
        return value.strftime("%H:%M")
    return str(value) if isinstance(value, timedelta) else value


def read_letivas_report(path: Path, query: str) -> dict:
    page_size = 25
    try:
        page = max(1, int(parse_qs(query).get("page", ["1"])[0]))
    except ValueError:
        page = 1
    with path.open("rb") as file:
        workbook = load_workbook(file, read_only=True, data_only=True)
        try:
            if "Letivas" not in workbook.sheetnames:
                raise ValueError("A aba Letivas não está disponível no relatório.")
            sheet = workbook["Letivas"]
            columns = next(sheet.iter_rows(max_row=1, values_only=True), ())
            total = max(0, sheet.max_row - 1)
            pages = max(1, (total + page_size - 1) // page_size)
            page = min(page, pages)
            first = 2 + (page - 1) * page_size
            rows = [[report_cell(value) for value in row] for row in sheet.iter_rows(
                min_row=first, max_row=min(sheet.max_row, first + page_size - 1), values_only=True,
            )] if total else []
            return {"columns": columns, "rows": rows, "total": total, "page": page, "pages": pages}
        finally:
            workbook.close()


def excel_base(options: dict) -> Path:
    path = options.get("excelPath", "")
    if not isinstance(path, str) or not path.strip():
        raise ValueError("Informe o caminho da base Excel.")
    base = ROOT / path.strip()
    if base.suffix.lower() not in (".xlsx", ".xlsm") or not base.is_file():
        raise ValueError("Selecione um arquivo Excel existente (.xlsx ou .xlsm).")
    return base


def select_excel_path(options: dict) -> str | None:
    try:
        import tkinter as tk
        from tkinter import filedialog
    except ImportError:
        raise ValueError("O seletor de arquivos está indisponível. Digite ou cole o caminho da base Excel.") from None

    if not EXCEL_DIALOG.acquire(blocking=False):
        raise RuntimeError("Já existe uma janela de seleção de arquivo aberta.")
    try:
        path = options.get("excelPath")
        current = ROOT / path.strip() if isinstance(path, str) and path.strip() else ROOT / "dados"
        folder = current if current.is_dir() else current.parent
        dialog = tk.Tk()
        try:
            dialog.withdraw()
            dialog.attributes("-topmost", True)
            selected = filedialog.askopenfilename(
                parent=dialog,
                title="Selecionar base Excel",
                initialdir=str(folder if folder.is_dir() else ROOT),
                filetypes=[("Planilhas Excel", ("*.xlsx", "*.xlsm"))],
            )
        finally:
            dialog.destroy()
        return str(excel_base({"excelPath": selected})) if selected else None
    except tk.TclError:
        raise ValueError("Não foi possível abrir o seletor. Digite ou cole o caminho da base Excel.") from None
    finally:
        EXCEL_DIALOG.release()


def validate_source(options: dict) -> str:
    if options.get("source") == "excel":
        try:
            _, total = inspect_dw_export(excel_base(options))
        except BadZipFile:
            raise ValueError("A base selecionada não é uma planilha Excel válida.") from None
        return f"Base Excel validada. Linhas informadas: {total}." if total else "Colunas da base Excel validadas."
    if options.get("source") == "sql":
        sources = inspect_sql_sources(load_config().get("sql_server", {}))
        return "Consultas validadas: " + ", ".join(sources)
    raise ValueError("Selecione a fonte da agenda.")


def selected_profile(config: dict, options: dict) -> Profile:
    profile = next((item for item in profiles(config) if item.id == options.get("profile")), None)
    if profile is None:
        raise ValueError("Selecione um perfil de template válido.")
    return profile


def inspect_requests(options: dict) -> dict:
    config = load_config()
    profile = selected_profile(config, options)
    input_dir, _ = directories(config)
    found, missing = validate_input_directory(input_dir, source_folders(config))
    files = [file for _, folder in found for file in discover_excel_files(folder)[0]]
    if not files:
        raise ValueError("Nenhuma planilha de solicitações encontrada nas pastas de entrada.")
    try:
        sheet, mapping, _ = preview_mapping(files[0], profile, limit=0)
    except (BadZipFile, ValueError) as exc:
        raise ValueError(f"{files[0].name}: {exc}") from None
    return {"count": len(files), "file": files[0].name, "sheet": sheet, "mapping": mapping,
            "missing": [folder.name for folder in missing]}


class Execution:
    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.token = CancellationToken()
        self.logs: deque[str] = deque(maxlen=70)
        self.state = {"status": "idle", "stage": "Aguardando execução", "progress": 0}

    def snapshot(self) -> dict:
        with self.lock:
            return {**self.state, "logs": list(self.logs)}

    def start(self, options: dict) -> None:
        config = load_config()
        input_dir, output_dir = directories(config)
        profile = selected_profile(config, options)
        source = options.get("source")
        if source not in ("sql", "excel"):
            raise ValueError("Selecione a fonte da agenda.")
        base, coverage = None, None
        if source == "excel":
            base = excel_base(options)
            raw_start, raw_end = options.get("start"), options.get("end")
            if raw_start or raw_end:
                start, end = parse_date(raw_start), parse_date(raw_end)
                if not start or not end or start > end:
                    raise ValueError("Informe as duas datas de cobertura em ordem cronológica.")
                coverage = Coverage(True, start, end)
        with self.lock:
            if self.state["status"] in ("running", "cancelling"):
                raise RuntimeError("Já existe uma execução em andamento.")
            self.token = CancellationToken()
            self.logs.clear()
            self.state = {"status": "running", "stage": "Iniciando verificação", "progress": 0}
        threading.Thread(
            target=self._run, args=(config, input_dir, output_dir, profile, base, coverage, source),
            daemon=True,
        ).start()

    def _run(self, config, input_dir, output_dir, profile, base, coverage, source) -> None:
        def log(message: str) -> None:
            with self.lock:
                self.logs.append(message)

        def progress(stage: str, percent: int | None, item: str | None) -> None:
            with self.lock:
                self.state["stage"] = f"{stage} · {item}" if item else stage
                if percent is not None:
                    self.state["progress"] = percent

        logger = None
        try:
            logger = configure_logging(output_dir / "logs", uuid4().hex, log)
            processor = Processor(config, logger, progress)
            processor.run(input_dir, output_dir, profile, base, coverage, self.token, source=source)
            with self.lock:
                self.state.update(status="completed", stage=processor.last_summary.status, progress=100,
                                  summary=asdict(processor.last_summary))
        except CancelledError:
            with self.lock:
                self.state.update(status="cancelled", stage="Execução cancelada.")
        except Exception as exc:
            with self.lock:
                self.state.update(status="failed", stage=str(exc) or "Falha durante a execução.")
        finally:
            if logger:
                for handler in logger.handlers[:]:
                    logger.removeHandler(handler)
                    handler.close()

    def cancel(self) -> None:
        with self.lock:
            if self.state["status"] == "running" and self.state["progress"] < 90:
                self.token.cancel()
                self.state.update(status="cancelling", stage="Cancelamento solicitado")


class WebServer(ThreadingHTTPServer):
    def __init__(self, port: int):
        self.execution = Execution()
        super().__init__(("127.0.0.1", port), Handler)


class Handler(BaseHTTPRequestHandler):
    server: WebServer

    def log_message(self, format: str, *args) -> None:
        if sys.stderr is not None:
            with suppress(OSError, ValueError):
                super().log_message(format, *args)

    def _local(self) -> bool:
        host = self.headers.get("Host")
        port = self.server.server_port
        origin = self.headers.get("Origin")
        if host not in (f"127.0.0.1:{port}", f"localhost:{port}") or (origin and origin != f"http://{host}"):
            self._json({"error": "Acesse a página pelo endereço local do aplicativo."}, HTTPStatus.FORBIDDEN)
            return False
        return True

    def _headers(self, content_type: str, size: int, status: int = 200, filename: str | None = None) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(size))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy", "default-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'")
        if filename:
            self.send_header("Content-Disposition", f'attachment; filename="{filename}"')
        self.end_headers()

    def _json(self, value: dict, status: int = 200) -> None:
        data = json.dumps(value, ensure_ascii=False).encode("utf-8")
        self._headers("application/json; charset=utf-8", len(data), status)
        self.wfile.write(data)

    def do_GET(self) -> None:
        if not self._local():
            return
        url = urlsplit(self.path)
        path = url.path
        report = path.removeprefix("/api/reports/") if path.startswith("/api/reports/") else ""
        try:
            if path in STATIC or path in PAGES:
                file, content_type = STATIC["/" if path in PAGES else path]
                data = file.read_bytes()
                self._headers(content_type, len(data))
                self.wfile.write(data)
            elif path == "/api/state":
                self._json(self.server.execution.snapshot())
            elif path == "/api/config":
                config = load_config()
                _, output_dir = directories(config)
                self._json({
                    "profiles": [{"id": p.id, "name": p.name} for p in profiles(config)],
                    "source": config.get("agenda_source", "excel"),
                    "folders": {key: {"path": str(folder.resolve()), "exists": folder.is_dir()}
                                for key, folder in project_folders(config).items()},
                    "excelPath": str(ROOT / "dados" / "base_dw.xlsx"),
                    "reports": {key: (output_dir / filename).is_file() for key, filename in REPORTS.items()},
                })
            elif path == "/api/reports/letivas/preview":
                _, output_dir = directories(load_config())
                with self.server.execution.lock:
                    if self.server.execution.state["status"] in ("running", "cancelling"):
                        self._json({"error": "Aguarde o término da execução."}, HTTPStatus.CONFLICT)
                        return
                    preview = read_letivas_report(output_dir / REPORTS["letivas"], url.query)
                self._json(preview)
            elif report in REPORTS:
                filename = REPORTS[report]
                _, output_dir = directories(load_config())
                with self.server.execution.lock:
                    if self.server.execution.state["status"] in ("running", "cancelling"):
                        self._json({"error": "Aguarde o término da execução."}, HTTPStatus.CONFLICT)
                        return
                    file = (output_dir / filename).open("rb")
                with file:
                    self._headers("application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", file.seek(0, 2), filename=filename)
                    file.seek(0)
                    shutil.copyfileobj(file, self.wfile)
            else:
                self._json({"error": "Página não encontrada."}, HTTPStatus.NOT_FOUND)
        except FileNotFoundError:
            self._json({"error": "Arquivo ainda indisponível."}, HTTPStatus.NOT_FOUND)
        except (OSError, ValueError, BadZipFile) as exc:
            if not isinstance(exc, (BrokenPipeError, ConnectionResetError)):
                self._json({"error": str(exc)}, HTTPStatus.INTERNAL_SERVER_ERROR)

    def do_POST(self) -> None:
        if not self._local():
            return
        try:
            size = int(self.headers.get("Content-Length", "0"))
            if not 0 < size <= 8192 or self.headers.get_content_type() != "application/json":
                raise ValueError("Envie uma solicitação JSON válida.")
            options = json.loads(self.rfile.read(size))
            if not isinstance(options, dict):
                raise ValueError("Configuração da execução inválida.")
            if self.path == "/api/run":
                self.server.execution.start(options)
            elif self.path == "/api/cancel":
                self.server.execution.cancel()
            elif self.path == "/api/validate-source":
                self._json({"message": validate_source(options)})
                return
            elif self.path == "/api/preview":
                self._json(inspect_requests(options))
                return
            elif self.path == "/api/select-excel":
                self._json({"excelPath": select_excel_path(options)})
                return
            elif self.path == "/api/open-folder":
                folder = project_folders(load_config()).get(str(options.get("folder", "")))
                if folder is None or not folder.is_dir():
                    raise ValueError("A pasta do projeto ainda não está disponível.")
                if sys.platform != "win32":
                    raise ValueError("Abra o caminho exibido no gerenciador de arquivos.")
                os.startfile(folder)
                self._json({"opened": True})
                return
            else:
                self._json({"error": "Ação não encontrada."}, HTTPStatus.NOT_FOUND)
                return
            self._json(self.server.execution.snapshot(), HTTPStatus.ACCEPTED)
        except RuntimeError as exc:
            self._json({"error": str(exc)}, HTTPStatus.CONFLICT)
        except (OSError, ValueError) as exc:
            self._json({"error": str(exc)}, HTTPStatus.BAD_REQUEST)


def open_when_ready(port: int, url: str) -> None:
    connection = HTTPConnection("127.0.0.1", port, timeout=5)
    try:
        connection.request("GET", "/")
        with connection.getresponse() as response:
            if response.status != HTTPStatus.OK:
                print(f"Falha ao carregar a página inicial (HTTP {response.status}).", flush=True)
                return
    except (OSError, HTTPException) as exc:
        print(f"Falha ao testar a página inicial: {exc}", flush=True)
        return
    finally:
        connection.close()
    if not webbrowser.open(url):
        print(f"Abra este endereço no navegador: {url}", flush=True)


def main() -> None:
    parser = argparse.ArgumentParser(description="Interface web local de Eventos Avulsos")
    parser.add_argument("--port", type=int, default=8080)
    parser.add_argument("--open", action="store_true", help="Abre a página no navegador")
    args = parser.parse_args()
    if not 1 <= args.port <= 65535 or args.port in (3000, 3001):
        parser.error("Escolha uma porta entre 1 e 65535, diferente de 3000 e 3001.")
    try:
        server = WebServer(args.port)
    except OSError as exc:
        parser.exit(1, f"Não foi possível usar a porta {args.port}. Informe outra com --port. ({exc})\n")
    with server:
        url = f"http://127.0.0.1:{server.server_port}"
        print(f"Eventos Avulsos em {url}. Mantenha esta janela aberta durante o uso.", flush=True)
        if args.open:
            threading.Thread(target=open_when_ready, args=(server.server_port, url), daemon=True).start()
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            server.execution.cancel()


if __name__ == "__main__":
    main()
