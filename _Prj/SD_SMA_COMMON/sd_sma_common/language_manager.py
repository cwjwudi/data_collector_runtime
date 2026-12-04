"""Shared multi-language presets, OPC UA language value resolver, stores, watcher, and routes."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from datetime import datetime, timezone
import json
import logging
import os
from pathlib import Path
import threading
from typing import Any, Mapping

from sd_sma_common.launcher_config_store import (
    read_launcher_section,
    resolve_launcher_config_path,
    write_launcher_section,
)
from sd_sma_common.opcua_manager import (
    OpcUaConfigStore,
    OpcUaConnectionManager,
    default_config_store as default_opcua_config_store,
    default_connection_manager,
    safe_disconnect,
)
from sd_sma_common.runtime_paths import resolve_data_root

logger = logging.getLogger(__name__)

ENV_LANGUAGE_CONFIG = "SD_SMA_LANGUAGE_CONFIG"
MIN_POLL_INTERVAL_S = 0.5
MAX_POLL_INTERVAL_S = 60.0
DEFAULT_POLL_INTERVAL_S = 2.0

INSTALLED_UI_LANGS: tuple[str, ...] = ("zh-CN", "en")


@dataclass(frozen=True)
class LanguagePreset:
    code_int: int
    lang: str
    local_name: str
    en_name: str
    date_format: str

    def to_dict(self) -> dict[str, Any]:
        installed = self.lang in INSTALLED_UI_LANGS
        return {
            "code_int": self.code_int,
            "lang": self.lang,
            "local_name": self.local_name,
            "en_name": self.en_name,
            "date_format": self.date_format,
            "installed": installed,
            "locked": self.code_int == 0,
        }


LANGUAGE_PRESETS: tuple[LanguagePreset, ...] = (
    LanguagePreset(0, "zh-CN", "简体中文", "Simplified Chinese", "YYYY/MM/DD"),
    LanguagePreset(1, "en", "English", "English", "DD/MM/YYYY"),
    LanguagePreset(2, "ja", "日本語", "Japanese", "YYYY/MM/DD"),
    LanguagePreset(3, "ko", "한국어", "Korean", "YYYY/MM/DD"),
    LanguagePreset(4, "de", "Deutsch", "German", "DD/MM/YYYY"),
    LanguagePreset(5, "fr", "Français", "French", "DD/MM/YYYY"),
    LanguagePreset(6, "es", "Español", "Spanish", "DD/MM/YYYY"),
    LanguagePreset(7, "pt", "Português", "Portuguese", "DD/MM/YYYY"),
    LanguagePreset(8, "ru", "Русский", "Russian", "DD/MM/YYYY"),
    LanguagePreset(9, "it", "Italiano", "Italian", "DD/MM/YYYY"),
)

DEFAULT_PRESET: LanguagePreset = LANGUAGE_PRESETS[0]
PRESETS_BY_INT: dict[int, LanguagePreset] = {p.code_int: p for p in LANGUAGE_PRESETS}
PRESETS_BY_LANG: dict[str, LanguagePreset] = {p.lang: p for p in LANGUAGE_PRESETS}

_STRING_ALIASES: dict[str, int] = {
    "0": 0,
    "false": 0,
    "zh-cn": 0,
    "zh": 0,
    "zh-chs": 0,
    "zh-hans": 0,
    "chs": 0,
    "cn": 0,
    "简体中文": 0,
    "中文": 0,
    "simplified chinese": 0,
    "chinese": 0,
    "1": 1,
    "true": 1,
    "en": 1,
    "en-us": 1,
    "en-gb": 1,
    "english": 1,
    "英文": 1,
    "英语": 1,
    "2": 2,
    "ja": 2,
    "ja-jp": 2,
    "jp": 2,
    "日本語": 2,
    "japanese": 2,
    "3": 3,
    "ko": 3,
    "ko-kr": 3,
    "kr": 3,
    "한국어": 3,
    "korean": 3,
    "4": 4,
    "de": 4,
    "de-de": 4,
    "deutsch": 4,
    "german": 4,
    "5": 5,
    "fr": 5,
    "fr-fr": 5,
    "français": 5,
    "francais": 5,
    "french": 5,
    "6": 6,
    "es": 6,
    "es-es": 6,
    "español": 6,
    "espanol": 6,
    "spanish": 6,
    "7": 7,
    "pt": 7,
    "pt-pt": 7,
    "pt-br": 7,
    "português": 7,
    "portugues": 7,
    "portuguese": 7,
    "8": 8,
    "ru": 8,
    "ru-ru": 8,
    "русский": 8,
    "russian": 8,
    "9": 9,
    "it": 9,
    "it-it": 9,
    "italiano": 9,
    "italian": 9,
}


@dataclass(frozen=True)
class LanguageResolveResult:
    preset: LanguagePreset
    ui_lang: str
    raw_value: Any
    raw_type: str
    fallback: bool
    reason: str = ""


def resolve_ui_lang(lang: str) -> str:
    if lang in INSTALLED_UI_LANGS:
        return lang
    if "en" in INSTALLED_UI_LANGS:
        return "en"
    return DEFAULT_PRESET.lang


def normalize_lang_code(value: str) -> str:
    cleaned = str(value or "").strip()
    if not cleaned:
        return ""
    if cleaned in PRESETS_BY_LANG:
        return cleaned
    lowered = cleaned.lower().replace("_", "-")
    if lowered in _STRING_ALIASES:
        return PRESETS_BY_INT[_STRING_ALIASES[lowered]].lang
    return ""


def parse_opcua_language_value(raw: Any) -> LanguageResolveResult:
    """Resolve bool/int/str OPC UA language values to 0..9 presets, falling back to 0 (zh-CN)."""
    if hasattr(raw, "Value") and not isinstance(raw, (bool, int, str, float, bytes)):
        raw = raw.Value

    raw_type = type(raw).__name__
    if raw is None:
        return LanguageResolveResult(DEFAULT_PRESET, resolve_ui_lang(DEFAULT_PRESET.lang), None, "None", True, "empty value")

    # bool is a subclass of int in Python; check it first.
    if isinstance(raw, bool):
        preset = PRESETS_BY_INT[1 if raw else 0]
        return LanguageResolveResult(preset, resolve_ui_lang(preset.lang), raw, "bool", False)

    if isinstance(raw, int):
        preset = PRESETS_BY_INT.get(int(raw))
        if preset is not None:
            return LanguageResolveResult(preset, resolve_ui_lang(preset.lang), int(raw), "int", False)
        return LanguageResolveResult(
            DEFAULT_PRESET,
            resolve_ui_lang(DEFAULT_PRESET.lang),
            int(raw),
            "int",
            True,
            f"out-of-range integer: {raw}",
        )

    if isinstance(raw, str):
        text = raw.strip()
        if not text:
            return LanguageResolveResult(DEFAULT_PRESET, resolve_ui_lang(DEFAULT_PRESET.lang), "", "str", True, "empty string")
        normalized = text.lower().replace("_", "-")
        code_int = _STRING_ALIASES.get(normalized)
        if code_int is not None:
            preset = PRESETS_BY_INT[code_int]
            return LanguageResolveResult(preset, resolve_ui_lang(preset.lang), text, "str", False)
        return LanguageResolveResult(
            DEFAULT_PRESET,
            resolve_ui_lang(DEFAULT_PRESET.lang),
            text,
            "str",
            True,
            f"unrecognized language string: {text}",
        )

    return LanguageResolveResult(
        DEFAULT_PRESET,
        resolve_ui_lang(DEFAULT_PRESET.lang),
        str(raw),
        raw_type,
        True,
        f"unsupported value type: {raw_type}",
    )


def list_language_presets() -> list[dict[str, Any]]:
    return [preset.to_dict() for preset in LANGUAGE_PRESETS]


def resolve_language_config_path(data_root: Path | None = None) -> Path:
    explicit = (os.getenv(ENV_LANGUAGE_CONFIG) or "").strip()
    if explicit:
        return Path(os.path.expandvars(explicit))
    return resolve_launcher_config_path(data_root)


def resolve_language_state_path(data_root: Path | None = None) -> Path:
    root = Path(data_root) if data_root is not None else resolve_data_root()
    return root / "state" / "language_state.json"


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def _atomic_write_json(path: Path, payload: Mapping[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
    with tmp.open("w", encoding="utf-8") as fh:
        json.dump(payload, fh, ensure_ascii=False, indent=2)
    tmp.replace(path)


def default_language_config() -> dict[str, Any]:
    return {
        "version": 1,
        "mode": "manual",
        "manual_lang": DEFAULT_PRESET.lang,
        "opcua": {
            "endpoint_ref": "",
            "node_id": "",
            "poll_interval_s": DEFAULT_POLL_INTERVAL_S,
        },
    }


def validate_language_config(data: Mapping[str, Any]) -> dict[str, Any]:
    if not isinstance(data, Mapping):
        raise ValueError("语言配置必须是 JSON 对象")

    mode = str(data.get("mode", "manual")).strip().lower()
    if mode not in {"manual", "opcua"}:
        raise ValueError(f"不支持的语言控制模式: {mode}")

    raw_manual = str(data.get("manual_lang", DEFAULT_PRESET.lang)).strip()
    manual_lang = normalize_lang_code(raw_manual)
    if manual_lang not in INSTALLED_UI_LANGS:
        raise ValueError(f"当前版本不支持的手动语言: {raw_manual}")

    raw_opcua = data.get("opcua")
    if raw_opcua is None:
        raw_opcua = {}
    if not isinstance(raw_opcua, Mapping):
        raise ValueError("opcua 配置必须是对象")

    endpoint_ref = str(raw_opcua.get("endpoint_ref") or "").strip()
    node_id = str(raw_opcua.get("node_id") or "").strip()
    raw_interval = raw_opcua.get("poll_interval_s", DEFAULT_POLL_INTERVAL_S)
    if isinstance(raw_interval, bool):
        raise ValueError("轮询周期必须是数值")
    try:
        poll_interval_s = float(raw_interval)
    except (TypeError, ValueError) as exc:
        raise ValueError("轮询周期必须是数值") from exc
    if not (MIN_POLL_INTERVAL_S <= poll_interval_s <= MAX_POLL_INTERVAL_S):
        raise ValueError(f"轮询周期需在 {MIN_POLL_INTERVAL_S} 到 {MAX_POLL_INTERVAL_S} 秒之间")

    return {
        "version": 1,
        "mode": mode,
        "manual_lang": manual_lang,
        "opcua": {
            "endpoint_ref": endpoint_ref,
            "node_id": node_id,
            "poll_interval_s": round(poll_interval_s, 2),
        },
    }


class LanguageConfigStore:
    """Atomic JSON store for language settings in DATA_ROOT/config/launcher/default.json."""

    def __init__(self, path: Path | None = None) -> None:
        self.path = Path(path) if path is not None else resolve_language_config_path()
        self._lock = threading.Lock()

    def load(self) -> dict[str, Any]:
        with self._lock:
            raw = read_launcher_section(self.path, "language")
            if raw is None:
                return default_language_config()
            try:
                return validate_language_config(raw)
            except ValueError as exc:
                logger.warning("Failed to load language config %s, using default: %s", self.path, exc)
                return default_language_config()

    def save(self, data: Mapping[str, Any]) -> dict[str, Any]:
        validated = validate_language_config(data)
        with self._lock:
            write_launcher_section(self.path, "language", validated)
        return validated


def build_manual_state(lang: str, *, revision: int = 0, source: str = "manual") -> dict[str, Any]:
    preset = PRESETS_BY_LANG.get(normalize_lang_code(lang), DEFAULT_PRESET)
    return {
        "version": 1,
        "revision": revision,
        "mode": "manual",
        "lang": preset.lang,
        "ui_lang": resolve_ui_lang(preset.lang),
        "code_int": preset.code_int,
        "date_format": preset.date_format,
        "source": source,
        "opcua_connected": False,
        "opcua_raw_value": None,
        "opcua_raw_type": "",
        "last_error": "",
        "updated_at": _utc_now_iso(),
    }


def build_opcua_state(
    resolved: LanguageResolveResult,
    *,
    connected: bool,
    last_error: str = "",
    revision: int = 0,
) -> dict[str, Any]:
    return {
        "version": 1,
        "revision": revision,
        "mode": "opcua",
        "lang": resolved.preset.lang,
        "ui_lang": resolved.ui_lang,
        "code_int": resolved.preset.code_int,
        "date_format": resolved.preset.date_format,
        "source": "fallback" if (not connected or resolved.fallback) else "opcua",
        "opcua_connected": connected,
        "opcua_raw_value": resolved.raw_value,
        "opcua_raw_type": resolved.raw_type,
        "last_error": last_error,
        "updated_at": _utc_now_iso(),
    }


_STATE_COMPARE_KEYS = (
    "mode",
    "lang",
    "ui_lang",
    "code_int",
    "date_format",
    "source",
    "opcua_connected",
    "opcua_raw_value",
    "opcua_raw_type",
    "last_error",
)


class LanguageStateStore:
    """Atomic writer + mtime-cached reader for DATA_ROOT/state/language_state.json."""

    def __init__(self, path: Path | None = None) -> None:
        self.path = Path(path) if path is not None else resolve_language_state_path()
        self._lock = threading.Lock()
        self._cache_sig: tuple[int, int] | None = None
        self._cache_data: dict[str, Any] | None = None

    def read(self, config_store: LanguageConfigStore | None = None) -> dict[str, Any]:
        with self._lock:
            try:
                stat = self.path.stat()
                sig = (stat.st_mtime_ns, stat.st_size)
                if self._cache_sig == sig and self._cache_data is not None:
                    return dict(self._cache_data)
                with self.path.open("r", encoding="utf-8") as fh:
                    raw = json.load(fh)
                if isinstance(raw, dict) and "lang" in raw and "date_format" in raw:
                    preset = PRESETS_BY_LANG.get(str(raw.get("lang", "")), DEFAULT_PRESET)
                    normalized = dict(raw)
                    normalized["date_format"] = preset.date_format
                    self._cache_sig = sig
                    self._cache_data = normalized
                    return dict(normalized)
            except (OSError, json.JSONDecodeError):
                self._cache_sig = None
                self._cache_data = None

        if config_store is not None:
            cfg = config_store.load()
            if cfg["mode"] == "manual":
                return build_manual_state(cfg["manual_lang"], revision=0, source="config_default")
        return build_manual_state(DEFAULT_PRESET.lang, revision=0, source="default")

    def write(self, state: Mapping[str, Any], *, only_if_changed: bool = False) -> dict[str, Any]:
        with self._lock:
            existing: dict[str, Any] | None = None
            if self.path.exists():
                try:
                    with self.path.open("r", encoding="utf-8") as fh:
                        loaded = json.load(fh)
                    if isinstance(loaded, dict):
                        existing = loaded
                except (OSError, json.JSONDecodeError):
                    existing = None

            if only_if_changed and existing is not None:
                if all(existing.get(k) == state.get(k) for k in _STATE_COMPARE_KEYS):
                    return dict(existing)

            next_rev = int(existing.get("revision", 0)) + 1 if existing is not None else 1
            payload = dict(state)
            preset = PRESETS_BY_LANG.get(str(payload.get("lang", "")), DEFAULT_PRESET)
            payload["date_format"] = preset.date_format
            payload["version"] = 1
            payload["revision"] = next_rev
            payload["updated_at"] = _utc_now_iso()
            _atomic_write_json(self.path, payload)
            try:
                stat = self.path.stat()
                self._cache_sig = (stat.st_mtime_ns, stat.st_size)
            except OSError:
                self._cache_sig = None
            self._cache_data = payload
            return dict(payload)


def to_public_i18n_state(state: Mapping[str, Any]) -> dict[str, Any]:
    lang = str(state.get("lang", DEFAULT_PRESET.lang))
    preset = PRESETS_BY_LANG.get(lang, DEFAULT_PRESET)
    return {
        "revision": int(state.get("revision", 0)),
        "mode": str(state.get("mode", "manual")),
        "lang": lang,
        "ui_lang": str(state.get("ui_lang", resolve_ui_lang(lang))),
        "code_int": int(state.get("code_int", DEFAULT_PRESET.code_int)),
        "date_format": preset.date_format,
        "source": str(state.get("source", "default")),
        "opcua_connected": bool(state.get("opcua_connected", False)),
        "updated_at": str(state.get("updated_at", "")),
    }


def install_language_routes(
    app: Any,
    *,
    state_store: LanguageStateStore | None = None,
    config_store: LanguageConfigStore | None = None,
) -> None:
    """Mount read-only GET /api/i18n/state on a FastAPI app."""
    s_store = state_store if state_store is not None else LanguageStateStore()
    c_store = config_store if config_store is not None else LanguageConfigStore()

    @app.get("/api/i18n/state")
    def get_i18n_state() -> dict[str, Any]:
        return to_public_i18n_state(s_store.read(c_store))


class LanguageOpcUaWatcher:
    """Single-point OPC UA language watcher hosted by Launcher."""

    def __init__(
        self,
        config_store: LanguageConfigStore,
        state_store: LanguageStateStore,
        opcua_store: OpcUaConfigStore | None = None,
        opcua_manager: OpcUaConnectionManager | None = None,
    ) -> None:
        self.config_store = config_store
        self.state_store = state_store
        self.opcua_store = opcua_store if opcua_store is not None else default_opcua_config_store()
        self.opcua_manager = opcua_manager if opcua_manager is not None else default_connection_manager

        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._loop: asyncio.AbstractEventLoop | None = None
        self._wake_event: asyncio.Event | None = None
        self._last_error_sig: str = ""

    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop_event.clear()
        self._thread = threading.Thread(target=self._run_thread, name="sd-sma-lang-watcher", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop_event.set()
        loop = self._loop
        wake = self._wake_event
        if loop is not None and wake is not None and loop.is_running():
            loop.call_soon_threadsafe(wake.set)
        if self._thread is not None:
            self._thread.join(timeout=3.0)
            self._thread = None

    def trigger_refresh(self) -> None:
        loop = self._loop
        wake = self._wake_event
        if loop is not None and wake is not None and loop.is_running():
            loop.call_soon_threadsafe(wake.set)

    def _run_thread(self) -> None:
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        self._loop = loop
        self._wake_event = asyncio.Event()
        try:
            loop.run_until_complete(self._loop_main())
        finally:
            try:
                loop.run_until_complete(self.opcua_manager.close_all())
            except Exception:
                logger.debug("Language watcher close_all failed", exc_info=True)
            loop.close()
            self._loop = None
            self._wake_event = None

    async def _loop_main(self) -> None:
        assert self._wake_event is not None
        while not self._stop_event.is_set():
            cfg = self.config_store.load()
            try:
                await self.sync_once_async(cfg)
            except Exception as exc:
                self._log_error_once("sync_unhandled", f"Language watcher error: {exc}")
            interval = float(cfg["opcua"]["poll_interval_s"]) if cfg["mode"] == "opcua" else 5.0
            self._wake_event.clear()
            try:
                await asyncio.wait_for(self._wake_event.wait(), timeout=interval)
            except asyncio.TimeoutError:
                pass

    def _log_error_once(self, key: str, message: str) -> None:
        if self._last_error_sig != key:
            logger.warning("%s", message)
            self._last_error_sig = key

    def _clear_error_log(self, recovered_msg: str = "") -> None:
        if self._last_error_sig:
            if recovered_msg:
                logger.info("%s", recovered_msg)
            self._last_error_sig = ""

    async def sync_once_async(self, config: Mapping[str, Any] | None = None) -> dict[str, Any]:
        cfg = dict(config) if config is not None else self.config_store.load()
        if cfg["mode"] == "manual":
            self._clear_error_log()
            state = build_manual_state(cfg["manual_lang"], source="manual")
            return self.state_store.write(state, only_if_changed=True)

        opcua_cfg = cfg["opcua"]
        endpoint_ref = str(opcua_cfg.get("endpoint_ref") or "").strip()
        node_id = str(opcua_cfg.get("node_id") or "").strip()

        if not node_id:
            err = "未绑定 OPC UA 语言控制变量，已回落简体中文"
            self._log_error_once("missing_node", err)
            fallback = LanguageResolveResult(DEFAULT_PRESET, resolve_ui_lang(DEFAULT_PRESET.lang), None, "", True, err)
            return self.state_store.write(
                build_opcua_state(fallback, connected=False, last_error=err),
                only_if_changed=True,
            )

        endpoint = self.opcua_store.get_endpoint(endpoint_ref or None)
        if endpoint is None or not endpoint.endpoint_url:
            err = f"OPC UA 端点不可用: {endpoint_ref or '(默认)'}"
            self._log_error_once(f"missing_ep:{endpoint_ref}", err)
            fallback = LanguageResolveResult(DEFAULT_PRESET, resolve_ui_lang(DEFAULT_PRESET.lang), None, "", True, err)
            return self.state_store.write(
                build_opcua_state(fallback, connected=False, last_error=err),
                only_if_changed=True,
            )

        try:
            client = await self.opcua_manager.acquire(
                endpoint.endpoint_url,
                endpoint.username,
                endpoint.password,
                timeout_s=endpoint.timeout_s,
            )
            if client is None:
                raise RuntimeError("OPC UA Endpoint URL 无效")
            raw_value = await client.get_node(node_id).read_value()
        except Exception as exc:
            await self.opcua_manager.invalidate(endpoint.endpoint_url, endpoint.username, endpoint.password)
            err = f"读取 OPC UA 语言节点失败 ({node_id}): {exc}"
            self._log_error_once(f"read_err:{endpoint.endpoint_url}:{node_id}:{type(exc).__name__}", err)
            fallback = LanguageResolveResult(DEFAULT_PRESET, resolve_ui_lang(DEFAULT_PRESET.lang), None, "", True, err)
            return self.state_store.write(
                build_opcua_state(fallback, connected=False, last_error=err),
                only_if_changed=True,
            )

        resolved = parse_opcua_language_value(raw_value)
        if resolved.fallback:
            err = f"OPC UA 语言节点值无法识别 ({resolved.raw_value!r})，已回落简体中文"
            self._log_error_once(f"invalid_val:{resolved.raw_value!r}", err)
            return self.state_store.write(
                build_opcua_state(resolved, connected=True, last_error=err),
                only_if_changed=True,
            )

        self._clear_error_log(
            f"OPC UA language watcher connected: node={node_id} -> {resolved.preset.lang} ({resolved.preset.code_int})"
        )
        return self.state_store.write(
            build_opcua_state(resolved, connected=True, last_error=""),
            only_if_changed=True,
        )

    async def probe_node_async(self, endpoint_ref: str, node_id: str) -> dict[str, Any]:
        cleaned_node = str(node_id or "").strip()
        if not cleaned_node:
            return {"ok": False, "message": "请先输入或选择语言控制变量 NodeId"}

        endpoint = self.opcua_store.get_endpoint(str(endpoint_ref or "").strip() or None)
        if endpoint is None or not endpoint.endpoint_url:
            return {"ok": False, "message": f"未找到可用的 OPC UA 连接: {endpoint_ref or '(默认)'}"}

        client = self.opcua_manager._client_factory(
            endpoint.endpoint_url,
            username=endpoint.username,
            password=endpoint.password,
            timeout_s=endpoint.timeout_s,
        )
        try:
            await client.connect()
            raw_value = await client.get_node(cleaned_node).read_value()
        except Exception as exc:
            return {"ok": False, "message": f"读取节点失败: {exc}"}
        finally:
            await safe_disconnect(client)

        resolved = parse_opcua_language_value(raw_value)
        return {
            "ok": True,
            "raw_value": resolved.raw_value,
            "raw_type": resolved.raw_type,
            "resolved_code_int": resolved.preset.code_int,
            "resolved_lang": resolved.preset.lang,
            "resolved_ui_lang": resolved.ui_lang,
            "date_format": resolved.preset.date_format,
            "fallback": resolved.fallback,
            "message": resolved.reason or "ok",
        }
