"""Encrypted 0o600 Feishu App credential vault and image uploader for opt-in Mode 2 notifications.

Security invariants:
- App secret is encrypted at rest using Fernet with a 0o600 key file; never stored in plaintext JSON.
- App secret and tenant_access_token are NEVER logged or returned by any API helper.
- Only local JPEG bytes (from LockMediaManager) are uploaded via Feishu's official IM image API.
- All HTTP calls use explicit timeouts and context managers (zero ResourceWarning) and degrade
  cleanly to ``None`` on error/timeout so notifications fall back to Mode 1 text cards.
"""
from __future__ import annotations

import contextlib
import json
import os
import secrets
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from cryptography.fernet import Fernet, InvalidToken

from app.core.logging import get_logger

logger = get_logger("feishu_media")

VAULT_FILENAME = "feishu_app_vault.json"
KEY_FILENAME = "feishu_app_vault.key"
FEISHU_TOKEN_URL = "https://open.feishu.cn/open-apis/auth/v3/tenant_access_token/internal"
FEISHU_IMAGE_UPLOAD_URL = "https://open.feishu.cn/open-apis/im/v1/images"
TOKEN_EXPIRY_MARGIN_S = 60.0
MAX_IMAGE_BYTES = 10 * 1024 * 1024  # 10 MiB Feishu IM image limit


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _write_atomic_0600(path: Path, raw_bytes: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{secrets.token_hex(6)}.tmp")
    with contextlib.suppress(FileNotFoundError):
        tmp.unlink()
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(raw_bytes)
            handle.flush()
            os.fsync(handle.fileno())
    except Exception:
        with contextlib.suppress(OSError):
            tmp.unlink()
        raise
    os.replace(tmp, path)
    with contextlib.suppress(OSError):
        os.chmod(path, 0o600)


def mask_app_id(app_id: str | None) -> str:
    s = str(app_id or "").strip()
    if not s:
        return ""
    if len(s) <= 8:
        return "****"
    return f"{s[:4]}****{s[-4:]}"


def _vault_paths(data_dir: Path | str) -> tuple[Path, Path]:
    base = Path(data_dir)
    return base / VAULT_FILENAME, base / KEY_FILENAME


def _load_or_create_key(key_path: Path) -> bytes:
    if key_path.is_file():
        key = key_path.read_bytes().strip()
        if key:
            with contextlib.suppress(OSError):
                os.chmod(key_path, 0o600)
            return key
    key = Fernet.generate_key()
    _write_atomic_0600(key_path, key + b"\n")
    return key


def save_feishu_app_credentials(
    data_dir: Path | str,
    app_id: str,
    app_secret: str,
) -> dict[str, Any]:
    """Encrypt and atomically persist Feishu App credentials with 0o600 permissions."""
    clean_id = str(app_id or "").strip()
    clean_secret = str(app_secret or "").strip()
    if not clean_id or not clean_secret:
        raise ValueError("飞书 App ID 和 App Secret 均不能为空")

    vault_path, key_path = _vault_paths(data_dir)
    key = _load_or_create_key(key_path)
    fernet = Fernet(key)
    plaintext = json.dumps({"app_id": clean_id, "app_secret": clean_secret}, ensure_ascii=False).encode("utf-8")
    ciphertext = fernet.encrypt(plaintext).decode("ascii")
    masked = mask_app_id(clean_id)
    record = {
        "version": 1,
        "app_id_masked": masked,
        "ciphertext": ciphertext,
        "updated_at": _now_iso(),
    }
    _write_atomic_0600(vault_path, json.dumps(record, ensure_ascii=False, indent=2).encode("utf-8"))
    return {"configured": True, "app_id_masked": masked}


def clear_feishu_app_credentials(data_dir: Path | str) -> dict[str, Any]:
    """Delete stored encrypted Feishu App credentials."""
    vault_path, _ = _vault_paths(data_dir)
    with contextlib.suppress(FileNotFoundError):
        vault_path.unlink()
    return {"configured": False, "app_id_masked": ""}


def load_feishu_app_credentials(data_dir: Path | str) -> tuple[str, str] | None:
    """Decrypt and return ``(app_id, app_secret)`` or ``None`` if not configured or unreadable."""
    vault_path, key_path = _vault_paths(data_dir)
    if not vault_path.is_file() or not key_path.is_file():
        return None
    try:
        record = json.loads(vault_path.read_text(encoding="utf-8"))
        if not isinstance(record, dict):
            return None
        ciphertext = str(record.get("ciphertext") or "").strip()
        if not ciphertext:
            return None
        key = key_path.read_bytes().strip()
        if not key:
            return None
        raw = Fernet(key).decrypt(ciphertext.encode("ascii"))
        parsed = json.loads(raw.decode("utf-8"))
        if not isinstance(parsed, dict):
            return None
        app_id = str(parsed.get("app_id") or "").strip()
        app_secret = str(parsed.get("app_secret") or "").strip()
        if not app_id or not app_secret:
            return None
        return app_id, app_secret
    except (OSError, ValueError, InvalidToken, json.JSONDecodeError) as exc:
        logger.debug("feishu app credential load failed: %s", type(exc).__name__)
        return None


def get_feishu_app_status(data_dir: Path | str) -> dict[str, Any]:
    """Return safe public status without ever exposing app_secret or raw app_id."""
    creds = load_feishu_app_credentials(data_dir)
    if creds is None:
        return {"configured": False, "app_id_masked": ""}
    app_id, _ = creds
    return {"configured": True, "app_id_masked": mask_app_id(app_id)}


def _build_multipart_jpeg(jpeg_bytes: bytes, *, boundary: str, filename: str = "visitor.jpg") -> bytes:
    """Encode multipart/form-data payload for Feishu ``/open-apis/im/v1/images``."""
    b = boundary.encode("ascii")
    parts = [
        b"--" + b + b"\r\n",
        b'Content-Disposition: form-data; name="image_type"\r\n\r\n',
        b"message\r\n",
        b"--" + b + b"\r\n",
        f'Content-Disposition: form-data; name="image"; filename="{filename}"\r\n'.encode("ascii"),
        b"Content-Type: image/jpeg\r\n\r\n",
        jpeg_bytes,
        b"\r\n--" + b + b"--\r\n",
    ]
    return b"".join(parts)


class FeishuImageUploader:
    """Thread-safe Feishu Open Platform image uploader with in-memory tenant_access_token cache."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        # app_id -> (tenant_access_token, expires_at_mono)
        self._token_cache: dict[str, tuple[str, float]] = {}

    def invalidate_token(self, app_id: str | None = None) -> None:
        with self._lock:
            if app_id is None:
                self._token_cache.clear()
            else:
                self._token_cache.pop(str(app_id).strip(), None)

    def _get_cached_token(self, app_id: str, now_mono: float) -> str | None:
        with self._lock:
            entry = self._token_cache.get(app_id)
            if entry is not None and now_mono < entry[1]:
                return entry[0]
            if entry is not None:
                self._token_cache.pop(app_id, None)
        return None

    def _store_cached_token(self, app_id: str, token: str, expire_seconds: float, now_mono: float) -> None:
        ttl = max(30.0, float(expire_seconds) - TOKEN_EXPIRY_MARGIN_S)
        with self._lock:
            self._token_cache[app_id] = (token, now_mono + ttl)

    def _fetch_tenant_access_token_sync(
        self,
        app_id: str,
        app_secret: str,
        *,
        timeout_s: float = 5.0,
    ) -> str | None:
        now_mono = time.monotonic()
        cached = self._get_cached_token(app_id, now_mono)
        if cached:
            return cached

        body = json.dumps({"app_id": app_id, "app_secret": app_secret}).encode("utf-8")
        req = urllib.request.Request(
            FEISHU_TOKEN_URL,
            data=body,
            headers={"Content-Type": "application/json; charset=utf-8"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=timeout_s) as resp:
            raw = resp.read().decode("utf-8", "replace")
        parsed = json.loads(raw) if raw else {}
        if not isinstance(parsed, dict) or parsed.get("code") != 0:
            logger.warning("Feishu tenant_access_token request rejected: code=%s", parsed.get("code") if isinstance(parsed, dict) else "invalid")
            return None
        token = str(parsed.get("tenant_access_token") or "").strip()
        if not token:
            return None
        expire_s = float(parsed.get("expire") or 7200)
        self._store_cached_token(app_id, token, expire_s, time.monotonic())
        return token

    def upload_image_sync(
        self,
        jpeg_bytes: bytes,
        app_id: str,
        app_secret: str,
        *,
        timeout_s: float = 5.0,
    ) -> str | None:
        """Upload local JPEG bytes to Feishu IM API and return ``image_key``, or ``None`` on error."""
        clean_id = str(app_id or "").strip()
        clean_secret = str(app_secret or "").strip()
        if not isinstance(jpeg_bytes, (bytes, bytearray)) or not jpeg_bytes or len(jpeg_bytes) > MAX_IMAGE_BYTES:
            return None
        if not clean_id or not clean_secret:
            return None

        started = time.monotonic()
        try:
            token = self._fetch_tenant_access_token_sync(clean_id, clean_secret, timeout_s=timeout_s)
            if not token:
                return None

            elapsed = time.monotonic() - started
            remaining = max(0.5, float(timeout_s) - elapsed)
            boundary = f"----SmartHomeFeishuBoundary{secrets.token_hex(12)}"
            payload = _build_multipart_jpeg(bytes(jpeg_bytes), boundary=boundary, filename="visitor.jpg")
            req = urllib.request.Request(
                FEISHU_IMAGE_UPLOAD_URL,
                data=payload,
                headers={
                    "Authorization": f"Bearer {token}",
                    "Content-Type": f"multipart/form-data; boundary={boundary}",
                },
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=remaining) as resp:
                raw = resp.read().decode("utf-8", "replace")
            parsed = json.loads(raw) if raw else {}
            if not isinstance(parsed, dict):
                return None
            code = parsed.get("code")
            if code != 0:
                if code in (99991661, 99991663, 99991664):
                    self.invalidate_token(clean_id)
                logger.warning("Feishu image upload rejected: code=%s", code)
                return None
            data = parsed.get("data")
            image_key = str(data.get("image_key") or "").strip() if isinstance(data, dict) else ""
            return image_key or None
        except (urllib.error.URLError, TimeoutError, OSError, ValueError, json.JSONDecodeError) as exc:
            logger.warning("Feishu image upload failed: %s", type(exc).__name__)
            return None
        except Exception as exc:
            logger.warning("Feishu image upload error: %s", type(exc).__name__)
            return None

