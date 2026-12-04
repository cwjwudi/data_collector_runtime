from __future__ import annotations

import json
import os
import re
import threading
from pathlib import Path
from typing import Any

import sys
COMMON_ROOT = Path(__file__).resolve().parents[2] / "SD_SMA_COMMON"
if str(COMMON_ROOT) not in sys.path:
    sys.path.insert(0, str(COMMON_ROOT))

from sd_sma_common.opcua_manager import (
    DEFAULT_OPCUA_HOST as _OPCUA_DEFAULT_HOST,
    DEFAULT_OPCUA_PORT as _OPCUA_DEFAULT_PORT,
    default_config_store as _default_opcua_config_store,
    normalize_opcua_endpoint_url,
)
from sd_sma_common.password_store import (
    migrate_password_mapping,
    password_is_configured,
    prepare_password_mapping,
    resolve_password,
)
from sd_sma_common.database_settings import database_credentials_from_env, without_database_credentials, effective_database_settings
from sd_sma_common.language_manager import normalize_lang_code


def normalize_column_label_entry(name: str, item: dict[str, Any] | None = None) -> dict[str, Any]:
    """Normalize a column's multilingual labels while staying compatible with label_en/label_zh."""
    raw = item if isinstance(item, dict) else {}
    raw_labels = raw.get("labels")
    labels: dict[str, str] = {}
    if isinstance(raw_labels, dict):
        for raw_lang, raw_val in raw_labels.items():
            lang_key = normalize_lang_code(str(raw_lang)) or str(raw_lang).strip()
            text = str(raw_val or "").strip()
            if lang_key and text:
                labels[lang_key] = text

    raw_en = str(raw.get("label_en") or "").strip()
    raw_zh = str(raw.get("label_zh") or "").strip()
    label_en = labels.get("en") or raw_en or name
    label_zh = labels.get("zh-CN") or raw_zh or name
    labels["zh-CN"] = label_zh
    labels["en"] = label_en

    return {
        "label_en": label_en,
        "label_zh": label_zh,
        "labels": labels,
    }


def build_display_columns(
    columns: list[str],
    column_labels: dict[str, dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    label_map = column_labels if isinstance(column_labels, dict) else {}
    result: list[dict[str, Any]] = []
    for name in columns:
        entry = normalize_column_label_entry(name, label_map.get(name))
        result.append(
            {
                "name": name,
                "label_en": entry["label_en"],
                "label_zh": entry["label_zh"],
                "labels": dict(entry["labels"]),
            }
        )
    return result


class UnifiedConfigStore:
    def __init__(
        self,
        config_dir: Path,
        *,
        legacy_app_settings_path: Path | None = None,
        legacy_query_view_config_path: Path | None = None,
        legacy_plugin_config_path: Path | None = None,
    ):
        self.config_dir = config_dir
        self.active_profile_path = config_dir / ".active_query_config"
        self.legacy_app_settings_path = legacy_app_settings_path
        self.legacy_query_view_config_path = legacy_query_view_config_path
        self.legacy_plugin_config_path = legacy_plugin_config_path
        self.legacy_filenames = {
            "app_settings.json",
            "query_view_config.json",
            "plugins_config.json",
        }
        self._cache_lock = threading.RLock()
        self._active_config_cache: dict[str, Any] | None = None
        self._active_config_signature: tuple[Any, ...] | None = None
        self._cached_active_name: str | None = None
        self._cached_pointer_signature: tuple[int, int] | None = None
        self.ensure_default_profile()

    @staticmethod
    def _file_signature(path: Path) -> tuple[int, int] | None:
        try:
            stat = path.stat()
        except OSError:
            return None
        return stat.st_mtime_ns, stat.st_size

    def _invalidate_active_cache(self) -> None:
        with self._cache_lock:
            self._active_config_cache = None
            self._active_config_signature = None
            self._cached_active_name = None
            self._cached_pointer_signature = None

    @staticmethod
    def _load_json(path: Path) -> dict[str, Any]:
        if not path.exists():
            return {}
        with path.open("r", encoding="utf-8") as f:
            data = json.load(f)
        if not isinstance(data, dict):
            return {}
        return data

    @staticmethod
    def _write_json(path: Path, data: dict[str, Any]) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)

    @staticmethod
    def _clone_json(data: Any) -> Any:
        return json.loads(json.dumps(data, ensure_ascii=False))

    @staticmethod
    def _safe_int(value: Any, default: int) -> int:
        try:
            return int(value)
        except (TypeError, ValueError):
            return default

    @classmethod
    def _default_app_settings(cls) -> dict[str, Any]:
        return {
            "database": {
                "type": "mysql",
                "name": "",
                "host": "127.0.0.1",
                "port": 3306,
            },
            "query_limits": {
                "requests_per_minute": 120,
                "default_window_hours": 24,
                "max_window_hours": 168,
            },
        }

    @classmethod
    def _default_opcua_settings(cls) -> dict[str, Any]:
        return {
            "endpoint_url": "",
            "username": "",
            "heartbeat_node": "",
            "poll_interval_ms": 500,
            "nodes": [],
        }

    @staticmethod
    def _clamp_poll_interval_ms(raw: Any) -> int:
        try:
            value = int(raw if raw is not None else 500)
        except (TypeError, ValueError):
            value = 500
        return max(50, min(value, 5000))

    @staticmethod
    def _normalize_opcua_nodes(raw: Any) -> list[dict[str, str]]:
        if raw is None:
            return []
        if not isinstance(raw, list):
            raise ValueError("opcua.nodes must be a list")
        nodes: list[dict[str, str]] = []
        seen_ids: set[str] = set()
        seen_names: set[str] = set()
        for index, item in enumerate(raw):
            if not isinstance(item, dict):
                raise ValueError(f"opcua.nodes[{index}] must be an object")
            name = str(item.get("name") or "").strip()
            node_id = str(item.get("node_id") or "").strip()
            if not name and not node_id:
                continue
            if not name or not node_id:
                raise ValueError(f"opcua.nodes[{index}] 需要名称和 NodeId")
            if node_id in seen_ids:
                raise ValueError(f"OPC UA 点位 NodeId 重复: {node_id}")
            if name in seen_names:
                raise ValueError(f"OPC UA 点位名称重复: {name}")
            seen_ids.add(node_id)
            seen_names.add(name)
            nodes.append({"name": name, "node_id": node_id})
        return nodes

    @classmethod
    def _normalize_opcua_settings(cls, raw: Any) -> dict[str, Any]:
        data = raw if isinstance(raw, dict) else {}
        normalized = {
            "endpoint_url": normalize_opcua_endpoint_url(str(data.get("endpoint_url", "") or "")),
            "username": str(data.get("username", "") or ""),
            "heartbeat_node": str(data.get("heartbeat_node", "") or "").strip(),
            "poll_interval_ms": cls._clamp_poll_interval_ms(data.get("poll_interval_ms", 500)),
            "nodes": cls._normalize_opcua_nodes(data.get("nodes")),
        }
        endpoint_ref = str(data.get("endpoint_ref", "") or "").strip()
        if endpoint_ref:
            normalized["endpoint_ref"] = endpoint_ref
        if "password" in data:
            normalized["password"] = str(data.get("password") or "")
        return normalized

    @classmethod
    def _default_query_view_config(cls) -> dict[str, Any]:
        return {
            "default_page_size": 50,
            "max_page_size": 500,
            "views": {
                "table": {
                    "title": "Table Query",
                    "description": "Generic table history query",
                    "time_field": "collection_time",
                    "batch_source": {},
                    "columns": [],
                    "sort_by": "collection_time",
                    "sort_dir": "desc",
                    "page_size": 50,
                    "default_filters": [],
                    "per_table": {},
                    "per_group": {},
                },
                "alarm": {
                    "title": "Alarm List",
                    "description": "Alarm history query",
                    "time_field": "ts",
                    "batch_source": {},
                    "columns": ["ts", "Status", "severity", "code", "msg", "Batch"],
                    "sort_by": "ts",
                    "sort_dir": "desc",
                    "page_size": 100,
                    "default_filters": [{"field": "Status", "op": "ne", "value": "0"}],
                    "per_table": {},
                    "per_group": {},
                },
                "audit": {
                    "title": "Audit List",
                    "description": "Audit history query",
                    "time_field": "ts",
                    "batch_source": {},
                    "columns": ["ts", "operator", "action", "result", "msg"],
                    "sort_by": "ts",
                    "sort_dir": "desc",
                    "page_size": 100,
                    "default_filters": [{"field": "action", "op": "like", "value": "%"}],
                    "per_table": {},
                    "per_group": {},
                },
            },
            "group_baselines": {},
        }

    @classmethod
    def _is_usable_query_view_config(cls, data: Any) -> bool:
        return isinstance(data, dict) and isinstance(data.get("views"), dict) and bool(data.get("views"))

    @classmethod
    def _default_profile_template(
        cls,
        profile_name: str,
        *,
        app_settings: dict[str, Any] | None = None,
        opcua: dict[str, Any] | None = None,
        query_view: dict[str, Any] | None = None,
        plugins: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        return {
            "version": 1,
            "name": profile_name,
            "app_settings": cls._clone_json(app_settings if isinstance(app_settings, dict) else cls._default_app_settings()),
            "opcua": cls._clone_json(opcua if isinstance(opcua, dict) else cls._default_opcua_settings()),
            "query_view": cls._clone_json(
                query_view if cls._is_usable_query_view_config(query_view) else cls._default_query_view_config()
            ),
            "plugins": cls._clone_json(plugins if isinstance(plugins, dict) else {"modules": {}}),
        }

    @classmethod
    def _blank_query_view_from(cls, source: Any) -> dict[str, Any]:
        if not cls._is_usable_query_view_config(source):
            return cls._default_query_view_config()

        source_dict = source if isinstance(source, dict) else {}
        source_views = source_dict.get("views", {})
        views: dict[str, Any] = {}
        for view_name, raw_view in source_views.items():
            if not isinstance(raw_view, dict):
                continue
            views[str(view_name)] = {
                "title": str(raw_view.get("title", view_name)),
                "description": str(raw_view.get("description", "")),
                "time_field": str(raw_view.get("time_field", "collection_time")),
                "batch_field": str(raw_view.get("batch_field", "")),
                "batch_source": cls._clone_json(raw_view.get("batch_source", {})) if isinstance(raw_view.get("batch_source"), dict) else {},
                "columns": cls._clone_json(raw_view.get("columns", [])) if isinstance(raw_view.get("columns"), list) else [],
                "sort_by": str(raw_view.get("sort_by", "collection_time")),
                "sort_dir": "asc" if str(raw_view.get("sort_dir", "desc")).lower() == "asc" else "desc",
                "page_size": max(1, cls._safe_int(raw_view.get("page_size", 50), 50)),
                "default_filters": (
                    cls._clone_json(raw_view.get("default_filters", []))
                    if isinstance(raw_view.get("default_filters"), list)
                    else []
                ),
                "per_table": {},
                "per_group": {},
            }
        if not views:
            return cls._default_query_view_config()

        default_page_size = max(1, cls._safe_int(source_dict.get("default_page_size", 50), 50))
        max_page_size = max(default_page_size, cls._safe_int(source_dict.get("max_page_size", 500), 500))
        return {
            "default_page_size": default_page_size,
            "max_page_size": max_page_size,
            "views": views,
            "group_baselines": {},
        }

    def _normalize_profile_data(self, data: Any, profile_name: str) -> tuple[dict[str, Any], bool]:
        normalized = dict(data) if isinstance(data, dict) else {}
        changed = not isinstance(data, dict)

        if normalized.get("version") != 1:
            normalized["version"] = 1
            changed = True
        if str(normalized.get("name") or "") != profile_name:
            normalized["name"] = profile_name
            changed = True

        if not isinstance(normalized.get("app_settings"), dict):
            normalized["app_settings"] = self._default_app_settings()
            changed = True
        app_settings = dict(normalized.get("app_settings", {}))
        database = app_settings.get("database")
        migrated_database = without_database_credentials(database) if isinstance(database, dict) else {}
        if not isinstance(database, dict):
            migrated_database = dict(self._default_app_settings()["database"])
        if migrated_database != database:
            app_settings["database"] = migrated_database
            normalized["app_settings"] = app_settings
            changed = True
        if not isinstance(normalized.get("opcua"), dict):
            normalized["opcua"] = self._default_opcua_settings()
            changed = True
        else:
            migrated_opcua, opcua_password_changed = migrate_password_mapping(
                self.config_dir,
                normalized.get("opcua"),
            )
            opcua_normalized = self._normalize_opcua_settings(migrated_opcua)
            if opcua_normalized != normalized.get("opcua"):
                normalized["opcua"] = opcua_normalized
                changed = True
            changed = changed or opcua_password_changed
        if not self._is_usable_query_view_config(normalized.get("query_view")):
            normalized["query_view"] = self._default_query_view_config()
            changed = True

        plugins = normalized.get("plugins")
        if not isinstance(plugins, dict):
            normalized["plugins"] = {"modules": {}}
            changed = True
        elif not isinstance(plugins.get("modules"), dict):
            normalized["plugins"] = {**plugins, "modules": {}}
            changed = True

        return normalized, changed

    @staticmethod
    def _safe_profile_name(filename: str) -> str:
        name = Path(str(filename or "")).name.strip()
        if not name:
            raise ValueError("config filename is required")
        if not name.lower().endswith(".json"):
            name = f"{name}.json"
        if name.startswith(".") or "/" in name or "\\" in name:
            raise ValueError("invalid config filename")
        return name

    def _profile_path(self, filename: str) -> Path:
        name = self._safe_profile_name(filename)
        target = (self.config_dir / name).resolve()
        if target.parent != self.config_dir.resolve():
            raise ValueError("invalid config filename")
        return target

    def _build_legacy_profile(self) -> dict[str, Any]:
        return self._default_profile_template(
            "default",
            app_settings=self._load_json(self.legacy_app_settings_path) if self.legacy_app_settings_path else None,
            query_view=self._load_json(self.legacy_query_view_config_path) if self.legacy_query_view_config_path else None,
            plugins=self._load_json(self.legacy_plugin_config_path) if self.legacy_plugin_config_path else {"modules": {}},
        )

    def _profile_files(self) -> list[Path]:
        return sorted(
            path
            for path in self.config_dir.glob("*.json")
            if path.name not in self.legacy_filenames
        )

    def ensure_default_profile(self) -> None:
        self.config_dir.mkdir(parents=True, exist_ok=True)
        profiles = self._profile_files()
        if not profiles:
            data, _ = self._normalize_profile_data(self._build_legacy_profile(), "default")
            self._write_json(self.config_dir / "default.json", data)
            self.active_profile_path.write_text("default.json", encoding="utf-8")
            return
        if not self.active_profile_path.exists():
            active_name = "default.json" if (self.config_dir / "default.json").exists() else profiles[0].name
            self.active_profile_path.write_text(active_name, encoding="utf-8")

    def list_profiles(self) -> list[dict[str, Any]]:
        self.ensure_default_profile()
        active = self.get_active_profile_name()
        profiles: list[dict[str, Any]] = []
        for path in self._profile_files():
            data = self._load_json(path)
            profiles.append(
                {
                    "filename": path.name,
                    "name": str(data.get("name", path.stem)),
                    "active": path.name == active,
                }
            )
        return profiles

    def get_active_profile_name(self) -> str:
        self.ensure_default_profile()
        raw = self.active_profile_path.read_text(encoding="utf-8").strip()
        name = self._safe_profile_name(raw or "default.json")
        if not self._profile_path(name).exists():
            profiles = self._profile_files()
            name = "default.json" if (self.config_dir / "default.json").exists() else profiles[0].name
            self.active_profile_path.write_text(name, encoding="utf-8")
        return name

    def set_active_profile(self, filename: str) -> dict[str, Any]:
        name = self._safe_profile_name(filename)
        path = self._profile_path(name)
        if not path.exists():
            raise FileNotFoundError(f"config profile not found: {name}")
        self.active_profile_path.write_text(name, encoding="utf-8")
        self._invalidate_active_cache()
        return self.get_active_config()

    def create_profile(self, filename: str) -> dict[str, Any]:
        name = self._safe_profile_name(filename)
        path = self._profile_path(name)
        if path.exists():
            raise FileExistsError(f"config profile already exists: {name}")

        active = self.get_active_config()
        data = self._default_profile_template(
            Path(name).stem,
            app_settings=active.get("app_settings") if isinstance(active.get("app_settings"), dict) else None,
            opcua=active.get("opcua") if isinstance(active.get("opcua"), dict) else None,
            query_view=self._blank_query_view_from(active.get("query_view")),
            plugins={"modules": {}},
        )
        self._write_json(path, data)
        self.active_profile_path.write_text(name, encoding="utf-8")
        self._invalidate_active_cache()

        return {
            "status": "created",
            "filename": name,
            "active": self.get_active_profile_name(),
            "profiles": self.list_profiles(),
        }

    def delete_profile(self, filename: str) -> dict[str, Any]:
        name = self._safe_profile_name(filename)
        path = self._profile_path(name)
        profiles = self._profile_files()
        if not path.exists() or path not in profiles:
            raise FileNotFoundError(f"config profile not found: {name}")
        if len(profiles) <= 1:
            path.unlink()
            if self.active_profile_path.exists():
                self.active_profile_path.unlink()
            self._invalidate_active_cache()
            self.ensure_default_profile()
            return {
                "status": "reset",
                "filename": name,
                "active": self.get_active_profile_name(),
                "profiles": self.list_profiles(),
            }

        was_active = name == self.get_active_profile_name()
        path.unlink()

        if was_active:
            remaining = self._profile_files()
            self.active_profile_path.write_text(remaining[0].name, encoding="utf-8")
        self._invalidate_active_cache()

        return {
            "status": "deleted",
            "filename": name,
            "active": self.get_active_profile_name(),
            "profiles": self.list_profiles(),
        }

    def get_active_config_with_revision(self) -> tuple[dict[str, Any], tuple[Any, ...]]:
        """Return an isolated active config and a revision that tracks external file changes."""
        with self._cache_lock:
            pointer_signature = self._file_signature(self.active_profile_path)
            if (
                self._cached_active_name is not None
                and pointer_signature == self._cached_pointer_signature
            ):
                active_name = self._cached_active_name
            else:
                active_name = self.get_active_profile_name()
                pointer_signature = self._file_signature(self.active_profile_path)
                self._cached_active_name = active_name
                self._cached_pointer_signature = pointer_signature

            path = self._profile_path(active_name)
            profile_signature = self._file_signature(path)
            signature: tuple[Any, ...] = (
                active_name,
                pointer_signature,
                profile_signature,
            )
            if self._active_config_cache is not None and signature == self._active_config_signature:
                return self._clone_json(self._active_config_cache), signature

            data = self._load_json(path)
            # 读取只在内存中兼容旧配置，实际清理留到用户保存。
            data, _ = self._normalize_profile_data(data, path.stem)

            self._active_config_cache = data
            self._active_config_signature = signature
            return self._clone_json(data), signature

    def get_active_config(self) -> dict[str, Any]:
        data, _revision = self.get_active_config_with_revision()
        return data

    def save_active_config(self, data: dict[str, Any]) -> None:
        path = self._profile_path(self.get_active_profile_name())
        normalized, _ = self._normalize_profile_data(data, path.stem)
        self._write_json(path, normalized)
        self._invalidate_active_cache()

    def get_app_settings(self) -> dict[str, Any]:
        settings = dict(self.get_active_config().get("app_settings", {}))
        database = dict(settings.get("database", {}))
        database['type'] = os.environ.get('SD_SMA_DB_ENGINE') or database.get('type', 'mysql')
        database["host"] = os.environ.get("SD_SMA_DB_HOST") or database.get("host", "127.0.0.1")
        database["port"] = int(os.environ.get("SD_SMA_DB_PORT") or database.get("port", 3306))
        database["name"] = os.environ.get("SD_SMA_DB_DATABASE") or database.get("name", "")
        database.update(database_credentials_from_env())
        settings["database"] = database
        return settings

    def get_public_app_settings(self) -> dict[str, Any]:
        config = self.get_active_config()
        settings = dict(config.get("app_settings", {}))
        database = without_database_credentials(effective_database_settings(settings.get('database', {})))
        database['launcher_managed'] = bool(os.getenv('SD_SMA_DB_CREDENTIAL_MANAGED'))
        database["host"] = os.environ.get("SD_SMA_DB_HOST") or database.get("host", "127.0.0.1")
        database["port"] = int(os.environ.get("SD_SMA_DB_PORT") or database.get("port", 3306))
        database["name"] = os.environ.get("SD_SMA_DB_DATABASE") or database.get("name", "")
        settings["database"] = database
        return settings

    def save_app_settings(self, data: dict[str, Any]) -> None:
        config = self.get_active_config()
        config["app_settings"] = dict(data)
        self.save_active_config(config)

    def get_query_view_config(self) -> dict[str, Any]:
        return dict(self.get_active_config().get("query_view", {}))

    def save_query_view_config(self, data: dict[str, Any]) -> None:
        config = self.get_active_config()
        config["query_view"] = data
        self.save_active_config(config)

    def get_plugins_config(self) -> dict[str, Any]:
        data = self.get_active_config().get("plugins", {"modules": {}})
        return data if isinstance(data, dict) else {"modules": {}}

    def save_plugins_config(self, data: dict[str, Any]) -> None:
        config = self.get_active_config()
        config["plugins"] = data
        self.save_active_config(config)

    def get_opcua_settings(self) -> dict[str, Any]:
        stored = self._normalize_opcua_settings(self.get_active_config().get("opcua"))
        runtime = dict(stored)
        runtime["password"] = resolve_password(
            self.config_dir,
            stored,
            env_name="SD_SMA_OPCUA_PASSWORD",
            label="OPC UA",
        )
        runtime.pop("password_enc", None)
        endpoint_ref = str(runtime.get("endpoint_ref") or "").strip() or None
        if endpoint_ref or not runtime.get("endpoint_url"):
            resolved = _default_opcua_config_store().resolve_endpoint(
                endpoint_ref,
                fallback_url=str(runtime.get("endpoint_url") or ""),
                fallback_username=str(runtime.get("username") or ""),
                fallback_password=str(runtime.get("password") or ""),
            )
            runtime["endpoint_url"] = resolved.endpoint_url
            runtime["username"] = resolved.username
            runtime["password"] = resolved.password
        return runtime

    def get_public_opcua_settings(self) -> dict[str, Any]:
        config = self.get_active_config()
        stored = self._normalize_opcua_settings(config.get("opcua"))
        public = dict(stored)
        public.pop("password", None)
        public.pop("password_enc", None)
        public["password_configured"] = password_is_configured(
            config.get("opcua"),
            "SD_SMA_OPCUA_PASSWORD",
        )
        return public

    def save_opcua_settings(self, data: dict[str, Any]) -> dict[str, Any]:
        config = self.get_active_config()
        existing = config.get("opcua", {})
        if isinstance(existing, dict) and "nodes" not in data:
            data = dict(data)
            data["nodes"] = existing.get("nodes") or []
        stored = prepare_password_mapping(
            self.config_dir,
            data,
            existing if isinstance(existing, dict) else {},
        )
        normalized = self._normalize_opcua_settings(stored)
        config["opcua"] = normalized
        self.save_active_config(config)
        return self.get_public_opcua_settings()

    def get_public_profile(self) -> dict[str, Any]:
        config = self.get_active_config()
        public = self._clone_json(config)
        public['app_settings'] = self.get_public_app_settings()
        settings = public.get("app_settings")
        if not isinstance(settings, dict):
            settings = self._default_app_settings()
            public["app_settings"] = settings
        opcua = self._normalize_opcua_settings(public.get("opcua"))
        opcua.pop("password", None)
        opcua.pop("password_enc", None)
        opcua["password_configured"] = password_is_configured(config.get("opcua"), "SD_SMA_OPCUA_PASSWORD")
        public["opcua"] = opcua
        return public

    def replace_active_profile(self, submitted: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
        """替换当前文件，保留 OPC UA 密码；库能连上时去掉不存在的分组。"""
        if not isinstance(submitted, dict):
            raise ValueError("配置必须为 JSON 对象")
        query_view = submitted.get("query_view")
        plugins = submitted.get("plugins")
        if not isinstance(query_view, dict) or not isinstance(plugins, dict):
            raise ValueError("整份保存需要 query_view 与 plugins")

        existing = self.get_active_config()
        app_settings = dict(submitted.get("app_settings") or {})
        database = app_settings.get("database")
        app_settings["database"] = without_database_credentials(database) if isinstance(database, dict) else {}
        if not isinstance(app_settings.get("query_limits"), dict):
            app_settings["query_limits"] = dict(self._default_app_settings()["query_limits"])

        profile = {
            "version": 1,
            "name": Path(self.get_active_profile_name()).stem,
            "app_settings": app_settings,
            "opcua": self._normalize_opcua_settings(
                prepare_password_mapping(
                    self.config_dir,
                    submitted.get("opcua") if isinstance(submitted.get("opcua"), dict) else {},
                    existing.get("opcua") if isinstance(existing.get("opcua"), dict) else {},
                )
            ),
            "query_view": self._clone_json(query_view),
            "plugins": self._clone_json(plugins),
        }
        runtime_database = effective_database_settings(app_settings['database'])
        live_groups = ConfigManager.probe_groups(runtime_database)
        report = ConfigManager.prune_editor_profile(profile, live_groups)
        ConfigManager.drop_view_query_conditions(profile.get("query_view"))
        ConfigManager(self)._validate_query_view_config(profile["query_view"])
        ConfigManager.validate_plugins(profile["plugins"])
        self.save_active_config(profile)
        return self.get_public_profile(), report


class ConfigManager:
    def __init__(self, config_store: UnifiedConfigStore):
        self.config_store = config_store

    @staticmethod
    def _load_json(path: Path) -> dict[str, Any]:
        if not path.exists():
            return {}
        with path.open("r", encoding="utf-8") as f:
            return json.load(f)

    @staticmethod
    def _write_json(path: Path, data: dict[str, Any]) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)

    def get_query_view_config(self) -> dict[str, Any]:
        return self.config_store.get_query_view_config()

    def _write_query_view_config(self, data: dict[str, Any]) -> None:
        self.config_store.save_query_view_config(data)

    @staticmethod
    def _validate_query_view_config(data: dict[str, Any]) -> None:
        if not isinstance(data, dict):
            raise ValueError("Query view config payload must be a JSON object")

        default_page_size = int(data.get("default_page_size", 50))
        max_page_size = int(data.get("max_page_size", 500))
        if default_page_size < 1:
            raise ValueError("default_page_size must be greater than 0")
        if max_page_size < 1:
            raise ValueError("max_page_size must be greater than 0")
        if default_page_size > max_page_size:
            raise ValueError("default_page_size must be less than or equal to max_page_size")

        views = data.get("views")
        if not isinstance(views, dict) or not views:
            raise ValueError("views must be a non-empty object")

        for view_name, view in views.items():
            if not isinstance(view, dict):
                raise ValueError(f"view '{view_name}' must be an object")

            columns = view.get("columns", [])
            if not isinstance(columns, list):
                raise ValueError(f"view '{view_name}'.columns must be a list")

            filters = view.get("default_filters", [])
            if not isinstance(filters, list):
                raise ValueError(f"view '{view_name}'.default_filters must be a list")

            batch_source = view.get("batch_source", {})
            if batch_source is not None and not isinstance(batch_source, dict):
                raise ValueError(f"view '{view_name}'.batch_source must be an object")
            if isinstance(batch_source, dict):
                source_table = str(batch_source.get("table", "") or "").strip()
                source_field = str(batch_source.get("field", "") or "").strip()
                if bool(source_table) != bool(source_field):
                    raise ValueError(f"view '{view_name}'.batch_source table/field must both be set or both be empty")
            if "query_conditions" in view:
                ConfigManager.normalize_query_conditions(view.get("query_conditions"))

            sort_dir = str(view.get("sort_dir", "desc")).lower()
            if sort_dir not in {"asc", "desc"}:
                raise ValueError(f"view '{view_name}'.sort_dir must be asc or desc")

            if "page_size" in view:
                page_size = int(view["page_size"])
                if page_size < 1 or page_size > max_page_size:
                    raise ValueError(f"view '{view_name}'.page_size out of range")

            per_table = view.get("per_table", {})
            if per_table is not None and not isinstance(per_table, dict):
                raise ValueError(f"view '{view_name}'.per_table must be an object")
            if isinstance(per_table, dict):
                for table_name, table_cfg in per_table.items():
                    if not isinstance(table_cfg, dict):
                        raise ValueError(f"view '{view_name}'.per_table.{table_name} must be an object")
                    if "columns" in table_cfg and not isinstance(table_cfg["columns"], list):
                        raise ValueError(f"view '{view_name}'.per_table.{table_name}.columns must be a list")
                    if "sort_dir" in table_cfg:
                        sdir = str(table_cfg["sort_dir"]).lower()
                        if sdir not in {"asc", "desc"}:
                            raise ValueError(f"view '{view_name}'.per_table.{table_name}.sort_dir must be asc or desc")
                    if "page_size" in table_cfg:
                        page_size = int(table_cfg["page_size"])
                        if page_size < 1 or page_size > max_page_size:
                            raise ValueError(f"view '{view_name}'.per_table.{table_name}.page_size out of range")
            per_group = view.get("per_group", {})
            if per_group is not None and not isinstance(per_group, dict):
                raise ValueError(f"view '{view_name}'.per_group must be an object")
            if isinstance(per_group, dict):
                for group_name, group_cfg in per_group.items():
                    if not isinstance(group_cfg, dict):
                        raise ValueError(f"view '{view_name}'.per_group.{group_name} must be an object")
                    if "columns" in group_cfg and not isinstance(group_cfg["columns"], list):
                        raise ValueError(f"view '{view_name}'.per_group.{group_name}.columns must be a list")
                    if "batch_source" in group_cfg:
                        group_source = group_cfg["batch_source"]
                        if not isinstance(group_source, dict):
                            raise ValueError(f"view '{view_name}'.per_group.{group_name}.batch_source must be an object")
                        group_source_table = str(group_source.get("table", "") or "").strip()
                        group_source_field = str(group_source.get("field", "") or "").strip()
                        if bool(group_source_table) != bool(group_source_field):
                            raise ValueError(
                                f"view '{view_name}'.per_group.{group_name}.batch_source table/field "
                                "must both be set or both be empty"
                            )
                    if "query_conditions" in group_cfg:
                        ConfigManager.normalize_query_conditions(group_cfg.get("query_conditions"))
                    if "sort_dir" in group_cfg:
                        sdir = str(group_cfg["sort_dir"]).lower()
                        if sdir not in {"asc", "desc"}:
                            raise ValueError(f"view '{view_name}'.per_group.{group_name}.sort_dir must be asc or desc")
                    if "page_size" in group_cfg:
                        page_size = int(group_cfg["page_size"])
                        if page_size < 1 or page_size > max_page_size:
                            raise ValueError(f"view '{view_name}'.per_group.{group_name}.page_size out of range")

        group_baselines = data.get("group_baselines", {})
        if group_baselines is not None and not isinstance(group_baselines, dict):
            raise ValueError("group_baselines must be an object")

    def save_query_view_config(self, data: dict[str, Any]) -> None:
        self._validate_query_view_config(data)
        self._write_query_view_config(data)

    def get_query_views(self) -> dict[str, Any]:
        config = self.get_query_view_config()
        views = config.get("views", {})
        if not isinstance(views, dict):
            return {}
        return views

    EDITOR_PLUGIN_MODULE = "general"

    @staticmethod
    def probe_groups(database: dict[str, Any]) -> set[str] | None:
        """连上则返回分组名；连不上返回 None，调用方不要据此删分组。"""
        from .database import QueryDatabase

        try:
            temp = QueryDatabase(database)
            temp.ping()
            return set(temp.list_groups())
        except Exception:
            return None

    @staticmethod
    def validate_plugins(data: dict[str, Any]) -> None:
        if not isinstance(data, dict):
            raise ValueError("plugins 配置必须为 JSON 对象")
        modules = data.get("modules")
        if not isinstance(modules, dict):
            raise ValueError("plugins 配置必须包含 modules 对象")
        for module_name, module_cfg in modules.items():
            if not isinstance(module_cfg, dict):
                raise ValueError(f"模块配置无效: {module_name}")
            pages = module_cfg.get("pages")
            if not isinstance(pages, dict):
                raise ValueError(f"模块 {module_name} 缺少 pages 配置")
            for idx in ("1", "2", "3", "4", "5"):
                if idx not in pages or not isinstance(pages[idx], dict):
                    raise ValueError(f"模块 {module_name} 缺少第 {idx} 页配置")

    @classmethod
    def prune_editor_profile(cls, profile: dict[str, Any], live_groups: set[str] | None) -> dict[str, Any]:
        """配置页只编辑 general，并在知道当前库分组时丢掉库里没有的分组与基线。"""
        report: dict[str, Any] = {
            "database_reached": live_groups is not None,
            "removed_groups": [],
            "removed_baselines": [],
            "removed_plugin_modules": [],
            "cleared_binds": [],
        }
        removed_groups: set[str] = set()
        query_view = profile.get("query_view")
        if live_groups is not None and isinstance(query_view, dict):
            views = query_view.get("views") if isinstance(query_view.get("views"), dict) else {}
            for view in views.values():
                if not isinstance(view, dict):
                    continue
                per_group = view.get("per_group")
                if not isinstance(per_group, dict):
                    continue
                for name in list(per_group):
                    if name not in live_groups:
                        del per_group[name]
                        removed_groups.add(str(name))
            baselines = query_view.get("group_baselines")
            if isinstance(baselines, dict):
                for name in list(baselines):
                    if name not in live_groups:
                        del baselines[name]
                        report["removed_baselines"].append(str(name))
        report["removed_groups"] = sorted(removed_groups)
        report["removed_baselines"] = sorted(set(report["removed_baselines"]))

        plugins = profile.get("plugins")
        modules = plugins.get("modules") if isinstance(plugins, dict) else None
        if isinstance(modules, dict):
            for name in list(modules):
                if name != cls.EDITOR_PLUGIN_MODULE:
                    del modules[name]
                    report["removed_plugin_modules"].append(str(name))
            report["removed_plugin_modules"].sort()
            general = modules.get(cls.EDITOR_PLUGIN_MODULE)
            if live_groups is not None and isinstance(general, dict):
                module_bind = str(general.get("bind_group") or "")
                if module_bind and module_bind not in live_groups:
                    general["bind_group"] = ""
                    report["cleared_binds"].append(f"{cls.EDITOR_PLUGIN_MODULE}:{module_bind}")
                pages = general.get("pages")
                if isinstance(pages, dict):
                    for idx, page in pages.items():
                        if not isinstance(page, dict):
                            continue
                        bind = str(page.get("bind_group") or "")
                        if bind and bind not in live_groups:
                            page["bind_group"] = ""
                            report["cleared_binds"].append(f"{cls.EDITOR_PLUGIN_MODULE}.{idx}:{bind}")
        return report

    LEGACY_QUERY_CONDITION_NAME = "批次号"
    _DICT_CONDITION_SKIP = {"id", "collection_time", "created_at", "is_backfill"}

    @staticmethod
    def _normalize_condition_labels(raw_labels: Any) -> dict[str, str]:
        if not isinstance(raw_labels, dict):
            return {}
        labels: dict[str, str] = {}
        for raw_lang, raw_val in raw_labels.items():
            lang_key = normalize_lang_code(str(raw_lang)) or str(raw_lang).strip()
            text = str(raw_val or "").strip()
            if lang_key and text:
                labels[lang_key] = text
        return labels

    @classmethod
    def normalize_query_conditions(cls, raw: Any) -> list[dict[str, Any]]:
        """校验查询条件；包含文字查询不使用来源表及来源字段。支持可选多语言 labels。"""
        if not isinstance(raw, list):
            raise ValueError("query_conditions must be a list")
        normalized: list[dict[str, Any]] = []
        seen: set[str] = set()
        for index, item in enumerate(raw):
            if not isinstance(item, dict):
                raise ValueError(f"query_conditions[{index}] must be an object")
            labels = cls._normalize_condition_labels(item.get("labels"))
            name = str(item.get("name") or "").strip()
            if not name and labels:
                name = labels.get("zh-CN") or labels.get("en") or next(iter(labels.values()))
            source_table = str(item.get("source_table") or "").strip()
            source_field = str(item.get("source_field") or "").strip()
            bind_field = str(item.get("bind_field") or "").strip()
            method = item.get("method", "eq")
            if method not in ("eq", "contains"):
                raise ValueError("不支持的查询方法")
            if method == "contains":
                source_table = source_field = ""
            if not name or not bind_field or (method == "eq" and (not source_table or not source_field)):
                raise ValueError(
                    f"query_conditions[{index}] 需要名称、来源表、来源字段和绑定列"
                )
            if name in seen:
                raise ValueError(f"query_conditions 名称重复: {name}")
            seen.add(name)
            entry: dict[str, Any] = {
                **({"method": method} if method == "contains" else {}),
                "name": name,
                "source_table": source_table,
                "source_field": source_field,
                "bind_field": bind_field,
            }
            if labels:
                entry["labels"] = labels
            normalized.append(entry)
        return normalized

    @classmethod
    def conditions_from_view(
        cls,
        view: dict[str, Any],
        group: str | None = None,
        *,
        allow_empty_bind: bool = False,
    ) -> list[dict[str, str]]:
        """解析某个 view（及可选 group）当前生效的查询条件。

        显式 query_conditions（含空列表）只认当前 group。View 级列表不再生效。
        没有分组列表时，旧配置收成一条名称固定为「批次号」的条件。
        """
        if not isinstance(view, dict):
            return []
        if group:
            per_group = view.get("per_group")
            group_cfg = per_group.get(group) if isinstance(per_group, dict) else None
            if isinstance(group_cfg, dict) and "query_conditions" in group_cfg:
                return cls.normalize_query_conditions(group_cfg.get("query_conditions"))
        raw_source = view.get("batch_source") if isinstance(view.get("batch_source"), dict) else {}
        bind_field = str(view.get("batch_field") or "").strip()
        if group:
            per_group = view.get("per_group")
            group_cfg = per_group.get(group) if isinstance(per_group, dict) else None
            if isinstance(group_cfg, dict):
                if isinstance(group_cfg.get("batch_source"), dict) and "batch_source" in group_cfg:
                    raw_source = group_cfg.get("batch_source") or {}
                if "batch_field" in group_cfg:
                    bind_field = str(group_cfg.get("batch_field") or "").strip()
        source_table = str((raw_source or {}).get("table") or "").strip()
        source_field = str((raw_source or {}).get("field") or "").strip()
        if not source_table or not source_field:
            return []
        if not bind_field and not allow_empty_bind:
            return []
        return [
            {
                "name": cls.LEGACY_QUERY_CONDITION_NAME,
                "source_table": source_table,
                "source_field": source_field,
                "bind_field": bind_field,
            }
        ]

    @classmethod
    def _conditions_explicit(cls, view: dict[str, Any], group: str | None) -> bool:
        if group:
            per_group = view.get("per_group")
            group_cfg = per_group.get(group) if isinstance(per_group, dict) else None
            if isinstance(group_cfg, dict) and "query_conditions" in group_cfg:
                return True
        return False

    @staticmethod
    def drop_view_query_conditions(query_view: dict[str, Any] | None) -> None:
        """查询条件只按 group 保存。整份写入时丢掉 View 上残留的 query_conditions。"""
        views = query_view.get("views") if isinstance(query_view, dict) else None
        if not isinstance(views, dict):
            return
        for view in views.values():
            if isinstance(view, dict):
                view.pop("query_conditions", None)

    @classmethod
    def conditions_from_dict_tables(
        cls,
        columns: list[str],
        labels: dict[str, dict[str, str]],
        tables: list[str],
        *,
        skip_fields: set[str] | None = None,
    ) -> list[dict[str, str]]:
        """组里已配置、且存在 dict_<列名> 字典表的列，收成可选条件。"""
        skip = {str(name) for name in (skip_fields or set())} | set(cls._DICT_CONDITION_SKIP)
        table_by_lower = {str(table).lower(): str(table) for table in tables}
        conditions: list[dict[str, str]] = []
        used_names: set[str] = set()
        for column in columns:
            if not column or column in skip:
                continue
            source_table = table_by_lower.get(f"dict_{column}".lower())
            if not source_table:
                continue
            col_meta = labels.get(column) if isinstance(labels.get(column), dict) else {}
            label = str(col_meta.get("label_zh") or "").strip() or column
            name = label if label not in used_names else column
            if name in used_names:
                continue
            used_names.add(name)
            cond_entry: dict[str, Any] = {
                "name": name,
                "source_table": source_table,
                "source_field": "value",
                "bind_field": column,
            }
            if isinstance(col_meta.get("labels"), dict) or str(col_meta.get("label_en") or "").strip():
                normalized_col = normalize_column_label_entry(column, col_meta)
                if normalized_col.get("labels"):
                    cond_entry["labels"] = dict(normalized_col["labels"])
            conditions.append(cond_entry)
        return conditions

    def resolve_query_conditions(
        self,
        view_name: str,
        group: str | None = None,
        *,
        source_tables: list[str] | None = None,
    ) -> list[dict[str, str]]:
        config = self.get_query_view_config()
        self._validate_query_view_config(config)
        views = config.get("views", {})
        if view_name not in views:
            raise ValueError(f"Unknown view_name: {view_name}")
        view = views[view_name]
        resolved = self.conditions_from_view(view, group)
        if self._conditions_explicit(view, group) or not group or not source_tables:
            return resolved
        view_fields = self.resolve_query_view(view_name, group=group)
        skip = {str(view_fields.get("time_field") or "")}
        used_names = {item["name"] for item in resolved}
        used_binds = {item["bind_field"] for item in resolved}
        for item in self.conditions_from_dict_tables(
            list(view_fields.get("columns") or []),
            view_fields.get("column_labels") or {},
            source_tables,
            skip_fields=skip,
        ):
            if item["name"] in used_names or item["bind_field"] in used_binds:
                continue
            resolved.append(item)
        return resolved

    def describe_query_conditions(self, view_name: str, group: str) -> dict[str, Any]:
        """配置页读取：未保存过 query_conditions 时带回旧批次号来源，绑定列可先为空。"""
        config = self.get_query_view_config()
        self._validate_query_view_config(config)
        views = config.get("views", {})
        if view_name not in views:
            raise ValueError(f"Unknown view_name: {view_name}")
        view = views[view_name]
        legacy = not self._conditions_explicit(view, group)
        return {
            "view_name": view_name,
            "group": group,
            "legacy": legacy,
            "conditions": self.conditions_from_view(view, group, allow_empty_bind=legacy),
        }

    def update_query_conditions(self, view_name: str, group: str, conditions: list[dict[str, Any]]) -> list[dict[str, str]]:
        config = self.get_query_view_config()
        self._validate_query_view_config(config)
        views = config.get("views", {})
        if view_name not in views:
            raise ValueError(f"Unknown view_name: {view_name}")
        normalized = self.normalize_query_conditions(conditions)
        group_config = views[view_name].get('per_group', {}).get(group)
        if not isinstance(group_config, dict):
            raise ValueError('请先保存查询分组配置')
        group_config["query_conditions"] = normalized
        self._validate_query_view_config(config)
        self._write_query_view_config(config)
        return normalized

    def resolve_batch_source(self, view_name: str, group: str | None = None) -> dict[str, str]:
        config = self.get_query_view_config()
        self._validate_query_view_config(config)
        views = config.get("views", {})
        if view_name not in views:
            raise ValueError(f"Unknown view_name: {view_name}")

        view = views[view_name]
        raw_source = view.get("batch_source", {})
        if group:
            per_group = view.get("per_group", {})
            group_config = per_group.get(group) if isinstance(per_group, dict) else None
            if isinstance(group_config, dict) and "batch_source" in group_config:
                raw_source = group_config.get("batch_source", {})

        source = raw_source if isinstance(raw_source, dict) else {}
        return {
            "table": str(source.get("table", "") or "").strip(),
            "field": str(source.get("field", "") or "").strip(),
        }

    def get_query_batch_source(self, view_name: str) -> dict[str, str]:
        source = self.resolve_batch_source(view_name)
        return {"view_name": view_name, **source}

    def update_query_batch_source(self, view_name: str, table: str, field: str) -> None:
        config = self.get_query_view_config()
        self._validate_query_view_config(config)
        views = config.get("views", {})
        if view_name not in views:
            raise ValueError(f"Unknown view_name: {view_name}")

        source_table = str(table or "").strip()
        source_field = str(field or "").strip()
        if bool(source_table) != bool(source_field):
            raise ValueError("batch_source table/field must both be set or both be empty")
        views[view_name]["batch_source"] = {"table": source_table, "field": source_field}
        self._validate_query_view_config(config)
        self._write_query_view_config(config)

    @staticmethod
    def _normalize_column_defs(column_defs: list[Any]) -> tuple[list[str], dict[str, dict[str, Any]]]:
        names: list[str] = []
        labels: dict[str, dict[str, Any]] = {}
        for item in column_defs:
            if isinstance(item, str):
                names.append(item)
                labels[item] = normalize_column_label_entry(item)
            elif isinstance(item, dict) and item.get("name"):
                name = str(item["name"])
                names.append(name)
                labels[name] = normalize_column_label_entry(name, item)
        return names, labels

    def resolve_query_view(self, view_name: str, table: str | None = None, group: str | None = None) -> dict[str, Any]:
        config = self.get_query_view_config()
        self._validate_query_view_config(config)
        views = config["views"]
        if view_name not in views:
            raise ValueError(f"Unknown view_name: {view_name}")

        view = views[view_name]
        resolved = {
            "name": view_name,
            "title": view.get("title", view_name),
            "time_field": view.get("time_field", "collection_time"),
            "batch_field": view.get("batch_field", ""),
            "sort_by": view.get("sort_by", "collection_time"),
            "sort_dir": str(view.get("sort_dir", "desc")).lower(),
            "default_page_size": int(config.get("default_page_size", 50)),
            "max_page_size": int(config.get("max_page_size", 500)),
            "page_size": int(view.get("page_size", config.get("default_page_size", 50))),
            "columns": [],
            "column_labels": {},
            "default_filters": view.get("default_filters", []),
            "description": view.get("description", ""),
        }
        base_columns, base_labels = self._normalize_column_defs(view.get("columns", []))
        resolved["columns"] = base_columns
        resolved["column_labels"] = base_labels

        if group:
            per_group = view.get("per_group", {})
            if isinstance(per_group, dict):
                group_override = per_group.get(group)
                if isinstance(group_override, dict):
                    if "columns" in group_override and isinstance(group_override["columns"], list):
                        gcols, glabels = self._normalize_column_defs(group_override["columns"])
                        resolved["columns"] = gcols
                        resolved["column_labels"] = glabels
                    if "time_field" in group_override and group_override["time_field"]:
                        resolved["time_field"] = str(group_override["time_field"])
                    if "batch_field" in group_override:
                        resolved["batch_field"] = str(group_override["batch_field"] or "")
                    if "sort_by" in group_override and group_override["sort_by"]:
                        resolved["sort_by"] = str(group_override["sort_by"])
                    if "sort_dir" in group_override and str(group_override["sort_dir"]).lower() in {"asc", "desc"}:
                        resolved["sort_dir"] = str(group_override["sort_dir"]).lower()
                    if "page_size" in group_override:
                        page_size = int(group_override["page_size"])
                        page_size = min(max(page_size, 1), resolved["max_page_size"])
                        resolved["page_size"] = page_size

        # 当传入 group 时，按需求仅使用 group 级配置，不再让 per_table 覆盖。
        if table and group is None:
            per_table = view.get("per_table", {})
            if isinstance(per_table, dict):
                override = per_table.get(table)
                if isinstance(override, dict):
                    if "columns" in override and isinstance(override["columns"], list):
                        table_columns, table_labels = self._normalize_column_defs(override["columns"])
                        resolved["columns"] = table_columns
                        resolved["column_labels"] = table_labels
                    if "time_field" in override and override["time_field"]:
                        resolved["time_field"] = str(override["time_field"])
                    if "batch_field" in override:
                        resolved["batch_field"] = str(override["batch_field"] or "")
                    if "sort_by" in override and override["sort_by"]:
                        resolved["sort_by"] = str(override["sort_by"])
                    if "sort_dir" in override and str(override["sort_dir"]).lower() in {"asc", "desc"}:
                        resolved["sort_dir"] = str(override["sort_dir"]).lower()
                    if "page_size" in override:
                        page_size = int(override["page_size"])
                        page_size = min(max(page_size, 1), resolved["max_page_size"])
                        resolved["page_size"] = page_size

        return resolved

    def get_group_baseline(self, group: str) -> str | None:
        config = self.get_query_view_config()
        group_baselines = config.get("group_baselines", {})
        if not isinstance(group_baselines, dict):
            return None
        value = group_baselines.get(group)
        if value is None:
            return None
        return str(value)

    def set_group_baseline(self, group: str, baseline_table: str) -> None:
        config = self.get_query_view_config()
        self._validate_query_view_config(config)
        group_baselines = config.setdefault("group_baselines", {})
        if not isinstance(group_baselines, dict):
            raise ValueError("group_baselines must be an object")
        group_baselines[group] = baseline_table
        self._validate_query_view_config(config)
        self._write_query_view_config(config)

    def get_query_table_config(self, view_name: str, table: str) -> dict[str, Any]:
        resolved = self.resolve_query_view(view_name, table)
        return {
            "view_name": view_name,
            "table": table,
            "sort_by": resolved["sort_by"],
            "sort_dir": resolved["sort_dir"],
            "page_size": resolved["page_size"],
            "columns": build_display_columns(resolved["columns"], resolved["column_labels"]),
        }

    def update_query_table_config(
        self,
        view_name: str,
        table: str,
        sort_by: str,
        sort_dir: str,
        page_size: int,
        columns: list[dict[str, Any]],
    ) -> None:
        config = self.get_query_view_config()
        self._validate_query_view_config(config)
        views = config.get("views", {})
        if view_name not in views:
            raise ValueError(f"Unknown view_name: {view_name}")

        view = views[view_name]
        per_table = view.setdefault("per_table", {})
        if not isinstance(per_table, dict):
            raise ValueError("per_table config must be an object")

        normalized_columns: list[dict[str, Any]] = []
        seen: set[str] = set()
        for col in columns:
            if not isinstance(col, dict):
                continue
            name = str(col.get("name", "")).strip()
            if not name or name in seen:
                continue
            seen.add(name)
            entry = normalize_column_label_entry(name, col)
            normalized_columns.append(
                {
                    "name": name,
                    "label_en": entry["label_en"],
                    "label_zh": entry["label_zh"],
                    "labels": entry["labels"],
                }
            )

        per_table[table] = {
            "columns": normalized_columns,
            "sort_by": str(sort_by),
            "sort_dir": "asc" if str(sort_dir).lower() == "asc" else "desc",
            "page_size": max(1, int(page_size)),
        }

        self._validate_query_view_config(config)
        self._write_query_view_config(config)

    def get_query_group_config(self, view_name: str, group: str, baseline_table: str) -> dict[str, Any]:
        resolved = self.resolve_query_view(view_name=view_name, table=baseline_table, group=group)
        return {
            "view_name": view_name,
            "group": group,
            "baseline_table": baseline_table,
            "time_field": resolved["time_field"],
            "batch_field": resolved["batch_field"],
            "sort_by": resolved["sort_by"],
            "sort_dir": resolved["sort_dir"],
            "page_size": resolved["page_size"],
            "columns": build_display_columns(resolved["columns"], resolved["column_labels"]),
        }

    def update_query_group_config(
        self,
        view_name: str,
        group: str,
        time_field: str,
        batch_field: str,
        sort_by: str,
        sort_dir: str,
        page_size: int,
        columns: list[dict[str, Any]],
        baseline_table: str | None = None,
    ) -> None:
        config = self.get_query_view_config()
        self._validate_query_view_config(config)
        views = config.get("views", {})
        if view_name not in views:
            raise ValueError(f"Unknown view_name: {view_name}")

        view = views[view_name]
        per_group = view.setdefault("per_group", {})
        if not isinstance(per_group, dict):
            raise ValueError("per_group config must be an object")

        normalized_columns: list[dict[str, Any]] = []
        seen: set[str] = set()
        for col in columns:
            if not isinstance(col, dict):
                continue
            name = str(col.get("name", "")).strip()
            if not name or name in seen:
                continue
            seen.add(name)
            entry = normalize_column_label_entry(name, col)
            normalized_columns.append(
                {
                    "name": name,
                    "label_en": entry["label_en"],
                    "label_zh": entry["label_zh"],
                    "labels": entry["labels"],
                }
            )

        previous = per_group.get(group) if isinstance(per_group.get(group), dict) else {}
        next_group = {
            "columns": normalized_columns,
            "time_field": str(time_field),
            "batch_field": str(batch_field or ""),
            "sort_by": str(sort_by),
            "sort_dir": "asc" if str(sort_dir).lower() == "asc" else "desc",
            "page_size": max(1, int(page_size)),
        }
        if "query_conditions" in previous:
            next_group["query_conditions"] = previous["query_conditions"]
        per_group[group] = next_group

        if baseline_table:
            group_baselines = config.setdefault("group_baselines", {})
            if not isinstance(group_baselines, dict):
                raise ValueError("group_baselines must be an object")
            group_baselines[group] = baseline_table

        self._validate_query_view_config(config)
        self._write_query_view_config(config)

    def list_configured_groups_by_view(self, view_name: str) -> list[str]:
        config = self.get_query_view_config()
        self._validate_query_view_config(config)
        views = config.get("views", {})
        if view_name not in views:
            raise ValueError(f"Unknown view_name: {view_name}")
        view = views[view_name]
        per_group = view.get("per_group", {})
        if not isinstance(per_group, dict):
            return []
        return sorted(str(name) for name in per_group.keys())

    def delete_query_group_config(self, view_name: str, group: str) -> bool:
        config = self.get_query_view_config()
        self._validate_query_view_config(config)
        views = config.get("views", {})
        if view_name not in views:
            raise ValueError(f"Unknown view_name: {view_name}")
        view = views[view_name]
        per_group = view.setdefault("per_group", {})
        if not isinstance(per_group, dict):
            raise ValueError("per_group config must be an object")
        existed = group in per_group
        baselines = config.get("group_baselines")
        baseline_existed = isinstance(baselines, dict) and group in baselines
        if existed:
            del per_group[group]
        if baseline_existed:
            del baselines[group]
        if existed or baseline_existed:
            self._validate_query_view_config(config)
            self._write_query_view_config(config)
        return existed or baseline_existed
