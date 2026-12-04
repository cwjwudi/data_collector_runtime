"""Offline selfcheck for sd_sma_common.language_manager and session_bridge /api/i18n/state exemption."""

from __future__ import annotations

import asyncio
import json
import sys
import tempfile
from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient

COMMON_ROOT = Path(__file__).resolve().parents[1]
if str(COMMON_ROOT) not in sys.path:
    sys.path.insert(0, str(COMMON_ROOT))

from sd_sma_common.language_manager import (  # noqa: E402
    LANGUAGE_PRESETS,
    LanguageConfigStore,
    LanguageOpcUaWatcher,
    LanguageStateStore,
    install_language_routes,
    parse_opcua_language_value,
)
from sd_sma_common.opcua_manager import OpcUaConfigStore, OpcUaConnectionManager  # noqa: E402
from sd_sma_common.session_bridge import EXEMPT_PATHS  # noqa: E402


class FakeNode:
    def __init__(self, reader) -> None:
        self._reader = reader

    async def read_value(self):
        return self._reader()


class FakeOpcUaClient:
    def __init__(self, state: dict, endpoint_url: str, **_kwargs) -> None:
        self.state = state
        self.endpoint_url = endpoint_url
        self.connected = False

    async def connect(self) -> None:
        if self.state.get("connect_error"):
            raise RuntimeError(self.state["connect_error"])
        self.connected = True

    async def disconnect(self) -> None:
        self.connected = False

    def get_node(self, node_id: str) -> FakeNode:
        def _read():
            if self.state.get("read_error"):
                raise RuntimeError(self.state["read_error"])
            return self.state["values"][node_id]

        return FakeNode(_read)


def check_parser() -> None:
    assert len(LANGUAGE_PRESETS) == 10

    # bool must be handled before int
    r_false = parse_opcua_language_value(False)
    assert not r_false.fallback and r_false.preset.code_int == 0 and r_false.preset.lang == "zh-CN" and r_false.raw_type == "bool"
    r_true = parse_opcua_language_value(True)
    assert not r_true.fallback and r_true.preset.code_int == 1 and r_true.preset.lang == "en" and r_true.raw_type == "bool"

    # integers 0..9
    expected_formats = {
        0: ("zh-CN", "zh-CN", "YYYY/MM/DD"),
        1: ("en", "en", "DD/MM/YYYY"),
        2: ("ja", "en", "YYYY/MM/DD"),
        3: ("ko", "en", "YYYY/MM/DD"),
        4: ("de", "en", "DD/MM/YYYY"),
        5: ("fr", "en", "DD/MM/YYYY"),
        6: ("es", "en", "DD/MM/YYYY"),
        7: ("pt", "en", "DD/MM/YYYY"),
        8: ("ru", "en", "DD/MM/YYYY"),
        9: ("it", "en", "DD/MM/YYYY"),
    }
    for code, (lang, ui_lang, fmt) in expected_formats.items():
        res = parse_opcua_language_value(code)
        assert not res.fallback
        assert res.preset.code_int == code
        assert res.preset.lang == lang
        assert res.ui_lang == ui_lang
        assert res.preset.date_format == fmt

    # string aliases
    cases = [
        ("0", 0), ("1", 1), ("4", 4), ("9", 9),
        ("false", 0), ("TRUE", 1),
        ("zh_CN", 0), ("简体中文", 0), ("Simplified Chinese", 0),
        ("en-US", 1), ("English", 1), ("英文", 1),
        ("日本語", 2), ("ko_KR", 3), ("Deutsch", 4), ("Français", 5),
        ("español", 6), ("pt-BR", 7), ("Русский", 8), ("Italiano", 9),
    ]
    for raw, code in cases:
        res = parse_opcua_language_value(raw)
        assert not res.fallback and res.preset.code_int == code, f"failed for {raw!r}: {res}"

    # fallbacks
    for bad in (None, "", "  ", -1, 10, 99, "unknown_lang", 1.5, ["en"]):
        res = parse_opcua_language_value(bad)
        assert res.fallback and res.preset.code_int == 0 and res.preset.lang == "zh-CN" and res.preset.date_format == "YYYY/MM/DD"


def check_stores_and_routes() -> None:
    assert "/api/i18n/state" in EXEMPT_PATHS

    with tempfile.TemporaryDirectory() as tmpdir:
        root = Path(tmpdir)
        cfg_store = LanguageConfigStore(root / "config" / "language.json")
        state_store = LanguageStateStore(root / "state" / "language_state.json")

        # default when files missing
        cfg = cfg_store.load()
        assert cfg["mode"] == "manual" and cfg["manual_lang"] == "zh-CN"
        default_state = state_store.read(cfg_store)
        assert default_state["lang"] == "zh-CN" and default_state["date_format"] == "YYYY/MM/DD"

        # validation errors
        for invalid in (
            {"mode": "invalid"},
            {"mode": "manual", "manual_lang": "de"},
            {"mode": "opcua", "manual_lang": "zh-CN", "opcua": {"poll_interval_s": 0.1}},
            {"mode": "opcua", "manual_lang": "zh-CN", "opcua": {"poll_interval_s": 99}},
        ):
            try:
                cfg_store.save(invalid)
                raise AssertionError(f"should reject {invalid}")
            except ValueError:
                pass

        saved = cfg_store.save({"mode": "manual", "manual_lang": "en", "opcua": {"poll_interval_s": 2.0}})
        assert saved["manual_lang"] == "en"
        # fallback read from config before state file exists
        from_cfg = state_store.read(cfg_store)
        assert from_cfg["lang"] == "en" and from_cfg["date_format"] == "DD/MM/YYYY"

        # legacy state file with MM/DD/YYYY should normalize to DD/MM/YYYY for en on read
        state_store.path.parent.mkdir(parents=True, exist_ok=True)
        state_store.path.write_text(json.dumps(dict(from_cfg, date_format="MM/DD/YYYY")), encoding="utf-8")
        assert state_store.read(cfg_store)["date_format"] == "DD/MM/YYYY"
        state_store.path.unlink()

        # write + revision increment + only_if_changed dedup
        w1 = state_store.write(from_cfg)
        assert w1["revision"] == 1
        w2 = state_store.write(from_cfg, only_if_changed=True)
        assert w2["revision"] == 1
        changed = dict(from_cfg, lang="zh-CN", ui_lang="zh-CN", code_int=0, date_format="YYYY/MM/DD")
        w3 = state_store.write(changed, only_if_changed=True)
        assert w3["revision"] == 2

        app = FastAPI()
        install_language_routes(app, state_store=state_store, config_store=cfg_store)
        with TestClient(app) as client:
            resp = client.get("/api/i18n/state")
            assert resp.status_code == 200
            body = resp.json()
            assert body["revision"] == 2
            assert body["lang"] == "zh-CN"
            assert body["date_format"] == "YYYY/MM/DD"


async def _run_watcher_checks() -> None:
    with tempfile.TemporaryDirectory() as tmpdir:
        root = Path(tmpdir)
        cfg_store = LanguageConfigStore(root / "config" / "language.json")
        state_store = LanguageStateStore(root / "state" / "language_state.json")
        opcua_store = OpcUaConfigStore(root / "config" / "opcua.json")
        opcua_store.save_endpoint("plc1", {"endpoint_url": "opc.tcp://127.0.0.1:4840/", "namespace": 6}, set_default=True)

        fake_state = {
            "connect_error": "",
            "read_error": "",
            "values": {"ns=6;s=::AsGlobalPV:gDataSQLOperate.Language": 1},
        }
        manager = OpcUaConnectionManager(
            client_factory=lambda url, **kw: FakeOpcUaClient(fake_state, url, **kw),
        )
        watcher = LanguageOpcUaWatcher(cfg_store, state_store, opcua_store, manager)

        # Manual mode
        cfg_store.save({"mode": "manual", "manual_lang": "en"})
        s_manual = await watcher.sync_once_async()
        assert s_manual["mode"] == "manual" and s_manual["lang"] == "en" and s_manual["date_format"] == "DD/MM/YYYY"

        # OPC UA mode: read 1 -> en
        cfg_store.save({
            "mode": "opcua",
            "manual_lang": "zh-CN",
            "opcua": {
                "endpoint_ref": "plc1",
                "node_id": "ns=6;s=::AsGlobalPV:gDataSQLOperate.Language",
                "poll_interval_s": 1.0,
            },
        })
        s1 = await watcher.sync_once_async()
        assert s1["source"] == "opcua" and s1["opcua_connected"] is True
        assert s1["lang"] == "en" and s1["ui_lang"] == "en" and s1["date_format"] == "DD/MM/YYYY"
        rev_after_en = s1["revision"]

        # Same value should not bump revision
        s1_again = await watcher.sync_once_async()
        assert s1_again["revision"] == rev_after_en

        # Reserved language 4 -> de + DD/MM/YYYY + ui_lang=en
        fake_state["values"]["ns=6;s=::AsGlobalPV:gDataSQLOperate.Language"] = 4
        s_de = await watcher.sync_once_async()
        assert s_de["lang"] == "de" and s_de["ui_lang"] == "en" and s_de["date_format"] == "DD/MM/YYYY"
        assert s_de["revision"] == rev_after_en + 1

        # Invalid value 99 -> fallback zh-CN
        fake_state["values"]["ns=6;s=::AsGlobalPV:gDataSQLOperate.Language"] = 99
        s_bad = await watcher.sync_once_async()
        assert s_bad["lang"] == "zh-CN" and s_bad["source"] == "fallback" and s_bad["opcua_connected"] is True

        # Disconnect error -> fallback zh-CN, opcua_connected=False
        fake_state["read_error"] = "connection lost"
        s_err = await watcher.sync_once_async()
        assert s_err["lang"] == "zh-CN" and s_err["source"] == "fallback" and s_err["opcua_connected"] is False

        # Recover -> back to en
        fake_state["read_error"] = ""
        fake_state["values"]["ns=6;s=::AsGlobalPV:gDataSQLOperate.Language"] = True
        s_rec = await watcher.sync_once_async()
        assert s_rec["lang"] == "en" and s_rec["source"] == "opcua" and s_rec["opcua_connected"] is True

        # Probe helper
        probe = await watcher.probe_node_async("plc1", "ns=6;s=::AsGlobalPV:gDataSQLOperate.Language")
        assert probe["ok"] is True and probe["resolved_lang"] == "en" and probe["date_format"] == "DD/MM/YYYY"

        await manager.close_all()


def main() -> int:
    check_parser()
    check_stores_and_routes()
    asyncio.run(_run_watcher_checks())
    print("language_manager_check: OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
