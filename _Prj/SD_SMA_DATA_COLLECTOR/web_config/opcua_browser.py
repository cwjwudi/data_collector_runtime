from __future__ import annotations

import asyncio
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

COMMON_ROOT = Path(__file__).resolve().parents[2] / "SD_SMA_COMMON"
if str(COMMON_ROOT) not in sys.path:
    sys.path.insert(0, str(COMMON_ROOT))

from sd_sma_common.opcua_manager import (
    ClientFactory,
    browse_node_children,
    create_asyncua_client,
    default_config_store,
    normalize_opcua_endpoint_url,
    read_node_metadata,
    safe_disconnect,
)


@dataclass
class OpcUaConnectionInfo:
    server_url: str = ""
    connected: bool = False


class OpcUaBrowserService:
    """Web 配置页使用的异步 OPC UA 浏览器，复用 sd_sma_common.opcua_manager。"""

    def __init__(self, *, client_factory: ClientFactory = create_asyncua_client) -> None:
        self._client: Any = None
        self._info = OpcUaConnectionInfo()
        self._lock = asyncio.Lock()
        self._client_factory = client_factory

    async def connect(
        self,
        host: str = "",
        port: int = 4840,
        *,
        username: str = "",
        password: str = "",
        endpoint_ref: str | None = None,
    ) -> dict[str, Any]:
        raw_host = str(host or "").strip()
        fallback_url = f"opc.tcp://{raw_host}:{port}" if raw_host else ""
        if endpoint_ref or not fallback_url:
            resolved = default_config_store().resolve_endpoint(
                endpoint_ref,
                fallback_url=fallback_url,
                fallback_username=username,
                fallback_password=password,
            )
            server_url = resolved.endpoint_url
            effective_user = resolved.username
            effective_password = resolved.password
            timeout_s = resolved.timeout_s
        else:
            server_url = normalize_opcua_endpoint_url(fallback_url) or fallback_url
            effective_user = username
            effective_password = password
            timeout_s = 4.0

        async with self._lock:
            await self._disconnect_unlocked()
            client = self._client_factory(
                server_url,
                username=effective_user,
                password=effective_password,
                timeout_s=timeout_s,
            )
            await client.connect()
            self._client = client
            self._info = OpcUaConnectionInfo(server_url=server_url, connected=True)
        return {"connected": True, "server_url": server_url}

    async def disconnect(self) -> None:
        async with self._lock:
            await self._disconnect_unlocked()

    async def _disconnect_unlocked(self) -> None:
        client = self._client
        self._client = None
        self._info.connected = False
        await safe_disconnect(client)

    def status(self) -> dict[str, Any]:
        return {
            "connected": self._info.connected,
            "server_url": self._info.server_url,
        }

    def _require_client(self) -> Any:
        if self._client is None or not self._info.connected:
            raise ValueError("OPC UA 未连接，请先执行连接")
        return self._client

    async def browse(self, node_id: str | None = None) -> list[dict[str, Any]]:
        client = self._require_client()
        return await browse_node_children(client, node_id=node_id, check_grandchildren=True)

    async def node_meta(self, node_id: str) -> dict[str, Any]:
        client = self._require_client()
        return await read_node_metadata(client, node_id)
