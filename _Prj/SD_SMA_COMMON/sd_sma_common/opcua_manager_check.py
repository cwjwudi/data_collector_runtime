"""Offline self-check for centralized OPC UA manager and all three service integrations.

Run: python _Prj/SD_SMA_COMMON/sd_sma_common/opcua_manager_check.py
"""

from __future__ import annotations

import asyncio
import os
import sys
from dataclasses import dataclass, field
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

ROOT = Path(__file__).resolve().parents[3]
COMMON_ROOT = ROOT / "_Prj" / "SD_SMA_COMMON"
COLLECTOR_ROOT = ROOT / "_Prj" / "SD_SMA_DATA_COLLECTOR"
QUERY_WEB_ROOT = ROOT / "_Prj" / "SD_SMA_DATA_COLLECTOR_QUERY_WEB"

for path in (COMMON_ROOT, COLLECTOR_ROOT, QUERY_WEB_ROOT):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

from sd_sma_common.opcua_manager import (
    ENV_OPCUA_CONFIG,
    ENV_OPCUA_NS,
    ENV_OPCUA_PASSWORD,
    ENV_OPCUA_URL,
    ENV_OPCUA_USER,
    OpcUaConfigStore,
    OpcUaConnectionManager,
    normalize_opcua_endpoint_url,
)
from sd_sma_common.session_bridge import LivePlc


@dataclass
class _FakeNodeId:
    raw: str

    def to_string(self) -> str:
        return self.raw


@dataclass
class _FakeLocalizedText:
    Text: str


@dataclass
class _FakeNodeClass:
    name: str


@dataclass
class FakeNode:
    node_id: str
    display_name: str
    node_class: str = "Object"
    value: Any = None
    datatype: str = "VariantType.Int32"
    children: list["FakeNode"] = field(default_factory=list)

    @property
    def nodeid(self) -> _FakeNodeId:
        return _FakeNodeId(self.node_id)

    async def get_children(self) -> list["FakeNode"]:
        return list(self.children)

    async def read_display_name(self) -> _FakeLocalizedText:
        return _FakeLocalizedText(self.display_name)

    async def read_node_class(self) -> _FakeNodeClass:
        return _FakeNodeClass(self.node_class)

    async def read_value(self) -> Any:
        return self.value

    async def read_data_type_as_variant_type(self) -> str:
        return self.datatype

    async def get_access_level(self) -> list[str]:
        return ["CurrentRead", "CurrentWrite"]


class FakeAsyncuaClient:
    """In-memory asyncua.Client stand-in for offline pool/browse/diagnostics checks."""

    def __init__(
        self,
        endpoint_url: str,
        *,
        username: str = "",
        password: str = "",
        timeout_s: float = 5.0,
        fail_connect: bool = False,
    ) -> None:
        self.endpoint_url = endpoint_url
        self.username = username
        self.password = password
        self.timeout_s = timeout_s
        self.fail_connect = fail_connect
        self.connect_calls = 0
        self.disconnect_calls = 0
        self.connected = False
        self._leaf = FakeNode("ns=6;s=::DataGen:EC", "EC", node_class="Variable", value=12.5, datatype="VariantType.Float")
        self._root = FakeNode("i=84", "Root", node_class="Object", children=[self._leaf])
        self._nodes: dict[Any, FakeNode] = {
            "i=84": self._root,
            "ns=6;s=::DataGen:EC": self._leaf,
        }

    async def connect(self) -> None:
        self.connect_calls += 1
        if self.fail_connect:
            raise ConnectionError(f"cannot reach {self.endpoint_url}")
        self.connected = True

    async def disconnect(self) -> None:
        self.disconnect_calls += 1
        self.connected = False

    async def get_namespace_array(self) -> list[str]:
        return ["http://opcfoundation.org/UA/", "urn:br:pv"]

    def get_root_node(self) -> FakeNode:
        return self._root

    def get_node(self, node_id: Any) -> FakeNode:
        if node_id in self._nodes:
            return self._nodes[node_id]
        text = str(node_id)
        if text in self._nodes:
            return self._nodes[text]
        return FakeNode(text, text, node_class="Variable", value="B&R AR")


def _clear_opcua_env() -> dict[str, str | None]:
    keys = (
        ENV_OPCUA_CONFIG,
        ENV_OPCUA_URL,
        ENV_OPCUA_USER,
        ENV_OPCUA_PASSWORD,
        ENV_OPCUA_NS,
        "SD_SMA_RUNTIME_USER",
        "SD_SMA_RUNTIME_PASSWORD",
    )
    saved = {k: os.environ.get(k) for k in keys}
    for k in keys:
        os.environ.pop(k, None)
    return saved


def _restore_env(saved: dict[str, str | None]) -> None:
    for k, v in saved.items():
        if v is None:
            os.environ.pop(k, None)
        else:
            os.environ[k] = v


def check_url_normalization() -> None:
    assert normalize_opcua_endpoint_url("") == ""
    assert normalize_opcua_endpoint_url("192.168.1.10") == "opc.tcp://192.168.1.10:4840/"
    assert normalize_opcua_endpoint_url("192.168.1.10:4841") == "opc.tcp://192.168.1.10:4841/"
    assert normalize_opcua_endpoint_url("opc tcp://10.0.0.1:4840") == "opc.tcp://10.0.0.1:4840/"
    assert normalize_opcua_endpoint_url("opc.tcp://plc.local:4840/") == "opc.tcp://plc.local:4840/"
    assert normalize_opcua_endpoint_url("http://127.0.0.1:8080") == ""


def check_config_store_and_precedence() -> None:
    saved = _clear_opcua_env()
    try:
        with TemporaryDirectory() as tmp:
            store = OpcUaConfigStore(Path(tmp) / "opcua.json")
            assert store.get_endpoint() is None

            pub1 = store.save_endpoint(
                "plc1",
                {
                    "endpoint_url": "192.168.50.10:4840",
                    "username": "op1",
                    "password": "secret1",
                    "namespace": 7,
                    "timeout_s": 6.5,
                },
                set_default=True,
            )
            assert pub1["endpoint_url"] == "opc.tcp://192.168.50.10:4840/"
            assert "password" not in pub1 and pub1["password_configured"] is True

            # Empty password preserves stored password; clear_password clears it.
            store.save_endpoint("plc1", {"endpoint_url": "192.168.50.10:4840", "username": "op1", "password": ""})
            ep = store.get_endpoint("plc1")
            assert ep is not None and ep.password == "secret1" and ep.namespace == 7

            store.save_endpoint("plc2", {"host": "192.168.50.20", "port": 4842, "username": "op2"})
            listing = store.list_public_endpoints()
            assert listing["default_endpoint"] == "plc1"
            assert set(listing["endpoints"].keys()) == {"plc1", "plc2"}
            assert all("password" not in item for item in listing["endpoints"].values())

            # Precedence: env > centralized opcua.json > fallback
            resolved = store.resolve_endpoint(fallback_url="127.0.0.1:4840", fallback_username="legacy")
            assert resolved.endpoint_url == "opc.tcp://192.168.50.10:4840/"
            assert resolved.username == "op1" and resolved.password == "secret1"

            os.environ[ENV_OPCUA_URL] = "10.1.2.3:4850"
            os.environ[ENV_OPCUA_USER] = "env_user"
            os.environ[ENV_OPCUA_PASSWORD] = "env_pwd"
            os.environ[ENV_OPCUA_NS] = "9"
            env_resolved = store.resolve_endpoint("plc1", fallback_url="127.0.0.1:4840")
            assert env_resolved.endpoint_url == "opc.tcp://10.1.2.3:4850/"
            assert env_resolved.username == "env_user"
            assert env_resolved.password == "env_pwd"
            assert env_resolved.namespace == 9

            os.environ.pop(ENV_OPCUA_PASSWORD)
            store.save_endpoint("plc1", {"endpoint_url": "192.168.50.10:4840", "clear_password": True})
            assert store.get_endpoint("plc1").password == ""
            assert store.delete_endpoint("plc1") is True
            assert store.load_raw()["default_endpoint"] == "plc2"
    finally:
        _restore_env(saved)


async def _check_connection_manager_async() -> None:
    created: list[FakeAsyncuaClient] = []

    def factory(endpoint_url: str, *, username: str = "", password: str = "", timeout_s: float = 5.0) -> FakeAsyncuaClient:
        client = FakeAsyncuaClient(
            endpoint_url,
            username=username,
            password=password,
            timeout_s=timeout_s,
            fail_connect="badhost" in endpoint_url,
        )
        created.append(client)
        return client

    mgr = OpcUaConnectionManager(idle_timeout_s=60.0, connect_timeout_s=3.0, client_factory=factory)
    assert not mgr.is_connected()

    c1 = await mgr.acquire("192.168.1.1:4840", username="u1", password="p1")
    c2 = await mgr.acquire("opc.tcp://192.168.1.1:4840/", username="u1", password="p1")
    assert c1 is c2 and c1.connect_calls == 1
    assert mgr.is_connected("192.168.1.1:4840")

    c3 = await mgr.acquire("192.168.1.2:4840", username="u2", password="p2")
    assert c3 is not c1 and len(created) == 2
    st = mgr.status()
    assert st["active_count"] == 2
    assert all("password" not in item for item in st["connections"])

    # Invalidate single endpoint
    await mgr.invalidate("192.168.1.1:4840", username="u1", password="p1")
    assert c1.disconnect_calls == 1
    assert not mgr.is_connected("192.168.1.1:4840")
    assert mgr.is_connected("192.168.1.2:4840")

    # One-shot check_connection, browse_children, read_node_meta
    ok_res = await mgr.check_connection("192.168.1.3:4840", username="u3", password="p3")
    assert ok_res["ok"] is True and ok_res["namespace_count"] == 2
    assert created[-1].disconnect_calls == 1

    fail_res = await mgr.check_connection("badhost:4840")
    assert fail_res["ok"] is False

    invalid_res = await mgr.check_connection("not-a-valid://url")
    assert invalid_res["ok"] is False

    items = await mgr.browse_children("192.168.1.3:4840")
    assert len(items) == 1 and items[0]["node_id"] == "ns=6;s=::DataGen:EC"
    assert items[0]["has_children"] is False

    meta = await mgr.read_node_meta("192.168.1.3:4840", "ns=6;s=::DataGen:EC")
    assert meta["display_name"] == "EC" and meta["datatype"] == "VariantType.Float"

    await mgr.close_all()
    assert not mgr.is_connected()
    assert c3.disconnect_calls == 1


def check_service_integrations() -> None:
    from app.config_manager import UnifiedConfigStore
    from core.config_loader import ConfigLoader
    from web_config.config_manager import CollectorConfigManager
    from web_config.opcua_browser import OpcUaBrowserService

    saved = _clear_opcua_env()
    try:
        with TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            central_path = tmp_path / "config" / "opcua.json"
            store = OpcUaConfigStore(central_path)
            store.save_endpoint(
                "plc_main",
                {
                    "endpoint_url": "192.168.88.10:4840",
                    "username": "central_user",
                    "password": "central_pwd",
                    "namespace": 8,
                    "timeout_s": 4.5,
                },
                set_default=True,
            )
            os.environ[ENV_OPCUA_CONFIG] = str(central_path)

            # 1. session_bridge.LivePlc.from_env() reads centralized config
            plc = LivePlc.from_env()
            assert plc.endpoint == "opc.tcp://192.168.88.10:4840/"
            assert plc.username == "central_user"
            assert plc.password == "central_pwd"
            assert plc._ns == 8

            # 2. Collector ConfigLoader: endpoint_ref uses central, legacy host/port stays intact
            cfg = ConfigLoader._parse_config(
                {
                    "communications": [
                        {"name": "central_comm", "type": "opcua", "endpoint_ref": "plc_main"},
                        {"name": "legacy_comm", "type": "opcua", "host": "192.168.50.233", "port": 4840},
                    ],
                    "connections": [],
                    "points": [],
                    "groups": [],
                    "database": {"type": "sqlite", "name": "test.db"},
                },
                config_dir=tmp_path,
            )
            comms = {c.name: c for c in cfg.communications}
            assert comms["central_comm"].server_url == "opc.tcp://192.168.88.10:4840/"
            assert comms["central_comm"].username == "central_user"
            assert comms["central_comm"].password == "central_pwd"
            assert comms["legacy_comm"].server_url == "opc.tcp://192.168.50.233:4840"
            assert comms["legacy_comm"].username == ""

            # CollectorConfigManager masks/preserves communication password while stripping DB credentials
            col_mgr = CollectorConfigManager(tmp_path / "collector")
            sanitized, _ = col_mgr.sanitize_for_ui(
                {"communications": [{"name": "c1", "type": "opcua", "host": "127.0.0.1", "port": 4840, "password": "pw"}]}
            )
            assert sanitized["communications"][0]["password"] == ""
            assert sanitized["communications"][0]["password_configured"] is True

            col_payload = {
                "communications": [
                    {"name": "central_comm", "type": "opcua", "host": "127.0.0.1", "port": 4840, "endpoint_ref": "plc_main"},
                    {"name": "local_comm", "type": "opcua", "host": "192.168.50.233", "port": 4840, "username": "u1", "password": "pw1"},
                ],
                "connections": [],
                "points": [],
                "groups": [],
                "database": {"type": "sqlite", "name": "test.db", "username": "root", "password": "secret", "data_groups": []},
                "logging": col_mgr.default_payload()["logging"],
                "persistent_queue": col_mgr.default_payload()["persistent_queue"],
            }
            saved_file = col_mgr.write_collector_config(col_payload, "roundtrip.json")
            # Re-save with blank communication password: must preserve existing comm password and strip DB credentials.
            col_payload["communications"][1]["password"] = ""
            col_mgr.write_collector_config(col_payload, "roundtrip.json")
            raw_saved = col_mgr._load_json(saved_file)
            assert "username" not in raw_saved["database"] and "password" not in raw_saved["database"]
            loaded_cfg = ConfigLoader.load_from_file(str(saved_file))
            loaded_comms = {c.name: c for c in loaded_cfg.communications}
            assert loaded_comms["central_comm"].server_url == "opc.tcp://192.168.88.10:4840/"
            assert loaded_comms["central_comm"].password == "central_pwd"
            assert loaded_comms["local_comm"].password == "pw1"

            # resolve_opcua_config_path expands env vars in SD_SMA_DATA_ROOT consistently with runtime_paths
            from sd_sma_common.opcua_manager import resolve_opcua_config_path

            prev_cfg = os.environ.pop(ENV_OPCUA_CONFIG, None)
            prev_root = os.environ.get("SD_SMA_DATA_ROOT")
            prev_var = os.environ.get("SD_SMA_OPCUA_TEST_ROOT")
            try:
                os.environ["SD_SMA_OPCUA_TEST_ROOT"] = str(tmp_path)
                os.environ["SD_SMA_DATA_ROOT"] = "%SD_SMA_OPCUA_TEST_ROOT%" if os.name == "nt" else "$SD_SMA_OPCUA_TEST_ROOT"
                assert resolve_opcua_config_path() == (tmp_path / "config" / "launcher" / "default.json").resolve()
            finally:
                if prev_cfg is not None:
                    os.environ[ENV_OPCUA_CONFIG] = prev_cfg
                if prev_root is None:
                    os.environ.pop("SD_SMA_DATA_ROOT", None)
                else:
                    os.environ["SD_SMA_DATA_ROOT"] = prev_root
                if prev_var is None:
                    os.environ.pop("SD_SMA_OPCUA_TEST_ROOT", None)
                else:
                    os.environ["SD_SMA_OPCUA_TEST_ROOT"] = prev_var

            # OpcUaBrowserService connects via endpoint_ref using injected FakeAsyncuaClient
            browser = OpcUaBrowserService(client_factory=FakeAsyncuaClient)
            res = asyncio.run(browser.connect(endpoint_ref="plc_main"))
            assert res["connected"] is True and res["server_url"] == "opc.tcp://192.168.88.10:4840/"
            browsed = asyncio.run(browser.browse())
            assert len(browsed) == 1 and browsed[0]["display_name"] == "EC"
            meta = asyncio.run(browser.node_meta("ns=6;s=::DataGen:EC"))
            assert meta["display_name"] == "EC"
            asyncio.run(browser.disconnect())
            assert browser.status()["connected"] is False

            # 3. Query Web UnifiedConfigStore falls back to central when profile endpoint_url is empty
            qw_store = UnifiedConfigStore(tmp_path / "query_web")
            qw_settings = qw_store.get_opcua_settings()
            assert qw_settings["endpoint_url"] == "opc.tcp://192.168.88.10:4840/"
            assert qw_settings["username"] == "central_user"
            assert qw_settings["password"] == "central_pwd"

            # Explicit profile endpoint_url remains backward-compatible
            qw_store.save_opcua_settings({"endpoint_url": "192.168.1.99:4840", "username": "local_u"})
            local_settings = qw_store.get_opcua_settings()
            assert local_settings["endpoint_url"] == "opc.tcp://192.168.1.99:4840/"
            assert local_settings["username"] == "local_u"

            # Explicit endpoint_ref overrides local URL and round-trips cleanly
            pub_ref = qw_store.save_opcua_settings({"endpoint_ref": "plc_main", "endpoint_url": ""})
            assert pub_ref.get("endpoint_ref") == "plc_main"
            resolved_ref = qw_store.get_opcua_settings()
            assert resolved_ref["endpoint_url"] == "opc.tcp://192.168.88.10:4840/"
            assert resolved_ref["username"] == "central_user"
            assert resolved_ref["password"] == "central_pwd"

            # Store set_default_endpoint switches default and rejects unknown name
            store.save_endpoint("plc_secondary", {"endpoint_url": "192.168.88.20:4840"})
            assert store.set_default_endpoint("plc_secondary") == "plc_secondary"
            assert store.list_public_endpoints()["default_endpoint"] == "plc_secondary"
            try:
                store.set_default_endpoint("missing_ep")
                raise AssertionError("expected KeyError for missing endpoint")
            except KeyError:
                pass
    finally:
        _restore_env(saved)


def check_web_endpoint_ref_apis() -> None:
    from fastapi.testclient import TestClient
    from sd_sma_common.opcua_manager import default_connection_manager

    saved = _clear_opcua_env()
    prev_factory = default_connection_manager._client_factory
    try:
        with TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            central_path = tmp_path / "config" / "opcua.json"
            store = OpcUaConfigStore(central_path)
            store.save_endpoint(
                "plc_main",
                {
                    "endpoint_url": "192.168.88.10:4840",
                    "username": "central_user",
                    "password": "central_pwd",
                    "namespace": 6,
                },
                set_default=True,
            )
            os.environ["SD_SMA_DATA_ROOT"] = str(tmp_path)
            os.environ[ENV_OPCUA_CONFIG] = str(central_path)
            os.environ["SD_SMA_QUERY_WEB_CONFIG_DIR"] = str(tmp_path / "query_web")
            os.environ["SD_SMA_COLLECTOR_CONFIG_DIR"] = str(tmp_path / "collector")
            os.environ["SD_SMA_SESSION_SECRET"] = "test-session-secret-for-opcua-check"
            default_connection_manager._client_factory = FakeAsyncuaClient

            # Query Web endpoints with isolated config_store
            import app.main as qw_main
            from app.config_manager import UnifiedConfigStore
            from app import opcua_client as qw_opcua

            orig_qw_store = qw_main.config_store
            qw_main.config_store = UnifiedConfigStore(tmp_path / "query_web")
            try:
                qw_client = TestClient(qw_main.app)
                ce = qw_client.get("/api/config/opcua/central-endpoints")
                assert ce.status_code == 200
                assert ce.json()["default_endpoint"] == "plc_main"
                assert "password" not in ce.json()["endpoints"]["plc_main"]

                # Acquire a pooled session, then save endpoint_ref and confirm pool is closed.
                asyncio.run(default_connection_manager.acquire("192.168.88.10:4840", "central_user", "central_pwd"))
                assert qw_opcua.is_connected() is True
                saved_resp = qw_client.post(
                    "/api/config/opcua",
                    json={"endpoint_ref": "plc_main", "heartbeat_node": "ns=6;s=::DataRev:uiHeartBeat"},
                )
                assert saved_resp.status_code == 200
                assert saved_resp.json().get("endpoint_ref") == "plc_main"
                assert qw_opcua.is_connected() is False

                # test_only + /api/opcua/check + /api/config/opcua/browse via endpoint_ref
                test_resp = qw_client.post(
                    "/api/config/opcua",
                    json={"endpoint_ref": "plc_main", "test_only": True},
                )
                assert test_resp.status_code == 200 and test_resp.json()["ok"] is True

                chk_resp = qw_client.post("/api/opcua/check", json={"endpoint_ref": "plc_main"})
                assert chk_resp.status_code == 200 and chk_resp.json()["ok"] is True

                br_resp = qw_client.post("/api/config/opcua/browse", json={"endpoint_ref": "plc_main", "node_id": ""})
                assert br_resp.status_code == 200
                assert len(br_resp.json()["items"]) == 1
                assert br_resp.json()["items"][0]["display_name"] == "EC"

                missing_resp = qw_client.post("/api/opcua/check", json={"endpoint_ref": "no_such_ep"})
                assert missing_resp.status_code == 400
            finally:
                qw_main.config_store = orig_qw_store

            # Collector central-endpoints route and communications endpoint_ref persistence
            import web_config.main as col_main
            from web_config.config_manager import CollectorConfigManager

            orig_col_cfg = col_main.cfg
            col_main.cfg = CollectorConfigManager(tmp_path / "collector")
            try:
                col_client = TestClient(col_main.app)
                col_ce = col_client.get("/api/opcua/central-endpoints")
                assert col_ce.status_code == 200
                assert col_ce.json()["default_endpoint"] == "plc_main"
                assert "password" not in col_ce.json()["endpoints"]["plc_main"]

                payload = {
                    "communications": [{"name": "PLC_1", "type": "opcua", "endpoint_ref": "plc_main", "host": "127.0.0.1", "port": 4840}],
                    "connections": [],
                    "points": [],
                    "groups": [],
                    "database": {"type": "sqlite", "name": "test.db", "data_groups": []},
                }
                wr = col_client.post("/api/config/write", json={"filename": "central_test.json", "payload": payload})
                assert wr.status_code == 200
                loaded = col_client.get("/api/config/file", params={"filename": "central_test.json"})
                assert loaded.status_code == 200
                assert loaded.json()["payload"]["communications"][0]["endpoint_ref"] == "plc_main"
            finally:
                col_main.cfg = orig_col_cfg
    finally:
        default_connection_manager._client_factory = prev_factory
        default_connection_manager.reset_for_tests()
        os.environ.pop("SD_SMA_DATA_ROOT", None)
        os.environ.pop("SD_SMA_QUERY_WEB_CONFIG_DIR", None)
        os.environ.pop("SD_SMA_COLLECTOR_CONFIG_DIR", None)
        os.environ.pop("SD_SMA_SESSION_SECRET", None)
        _restore_env(saved)


def main() -> None:
    check_url_normalization()
    check_config_store_and_precedence()
    asyncio.run(_check_connection_manager_async())
    check_service_integrations()
    check_web_endpoint_ref_apis()
    print("opcua_manager_check: all assertions passed")


if __name__ == "__main__":
    main()
