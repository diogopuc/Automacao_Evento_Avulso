import io
import json
import threading
import sys
import time
from datetime import date, time as clock_time
from types import SimpleNamespace
from unittest.mock import Mock
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import pytest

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
    for registration in range(200, 230):
        workbook.active.append([str(registration), date(2026, 12, 9), clock_time(8), clock_time(10)])
    workbook.save(source / "solicitacoes.xlsx")
    base = tmp_path / "base.xlsx"
    workbook = Workbook()
    workbook.active.append([
        "MATRICULA_ADP", "DATA", "HORARIO_INICIO HR Relogio", "HORARIO_FIM HR Relogio",
        "TIPO_ATIVIDADE", "DISCIPLINA_ATIVIDADE_NOME",
    ])
    workbook.active.append(["123", date(2026, 12, 9), clock_time(9), clock_time(10), "Letiva", "Aula"])
    workbook.save(base)
    dialog = Mock()
    choose = Mock(side_effect=[base.as_posix(), ""])
    monkeypatch.setitem(sys.modules, "tkinter", SimpleNamespace(
        Tk=lambda: dialog, TclError=RuntimeError,
        filedialog=SimpleNamespace(askopenfilename=choose),
    ))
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
            selected = json.loads(request("/api/select-excel", {"excelPath": str(base.parent)}))
            assert selected["excelPath"] == str(base)
            assert choose.call_args.kwargs["initialdir"] == str(base.parent)
            assert json.loads(request("/api/select-excel", selected))["excelPath"] is None
            assert dialog.destroy.call_count == 2
            options = {"source": "excel", "profile": "teste", **selected,
                       "start": "2026-12-08", "end": "2026-12-10"}
            assert json.loads(request("/api/config"))["profiles"][0]["id"] == "teste"
            assert "validada" in json.loads(request("/api/validate-source", options))["message"]
            preview = json.loads(request("/api/preview", options))
            assert preview["count"] == 1
            assert preview["file"] == "solicitacoes.xlsx"
            assert preview["mapping"]["inicio"] == "C - Início"
            def run_and_wait(options):
                request("/api/run", options)
                deadline = time.monotonic() + 6
                while time.monotonic() < deadline:
                    state = json.loads(request("/api/state"))
                    if state["status"] == "completed":
                        return state
                    assert state["status"] in ("running", "cancelling"), state
                    time.sleep(0.03)
                raise AssertionError("A verificação não terminou dentro do prazo.")

            state = run_and_wait(options)
            assert state["summary"]["conflicts"] == 1
            workbook = load_workbook(io.BytesIO(request("/api/reports/letivas")))
            assert workbook.sheetnames == ["Letivas"]
            columns, *rows = workbook["Letivas"].values
            assert len(rows) == 31
            assert rows[-1][columns.index("Matrícula")] == "229"
            result_column = columns.index("Resultado da verificação")
            assert rows[0][result_column].startswith("Conflito")
            workbook.close()
            assert b'data-page="/relatorios"' in request("/relatorios")
            with pytest.raises(HTTPError) as removed_preview:
                request("/api/reports/letivas/preview")
            assert removed_preview.value.code == 404
            removed_preview.value.close()
            assert json.loads(request("/api/config"))["folders"]["output"]["exists"]
            workbook = load_workbook(io.BytesIO(request("/api/reports/detalhes")))
            assert "Detalhamento de conflitos" in workbook.sheetnames
            workbook.close()

            workbook = load_workbook(source / "solicitacoes.xlsx")
            workbook.active.append(["123", date(2026, 12, 9), clock_time(9), clock_time(11)])
            workbook.active.append(["123", date(2026, 12, 9), clock_time(11), clock_time(12)])
            workbook.save(source / "solicitacoes.xlsx")
            workbook.close()
            state = run_and_wait(options)
            assert state["summary"]["conflicts"] == 2
            assert state["summary"]["conflict_occurrences"] == 4
            assert state["summary"]["no_conflicts"] == 31
            assert state["summary"]["not_verified"] == 0
            workbook = load_workbook(io.BytesIO(request("/api/reports/letivas")))
            columns, *rows = workbook["Letivas"].values
            result_column = columns.index("Resultado da verificação")
            assert "solicitacoes.xlsx" in rows[0][result_column]
            assert "linha 33" in rows[0][result_column]
            assert "Conflito com atividade do Agenda" in rows[0][result_column]
            assert "Conflito com outra solicitação avulsa" in rows[0][result_column]
            assert rows[-1][result_column] == "Sem conflito."
            workbook.close()
        finally:
            server.shutdown()
            thread.join()


def test_web_rejects_invalid_actions_with_clear_messages(tmp_path, monkeypatch):
    (tmp_path / "1. LETIVA").mkdir()
    config = {
        "input_directory": str(tmp_path), "output_directory": str(tmp_path / "resultados"),
        "source_folders": [{"name": "1. LETIVA"}],
        "profiles": [{"id": "teste", "name": "Teste", "sheet_names": [], "header_row": 1,
                      "first_data_row": 2, "fields": {"matricula": {"column": "A"}, "data": {"column": "B"}}}],
    }
    monkeypatch.setattr(web, "load_config", lambda: config)
    opened = Mock()
    monkeypatch.setattr(web.os, "startfile", opened, raising=False)
    monkeypatch.setattr(web.sys, "platform", "win32")
    with web.WebServer(0) as server:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()

        def post(path, payload):
            request = Request(f"http://127.0.0.1:{server.server_port}{path}", json.dumps(payload).encode(),
                              {"Content-Type": "application/json"})
            try:
                with urlopen(request, timeout=5) as response:
                    return response.status, json.loads(response.read())
            except HTTPError as error:
                with error:
                    return error.code, json.loads(error.read())

        try:
            assert post("/api/preview", {"profile": "teste"}) == (400, {"error": "Nenhuma planilha de solicitações encontrada nas pastas de entrada."})
            assert post("/api/preview", {"profile": "outro"})[1]["error"] == "Selecione um perfil de template válido."
            assert post("/api/validate-source", {})[1]["error"] == "Selecione a fonte da agenda."
            assert post("/api/validate-source", {"source": "sql", "sqlEmail": "invalido"})[1]["error"].startswith("Informe um e-mail corporativo válido")
            assert post("/api/run", {"profile": "teste", "source": "letivas"})[1]["error"] == "Selecione a fonte da agenda."
            pos_only_start = {"profile": "teste", "source": "sql", "sqlEmail": "docente@example.org", "posStart": "2026-12-01"}
            assert post("/api/run", pos_only_start)[1]["error"] == "Informe as duas datas do período da pós-graduação em ordem cronológica."
            assert post("/api/run", {**pos_only_start, "posEnd": "2026-11-30"})[0] == 400
            assert post("/api/open-folder", {"folder": "../.."})[1]["error"] == "A pasta do projeto ainda não está disponível."
            assert post("/api/open-folder", {"folder": "input"}) == (200, {"opened": True})
            opened.assert_called_once_with(tmp_path)
            assert post("/api/desconhecida", {}) == (404, {"error": "Ação não encontrada."})
        finally:
            server.shutdown()
            thread.join()


def test_static_files_are_served_from_bundled_resources():
    for path, (file, _) in web.STATIC.items():
        assert file.is_file(), path


def test_terminal_logs_only_failed_requests(monkeypatch):
    logged = Mock()
    monkeypatch.setattr(web.BaseHTTPRequestHandler, "log_message", logged)
    with web.WebServer(0) as server:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        base = f"http://127.0.0.1:{server.server_port}"
        try:
            for _ in range(3):
                with urlopen(f"{base}/api/state", timeout=5) as response:
                    assert response.status == 200
            with pytest.raises(HTTPError) as missing:
                urlopen(f"{base}/nao-existe", timeout=5)
            missing.value.close()
        finally:
            server.shutdown()
            thread.join()
    assert logged.call_count == 1
    assert "/nao-existe" in logged.call_args.args[1]
