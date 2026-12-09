from __future__ import annotations

import argparse
from pathlib import Path

from .config import load_config, profiles
from .logging_config import configure_logging
from .models import CancellationToken, Coverage
from .normalize import parse_date
from .orchestrator import Processor


def main() -> None:
    parser = argparse.ArgumentParser(description="Compara solicitações letivas entre si ou também com a agenda docente.")
    parser.add_argument("--entrada", required=True)
    parser.add_argument("--saida", required=True)
    parser.add_argument("--perfil", default="novo_evento_avulso")
    parser.add_argument("--fonte", choices=("excel", "sql", "letivas"), default="excel")
    parser.add_argument("--arquivo-dw", type=Path)
    parser.add_argument("--cobertura-inicio")
    parser.add_argument("--cobertura-fim")
    args = parser.parse_args()
    coverage = None
    if args.fonte == "excel":
        if not args.arquivo_dw:
            parser.error("Informe --arquivo-dw para usar Excel.")
        if args.cobertura_inicio is not None or args.cobertura_fim is not None:
            start, end = parse_date(args.cobertura_inicio), parse_date(args.cobertura_fim)
            if start is None or end is None or start > end:
                parser.error("Informe um intervalo válido em --cobertura-inicio e --cobertura-fim.")
            coverage = Coverage(True, start, end)
    elif any(value is not None for value in (args.arquivo_dw, args.cobertura_inicio, args.cobertura_fim)):
        parser.error("Arquivo e cobertura manual são opções da fonte Excel.")
    config = load_config()
    profile = next(profile for profile in profiles(config) if profile.id == args.perfil)
    logger = configure_logging(Path(args.saida) / "logs", "cli")
    output = Processor(config, logger, lambda stage, percentage, item: print(f"{percentage if percentage is not None else '?':>3}% {stage} {item or ''}")).run(
        Path(args.entrada), Path(args.saida), profile, args.arquivo_dw, coverage, CancellationToken(), source=args.fonte,
    )
    print(output)


if __name__ == "__main__":
    main()
