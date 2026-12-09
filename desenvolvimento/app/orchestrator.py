from __future__ import annotations

import logging
from datetime import datetime, timedelta
from pathlib import Path
from uuid import uuid4

from .conflicts import check_conflicts
from .discovery import discover_excel_files, output_is_safe, validate_input_directory
from .dw import load_dw_export
from .exporter import export_report
from .models import CancelledError, CancellationToken, Coverage, RunSummary
from .profiles import Profile
from .reader import read_requests
from .rest_rules import check_rest_rules
from .sql_source import load_sql_activities


class Processor:
    def __init__(self, config: dict, logger: logging.Logger, progress=lambda *_: None):
        self.config, self.logger, self.progress = config, logger, progress
        self.last_summary: RunSummary | None = None

    def _stage(self, name: str, percentage: int | None = None, current: str | None = None) -> None:
        suffix = f" — {current}" if current else ""
        self.logger.info("%s%s", name, suffix)
        self.progress(name, percentage, current)

    def validate(self, input_dir: Path):
        from .config import source_folders

        return validate_input_directory(input_dir, source_folders(self.config))

    def run(self, input_dir: Path, output_dir: Path, profile: Profile, dw_file: Path | None, coverage: Coverage | None, token: CancellationToken, *, source: str = "excel") -> Path:
        from .config import source_folders

        execution_id = str(uuid4())
        if source not in ("excel", "sql", "letivas"):
            raise ValueError("Escolha Excel, SQL Server ou Somente letivas.")
        if source == "excel" and (dw_file is None or not dw_file.is_file()):
            raise ValueError("Selecione a base Excel exportada da view.")
        internal_only = source == "letivas"
        source_label = "Somente solicitações letivas" if internal_only else "SQL Server · Agenda Docente"
        if source == "excel":
            source_label = f"Arquivo exportado da view: {dw_file.name}"
        summary = RunSummary(execution_id, datetime.now().isoformat(timespec="seconds"), source_label)
        folders = source_folders(self.config)
        if not output_is_safe(output_dir, input_dir, folders):
            raise ValueError("A pasta de saída não pode ficar dentro de uma pasta de origem habilitada.")
        self._stage("Validando configurações")
        found, missing = self.validate(input_dir)
        if not found:
            raise ValueError("Nenhuma pasta de origem habilitada foi encontrada.")

        issues = [["Pasta ausente", folder.name, "Pasta habilitada não encontrada"] for folder in missing]
        file_rows: list[list[object]] = []
        records = []
        self._stage("Localizando arquivos")
        work = []
        for folder, path in found:
            eligible, ignored = discover_excel_files(path)
            summary.files_found += len(eligible)
            for item in ignored:
                file_rows.append([folder.name, item.name, "Ignorado", "Temporário ou formato não suportado"])
            if not eligible:
                issues.append(["Pasta sem arquivo", folder.name, "Nenhum arquivo disponível para processamento"])
            work.extend((folder, item) for item in eligible)
        if not work:
            raise ValueError("Nenhum arquivo Excel elegível foi encontrado nas pastas disponíveis.")
        for index, (folder, file) in enumerate(work, 1):
            token.raise_if_cancelled()
            self._stage("Lendo solicitações", 5 + int(index / len(work) * 45), file.name)
            try:
                loaded, warnings = read_requests(file, profile, token)
                records.extend(loaded)
                summary.files_processed += 1
                file_rows.append([folder.name, file.name, "Processado", "; ".join(warnings)])
                issues.extend([["Leitura", file.name, warning] for warning in warnings])
            except CancelledError:
                self.logger.info("Cancelamento solicitado durante a leitura de %s", file.name)
                raise
            except Exception as exc:
                summary.files_with_error += 1
                summary.status = "Concluído com pendências"
                file_rows.append([folder.name, file.name, "Erro", str(exc)])
                issues.append(["Arquivo", file.name, str(exc)])
                self.logger.exception("Falha ao ler arquivo %s", file.name)

        summary.letivas = len(records)
        activities = []
        failed: str | None = None
        try:
            wanted_keys = {
                (record.matricula, day)
                for record in records
                if not record.issues
                for day in (record.activity_date - timedelta(days=1), record.activity_date, record.activity_date + timedelta(days=1))
            }
            if internal_only:
                self._stage("Comparação entre solicitações letivas", 70)
            elif not wanted_keys:
                self._stage("Consulta de agenda dispensada", 70, "não há Evento Avulso válido para comparar")
            elif source == "sql":
                self._stage("Consultando o Agenda Docente", 55)
                activities = load_sql_activities(
                    self.config.get("sql_server", {}), wanted_keys, token,
                    lambda done, total: self._stage("Consultando o Agenda Docente", 55 + int(done / total * 15), f"{done} de {total} lotes"),
                )
                days = [day for _, day in wanted_keys]
                coverage = Coverage(True, min(days), max(days))
            else:
                self._stage("Carregando arquivo exportado da view", 55, dw_file.name)
                activities = load_dw_export(
                    dw_file,
                    token,
                    lambda done, total: self._stage(
                        "Carregando arquivo exportado da view",
                        55 + int(done / total * 15) if total else 70,
                        f"{done:,} de {total:,} linhas" if total else f"{done:,} linhas processadas",
                    ),
                    wanted_keys,
                )
        except CancelledError:
            self.logger.info("Cancelamento confirmado durante a leitura do arquivo da view.")
            raise
        except Exception as exc:
            failed = f"falha ao consultar a fonte da agenda: {exc}"
            summary.status = "Concluído com pendências"
            issues.append(["Fonte da agenda", source_label, failed])
            self.logger.error("Falha ao consultar a fonte da agenda: %s", failed)

        if missing or summary.files_with_error:
            reason = "há pastas de origem ausentes ou arquivos não processados; a verificação pode estar incompleta"
            failed = f"{failed}; {reason}" if failed else reason

        self._stage("Verificando conflitos", 75)
        token.raise_if_cancelled()
        details = check_conflicts(records, activities, coverage, failed, internal_only=internal_only)
        if internal_only:
            for record in records:
                record.intrajornada_message = record.interjornada_message = "Não verificado - modo Somente letivas."
        else:
            self._stage("Validando intrajornada e interjornada", 82)
            check_rest_rules(records, activities, coverage, failed)
        summary.conflicts = sum(record.result_message.startswith("Conflito") for record in records)
        summary.no_conflicts = sum(record.result_message.startswith("Sem conflito") for record in records)
        summary.not_verified = len(records) - summary.conflicts - summary.no_conflicts
        summary.conflict_occurrences = len(details)
        summary.intra_irregular = sum(r.intrajornada_message.startswith("Não conforme") for r in records)
        summary.inter_irregular = sum(r.interjornada_message.startswith("Não conforme") for r in records)
        summary.rest_not_verified = sum(r.intrajornada_message.startswith("Não verificado") or r.interjornada_message.startswith("Não verificado") for r in records)
        if issues or summary.not_verified or summary.intra_irregular or summary.inter_irregular or (summary.rest_not_verified and not internal_only):
            summary.status = "Concluído com pendências"
        self._stage("Gerando relatório", 90)
        token.raise_if_cancelled()
        output = export_report(output_dir, summary, records, details, file_rows, issues)
        self.last_summary = summary
        self._stage("Finalizando", 100, output.name)
        self.logger.info("Relatório gerado: %s", output)
        return output
