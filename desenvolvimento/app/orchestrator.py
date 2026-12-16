from __future__ import annotations

import logging
from datetime import date, datetime, timedelta
from pathlib import Path
from uuid import uuid4

from .conflicts import check_conflicts
from .discovery import discover_excel_files, output_is_safe, validate_input_directory
from .dw import load_dw_export
from .exporter import DEFAULT_KEEP_VERSIONS, export_report
from .models import CancelledError, CancellationToken, Coverage, DwActivity, RequestRecord, RunSummary
from .normalize import normalize_id, parse_date
from .profiles import Profile
from .reader import read_requests
from .rest_rules import check_rest_rules
from .sql_source import FIELDS, _sql_time, load_sql_activities, load_sql_period, pos_query, sql_connection, sql_teacher_key

MAX_POS_PERIOD_DAYS = 366


def _schedule_issues(record: RequestRecord) -> None:
    if not record.matricula:
        record.issues.append("Matrícula ausente ou inválida")
    if not record.activity_date:
        record.issues.append("Data ausente ou inválida")
    if not record.start_time or not record.end_time:
        record.issues.append("Horário de início ou término ausente ou inválido")
    elif record.end_time <= record.start_time:
        record.issues.append("Término igual ou anterior ao início")


def _identity(matricula, day, start, end, activity_type, description) -> tuple:
    return (matricula, day, start, end, activity_type or "", description or "")


def pos_records_from_rows(rows: list[dict], letivas: list[RequestRecord], query_name: str) -> list[RequestRecord]:
    """Turn the rows of the postgraduate period into records verified like the letivas.

    Registrations equal to a letiva's except for leading zeros take the letiva's spelling, so
    both sides meet in the comparisons. Identical rows (the same class repeated by the view)
    become a single record.
    """
    canonical = {sql_teacher_key(record.matricula): record.matricula for record in letivas if record.matricula}
    seen: set[tuple] = set()
    records: list[RequestRecord] = []
    for row in rows:
        raw_id = normalize_id(row.get("matricula"))
        matricula = canonical.setdefault(sql_teacher_key(raw_id), raw_id) if raw_id else None
        day = parse_date(row.get("data"))
        start, end = _sql_time(row.get("inicio")), _sql_time(row.get("fim"))
        activity_type, description = str(row.get("tipo") or ""), str(row.get("descricao") or "")
        identity = _identity(matricula, day, start, end, activity_type, description)
        if identity in seen:
            continue
        seen.add(identity)
        extras = {key: value for key, value in row.items() if key not in FIELDS}
        values = {"Matrícula": matricula or row.get("matricula"), **extras, "Data": day, "Início": start, "Fim": end}
        record = RequestRecord(
            values, matricula, day, start, end, str(uuid4()),
            source_file=f"Consulta SQL {query_name}", source_sheet=query_name,
            kind="pos", activity_type=activity_type, description=description,
        )
        _schedule_issues(record)
        records.append(record)
    return records


def merge_pos_activities(pos_records: list[RequestRecord], activities: list[DwActivity], query_name: str) -> list[DwActivity]:
    """Move the postgraduate classes read as agenda into the records list.

    Classes outside the verified period still take part in the comparisons (report=False).
    Returns the remaining agenda: other sources, plus undated postgraduate rows that flag
    the teacher, minus activities with the same registration, date and times as a class,
    treated as the same class listed by both sources.
    """
    known = {_identity(r.matricula, r.activity_date, r.start_time, r.end_time, r.activity_type, r.description) for r in pos_records}
    for activity in activities:
        if activity.source != query_name or activity.activity_date is None:
            continue
        identity = _identity(activity.matricula, activity.activity_date, activity.start_time, activity.end_time, activity.activity_type, activity.description)
        if identity in known:
            continue
        known.add(identity)
        record = RequestRecord(
            {}, activity.matricula, activity.activity_date, activity.start_time, activity.end_time, str(uuid4()),
            source_file=f"Consulta SQL {query_name}", source_sheet=query_name, kind="pos", report=False,
            activity_type=activity.activity_type or "", description=activity.description or "",
        )
        _schedule_issues(record)
        pos_records.append(record)
    classes = {(r.matricula, r.activity_date, r.start_time, r.end_time) for r in pos_records if not r.issues}
    return [
        activity for activity in activities
        if (activity.source == query_name and activity.activity_date is None)
        or (activity.source != query_name and (activity.matricula, activity.activity_date, activity.start_time, activity.end_time) not in classes)
    ]


def _summarize(records: list[RequestRecord]) -> tuple[int, int, int, int, int]:
    conflicts = sum(record.result_message.startswith("Conflito") for record in records)
    no_conflicts = sum(record.result_message.startswith("Sem conflito") for record in records)
    intra = sum(record.intrajornada_message.startswith("Não conforme") for record in records)
    inter = sum(record.interjornada_message.startswith("Não conforme") for record in records)
    return conflicts, no_conflicts, len(records) - conflicts - no_conflicts, intra, inter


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

    def run(
        self, input_dir: Path, output_dir: Path, profile: Profile, dw_file: Path | None, coverage: Coverage | None,
        token: CancellationToken, *, source: str = "excel", pos_period: tuple[date, date] | None = None,
    ) -> Path:
        from .config import source_folders

        execution_id = str(uuid4())
        if source not in ("excel", "sql"):
            raise ValueError("Escolha Excel ou SQL Server como fonte da agenda.")
        if pos_period is not None:
            if source != "sql":
                raise ValueError("A verificação da pós-graduação está disponível somente com a fonte SQL Server.")
            pos_start, pos_end = pos_period
            if pos_start > pos_end or (pos_end - pos_start).days >= MAX_POS_PERIOD_DAYS:
                raise ValueError(f"Informe um período da pós-graduação em ordem cronológica, com até {MAX_POS_PERIOD_DAYS} dias.")
        if source == "excel" and (dw_file is None or not dw_file.is_file()):
            raise ValueError("Selecione a base Excel exportada da view.")
        source_label = f"Arquivo exportado da view: {dw_file.name}" if source == "excel" else "SQL Server · Agenda Docente"
        keep_versions = self.config.get("versionamento_manter", DEFAULT_KEEP_VERSIONS)
        if not isinstance(keep_versions, int) or isinstance(keep_versions, bool) or keep_versions < 1:
            raise ValueError("Informe em versionamento_manter um número inteiro maior que zero.")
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
                self.logger.info("Pasta %s sem planilhas para processar.", folder.name)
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
        letivas = records
        pos_records: list[RequestRecord] = []
        activities: list[DwActivity] = []
        failed: str | None = None

        def wanted(items: list[RequestRecord]) -> set[tuple[str, date]]:
            return {
                (record.matricula, day)
                for record in items
                if not record.issues
                for day in (record.activity_date - timedelta(days=1), record.activity_date, record.activity_date + timedelta(days=1))
            }

        try:
            if source == "sql":
                settings = self.config.get("sql_server", {})
                pos = pos_query(settings)
                with sql_connection(settings) as connection:
                    if pos_period is not None:
                        self._stage("Consultando aulas de pós-graduação", 52)
                        rows = load_sql_period(
                            settings, *pos_period, token,
                            lambda done, total: self._stage("Consultando aulas de pós-graduação", 52, f"{done} de {total} períodos"),
                            connection,
                        )
                        pos_records = pos_records_from_rows(rows, letivas, pos.name)
                        self.logger.info("Aulas de pós-graduação no período: %s", len(pos_records))
                    wanted_keys = wanted(letivas + pos_records)
                    if not wanted_keys:
                        self._stage("Consulta de agenda dispensada", 70, "não há registro válido para comparar")
                    else:
                        self._stage("Consultando o Agenda Docente", 55)
                        activities = load_sql_activities(
                            settings, wanted_keys, token,
                            lambda done, total: self._stage("Consultando o Agenda Docente", 55 + int(done / total * 15), f"{done} de {total} lotes"),
                            connection,
                        )
                        days = [day for _, day in wanted_keys]
                        coverage = Coverage(True, min(days), max(days))
                if pos is not None:
                    activities = merge_pos_activities(pos_records, activities, pos.name)
            elif not (wanted_keys := wanted(letivas)):
                self._stage("Consulta de agenda dispensada", 70, "não há Evento Avulso válido para comparar")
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
            self.logger.info("Cancelamento confirmado durante a consulta da agenda.")
            raise
        except Exception as exc:
            failed = f"falha ao consultar a fonte da agenda: {exc}"
            summary.status = "Concluído com pendências"
            issues.append(["Fonte da agenda", source_label, failed])
            self.logger.error("%s", failed)

        if missing or summary.files_with_error:
            reason = "há pastas de origem ausentes ou arquivos não processados; a verificação pode estar incompleta"
            failed = f"{failed}; {reason}" if failed else reason

        self._stage("Verificando conflitos", 75)
        token.raise_if_cancelled()
        compared = letivas + pos_records
        details = check_conflicts(compared, activities, coverage, failed)
        self._stage("Validando intrajornada e interjornada", 82)
        check_rest_rules(compared, activities, coverage, failed)
        reported_pos = [record for record in pos_records if record.report]
        reported_ids = {record.record_id for record in letivas + reported_pos}
        details = [detail for detail in details if detail.request_id in reported_ids]
        for matricula in sorted({activity.matricula for activity in activities if activity.matricula and activity.activity_date is None}):
            issues.append(["Agenda sem data", matricula, "A agenda tem atividade sem data válida para o docente; as verificações dele ficaram como Não verificado. Corrija a data na fonte da agenda."])
        summary.conflicts, summary.no_conflicts, summary.not_verified, summary.intra_irregular, summary.inter_irregular = _summarize(letivas)
        summary.conflict_occurrences = len(details)
        summary.rest_not_verified = sum(r.intrajornada_message.startswith("Não verificado") or r.interjornada_message.startswith("Não verificado") for r in letivas)
        summary.pos_aulas = len(reported_pos)
        summary.pos_conflicts, summary.pos_no_conflicts, summary.pos_not_verified, summary.pos_intra_irregular, summary.pos_inter_irregular = _summarize(reported_pos)
        if (
            issues or summary.not_verified or summary.intra_irregular or summary.inter_irregular or summary.rest_not_verified
            or summary.pos_not_verified or summary.pos_intra_irregular or summary.pos_inter_irregular
        ):
            summary.status = "Concluído com pendências"
        self._stage("Gerando relatório", 90)
        token.raise_if_cancelled()
        output = export_report(
            output_dir, summary, letivas, details, file_rows, issues,
            pos_records=reported_pos if pos_period is not None else None, keep_versions=keep_versions,
        )
        self.last_summary = summary
        self._stage("Finalizando", 100, output.name)
        self.logger.info("Relatório gerado: %s", output)
        return output
