"""Offline self-check for Launcher centralized OPC UA endpoint API and env passthrough.

Run: python _Launcher/launcher_opcua_check.py
"""
from __future__ import annotations

import os
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
LAUNCHER_DIR = Path(__file__).resolve().parent
for p in (LAUNCHER_DIR, ROOT / "_Prj" / "SD_SMA_COMMON"):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

from fastapi.testclient import TestClient

from launcher_security import LauncherSecurityStore
from launcher_web import create_management_app
from sd_sma_common.opcua_manager import OpcUaConfigStore, OpcUaConnectionManager


class _FakeSupervisor:
    def __init__(self) -> None:
        self.restarted: list[list[str]] = []

    def restart_if_running(self, names: list[str]) -> None:
        self.restarted.append(list(names))


class _FakeNode:
    def __init__(self, value: Any) -> None:
        self._value = value

    async def read_value(self) -> Any:
        return self._value


class _FakeAsyncuaClient:
    def __init__(
        self,
        endpoint_url: str,
        *,
        username: str = "",
        password: str = "",
        timeout_s: float = 5.0,
    ) -> None:
        self.endpoint_url = endpoint_url
        self.username = username
        self.password = password
        self.timeout_s = timeout_s

    async def connect(self) -> None:
        if "unreachable" in self.endpoint_url:
            raise ConnectionError("refused")

    async def disconnect(self) -> None:
        return None

    async def get_namespace_array(self) -> list[str]:
        return ["http://opcfoundation.org/UA/", "urn:br:pv", "urn:br:extra"]

    def get_node(self, node_id: Any) -> _FakeNode:
        text = str(node_id)
        if "2261" in text or "ProductName" in text:
            return _FakeNode("B&R Automation Runtime")
        return _FakeNode("0")


def check_launcher_opcua_api() -> None:
    with TemporaryDirectory() as temp:
        tmp = Path(temp)
        security = LauncherSecurityStore(tmp / "security.json")
        store = OpcUaConfigStore(tmp / "config" / "opcua.json")
        supervisor = _FakeSupervisor()
        manager = OpcUaConnectionManager(client_factory=_FakeAsyncuaClient)
        app = create_management_app(
            supervisor,
            security,
            None,
            LAUNCHER_DIR / "static",
            opcua_store=store,
            opcua_manager=manager,
        )
        client = TestClient(app)

        # Protected by require_admin before PIN decision / unlock.
        assert client.get("/api/launcher/opcua/endpoints").status_code == 428
        assert client.post("/api/launcher/auth/setup", json={"pin": "123456"}).status_code == 200

        empty = client.get("/api/launcher/opcua/endpoints")
        assert empty.status_code == 200
        assert empty.json() == {"default_endpoint": "", "endpoints": {}}

        # Create endpoint 1
        created = client.post(
            "/api/launcher/opcua/endpoints",
            json={
                "name": "arsim_cp1586",
                "endpoint_url": "127.0.0.1:4840",
                "username": "br",
                "password": "123",
                "namespace": 6,
                "timeout_s": 5.0,
                "set_default": True,
            },
        )
        assert created.status_code == 200
        body = created.json()
        assert body["ok"] is True
        assert body["default_endpoint"] == "arsim_cp1586"
        assert body["endpoint"]["endpoint_url"] == "opc.tcp://127.0.0.1:4840/"
        assert body["endpoint"]["password_configured"] is True
        assert "password" not in body["endpoint"]
        assert supervisor.restarted[-1] == ["collector_web", "query_web"]

        # Update with empty password preserves password; clear_password clears it.
        client.post(
            "/api/launcher/opcua/endpoints",
            json={"name": "arsim_cp1586", "endpoint_url": "127.0.0.1:4840", "username": "br", "password": ""},
        )
        ep = store.get_endpoint("arsim_cp1586")
        assert ep is not None and ep.password == "123"

        # Test connection success
        test_ok = client.post("/api/launcher/opcua/endpoints/arsim_cp1586/test")
        assert test_ok.status_code == 200
        ok_data = test_ok.json()
        assert ok_data["ok"] is True
        assert ok_data["namespace_count"] == 3
        assert ok_data["product_name"]

        # Create second endpoint (unreachable) and switch default
        client.post(
            "/api/launcher/opcua/endpoints",
            json={"name": "plc_backup", "endpoint_url": "unreachable:4840", "set_default": False},
        )
        test_fail = client.post("/api/launcher/opcua/endpoints/plc_backup/test")
        assert test_fail.status_code == 400

        # Unexpected runtime error in check_connection must map cleanly to HTTP 400.
        original_check = manager.check_connection

        async def _boom(*args: Any, **kwargs: Any) -> dict[str, Any]:
            raise RuntimeError("simulated runtime error")

        manager.check_connection = _boom  # type: ignore[method-assign]
        try:
            test_err = client.post("/api/launcher/opcua/endpoints/arsim_cp1586/test")
            assert test_err.status_code == 400
            assert "simulated runtime error" in test_err.json().get("detail", "")
        finally:
            manager.check_connection = original_check  # type: ignore[method-assign]

        sw = client.put("/api/launcher/opcua/default", json={"name": "plc_backup"})
        assert sw.status_code == 200 and sw.json()["default_endpoint"] == "plc_backup"
        assert supervisor.restarted[-1] == ["collector_web", "query_web"]

        assert client.put("/api/launcher/opcua/default", json={"name": "nonexistent"}).status_code == 404

        # Clear password and delete
        client.post(
            "/api/launcher/opcua/endpoints",
            json={"name": "arsim_cp1586", "endpoint_url": "127.0.0.1:4840", "clear_password": True},
        )
        ep_cleared = store.get_endpoint("arsim_cp1586")
        assert ep_cleared is not None and ep_cleared.password == ""

        deleted = client.delete("/api/launcher/opcua/endpoints/plc_backup")
        assert deleted.status_code == 200
        assert deleted.json()["default_endpoint"] == "arsim_cp1586"
        assert client.delete("/api/launcher/opcua/endpoints/plc_backup").status_code == 404

        # Locking blocks access again
        client.post("/api/launcher/auth/lock")
        assert client.get("/api/launcher/opcua/endpoints").status_code == 401


def check_launcher_env_passthrough() -> None:
    src = (LAUNCHER_DIR / "sd_sma_launcher.py").read_text(encoding="utf-8")
    assert '"SD_SMA_DATA_ROOT"' in src, "sd_sma_launcher.py must forward SD_SMA_DATA_ROOT"
    assert '"SD_SMA_OPCUA_CONFIG"' in src, "sd_sma_launcher.py must forward SD_SMA_OPCUA_CONFIG"
    assert "opcua_store=opcua_store" in src, "sd_sma_launcher.py must bind opcua_store to DATA_ROOT"


def main() -> None:
    check_launcher_opcua_api()
    check_launcher_env_passthrough()
    print("launcher_opcua_check: OK")


if __name__ == "__main__":
    main()
