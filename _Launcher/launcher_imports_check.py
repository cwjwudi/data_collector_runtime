"""Self-check for unified config/launcher/default.json and Launcher config import."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from fastapi.testclient import TestClient

_LAUNCHER_DIR = Path(__file__).resolve().parent
_COMMON_ROOT = _LAUNCHER_DIR.parent / "_Prj" / "SD_SMA_COMMON"
for _p in (str(_LAUNCHER_DIR), str(_COMMON_ROOT)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from launcher_imports import ConfigImportManager
from launcher_security import LauncherSecurityStore
from launcher_web import create_management_app
from sd_sma_common.language_manager import LanguageConfigStore, LanguageOpcUaWatcher, LanguageStateStore
from sd_sma_common.opcua_manager import OpcUaConfigStore, OpcUaConnectionManager
from sd_sma_common.password_store import encrypt_portable_password, is_encrypted_password


class _FakeSupervisor:
    def __init__(self, running: set[str] | None = None) -> None:
        self.running = set(running or {"collector_web", "query_web"})
        self.restarted: list[list[str]] = []

    def status(self) -> dict:
        return {
            "services": [
                {
                    "name": name,
                    "desired_running": name in self.running,
                    "pid": 1234 if name in self.running else None,
                    "state": "running" if name in self.running else "stopped",
                    "health_ready": name in self.running,
                }
                for name in ("collector_web", "query_web", "db_admin", "report_copy")
            ]
        }

    def restart_if_running(self, names: list[str]) -> None:
        self.restarted.append(list(names))

    def command(self, name: str, action: str) -> dict:
        return {"name": name, "action": action}


def _check_unified_launcher_config() -> None:
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        unified = root / "config" / "launcher" / "default.json"
        opcua_store = OpcUaConfigStore(unified)
        lang_store = LanguageConfigStore(unified)

        opcua_store.save_endpoint(
            "plc_main",
            {"endpoint_url": "opc.tcp://10.0.0.10:4840/", "namespace": 6, "timeout_s": 5.0},
            set_default=True,
        )
        lang_store.save({"mode": "manual", "manual_lang": "en", "opcua": {"endpoint_ref": "plc_main", "node_id": "", "poll_interval_s": 2.0}})

        # Database settings stored in config/launcher/default.json with encrypted password
        security_init = LauncherSecurityStore(root / "secrets" / "launcher_security.json")
        security_init.disable_pin()
        security_init.apply_database_binding(
            {"mode": "external", "external_credential_id": "ext1"},
            {"id": "ext1", "name": "ext1", "engine": "mysql", "host": "10.0.0.20", "port": 3306, "username": "u", "database": "d", "password": "db-secret"},
        )
        doc = json.loads(unified.read_text(encoding="utf-8"))
        assert "opcua" in doc and "language" in doc and "database" in doc
        saved_db_pwd = doc["database"]["credentials"][0]["password"]
        assert is_encrypted_password(saved_db_pwd) and saved_db_pwd != "db-secret"
        pin_doc = json.loads((root / "secrets" / "launcher_security.json").read_text(encoding="utf-8"))
        assert "database_binding" not in pin_doc and "credentials" not in pin_doc
        reloaded_sec = LauncherSecurityStore(root / "secrets" / "launcher_security.json")
        assert reloaded_sec.credential_for_service("collector_web")["password"] == "db-secret"

        # Updating opcua must preserve language and database sections
        opcua_store.save_endpoint("plc_backup", {"endpoint_url": "opc.tcp://10.0.0.11:4840/"})
        assert lang_store.load()["manual_lang"] == "en"
        assert opcua_store.get_endpoint("plc_backup").endpoint_url == "opc.tcp://10.0.0.11:4840/"
        assert LauncherSecurityStore(root / "secrets" / "launcher_security.json").credential_for_service("collector_web")["password"] == "db-secret"

    # Legacy config/opcua.json + config/language.json fallback & merge on save
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / "config").mkdir(parents=True)
        (root / "config" / "opcua.json").write_text(
            json.dumps({"version": 1, "default_endpoint": "legacy_plc", "endpoints": {"legacy_plc": {"endpoint_url": "opc.tcp://127.0.0.1:4840/"}}}),
            encoding="utf-8",
        )
        (root / "config" / "language.json").write_text(
            json.dumps({"version": 1, "mode": "manual", "manual_lang": "en", "opcua": {"endpoint_ref": "", "node_id": "", "poll_interval_s": 2.0}}),
            encoding="utf-8",
        )
        unified = root / "config" / "launcher" / "default.json"
        opcua_store = OpcUaConfigStore(unified)
        lang_store = LanguageConfigStore(unified)
        assert opcua_store.get_endpoint("legacy_plc").endpoint_url == "opc.tcp://127.0.0.1:4840/"
        assert lang_store.load()["manual_lang"] == "en"

        # Writing language section pulls legacy opcua section into unified file
        lang_store.save({"mode": "manual", "manual_lang": "zh-CN", "opcua": {"endpoint_ref": "", "node_id": "", "poll_interval_s": 2.0}})
        assert unified.is_file()
        assert opcua_store.get_endpoint("legacy_plc").endpoint_url == "opc.tcp://127.0.0.1:4840/"


def _write_four_service_bundle(bundle: Path) -> None:
    (bundle / "collector").mkdir(parents=True)
    (bundle / "collector" / "demo.json").write_text(json.dumps({"communications": {}, "points": []}), encoding="utf-8")
    (bundle / "query_web").mkdir(parents=True)
    (bundle / "query_web" / "default.json").write_text(json.dumps({"version": 1, "query_view": {}}), encoding="utf-8")
    (bundle / "db_admin").mkdir(parents=True)
    (bundle / "db_admin" / "default.json").write_text(json.dumps({"backup_dir": "backups"}), encoding="utf-8")
    (bundle / "report_copy").mkdir(parents=True)
    (bundle / "report_copy" / "default.json").write_text(json.dumps({"report_source_dir": "src"}), encoding="utf-8")


def _check_import_settings_and_bundles() -> None:
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        extra_dir = root / "external_source"
        extra_dir.mkdir()
        importer = ConfigImportManager(root)

        # Settings live under state/import_settings.json (not config/launcher/)
        importer.update_settings([str(extra_dir)])
        assert (root / "state" / "import_settings.json").is_file()
        assert not (root / "config" / "launcher" / "import_settings.json").exists()
        assert importer.settings()["allowed_import_roots"] == [str(extra_dir.resolve())]

        # 4-folder legacy bundle still passes
        bundle4 = root / "ImportBox" / "bundle4"
        _write_four_service_bundle(bundle4)
        preview4 = importer.inspect("all", [str(bundle4)])
        assert set(preview4["services"]) == {"collector_web", "query_web", "db_admin", "report_copy"}

        # Partial bundle (only collector + launcher) succeeds without requiring all folders
        partial = root / "ImportBox" / "partial_bundle"
        (partial / "collector").mkdir(parents=True)
        (partial / "collector" / "demo.json").write_text(json.dumps({"communications": {}, "points": []}), encoding="utf-8")
        preview_partial = importer.inspect("all", [str(partial)])
        assert preview_partial["services"] == ["collector_web"]

        # Empty bundle directory raises error
        empty_bundle = root / "ImportBox" / "empty_bundle"
        empty_bundle.mkdir(parents=True)
        try:
            importer.inspect("all", [str(empty_bundle)])
        except ValueError as exc:
            assert "未找到" in str(exc)
        else:
            raise AssertionError("Empty bundle should fail inspection")

        # 5-folder bundle with launcher/ preserves encrypted OPC UA password and auto-encrypts plaintext DB password
        bundle5 = root / "ImportBox" / "bundle5"
        _write_four_service_bundle(bundle5)
        (bundle5 / "launcher").mkdir(parents=True)
        encrypted_opcua_pwd = encrypt_portable_password("opcua-portable-pwd")
        (bundle5 / "launcher" / "default.json").write_text(
            json.dumps(
                {
                    "version": 1,
                    "opcua": {
                        "default_endpoint": "site_a",
                        "endpoints": {
                            "site_a": {
                                "endpoint_url": "opc.tcp://192.168.1.10:4840/",
                                "username": "op",
                                "password": encrypted_opcua_pwd,
                            }
                        },
                    },
                    "language": {
                        "version": 1,
                        "mode": "manual",
                        "manual_lang": "en",
                        "opcua": {"endpoint_ref": "", "node_id": "", "poll_interval_s": 2.0},
                    },
                    "database": {
                        "database_binding": {"mode": "external", "external_credential_id": "migrated_db"},
                        "credentials": [
                            {
                                "id": "migrated_db",
                                "name": "migrated_db",
                                "engine": "mysql",
                                "host": "192.168.1.20",
                                "port": 3306,
                                "username": "sma",
                                "database": "sma_db",
                                "password": "plain-db-should-encrypt",
                            }
                        ],
                        "assignments": {},
                    },
                }
            ),
            encoding="utf-8",
        )
        preview5 = importer.inspect("all", [str(bundle5)])
        assert "launcher" in preview5["services"]
        assert any("已自动加密外部明文密码" in w and "database" in w for w in preview5["warnings"])
        assert not any("opcua" in w for w in preview5["warnings"])

        # Apply through launcher_web: restarts OPC UA + DB services, hot-syncs language, reloads database
        supervisor = _FakeSupervisor(running={"collector_web", "query_web", "db_admin"})
        security = LauncherSecurityStore(root / "secrets" / "launcher_security.json")
        security.disable_pin()
        unified = root / "config" / "launcher" / "default.json"
        opcua_store = OpcUaConfigStore(unified)
        lang_cfg = LanguageConfigStore(unified)
        lang_state = LanguageStateStore(root / "state" / "language_state.json")
        lang_watcher = LanguageOpcUaWatcher(lang_cfg, lang_state, opcua_store, OpcUaConnectionManager())
        app = create_management_app(
            supervisor=supervisor,
            security=security,
            importer=importer,
            static_dir=_LAUNCHER_DIR / "static",
            opcua_store=opcua_store,
            language_config=lang_cfg,
            language_state=lang_state,
            language_watcher=lang_watcher,
        )
        client = TestClient(app)

        # Single-module launcher import
        single_inspect = client.post(
            "/api/launcher/import/inspect",
            json={"service": "launcher", "paths": [str(bundle5 / "launcher" / "default.json")]},
        )
        assert single_inspect.status_code == 200, single_inspect.text
        token = single_inspect.json()["preview_token"]
        applied = client.post("/api/launcher/import/apply", json={"preview_token": token})
        assert applied.status_code == 200, applied.text
        data = applied.json()
        assert data["ok"] is True
        assert set(data["restarted_services"]) == {"collector_web", "query_web", "db_admin"}
        assert lang_state.read(lang_cfg)["lang"] == "en"
        assert opcua_store.get_endpoint("site_a").password == "opcua-portable-pwd"
        assert security.credential_for_service("collector_web")["password"] == "plain-db-should-encrypt"
        saved_doc = json.loads(unified.read_text(encoding="utf-8"))
        assert saved_doc["opcua"]["endpoints"]["site_a"]["password"] == encrypted_opcua_pwd
        assert is_encrypted_password(saved_doc["database"]["credentials"][0]["password"])


def main() -> None:
    _check_unified_launcher_config()
    _check_import_settings_and_bundles()
    print("launcher_imports_check: unified launcher config, state/import_settings, and launcher import passed")


if __name__ == "__main__":
    main()
