"""Offline self-check for Launcher multi-language settings, probe, and OPC UA browse APIs."""

from __future__ import annotations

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
from sd_sma_common.language_manager import LanguageConfigStore, LanguageOpcUaWatcher, LanguageStateStore
from sd_sma_common.opcua_manager import OpcUaConfigStore, OpcUaConnectionManager


class _FakeSupervisor:
    def restart_if_running(self, names: list[str]) -> None:
        return None


class _FakeText:
    def __init__(self, text: str) -> None:
        self.Text = text


class _FakeNodeClass:
    def __init__(self, name: str) -> None:
        self.name = name


class _FakeNodeId:
    def __init__(self, text: str) -> None:
        self._text = text

    def to_string(self) -> str:
        return self._text


class _FakeNode:
    def __init__(self, node_id: str, display_name: str, node_class: str, *, value: Any = None, children=None) -> None:
        self.nodeid = _FakeNodeId(node_id)
        self._display_name = display_name
        self._node_class = node_class
        self._value = value
        self._children = list(children or [])

    async def read_display_name(self) -> _FakeText:
        return _FakeText(self._display_name)

    async def read_node_class(self) -> _FakeNodeClass:
        return _FakeNodeClass(self._node_class)

    async def get_children(self) -> list[_FakeNode]:
        return list(self._children)

    async def read_value(self) -> Any:
        return self._value


class _FakeClient:
    def __init__(self, state: dict[str, Any], endpoint_url: str, **_kw: Any) -> None:
        self.state = state
        self.endpoint_url = endpoint_url

    async def connect(self) -> None:
        return None

    async def disconnect(self) -> None:
        return None

    def get_root_node(self) -> _FakeNode:
        return self.get_node("i=84")

    def get_node(self, node_id: str) -> _FakeNode:
        lang_node = _FakeNode(
            "ns=6;s=::AsGlobalPV:gDataSQLOperate.Language",
            "Language",
            "Variable",
            value=self.state["lang_value"],
        )
        operate_node = _FakeNode(
            "ns=6;s=::AsGlobalPV:gDataSQLOperate",
            "gDataSQLOperate",
            "Variable",
            children=[lang_node],
        )
        root_node = _FakeNode("i=84", "Root", "Object", children=[operate_node])
        nodes = {
            "i=84": root_node,
            "ns=6;s=::AsGlobalPV:gDataSQLOperate": operate_node,
            "ns=6;s=::AsGlobalPV:gDataSQLOperate.Language": lang_node,
        }
        if node_id not in nodes:
            raise KeyError(f"Unknown node: {node_id}")
        return nodes[node_id]


def check_launcher_language_api() -> None:
    with TemporaryDirectory() as temp:
        tmp = Path(temp)
        security = LauncherSecurityStore(tmp / "security.json")
        opcua_store = OpcUaConfigStore(tmp / "config" / "opcua.json")
        opcua_store.save_endpoint("arsim_cp1586", {"endpoint_url": "opc.tcp://127.0.0.1:4840/", "namespace": 6}, set_default=True)
        fake_state = {"lang_value": 1}
        opcua_manager = OpcUaConnectionManager(client_factory=lambda url, **kw: _FakeClient(fake_state, url, **kw))
        lang_cfg = LanguageConfigStore(tmp / "config" / "language.json")
        lang_state = LanguageStateStore(tmp / "state" / "language_state.json")
        watcher = LanguageOpcUaWatcher(lang_cfg, lang_state, opcua_store, opcua_manager)

        app = create_management_app(
            _FakeSupervisor(),
            security,
            None,
            LAUNCHER_DIR / "static",
            opcua_store=opcua_store,
            opcua_manager=opcua_manager,
            language_config=lang_cfg,
            language_state=lang_state,
            language_watcher=watcher,
        )
        client = TestClient(app)

        # Public /api/i18n/state works without admin PIN
        pub = client.get("/api/i18n/state")
        assert pub.status_code == 200
        assert pub.json()["lang"] == "zh-CN" and pub.json()["date_format"] == "YYYY/MM/DD"

        # Admin routes require PIN decision / unlock
        assert client.get("/api/launcher/language").status_code == 428
        assert client.post("/api/launcher/auth/setup", json={"pin": "123456"}).status_code == 200

        # Lock -> 401
        assert client.post("/api/launcher/auth/lock").status_code == 200
        assert client.get("/api/launcher/language").status_code == 401
        assert client.post("/api/launcher/auth/unlock", json={"pin": "123456"}).status_code == 200

        # GET language config + presets
        res = client.get("/api/launcher/language")
        assert res.status_code == 200
        body = res.json()
        assert len(body["presets"]) == 10
        assert body["config"]["mode"] == "manual"
        assert "arsim_cp1586" in body["endpoints"]

        # Reject invalid mode / unsupported manual language
        assert client.put("/api/launcher/language", json={"mode": "bad"}).status_code == 400
        assert client.put("/api/launcher/language", json={"mode": "manual", "manual_lang": "de"}).status_code == 400

        # Manual switch to en
        updated = client.put("/api/launcher/language", json={"mode": "manual", "manual_lang": "en"})
        assert updated.status_code == 200
        assert updated.json()["state"]["lang"] == "en"
        assert updated.json()["state"]["date_format"] == "DD/MM/YYYY"
        assert client.get("/api/i18n/state").json()["lang"] == "en"

        # Browse address space
        browse = client.post("/api/launcher/opcua/browse", json={"endpoint_ref": "arsim_cp1586", "node_id": ""})
        assert browse.status_code == 200
        assert browse.json()["children"][0]["display_name"] == "gDataSQLOperate"
        assert browse.json()["children"][0]["has_children"] is True

        browse2 = client.post(
            "/api/launcher/opcua/browse",
            json={"endpoint_ref": "arsim_cp1586", "node_id": "ns=6;s=::AsGlobalPV:gDataSQLOperate"},
        )
        assert browse2.status_code == 200
        assert browse2.json()["children"][0]["node_id"] == "ns=6;s=::AsGlobalPV:gDataSQLOperate.Language"

        # Probe node
        probe = client.post(
            "/api/launcher/language/probe",
            json={"endpoint_ref": "arsim_cp1586", "node_id": "ns=6;s=::AsGlobalPV:gDataSQLOperate.Language"},
        )
        assert probe.status_code == 200
        assert probe.json()["resolved_lang"] == "en" and probe.json()["date_format"] == "DD/MM/YYYY"

        # Switch to opcua mode with reserved language 4 (de)
        fake_state["lang_value"] = 4
        opcua_saved = client.put(
            "/api/launcher/language",
            json={
                "mode": "opcua",
                "manual_lang": "zh-CN",
                "opcua": {
                    "endpoint_ref": "arsim_cp1586",
                    "node_id": "ns=6;s=::AsGlobalPV:gDataSQLOperate.Language",
                    "poll_interval_s": 2.0,
                },
            },
        )
        assert opcua_saved.status_code == 200
        st = opcua_saved.json()["state"]
        assert st["lang"] == "de" and st["ui_lang"] == "en" and st["date_format"] == "DD/MM/YYYY"
        pub2 = client.get("/api/i18n/state").json()
        assert pub2["lang"] == "de" and pub2["ui_lang"] == "en" and pub2["date_format"] == "DD/MM/YYYY"


def main() -> int:
    check_launcher_language_api()
    print("launcher_language_check: OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
