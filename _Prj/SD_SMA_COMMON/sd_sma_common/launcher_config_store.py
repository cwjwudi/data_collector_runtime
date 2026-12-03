"""Shared atomic JSON section store for DATA_ROOT/config/launcher/default.json."""

from __future__ import annotations

import json
import logging
import os
import threading
from pathlib import Path
from typing import Any, Mapping

from .runtime_paths import resolve_data_root

logger = logging.getLogger(__name__)

_LAUNCHER_CONFIG_LOCK = threading.RLock()

LEGACY_SECTION_FILES: dict[str, str] = {
    "opcua": "opcua.json",
    "language": "language.json",
}


def resolve_launcher_config_path(data_root: Path | None = None) -> Path:
    """Locate centralized config/launcher/default.json under SD_SMA_DATA_ROOT or repository root."""
    if data_root is not None:
        return Path(data_root) / "config" / "launcher" / "default.json"
    if (os.getenv("SD_SMA_DATA_ROOT") or "").strip():
        return resolve_data_root() / "config" / "launcher" / "default.json"
    cwd_candidate = Path("config") / "launcher" / "default.json"
    if cwd_candidate.exists():
        return cwd_candidate
    repo_root = Path(__file__).resolve().parents[3]
    return repo_root / "config" / "launcher" / "default.json"


def is_unified_launcher_config_path(path: Path) -> bool:
    return path.name.lower() == "default.json" and path.parent.name.lower() == "launcher"


def _read_json_dict(path: Path) -> dict[str, Any] | None:
    if not path.exists():
        return None
    try:
        with path.open("r", encoding="utf-8-sig") as fh:
            data = json.load(fh)
    except (OSError, json.JSONDecodeError) as exc:
        logger.warning("Failed to load launcher config %s: %s", path, exc)
        return None
    return data if isinstance(data, dict) else None


def _atomic_write_json(path: Path, payload: Mapping[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
    with tmp.open("w", encoding="utf-8") as fh:
        json.dump(payload, fh, ensure_ascii=False, indent=2)
    tmp.replace(path)


def _is_unified_document(path: Path, doc: dict[str, Any] | None) -> bool:
    if is_unified_launcher_config_path(path):
        return True
    if not isinstance(doc, dict):
        return False
    # Unified documents wrap opcua endpoints, language, or database under named top-level sections.
    if isinstance(doc.get("language"), dict) or isinstance(doc.get("database"), dict):
        return True
    opcua = doc.get("opcua")
    return isinstance(opcua, dict) and ("endpoints" in opcua or "default_endpoint" in opcua)


def read_launcher_section(path: Path, section: str) -> dict[str, Any] | None:
    """Read a named section from unified config/launcher/default.json or a standalone file."""
    with _LAUNCHER_CONFIG_LOCK:
        doc = _read_json_dict(path)
        if doc is not None:
            if _is_unified_document(path, doc):
                sec = doc.get(section)
                if isinstance(sec, dict):
                    return dict(sec)
            else:
                return dict(doc)

        if is_unified_launcher_config_path(path):
            legacy_name = LEGACY_SECTION_FILES.get(section)
            if legacy_name:
                legacy_path = path.parent.parent / legacy_name
                legacy_doc = _read_json_dict(legacy_path)
                if legacy_doc is not None:
                    return dict(legacy_doc)
        return None


def write_launcher_section(path: Path, section: str, section_data: Mapping[str, Any]) -> None:
    """Atomically write a named section into unified config/launcher/default.json or a standalone file."""
    with _LAUNCHER_CONFIG_LOCK:
        existing = _read_json_dict(path)
        if not _is_unified_document(path, existing):
            _atomic_write_json(path, dict(section_data))
            return

        doc: dict[str, Any] = dict(existing) if isinstance(existing, dict) else {"version": 1}
        doc["version"] = int(doc.get("version") or 1)
        if is_unified_launcher_config_path(path):
            for other_section, legacy_name in LEGACY_SECTION_FILES.items():
                if other_section == section or other_section in doc:
                    continue
                legacy_doc = _read_json_dict(path.parent.parent / legacy_name)
                if legacy_doc is not None:
                    doc[other_section] = legacy_doc
        doc[section] = dict(section_data)
        _atomic_write_json(path, doc)
