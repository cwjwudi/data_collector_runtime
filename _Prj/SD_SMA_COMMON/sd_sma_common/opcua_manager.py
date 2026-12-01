"""Centralized OPC UA configuration store, client factory, connection pool, and browse helpers."""

from __future__ import annotations

import asyncio
import hashlib
import inspect
import json
import logging
import os
import re
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Mapping

from sd_sma_common.password_store import (
    migrate_password_mapping,
    password_is_configured,
    prepare_password_mapping,
    resolve_password,
)
from sd_sma_common.runtime_paths import resolve_data_root

logger = logging.getLogger(__name__)

DEFAULT_OPCUA_HOST = "127.0.0.1"
DEFAULT_OPCUA_PORT = 4840
DEFAULT_OPCUA_NAMESPACE = 6
DEFAULT_CONNECT_TIMEOUT_S = 5.0
DEFAULT_POOL_IDLE_S = 90.0

ENV_OPCUA_CONFIG = "SD_SMA_OPCUA_CONFIG"
ENV_OPCUA_URL = "SD_SMA_OPCUA_URL"
ENV_OPCUA_USER = "SD_SMA_OPCUA_USER"
ENV_OPCUA_PASSWORD = "SD_SMA_OPCUA_PASSWORD"
ENV_OPCUA_NS = "SD_SMA_OPCUA_NS"

ClientFactory = Callable[..., Any]


def normalize_opcua_endpoint_url(endpoint_url: str, default_port: int = DEFAULT_OPCUA_PORT) -> str:
    """Normalize UI/profile endpoint strings to opc.tcp://host:port/."""
    raw = str(endpoint_url or "").strip()
    if not raw:
        return ""

    text = re.sub(r"^opc\s+tcp:", "opc.tcp:", raw, flags=re.IGNORECASE)
    if not text.lower().startswith("opc.tcp://"):
        host_port = re.match(r"^([^/:]+):(\d+)(?:/.*)?$", text)
        if host_port:
            text = f"opc.tcp://{host_port.group(1)}:{host_port.group(2)}/"
        elif re.match(r"^[A-Za-z0-9_.-]+$", text):
            text = f"opc.tcp://{text}:{default_port}/"
        else:
            return ""
    elif not text.endswith("/"):
        text = f"{text}/"

    match = re.match(r"^opc\.tcp://([^/:]+):(\d+)/", text, flags=re.IGNORECASE)
    if not match or not match.group(1) or int(match.group(2)) <= 0:
        return ""
    return text


def password_fingerprint(password: str) -> str:
    if not password:
        return ""
    return hashlib.sha256(password.encode("utf-8")).hexdigest()


def resolve_opcua_config_path(data_root: Path | None = None) -> Path:
    """Locate centralized config/opcua.json under SD_SMA_DATA_ROOT or repository root."""
    explicit = (os.getenv(ENV_OPCUA_CONFIG) or "").strip()
    if explicit:
        return Path(os.path.expandvars(explicit))
    if data_root is not None:
        return Path(data_root) / "config" / "opcua.json"
    if (os.getenv("SD_SMA_DATA_ROOT") or "").strip():
        return resolve_data_root() / "config" / "opcua.json"
    cwd_candidate = Path("config") / "opcua.json"
    if cwd_candidate.exists():
        return cwd_candidate
    repo_root = Path(__file__).resolve().parents[3]
    return repo_root / "config" / "opcua.json"


@dataclass(frozen=True)
class OpcUaEndpointConfig:
    name: str = "default"
    endpoint_url: str = ""
    username: str = ""
    password: str = ""
    namespace: int = DEFAULT_OPCUA_NAMESPACE
    timeout_s: float = DEFAULT_CONNECT_TIMEOUT_S

    def to_public_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "endpoint_url": self.endpoint_url,
            "username": self.username,
            "password_configured": bool(self.password),
            "namespace": self.namespace,
            "timeout_s": self.timeout_s,
        }


def _safe_int(value: Any, default: int, *, minimum: int | None = None) -> int:
    try:
        parsed = int(value)
    except (TypeError, ValueError):
        parsed = default
    if minimum is not None:
        return max(minimum, parsed)
    return parsed


def _safe_float(value: Any, default: float, *, minimum: float | None = None) -> float:
    try:
        parsed = float(value)
    except (TypeError, ValueError):
        parsed = default
    if minimum is not None:
        return max(minimum, parsed)
    return parsed


class OpcUaConfigStore:
    """Read/write centralized multi-endpoint OPC UA configuration (DATA_ROOT/config/opcua.json)."""

    def __init__(self, path: Path | None = None) -> None:
        self.path = Path(path) if path is not None else resolve_opcua_config_path()

    @property
    def config_dir(self) -> Path:
        return self.path.parent

    def load_raw(self) -> dict[str, Any]:
        if not self.path.exists():
            return {"version": 1, "default_endpoint": "", "endpoints": {}}
        try:
            with self.path.open("r", encoding="utf-8") as fh:
                data = json.load(fh)
        except (OSError, json.JSONDecodeError) as exc:
            logger.warning("Failed to load centralized OPC UA config %s: %s", self.path, exc)
            return {"version": 1, "default_endpoint": "", "endpoints": {}}
        if not isinstance(data, dict):
            return {"version": 1, "default_endpoint": "", "endpoints": {}}
        raw_endpoints = data.get("endpoints")
        endpoints: dict[str, dict[str, Any]] = {}
        if isinstance(raw_endpoints, dict):
            for key, value in raw_endpoints.items():
                ep_name = str(key or "").strip()
                if ep_name and isinstance(value, dict):
                    endpoints[ep_name] = self._normalize_stored_entry(value)
        default_ep = str(data.get("default_endpoint") or "").strip()
        if default_ep and default_ep not in endpoints:
            default_ep = next(iter(endpoints), "")
        elif not default_ep and endpoints:
            default_ep = "default" if "default" in endpoints else next(iter(endpoints))
        return {
            "version": int(data.get("version") or 1),
            "default_endpoint": default_ep,
            "endpoints": endpoints,
        }

    def _normalize_stored_entry(self, raw: Mapping[str, Any]) -> dict[str, Any]:
        migrated, _ = migrate_password_mapping(self.config_dir, raw)
        url_raw = str(migrated.get("endpoint_url") or "").strip()
        if not url_raw and migrated.get("host"):
            host = str(migrated.get("host") or "").strip()
            port = _safe_int(migrated.get("port"), DEFAULT_OPCUA_PORT, minimum=1)
            url_raw = f"opc.tcp://{host}:{port}/"
        entry: dict[str, Any] = {
            "endpoint_url": normalize_opcua_endpoint_url(url_raw),
            "username": str(migrated.get("username") or ""),
            "namespace": _safe_int(migrated.get("namespace"), DEFAULT_OPCUA_NAMESPACE, minimum=0),
            "timeout_s": _safe_float(migrated.get("timeout_s"), DEFAULT_CONNECT_TIMEOUT_S, minimum=0.1),
        }
        if "password" in migrated:
            entry["password"] = str(migrated.get("password") or "")
        return entry

    def _write_raw(self, data: dict[str, Any]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_name(f".{self.path.name}.tmp")
        with tmp.open("w", encoding="utf-8") as fh:
            json.dump(data, fh, ensure_ascii=False, indent=2)
        tmp.replace(self.path)

    def save_endpoint(
        self,
        name: str,
        data: Mapping[str, Any],
        *,
        set_default: bool = False,
    ) -> dict[str, Any]:
        ep_name = str(name or "").strip()
        if not ep_name:
            raise ValueError("OPC UA 端点名称不能为空")
        store_data = self.load_raw()
        endpoints: dict[str, dict[str, Any]] = store_data["endpoints"]
        existing = endpoints.get(ep_name, {})
        merged = {**existing, **dict(data)}
        prepared = prepare_password_mapping(self.config_dir, merged, existing)
        raw_url = str(prepared.get("endpoint_url") or "").strip()
        if raw_url and not normalize_opcua_endpoint_url(raw_url):
            raise ValueError(f"无效的 OPC UA Endpoint URL: {raw_url}")
        normalized = self._normalize_stored_entry(prepared)
        endpoints[ep_name] = normalized
        if set_default or not store_data["default_endpoint"]:
            store_data["default_endpoint"] = ep_name
        self._write_raw(store_data)
        return self._to_public_entry(ep_name, normalized)

    def delete_endpoint(self, name: str) -> bool:
        ep_name = str(name or "").strip()
        store_data = self.load_raw()
        endpoints: dict[str, dict[str, Any]] = store_data["endpoints"]
        if ep_name not in endpoints:
            return False
        del endpoints[ep_name]
        if store_data["default_endpoint"] == ep_name:
            store_data["default_endpoint"] = next(iter(endpoints), "")
        self._write_raw(store_data)
        return True

    def set_default_endpoint(self, name: str) -> str:
        ep_name = str(name or "").strip()
        if not ep_name:
            raise ValueError("OPC UA 端点名称不能为空")
        store_data = self.load_raw()
        endpoints: dict[str, dict[str, Any]] = store_data["endpoints"]
        if ep_name not in endpoints:
            raise KeyError(f"OPC UA 端点不存在: {ep_name}")
        store_data["default_endpoint"] = ep_name
        self._write_raw(store_data)
        return ep_name

    def _to_public_entry(self, name: str, stored: Mapping[str, Any]) -> dict[str, Any]:
        return {
            "name": name,
            "endpoint_url": str(stored.get("endpoint_url") or ""),
            "username": str(stored.get("username") or ""),
            "password_configured": password_is_configured(stored, ENV_OPCUA_PASSWORD),
            "namespace": _safe_int(stored.get("namespace"), DEFAULT_OPCUA_NAMESPACE, minimum=0),
            "timeout_s": _safe_float(stored.get("timeout_s"), DEFAULT_CONNECT_TIMEOUT_S, minimum=0.1),
        }

    def list_public_endpoints(self) -> dict[str, Any]:
        store_data = self.load_raw()
        return {
            "default_endpoint": store_data["default_endpoint"],
            "endpoints": {
                name: self._to_public_entry(name, entry)
                for name, entry in store_data["endpoints"].items()
            },
        }

    def get_endpoint(self, name: str | None = None) -> OpcUaEndpointConfig | None:
        store_data = self.load_raw()
        endpoints: dict[str, dict[str, Any]] = store_data["endpoints"]
        target = str(name or "").strip() or store_data["default_endpoint"]
        if not target or target not in endpoints:
            return None
        entry = endpoints[target]
        return OpcUaEndpointConfig(
            name=target,
            endpoint_url=str(entry.get("endpoint_url") or ""),
            username=str(entry.get("username") or ""),
            password=resolve_password(self.config_dir, entry, ENV_OPCUA_PASSWORD, label="OPC UA"),
            namespace=_safe_int(entry.get("namespace"), DEFAULT_OPCUA_NAMESPACE, minimum=0),
            timeout_s=_safe_float(entry.get("timeout_s"), DEFAULT_CONNECT_TIMEOUT_S, minimum=0.1),
        )

    def resolve_endpoint(
        self,
        name: str | None = None,
        *,
        fallback_url: str = "",
        fallback_username: str = "",
        fallback_password: str = "",
        fallback_namespace: int = DEFAULT_OPCUA_NAMESPACE,
        fallback_timeout_s: float = DEFAULT_CONNECT_TIMEOUT_S,
        allow_env_override: bool = True,
    ) -> OpcUaEndpointConfig:
        """Resolve OPC UA endpoint with precedence: env > centralized opcua.json > caller fallback."""
        central = self.get_endpoint(name)
        url = central.endpoint_url if central and central.endpoint_url else normalize_opcua_endpoint_url(fallback_url)
        username = central.username if central and central.username else str(fallback_username or "")
        password = central.password if central and central.password else str(fallback_password or "")
        namespace = central.namespace if central else _safe_int(fallback_namespace, DEFAULT_OPCUA_NAMESPACE, minimum=0)
        timeout_s = central.timeout_s if central else _safe_float(fallback_timeout_s, DEFAULT_CONNECT_TIMEOUT_S, minimum=0.1)
        resolved_name = central.name if central else (str(name or "").strip() or "default")

        if allow_env_override:
            env_url = (os.getenv(ENV_OPCUA_URL) or "").strip()
            if env_url:
                normalized_env_url = normalize_opcua_endpoint_url(env_url)
                if normalized_env_url:
                    url = normalized_env_url
            env_user = os.getenv(ENV_OPCUA_USER)
            if env_user is not None and env_user != "":
                username = env_user
            env_pwd = os.getenv(ENV_OPCUA_PASSWORD)
            if env_pwd is not None:
                password = env_pwd
            env_ns = (os.getenv(ENV_OPCUA_NS) or "").strip()
            if env_ns:
                namespace = _safe_int(env_ns, namespace, minimum=0)

        return OpcUaEndpointConfig(
            name=resolved_name,
            endpoint_url=url,
            username=username,
            password=password,
            namespace=namespace,
            timeout_s=timeout_s,
        )


def create_asyncua_client(
    endpoint_url: str,
    *,
    username: str = "",
    password: str = "",
    timeout_s: float = DEFAULT_CONNECT_TIMEOUT_S,
    watchdog_interval: float | None = None,
    auto_reconnect: bool | None = None,
) -> Any:
    """Build a configured asyncua.Client with normalized URL, timeout, and optional credentials."""
    from asyncua import Client

    normalized = normalize_opcua_endpoint_url(endpoint_url) or str(endpoint_url or "").strip()
    if not normalized:
        raise ValueError("OPC UA endpoint_url is empty or invalid")

    kwargs: dict[str, Any] = {
        "url": normalized,
        "timeout": max(0.1, float(timeout_s)),
    }
    sig_params = inspect.signature(Client).parameters
    if watchdog_interval is not None and "watchdog_intervall" in sig_params:
        kwargs["watchdog_intervall"] = max(0.1, float(watchdog_interval))
    if auto_reconnect is not None and "auto_reconnect" in sig_params:
        kwargs["auto_reconnect"] = bool(auto_reconnect)

    client = Client(**kwargs)
    if username:
        client.set_user(username)
        client.set_password(password or "")
    return client


async def safe_disconnect(client: Any, *, timeout_s: float | None = None) -> None:
    if client is None:
        return
    try:
        coro = client.disconnect()
        if timeout_s is not None:
            await asyncio.wait_for(coro, timeout=timeout_s)
        else:
            await coro
    except Exception:
        logger.debug("OPC UA disconnect ignored", exc_info=True)


async def browse_node_children(
    client: Any,
    node_id: str | None = None,
    *,
    check_grandchildren: bool = False,
) -> list[dict[str, Any]]:
    node = client.get_root_node() if not str(node_id or "").strip() else client.get_node(str(node_id).strip())
    children = await node.get_children()
    rows: list[dict[str, Any]] = []
    for child in children:
        try:
            display_name = (await child.read_display_name()).Text
        except Exception:
            display_name = str(child)
        try:
            node_class = (await child.read_node_class()).name
        except Exception:
            node_class = "Unknown"
        if check_grandchildren:
            try:
                has_children = bool(await child.get_children())
            except Exception:
                has_children = False
        else:
            has_children = node_class not in {"Variable", "VariableType"}
        rows.append(
            {
                "node_id": child.nodeid.to_string(),
                "display_name": display_name or child.nodeid.to_string(),
                "node_class": node_class,
                "has_children": has_children,
            }
        )
    return rows


async def read_node_metadata(client: Any, node_id: str) -> dict[str, Any]:
    node = client.get_node(node_id)
    meta: dict[str, Any] = {"node_id": node_id}
    try:
        meta["display_name"] = (await node.read_display_name()).Text
    except Exception:
        meta["display_name"] = node_id
    try:
        meta["datatype"] = str(await node.read_data_type_as_variant_type())
    except Exception:
        meta["datatype"] = "Unknown"
    try:
        meta["access_level"] = [str(item) for item in await node.get_access_level()]
    except Exception:
        meta["access_level"] = []
    return meta


@dataclass
class _PooledSession:
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    client: Any = None
    event_loop: asyncio.AbstractEventLoop | None = None
    last_used: float = 0.0
    endpoint_url: str = ""
    username: str = ""
    password_fp: str = ""


class OpcUaConnectionManager:
    """Centralized async OPC UA connection pool and one-shot diagnostics/browse helpers."""

    def __init__(
        self,
        *,
        idle_timeout_s: float = DEFAULT_POOL_IDLE_S,
        connect_timeout_s: float = DEFAULT_CONNECT_TIMEOUT_S,
        client_factory: ClientFactory = create_asyncua_client,
    ) -> None:
        self.idle_timeout_s = max(1.0, float(idle_timeout_s))
        self.connect_timeout_s = max(0.1, float(connect_timeout_s))
        self._client_factory = client_factory
        self._sessions: dict[tuple[str, str, str], _PooledSession] = {}

    @staticmethod
    def _pool_key(endpoint_url: str, username: str, password: str) -> tuple[str, str, str]:
        return (normalize_opcua_endpoint_url(endpoint_url), username or "", password_fingerprint(password))

    async def _invalidate_entry(self, entry: _PooledSession) -> None:
        client = entry.client
        entry.client = None
        entry.event_loop = None
        await safe_disconnect(client)

    async def acquire(
        self,
        endpoint_url: str,
        username: str = "",
        password: str = "",
        *,
        timeout_s: float | None = None,
    ) -> Any:
        normalized = normalize_opcua_endpoint_url(endpoint_url)
        if not normalized:
            logger.warning("OPC UA endpoint_url is empty or invalid")
            return None

        key = (normalized, username or "", password_fingerprint(password))
        entry = self._sessions.get(key)
        if entry is None:
            entry = _PooledSession(endpoint_url=normalized, username=username or "", password_fp=key[2])
            self._sessions[key] = entry

        async with entry.lock:
            current_loop = asyncio.get_running_loop()
            if entry.client is not None and entry.event_loop is not current_loop:
                await self._invalidate_entry(entry)
            if entry.client is not None and (time.monotonic() - entry.last_used > self.idle_timeout_s):
                await self._invalidate_entry(entry)
            if entry.client is None:
                client = self._client_factory(
                    normalized,
                    username=username or "",
                    password=password or "",
                    timeout_s=self.connect_timeout_s if timeout_s is None else timeout_s,
                )
                try:
                    await client.connect()
                except Exception:
                    await safe_disconnect(client)
                    raise
                entry.client = client
                entry.event_loop = current_loop
            entry.last_used = time.monotonic()
            return entry.client

    async def invalidate(
        self,
        endpoint_url: str | None = None,
        username: str = "",
        password: str = "",
    ) -> None:
        if endpoint_url is None:
            for entry in list(self._sessions.values()):
                async with entry.lock:
                    await self._invalidate_entry(entry)
            return
        key = self._pool_key(endpoint_url, username, password)
        entry = self._sessions.get(key)
        if entry is not None:
            async with entry.lock:
                await self._invalidate_entry(entry)

    async def close_all(self) -> None:
        entries = list(self._sessions.values())
        self._sessions.clear()
        for entry in entries:
            async with entry.lock:
                await self._invalidate_entry(entry)

    def reset_for_tests(self) -> None:
        self._sessions.clear()

    def is_connected(self, endpoint_url: str | None = None) -> bool:
        if endpoint_url is None:
            return any(entry.client is not None for entry in self._sessions.values())
        normalized = normalize_opcua_endpoint_url(endpoint_url)
        return any(
            entry.client is not None and entry.endpoint_url == normalized
            for entry in self._sessions.values()
        )

    def status(self) -> dict[str, Any]:
        now = time.monotonic()
        connections: list[dict[str, Any]] = []
        for entry in self._sessions.values():
            connected = entry.client is not None
            connections.append(
                {
                    "endpoint_url": entry.endpoint_url,
                    "username": entry.username,
                    "connected": connected,
                    "idle_seconds": round(max(0.0, now - entry.last_used), 2) if connected else None,
                }
            )
        return {
            "active_count": sum(1 for item in connections if item["connected"]),
            "connections": connections,
        }

    async def check_connection(
        self,
        endpoint_url: str,
        username: str = "",
        password: str = "",
        *,
        timeout_s: float | None = None,
    ) -> dict[str, Any]:
        """Connect to OPC UA server, read basic server info, then disconnect."""
        from asyncua import ua

        endpoint = normalize_opcua_endpoint_url(endpoint_url)
        if not endpoint:
            return {"ok": False, "message": "Endpoint URL 无效或为空，请在配置页填写 IP 与端口后保存"}

        client = self._client_factory(
            endpoint,
            username=username or "",
            password=password or "",
            timeout_s=self.connect_timeout_s if timeout_s is None else timeout_s,
        )
        try:
            await client.connect()
            namespaces = await client.get_namespace_array()
            product_name = ""
            server_state = ""
            try:
                product_name = str(
                    await client.get_node(ua.ObjectIds.Server_ServerStatus_BuildInfo_ProductName).read_value()
                    or ""
                )
            except Exception:
                logger.debug("OPC UA test read product name failed", exc_info=True)
            try:
                server_state = str(
                    await client.get_node(ua.ObjectIds.Server_ServerStatus_State).read_value()
                )
            except Exception:
                logger.debug("OPC UA test read server state failed", exc_info=True)
            return {
                "ok": True,
                "status": "ok",
                "message": "OPC UA 连接成功",
                "endpoint_url": endpoint,
                "product_name": product_name,
                "server_state": server_state,
                "namespace_count": len(namespaces) if namespaces else 0,
            }
        except Exception as exc:
            logger.warning("OPC UA test connection failed endpoint=%s: %s", endpoint, exc)
            return {
                "ok": False,
                "status": "error",
                "message": f"OPC UA 连接失败: {exc}",
                "endpoint_url": endpoint,
            }
        finally:
            await safe_disconnect(client)

    async def browse_children(
        self,
        endpoint_url: str,
        node_id: str = "",
        username: str = "",
        password: str = "",
        *,
        timeout_s: float | None = None,
        check_grandchildren: bool = False,
    ) -> list[dict[str, Any]]:
        """Browse one level using a short-lived connection."""
        endpoint = normalize_opcua_endpoint_url(endpoint_url)
        if not endpoint:
            raise ValueError("Endpoint URL 无效或为空，请先填写 IP 与端口")
        client = self._client_factory(
            endpoint,
            username=username or "",
            password=password or "",
            timeout_s=self.connect_timeout_s if timeout_s is None else timeout_s,
        )
        try:
            await client.connect()
            return await browse_node_children(
                client,
                node_id=node_id,
                check_grandchildren=check_grandchildren,
            )
        finally:
            await safe_disconnect(client)

    async def read_node_meta(
        self,
        endpoint_url: str,
        node_id: str,
        username: str = "",
        password: str = "",
        *,
        timeout_s: float | None = None,
    ) -> dict[str, Any]:
        endpoint = normalize_opcua_endpoint_url(endpoint_url)
        if not endpoint:
            raise ValueError("Endpoint URL 无效或为空，请先填写 IP 与端口")
        client = self._client_factory(
            endpoint,
            username=username or "",
            password=password or "",
            timeout_s=self.connect_timeout_s if timeout_s is None else timeout_s,
        )
        try:
            await client.connect()
            return await read_node_metadata(client, node_id)
        finally:
            await safe_disconnect(client)


default_connection_manager = OpcUaConnectionManager()


def default_config_store(data_root: Path | None = None) -> OpcUaConfigStore:
    return OpcUaConfigStore(resolve_opcua_config_path(data_root))
