"""Portable fixed-key encrypted configuration passwords; public responses must omit their values."""
from __future__ import annotations

import base64
import hashlib
import logging
import os
from pathlib import Path
from typing import Any, Mapping

from cryptography.fernet import Fernet, InvalidToken

PORTABLE_ENC_PREFIX = "enc:v1:"
_PORTABLE_KEY_SEED = b"sd-sma-runtime-portable-password-v1::B&R-Automation-SD-SMA"
_PORTABLE_FERNET = Fernet(base64.urlsafe_b64encode(hashlib.sha256(_PORTABLE_KEY_SEED).digest()))


def is_encrypted_password(value: Any) -> bool:
    return isinstance(value, str) and value.startswith(PORTABLE_ENC_PREFIX)


def encrypt_portable_password(value: Any) -> str:
    """Encrypt a non-empty password with the fixed portable key; preserve already-encrypted values."""
    text = str(value or "")
    if not text:
        return ""
    if text.startswith(PORTABLE_ENC_PREFIX):
        return text
    token = _PORTABLE_FERNET.encrypt(text.encode("utf-8")).decode("ascii")
    return f"{PORTABLE_ENC_PREFIX}{token}"


def decrypt_portable_password(value: Any) -> str:
    """Decrypt a portable-encrypted password; pass legacy plaintext through unchanged."""
    text = str(value or "")
    if not text:
        return ""
    if not text.startswith(PORTABLE_ENC_PREFIX):
        return text
    token = text[len(PORTABLE_ENC_PREFIX) :]
    try:
        return _PORTABLE_FERNET.decrypt(token.encode("ascii")).decode("utf-8")
    except InvalidToken:
        logging.getLogger(__name__).warning("Unable to decrypt portable password token")
        return ""


def migrate_password_mapping(config_dir: Path, raw: Mapping[str, Any] | None) -> tuple[dict[str, Any], bool]:
    data = dict(raw or {})
    changed = "password_enc" in data
    if data.pop("password_enc", None) and not data.get("password"):
        logging.getLogger(__name__).warning("Legacy password discarded in %s; enter the password again", config_dir)
    return data, changed


def prepare_password_mapping(
    config_dir: Path,
    submitted: Mapping[str, Any] | None,
    existing: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    data, _ = migrate_password_mapping(config_dir, submitted)
    old, _ = migrate_password_mapping(config_dir, existing)
    clear = bool(data.pop("clear_password", False))
    data.pop("password_configured", None)
    if clear:
        data["password"] = ""
    else:
        raw_password = str(data.get("password") or old.get("password") or "")
        data["password"] = encrypt_portable_password(raw_password)
    return data


def resolve_password(config_dir: Path, raw: Mapping[str, Any] | None, env_name: str, label: str = "") -> str:
    value = os.getenv(env_name)
    if value is not None:
        return value
    return decrypt_portable_password((raw or {}).get("password") or "")


def password_is_configured(raw: Mapping[str, Any] | None, env_name: str) -> bool:
    return bool(resolve_password(Path(), raw, env_name))
