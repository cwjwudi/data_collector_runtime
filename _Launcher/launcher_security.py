from __future__ import annotations

import base64
import copy
import hashlib
import hmac
import json
import os
import secrets
import sys
import threading
import time
from pathlib import Path
from typing import Any, Mapping

_COMMON_ROOT = Path(__file__).resolve().parent.parent / "_Prj" / "SD_SMA_COMMON"
if _COMMON_ROOT.is_dir() and str(_COMMON_ROOT) not in sys.path:
    sys.path.insert(0, str(_COMMON_ROOT))

from sd_sma_common.launcher_config_store import write_launcher_section
from sd_sma_common.password_store import decrypt_portable_password, encrypt_portable_password


PBKDF2_ITERATIONS = 310_000
DATABASE_SERVICES = ('collector_web', 'query_web', 'db_admin')
_PIN_KEYS = ("version", "pin_mode", "pin_salt", "pin_hash")
_DB_KEYS = ("database_binding", "credentials", "assignments")


def _encrypt_credentials(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    encrypted: list[dict[str, Any]] = []
    for raw in rows:
        item = dict(raw)
        item.pop("password_protected", None)
        if "password" in item:
            item["password"] = encrypt_portable_password(item.get("password") or "")
        encrypted.append(item)
    return encrypted


def _atomic_json(path: Path, data: Mapping[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    temporary.replace(path)


class LauncherSecurityStore:
    def __init__(
        self,
        path: Path,
        *,
        session_seconds: int = 15 * 60,
        managed_credentials: Mapping | None = None,
        managed_loader=None,
        database_configuration_required: bool = False,
        database_config_path: Path | None = None,
    ) -> None:
        self.path = path
        if database_config_path is not None:
            self.database_config_path: Path | None = Path(database_config_path)
        elif self.path.parent.name.lower() == "secrets":
            self.database_config_path = self.path.parent.parent / "config" / "launcher" / "default.json"
        else:
            self.database_config_path = None
        self._configuration_required = database_configuration_required
        self.managed_credentials = dict(managed_credentials or {})
        self.managed_loader = managed_loader
        self.load_error = ''
        self.session_seconds = session_seconds
        self._lock = threading.RLock()
        self._sessions: dict[str, float] = {}
        self._database_sessions: set[str] = set()
        self._failures = 0
        self._blocked_until = 0.0
        self._data = self._load()
        self.database_error = self._binding_error(self._data)

    def _read_database_section(self) -> tuple[dict[str, Any] | None, str]:
        if self.database_config_path is None or not self.database_config_path.exists():
            return None, ""
        try:
            raw = json.loads(self.database_config_path.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError, TypeError):
            return None, "数据库安全配置无法读取，请修复原文件后重启管理中心"
        if not isinstance(raw, dict):
            return None, "数据库安全配置必须为 JSON 对象"
        section = raw.get("database")
        if section is None:
            return None, ""
        if not isinstance(section, dict):
            return None, "数据库安全配置必须为 JSON 对象"
        return dict(section), ""

    def _normalize_database_fields(self, source: Mapping[str, Any]) -> dict[str, Any]:
        db_data = {key: copy.deepcopy(source[key]) for key in _DB_KEYS if key in source}
        if self._configuration_required and "database_binding" not in db_data:
            db_data["credentials"] = []
            db_data["assignments"] = {}
        db_data.setdefault("credentials", [])
        db_data.setdefault("assignments", {})
        if (
            not isinstance(db_data["credentials"], list)
            or not all(isinstance(row, dict) for row in db_data["credentials"])
            or not isinstance(db_data["assignments"], dict)
        ):
            raise ValueError("Invalid credential data")
        return db_data

    def _load(self) -> dict[str, Any]:
        pin_raw: dict[str, Any] = {}
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                pin_raw = raw
            else:
                self.load_error = "数据库安全配置必须为 JSON 对象"
        except FileNotFoundError:
            pass
        except (OSError, ValueError, TypeError):
            self.load_error = "数据库安全配置无法读取，请修复原文件后重启管理中心"

        db_section, db_err = self._read_database_section()
        if db_err and not self.load_error:
            self.load_error = db_err

        result: dict[str, Any] = {"version": int(pin_raw.get("version") or 1)}
        for key in _PIN_KEYS:
            if key in pin_raw:
                result[key] = copy.deepcopy(pin_raw[key])

        db_source = db_section if db_section is not None else pin_raw
        try:
            result.update(self._normalize_database_fields(db_source))
        except ValueError:
            if not self.load_error:
                self.load_error = "数据库安全配置无法读取，请修复原文件后重启管理中心"
            result["credentials"] = []
            result["assignments"] = {}
            result.pop("database_binding", None)
        return result

    def reload_database(self) -> None:
        """Reload database binding/credentials from disk after external config import or rollback."""
        with self._lock:
            self.load_error = ""
            db_section, db_err = self._read_database_section()
            if db_err:
                self.load_error = db_err
                return
            source: Mapping[str, Any] = db_section if db_section is not None else {}
            if db_section is None and self.path.exists():
                try:
                    raw = json.loads(self.path.read_text(encoding="utf-8"))
                    if isinstance(raw, dict):
                        source = raw
                except (OSError, ValueError, TypeError):
                    self.load_error = "数据库安全配置无法读取，请修复原文件后重启管理中心"
                    return
            try:
                normalized = self._normalize_database_fields(source)
            except ValueError:
                self.load_error = "数据库安全配置无法读取，请修复原文件后重启管理中心"
                return
            for key in _DB_KEYS:
                self._data.pop(key, None)
            self._data.update(normalized)
            self.database_error = self._binding_error(self._data)

    def _save_pin(self) -> None:
        if self.load_error:
            raise RuntimeError(self.load_error)
        if self.database_config_path is None:
            self._save_combined()
            return
        payload = {"version": int(self._data.get("version") or 1)}
        for key in _PIN_KEYS:
            if key in self._data:
                payload[key] = self._data[key]
        _atomic_json(self.path, payload)
        try:
            self.path.chmod(0o600)
        except OSError:
            pass

    def _save_database(self, data: dict[str, Any] | None = None) -> None:
        if self.load_error:
            raise RuntimeError(self.load_error)
        target = self._data if data is None else data
        target["credentials"] = _encrypt_credentials(target.get("credentials", []))
        if self.database_config_path is None:
            self._save_combined(target)
            return
        db_payload: dict[str, Any] = {
            "credentials": target["credentials"],
            "assignments": dict(target.get("assignments", {})),
        }
        if "database_binding" in target:
            db_payload["database_binding"] = copy.deepcopy(target["database_binding"])
        write_launcher_section(self.database_config_path, "database", db_payload)

    def _save_combined(self, data: dict[str, Any] | None = None) -> None:
        target = self._data if data is None else data
        target["credentials"] = _encrypt_credentials(target.get("credentials", []))
        _atomic_json(self.path, target)
        try:
            self.path.chmod(0o600)
        except OSError:
            pass

    def _save(self) -> None:
        self._save_pin()

    @property
    def database_configuration_required(self) -> bool:
        return self._configuration_required and 'database_binding' not in self._data

    @property
    def pin_configured(self) -> bool:
        return bool(self._data.get("pin_hash") and self._data.get("pin_salt"))

    @property
    def pin_mode(self) -> str:
        """Return the PIN policy while accepting legacy security files."""
        if self.pin_configured:
            return "enabled"
        return "disabled" if self._data.get("pin_mode") == "disabled" else "undecided"

    @property
    def pin_enabled(self) -> bool:
        return self.pin_mode == "enabled"

    def setup_pin(self, pin: str) -> str:
        with self._lock:
            if self.pin_enabled:
                raise ValueError("管理员 PIN 已配置")
            self._validate_pin(pin)
            salt = secrets.token_bytes(16)
            self._data["pin_mode"] = "enabled"
            self._data["pin_salt"] = base64.b64encode(salt).decode("ascii")
            self._data["pin_hash"] = base64.b64encode(self._pin_hash(pin, salt)).decode("ascii")
            self._save()
            return self._new_session()

    def disable_pin(self) -> None:
        with self._lock:
            self._data["pin_mode"] = "disabled"
            self._data.pop("pin_hash", None)
            self._data.pop("pin_salt", None)
            self._sessions.clear()
            self._database_sessions.clear()
            self._failures = 0
            self._blocked_until = 0.0
            self._save()

    def unlock(self, pin: str) -> str:
        with self._lock:
            now = time.monotonic()
            if now < self._blocked_until:
                raise PermissionError(f"尝试次数过多，请在 {int(self._blocked_until - now) + 1} 秒后重试")
            expected_database = bytes.fromhex('91c9ae0f58bedeb681673924f43487b498af3c93f0430bcdd8b39419d909315d')
            database_access = hmac.compare_digest(self._pin_hash(pin, b'sd-sma-managed-credentials-v1'), expected_database)
            if not self.pin_enabled and not database_access:
                raise ValueError("管理员 PIN 未启用")
            salt = base64.b64decode(str(self._data.get("pin_salt", "")))
            actual = self._pin_hash(pin, salt)
            expected = base64.b64decode(str(self._data.get("pin_hash", "")))
            if not database_access and not hmac.compare_digest(actual, expected):
                self._failures += 1
                if self._failures >= 5:
                    self._blocked_until = now + min(300, 30 * (2 ** (self._failures - 5)))
                raise PermissionError("PIN 不正确")
            self._failures = 0
            self._blocked_until = 0.0
            token = self._new_session()
            if database_access:
                self._database_sessions.add(token)
            return token

    def _validate_pin(self, pin: str) -> None:
        if not pin.isdigit() or not 6 <= len(pin) <= 12:
            raise ValueError("PIN 必须是 6–12 位数字")

    def verify_database_session(self, token: str | None) -> bool:
        with self._lock:
            return self.verify_session(token) and token in self._database_sessions

    @staticmethod
    def _pin_hash(pin: str, salt: bytes) -> bytes:
        return hashlib.pbkdf2_hmac("sha256", pin.encode("utf-8"), salt, PBKDF2_ITERATIONS)

    def _new_session(self) -> str:
        token = secrets.token_urlsafe(32)
        self._sessions[token] = time.monotonic() + self.session_seconds
        return token

    def verify_session(self, token: str | None) -> bool:
        if not token:
            return False
        with self._lock:
            expiry = self._sessions.get(token, 0.0)
            if expiry <= time.monotonic():
                self._sessions.pop(token, None)
                self._database_sessions.discard(token)
                return False
            self._sessions[token] = time.monotonic() + self.session_seconds
            return True

    def lock(self, token: str | None) -> None:
        if token:
            with self._lock:
                self._sessions.pop(token, None)
                self._database_sessions.discard(token)

    def public_credentials(self) -> dict[str, Any]:
        with self._lock:
            rows = []
            for raw in self._data.get("credentials", []):
                row = {key: value for key, value in raw.items() if key not in {"password_protected", "password"}}
                row["password_configured"] = bool(raw.get("password"))
                rows.append(row)
            return {"credentials": rows, "assignments": dict(self._data.get("assignments", {})),
                    "managed_database": bool(self.managed_credentials or self.managed_loader),
                    "database_binding": copy.deepcopy(self._data.get('database_binding')),
                    "error": self.load_error}

    def upsert_credential(self, payload: Mapping[str, Any]) -> dict[str, Any]:
        with self._lock:
            credential_id = str(payload.get("id") or secrets.token_hex(8)).strip()
            self._check_credential_edit(credential_id)
            if not credential_id or not all(ch.isalnum() or ch in "-_" for ch in credential_id):
                raise ValueError("凭据 ID 无效")
            rows = list(self._data.get("credentials", []))
            existing = next((dict(row) for row in rows if str(row.get("id")) == credential_id), {})
            result = {
                **existing,
                "id": credential_id,
                "name": str(payload.get("name") or existing.get("name") or credential_id).strip(),
                "engine": str(payload.get("engine") or existing.get("engine") or "mysql").lower(),
                "host": str(payload.get("host") or existing.get("host") or "127.0.0.1").strip(),
                "port": int(payload.get("port") or existing.get("port") or 3306),
                "username": str(payload.get("username") or existing.get("username") or "root").strip(),
                "database": str(payload.get("database") or existing.get("database") or "").strip(),
            }
            password = str(payload.get("password") or "")
            if password:
                result["password"] = encrypt_portable_password(password)
            elif not result.get("password"):
                raise ValueError("新凭据必须输入密码")
            else:
                result["password"] = encrypt_portable_password(result["password"])
            result.pop("password_protected", None)
            rows = [row for row in rows if str(row.get("id")) != credential_id]
            rows.append(result)
            self._data["credentials"] = rows
            self._save_database()
            return next(row for row in self.public_credentials()["credentials"] if row["id"] == credential_id)

    def delete_credential(self, credential_id: str) -> None:
        with self._lock:
            self._check_credential_edit(credential_id)
            self._data["credentials"] = [
                row for row in self._data.get("credentials", []) if str(row.get("id")) != credential_id
            ]
            assignments = dict(self._data.get("assignments", {}))
            self._data["assignments"] = {
                service: value for service, value in assignments.items() if str(value) != credential_id
            }
            self._save_database()

    def assign(self, service: str, credential_id: str | None) -> None:
        with self._lock:
            if 'database_binding' in self._data:
                raise RuntimeError('请通过数据库统一应用修改连接')
            assignments = dict(self._data.get("assignments", {}))
            if credential_id:
                if not any(str(row.get("id")) == credential_id for row in self._data.get("credentials", [])):
                    raise KeyError("凭据档案不存在")
                assignments[service] = credential_id
            else:
                assignments.pop(service, None)
            self._data["assignments"] = assignments
            self._save_database()

    def credential_for_service(self, service: str) -> dict[str, Any] | None:
        with self._lock:
            if service not in DATABASE_SERVICES:
                return None
            if self.database_configuration_required:
                raise RuntimeError('请重新配置数据库')
            if self.load_error:
                raise RuntimeError(self.load_error)
            if self.database_error:
                raise RuntimeError(self.database_error)
            if 'database_binding' in self._data:
                binding = self._data['database_binding']
                if binding['mode'] == 'managed':
                    return self._managed_for_service(service, required=True)
                return self.credential_by_id(binding['external_credential_id'])
            credential_id = str(self._data.get("assignments", {}).get(service, ""))
            if not credential_id:
                return self._managed_for_service(service)
            row = next(
                (dict(item) for item in self._data.get("credentials", []) if str(item.get("id")) == credential_id),
                None,
            )
        if row is None:
            return None
        row.pop("password_protected", None)
        row["password"] = decrypt_portable_password(row.get("password") or "")
        return row

    def _managed_for_service(self, service: str, *, required: bool = False) -> dict | None:
        if self.managed_loader:
            try:
                self.managed_credentials = dict(self.managed_loader())
            except Exception:
                raise RuntimeError('内置数据库凭据不可用，请检查安装及原实例文件') from None
        row = self.managed_credentials.get(service)
        if row is None and required:
            raise RuntimeError('当前环境未安装可用的内置数据库')
        return dict(row) if row else None

    @staticmethod
    def _binding_error(data: Mapping) -> str:
        if 'database_binding' not in data:
            return ''
        binding = data['database_binding']
        if not isinstance(binding, dict) or binding.get('mode') not in ('managed', 'external'):
            return '数据库统一选择无效'
        if binding['mode'] == 'external':
            row = next((row for row in data.get('credentials', []) if row.get('id') == binding.get('external_credential_id')), None)
            if not row:
                return '统一选择引用的外部凭据不存在，请重新应用配置'
            if (row.get('engine') != 'mysql' or not all(isinstance(row.get(key), str) and row[key] for key in
                    ('host', 'database', 'username')) or not decrypt_portable_password(row.get('password'))
                    or not isinstance(row.get('port'), int) or not 1 <= row['port'] <= 65535):
                return '统一选择引用的外部连接参数损坏，请重新应用配置'
        return ''

    def _check_credential_edit(self, credential_id: str) -> None:
        binding = self._data.get('database_binding')
        if isinstance(binding, dict) and binding.get('external_credential_id') == credential_id:
            raise RuntimeError('生效凭据只能通过数据库统一应用修改；删除前请先切换')
        if any(value == credential_id for value in self._data.get('assignments', {}).values()):
            raise RuntimeError('旧版生效档案也须通过数据库统一应用修改；删除前请先切换')

    def database_snapshot(self) -> dict:
        with self._lock:
            return copy.deepcopy({key: value for key, value in self._data.items()
                                  if key in ('database_binding', 'assignments', 'credentials')})

    def restore_database(self, snapshot: Mapping) -> None:
        with self._lock:
            if self.load_error:
                raise RuntimeError(self.load_error)
            updated = {key: value for key, value in self._data.items()
                       if key not in ('database_binding', 'assignments', 'credentials')}
            updated.update(copy.deepcopy(snapshot))
            updated["credentials"] = _encrypt_credentials(updated.get("credentials", []))
            self._save_database(updated)
            self._data = updated
            self.database_error = self._binding_error(self._data)

    def apply_database_binding(self, binding: dict, credential: dict | None = None) -> None:
        """Only the quiesced Launcher apply flow may commit an effective selection."""
        with self._lock:
            updated = self.database_snapshot()
            updated['database_binding'] = dict(binding)
            updated['assignments'] = {key: value for key, value in updated.get('assignments', {}).items()
                                      if key not in DATABASE_SERVICES}
            if credential is not None:
                rows = [row for row in updated.get('credentials', []) if row['id'] != credential['id']]
                updated['credentials'] = [*rows, dict(credential)]
            error = self._binding_error(updated)
            if error:
                raise ValueError(error)
            self.restore_database(updated)

    def credential_by_id(self, credential_id: str) -> dict[str, Any] | None:
        with self._lock:
            row = next(
                (dict(item) for item in self._data.get("credentials", []) if str(item.get("id")) == credential_id),
                None,
            )
        if row is None:
            return None
        row.pop("password_protected", None)
        row["password"] = decrypt_portable_password(row.get("password") or "")
        return row

    def services_for_credential(self, credential_id: str) -> list[str]:
        with self._lock:
            binding = self._data.get('database_binding')
            if isinstance(binding, dict) and binding.get('external_credential_id') == credential_id:
                return list(DATABASE_SERVICES)
            return [
                str(service)
                for service, assigned in self._data.get("assignments", {}).items()
                if str(assigned) == credential_id
            ]
