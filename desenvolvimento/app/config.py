from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

from .models import Profile, SourceFolder


def application_root() -> Path:
    return Path(sys.executable).resolve().parent if getattr(sys, "frozen", False) else Path(__file__).resolve().parent.parent.parent


def resource_root() -> Path:
    """Folder with the files bundled in the executable (frontend, assets, default SQL)."""
    return Path(sys._MEIPASS) if getattr(sys, "frozen", False) else application_root()


def default_config_path() -> Path:
    return application_root() / "config" / "config.json"


def load_config(path: Path | None = None) -> dict[str, Any]:
    path = path or default_config_path()
    example = application_root() / "config" / "config.example.json"
    if not example.exists():
        example = resource_root() / "config" / "config.example.json"
    source = path if path.exists() else example
    if not source.exists():
        raise FileNotFoundError(f"Configuração não encontrada: {source}")
    return json.loads(source.read_text(encoding="utf-8"))


def save_config(config: dict[str, Any], path: Path | None = None) -> None:
    path = path or default_config_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(config, ensure_ascii=False, indent=2), encoding="utf-8")


def source_folders(config: dict[str, Any]) -> list[SourceFolder]:
    return [SourceFolder(**item) for item in config.get("source_folders", [])]


def profiles(config: dict[str, Any]) -> list[Profile]:
    return [Profile(**item) for item in config.get("profiles", [])]
