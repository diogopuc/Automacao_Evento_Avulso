import io
import json
import threading
import time
from datetime import date, time as clock_time
from unittest.mock import Mock
from urllib.request import Request, urlopen

from openpyxl import Workbook, load_workbook

from app import web


def test_web_opens_after_serving_html_even_if_terminal_log_fails(monkeypatch):
    monkeypatch.setattr(web.BaseHTTPRequestHandler, "log_message", Mock(side_effect=OSError("terminal encerrado")))
    browser = Mock(return_value=True)
    monkeypatch.setattr(web.webbrowser, "open", browser)
    with web.WebServer(0) as server:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        url = f"http://127.0.0.1:{server.server_port}"
        try:
            web.open_when_ready(server.server_port, url)
            browser.assert_called_once_with(url)
            with urlopen(url, timeout=5) as response:
                assert response.status == 200
                assert b"Eventos Avulsos" in response.read()
        finally:
            server.shutdown()
            thread.join()


def test_web_runs_a_workbook_check_and_serves_both_reports(tmp_path, monkeypatch):
    source = tmp_path / "1. LETIVA"
    source.mkdir()
    workbook = Workbook()
    workbook.active.append(["Matrícula", "Data", "Início", "Fim"])
    workbook.active.append(["123", date(2026, 12, 9), clock_time(8), clock_time(10)])
    workbook.save(source / "solicitacoes.xlsx")
    base = tmp_path / "base.xlsx"
    workbook = Workbook()
    workbook.active.append([
        "MATRICULA_ADP", "DATA", "HORARIO_INICIO HR Relogio", "HORARIO_FIM HR Relogio",
        "TIPO_ATIVIDADE", "DISCIPLINA_ATIVIDADE_NOME",
    ])
    workbook.active.append(["123", date(2026, 12, 9), clock_time(9), clock_time(10), "Letiva", "Aula"])
    workbook.save(base)
    config = {
        "input_directory": str(tmp_path), "output_directory": str(tmp_path / "resultados"),
        "source_folders": [{"name": source.name}],
        "profiles": [{"id": "teste", "name": "Teste", "sheet_names": [], "header_row": 1,
                      "first_data_row": 2, "fields": {
                          "matricula": {"column": "A"}, "data": {"column": "B"},
                          "inicio": {"column": "C"}, "fim": {"column": "D"},
                      }}],
    }
    monkeypatch.setattr(web, "load_config", lambda: config)
    with web.WebServer(0) as server:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()

        def request(path, payload=None):
            data = None if payload is None else json.dumps(payload).encode()
            with urlopen(Request(f"http://127.0.0.1:{server.server_port}{path}", data, {
                "Content-Type": "application/json",
            }), timeout=5) as response:
                return response.read()

        try:
            options = {"source": "excel", "profile": "teste", "excelPath": str(base),
                       "start": "2026-12-08", "end": "2026-12-10"}
            assert json.loads(request("/api/config"))["profiles"][0]["id"] == "teste"
            assert "validada" in json.loads(request("/api/validate-source", options))["message"]
            preview = json.loads(request("/api/preview", options))
            assert preview["count"] == 1
            assert preview["file"] == "solicitacoes.xlsx"
            assert preview["mapping"]["inicio"] == "C - Início"
            request("/api/run", options)
            deadline = time.monotonic() + 6
            while time.monotonic() < deadline:
                state = json.loads(request("/api/state"))
                if state["status"] not in ("running", "cancelling"):
                    break
                time.sleep(0.03)
            assert state["status"] == "completed", state
            assert state["summary"]["conflicts"] == 1
            workbook = load_workbook(io.BytesIO(request("/api/reports/letivas")))
            assert workbook.sheetnames == ["Letivas"]
            workbook.close()
            workbook = load_workbook(io.BytesIO(request("/api/reports/detalhes")))
            assert "Detalhamento de conflitos" in workbook.sheetnames
            workbook.close()
        finally:
            server.shutdown()
            thread.join()
