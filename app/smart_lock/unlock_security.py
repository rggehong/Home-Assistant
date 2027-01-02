"""LOCK-P5 Remote Unlock Security Manager: triple-gate policy, step-up auth, WebAuthn & tamper-evident audit."""
from __future__ import annotations

import hashlib
import hmac
import secrets
from datetime import datetime, timedelta
from typing import Any

from app.core.logging import get_logger
from app.smart_lock.models import (
    SmartLockAuthError,
    SmartLockError,
    SmartLockNotFoundError,
    SmartLockRateLimitError,
    iso_utc,
    parse_iso_dt,
    utc_now,
)
from app.smart_lock.store import SmartLockStore
from app.smart_lock.webauthn import (
    COSE_ALG_ES256,
    COSE_ALG_RS256,
    WebAuthnError,
    b64url_encode,
    verify_assertion,
    verify_registration,
)

logger = get_logger("smart_lock.unlock_security")

STEPUP_MAX_FAILURES = 3
STEPUP_LOCKOUT_SECONDS = 600
STEPUP_CHALLENGE_TTL_SECONDS = 45
WEBAUTHN_REGISTER_TTL_SECONDS = 120
STEPUP_TOKEN_TTL_SECONDS = 30

POLICY_DISABLED_REASON = "尚未开启门铃远程开锁，可在门锁设置中一键开启"
GRANT_REQUIRED_REASON = "当前账号未获得门锁远程开锁授权"
NO_ACTIVE_CALL_REASON = "当前无有效门铃呼叫会话，仅允许访客按门铃时远程开锁"
CALL_EXPIRED_REASON = "门铃呼叫窗口已超时，请等待访客重新按门铃"
HANDLED_BY_OTHER_REASON = "该门铃呼叫已由其他家庭成员处理"
COOLDOWN_ACTIVE_REASON = "远程开锁冷却中，请稍后再试"


def is_family_admin_principal(
    principal: dict[str, Any] | None,
    principal_id: str | None = None,
) -> bool:
    """Return True for household admins (legacy / super / lock.manage), auto-allowed for remote unlock."""
    clean_pid = str(
        principal_id
        or (principal.get("id") if isinstance(principal, dict) else "")
        or ""
    ).strip()
    if clean_pid == "legacy":
        return True
    if isinstance(principal, dict):
        if str(principal.get("id") or "").strip() == "legacy":
            return True
        if str(principal.get("role") or "").strip() == "super":
            return True
        perms = principal.get("permissions") or ()
        if "lock.manage" in perms:
            return True
        return False
    if clean_pid:
        try:
            from app import admin_db, admin_identity

            if admin_db.database().is_file():
                loaded = admin_identity.load_principal(clean_pid)
                if isinstance(loaded, dict):
                    return (
                        str(loaded.get("role") or "").strip() == "super"
                        or "lock.manage" in (loaded.get("permissions") or ())
                    )
        except Exception as exc:
            logger.debug("family admin lookup skipped: %s", type(exc).__name__)
    return False


def extract_principal_identity(principal: dict[str, Any] | None) -> tuple[str, str, str]:
    """Extract ``(principal_id, actor_name, username)`` safely from request principal dict."""
    if not isinstance(principal, dict):
        return "", "", ""
    pid = str(principal.get("id") or principal.get("user_id") or "").strip()
    username = str(principal.get("username") or "").strip()
    name = str(
        principal.get("display_name")
        or principal.get("name")
        or username
        or pid
    ).strip()
    return pid, name[:64], username[:64]


def _hash_secret_token(raw_token: str) -> str:
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def _verify_smarthome_password(principal: dict[str, Any], password: str) -> bool:
    """Verify SmartHome account password cleanly using admin_identity PBKDF2-SHA256."""
    if not isinstance(password, str) or not password:
        return False

    from app import admin_db, admin_identity
    from app.core import auth

    pid, _, username = extract_principal_identity(principal)
    if pid == "legacy" or username.casefold() in {"", "legacy"}:
        try:
            expected = auth._login_password()
        except Exception:
            return False
        return bool(expected and auth._same_secret(password, expected))

    if not admin_db.database().is_file():
        return False

    try:
        with admin_db.connection() as db:
            row = db.execute(
                "SELECT id, password_hash, enabled, expires_at FROM admin_users WHERE id = ?",
                (pid,),
            ).fetchone()
    except Exception as exc:
        logger.warning("stepup password lookup unavailable: %s", type(exc).__name__)
        return False

    if not row:
        # Match normal PBKDF2 work factor to avoid timing leaks
        admin_identity._derive(password, secrets.token_bytes(16))
        return False

    if not row["enabled"]:
        return False
    exp = row["expires_at"]
    if exp is not None and int(exp) <= int(utc_now().timestamp()):
        return False

    encoded = str(row["password_hash"] or "")
    parts = encoded.split("$")
    if len(parts) != 4:
        return False
    scheme, rounds, salt_hex, digest = parts
    if scheme != "pbkdf2_sha256" or rounds != "600000":
        return False
    try:
        salt = bytes.fromhex(salt_hex)
    except ValueError:
        return False
    return hmac.compare_digest(admin_identity._derive(password, salt), digest)


def _extract_assertion_fields(credential: dict[str, Any]) -> tuple[str, str, str, str]:
    """Normalize WebAuthn assertion payload (supports camelCase browser JSON & snake_case)."""
    if not isinstance(credential, dict):
        raise WebAuthnError("Passkey 验证凭据格式无效", code="WEBAUTHN_INVALID_CREDENTIAL")

    resp = credential.get("response") if isinstance(credential.get("response"), dict) else credential
    cred_id = str(
        credential.get("credential_id")
        or credential.get("id")
        or credential.get("rawId")
        or ""
    ).strip()
    client_data = str(
        resp.get("clientDataJSON")
        or resp.get("client_data_json")
        or credential.get("clientDataJSON")
        or credential.get("client_data_json")
        or ""
    ).strip()
    auth_data = str(
        resp.get("authenticatorData")
        or resp.get("authenticator_data")
        or credential.get("authenticatorData")
        or credential.get("authenticator_data")
        or ""
    ).strip()
    signature = str(
        resp.get("signature")
        or credential.get("signature")
        or ""
    ).strip()

    if not all((cred_id, client_data, auth_data, signature)):
        raise WebAuthnError("Passkey 响应缺少必要签名字段", code="WEBAUTHN_INCOMPLETE_ASSERTION")
    return cred_id, client_data, auth_data, signature


class UnlockSecurityManager:
    """Enforces home-first remote unlock policy, role-aware permissions, step-up auth, WebAuthn & audit trail."""

    def __init__(self, store: SmartLockStore) -> None:
        self.store = store

    def evaluate_unlock_eligibility(
        self,
        principal_id: str | None,
        call: dict[str, Any] | None,
        *,
        principal: dict[str, Any] | None = None,
        now_dt: datetime | None = None,
    ) -> tuple[bool, str, str]:
        """Evaluate home-first remote unlock eligibility.

        Returns ``(allowed, failure_code, human_reason)``.
        - Gate 1: Single ``remote_unlock_enabled`` switch (default OFF).
        - Gate 2: Family admins (``legacy`` / ``super`` / ``lock.manage``) are auto-allowed;
          non-admin household members require an explicit ``granted == 1`` row in ``lock_unlock_grants``.
        - Gate 3: Active unexpired doorbell call session + cooldown window.
        """
        ref_dt = now_dt or utc_now()
        policy = self.store.get_unlock_policy()

        # Gate 1: Global kill-switch (default OFF)
        if not policy["remote_unlock_enabled"]:
            return False, "policy_disabled", POLICY_DISABLED_REASON

        # Gate 2: Role-aware permission (auto-allow family admins; non-admin members require explicit grant)
        clean_pid = str(
            principal_id
            or (principal.get("id") if isinstance(principal, dict) else "")
            or ""
        ).strip()
        if not clean_pid:
            return False, "grant_required", GRANT_REQUIRED_REASON
        if not is_family_admin_principal(principal, clean_pid):
            grant = self.store.get_unlock_grant(clean_pid)
            if grant is None or not grant["granted"]:
                return False, "grant_required", GRANT_REQUIRED_REASON

        # Gate 3: Active, unexpired doorbell call session
        if call is None:
            return False, "no_active_call", NO_ACTIVE_CALL_REASON

        state = str(call.get("state") or "")
        if state in ("unlocking", "accepted", "unlocked_confirmed"):
            return False, "handled_by_other", HANDLED_BY_OTHER_REASON
        if state == "expired":
            return False, "call_expired", CALL_EXPIRED_REASON
        if state not in ("ringing", "confirming"):
            return False, "no_active_call", NO_ACTIVE_CALL_REASON

        exp_dt = parse_iso_dt(call.get("expires_at"))
        if exp_dt is None or exp_dt <= ref_dt:
            return False, "call_expired", CALL_EXPIRED_REASON

        # Gate 4: Post-attempt cooldown window
        cooldown_sec = max(0, int(policy.get("cooldown_seconds") or 0))
        if cooldown_sec > 0:
            last_attempt_iso = self.store.get_last_unlock_attempt_at(call.get("device_id"))
            if last_attempt_iso:
                last_dt = parse_iso_dt(last_attempt_iso)
                if last_dt is not None and (ref_dt - last_dt).total_seconds() < cooldown_sec:
                    return False, "cooldown_active", COOLDOWN_ACTIVE_REASON

        return True, "ok", ""

    def _assert_not_locked_out(self, principal_id: str, now_dt: datetime) -> None:
        lockout = self.store.get_stepup_lockout(principal_id)
        if not lockout or not lockout.get("locked_until"):
            return
        locked_dt = parse_iso_dt(lockout["locked_until"])
        if locked_dt is not None and locked_dt > now_dt:
            remaining = max(1, int((locked_dt - now_dt).total_seconds()))
            raise SmartLockRateLimitError(
                f"二次验证连续失败次数过多，请 {remaining} 秒后再试",
                code="stepup_locked",
            )

    def available_stepup_methods(self, principal_id: str | None, *, rp_id: str = "") -> list[str]:
        clean_pid = str(principal_id or "").strip()
        if not clean_pid:
            return ["password"]
        creds = self.store.list_webauthn_credentials(clean_pid)
        if rp_id:
            creds = [c for c in creds if c["rp_id"] == rp_id]
        return ["webauthn", "password"] if creds else ["password"]

    # --- WebAuthn Credential Enrollment ---

    def list_webauthn_credentials(self, principal_id: str) -> list[dict[str, Any]]:
        return self.store.list_webauthn_credentials(principal_id)

    def begin_webauthn_register(
        self,
        principal: dict[str, Any],
        *,
        rp_id: str,
        origin: str,
        label: str = "",
    ) -> dict[str, Any]:
        pid, actor_name, username = extract_principal_identity(principal)
        if not pid:
            raise SmartLockAuthError("缺少有效登录身份")
        clean_rp = str(rp_id or "").strip().lower()
        clean_origin = str(origin or "").strip().rstrip("/")
        if not clean_rp or not clean_origin:
            raise SmartLockError("WebAuthn 注册需要有效的 HTTPS 域名与 Origin", code="WEBAUTHN_ORIGIN_REQUIRED", status_code=400)

        now_dt = utc_now()
        exp_dt = now_dt + timedelta(seconds=WEBAUTHN_REGISTER_TTL_SECONDS)
        challenge_id = secrets.token_hex(16)
        challenge = b64url_encode(secrets.token_bytes(32))

        self.store.create_webauthn_challenge(
            challenge_id=challenge_id,
            principal_id=pid,
            purpose="register",
            call_id=None,
            challenge=challenge,
            rp_id=clean_rp,
            expected_origin=clean_origin,
            expires_at=iso_utc(exp_dt),
        )

        existing = self.store.list_webauthn_credentials(pid)
        exclude = [
            {"type": "public-key", "id": c["credential_id"]}
            for c in existing
            if c["rp_id"] == clean_rp
        ]

        return {
            "ok": True,
            "challenge_id": challenge_id,
            "expires_at": iso_utc(exp_dt),
            "label": str(label or "").strip()[:64],
            "publicKey": {
                "challenge": challenge,
                "rp": {"id": clean_rp, "name": "SmartHome 智能门锁"},
                "user": {
                    "id": b64url_encode(pid.encode("utf-8")),
                    "name": username or pid,
                    "displayName": actor_name or username or pid,
                },
                "pubKeyCredParams": [
                    {"type": "public-key", "alg": COSE_ALG_ES256},
                    {"type": "public-key", "alg": COSE_ALG_RS256},
                ],
                "authenticatorSelection": {
                    "authenticatorAttachment": "platform",
                    "residentKey": "preferred",
                    "userVerification": "required",
                },
                "attestation": "none",
                "excludeCredentials": exclude,
                "timeout": WEBAUTHN_REGISTER_TTL_SECONDS * 1000,
            },
        }

    def complete_webauthn_register(
        self,
        principal: dict[str, Any],
        *,
        challenge_id: str,
        client_data_json: str,
        attestation_object: str,
        label: str = "",
        origin: str = "",
        rp_id: str = "",
        surface: str = "",
        client_ip: str = "",
    ) -> dict[str, Any]:
        pid, actor_name, _ = extract_principal_identity(principal)
        if not pid:
            raise SmartLockAuthError("缺少有效登录身份")

        now_iso = iso_utc()
        ch = self.store.consume_webauthn_challenge(
            challenge_id=challenge_id,
            principal_id=pid,
            purpose="register",
            now_iso=now_iso,
        )
        if ch is None:
            self.record_audit(
                actor_id=pid,
                actor_name=actor_name,
                action="webauthn_register",
                outcome="failed",
                failure_code="WEBAUTHN_CHALLENGE_INVALID",
                surface=surface,
                client_ip=client_ip,
            )
            raise WebAuthnError("Passkey 注册挑战已过期或无效，请重新发起", code="WEBAUTHN_CHALLENGE_INVALID", status_code=400)

        # Always enforce the origin & rp_id bound when the challenge was minted
        bound_origin = ch["expected_origin"]
        bound_rp = ch["rp_id"]
        if origin and origin.strip().rstrip("/") != bound_origin:
            raise WebAuthnError("请求 Origin 与注册挑战不匹配", code="WEBAUTHN_ORIGIN_MISMATCH", status_code=401)
        if rp_id and rp_id.strip().lower() != bound_rp:
            raise WebAuthnError("请求 RP ID 与注册挑战不匹配", code="WEBAUTHN_RP_ID_MISMATCH", status_code=401)

        try:
            verified = verify_registration(
                challenge_b64url=ch["challenge"],
                expected_origin=bound_origin,
                expected_rp_id=bound_rp,
                client_data_json_b64url=client_data_json,
                attestation_object_b64url=attestation_object,
            )
        except WebAuthnError as exc:
            self.record_audit(
                actor_id=pid,
                actor_name=actor_name,
                action="webauthn_register",
                outcome="failed",
                failure_code=exc.code,
                surface=surface,
                client_ip=client_ip,
            )
            raise

        clean_label = str(label or "").strip()[:64] or "Passkey 设备"
        saved = self.store.create_webauthn_credential(
            credential_id=verified["credential_id"],
            principal_id=pid,
            label=clean_label,
            rp_id=bound_rp,
            alg=verified["alg"],
            public_key_json=verified["public_key_json"],
            sign_count=verified["sign_count"],
            created_at=now_iso,
        )
        self.record_audit(
            actor_id=pid,
            actor_name=actor_name,
            action="webauthn_register",
            outcome="ok",
            surface=surface,
            client_ip=client_ip,
            detail={"alg": verified["alg"], "rp_id": bound_rp, "label": clean_label},
        )
        return {"ok": True, "credential": saved}

    def delete_webauthn_credential(
        self,
        principal: dict[str, Any],
        credential_id: str,
        *,
        surface: str = "",
        client_ip: str = "",
    ) -> bool:
        pid, actor_name, _ = extract_principal_identity(principal)
        if not pid:
            raise SmartLockAuthError("缺少有效登录身份")
        deleted = self.store.delete_webauthn_credential(credential_id, principal_id=pid)
        if deleted:
            self.record_audit(
                actor_id=pid,
                actor_name=actor_name,
                action="webauthn_delete",
                outcome="ok",
                surface=surface,
                client_ip=client_ip,
                detail={"credential_id_prefix": credential_id[:12]},
            )
        return deleted

    # --- Step-Up Secondary Authentication ---

    def begin_stepup(
        self,
        principal: dict[str, Any],
        *,
        call_id: str,
        method: str,
        origin: str = "",
        rp_id: str = "",
        surface: str = "",
        client_ip: str = "",
    ) -> dict[str, Any]:
        pid, actor_name, _ = extract_principal_identity(principal)
        if not pid:
            raise SmartLockAuthError("缺少有效登录身份")

        now_dt = utc_now()
        now_iso = iso_utc(now_dt)
        self._assert_not_locked_out(pid, now_dt)

        call = self.store.get_doorbell_call(call_id)
        if call is None:
            raise SmartLockNotFoundError("门铃呼叫会话不存在", code="CALL_NOT_FOUND")

        allowed, code, reason = self.evaluate_unlock_eligibility(pid, call, principal=principal, now_dt=now_dt)
        if not allowed:
            self.record_audit(
                actor_id=pid,
                actor_name=actor_name,
                action="stepup_begin",
                device_id=call.get("device_id"),
                call_id=call_id,
                outcome="denied",
                failure_code=code,
                surface=surface,
                client_ip=client_ip,
            )
            status = 403 if code in ("policy_disabled", "grant_required") else (
                429 if code == "cooldown_active" else 409
            )
            raise SmartLockError(reason, code=code.upper(), status_code=status)

        clean_method = str(method or "").strip().lower()
        exp_dt = now_dt + timedelta(seconds=STEPUP_CHALLENGE_TTL_SECONDS)
        call_exp = parse_iso_dt(call.get("expires_at"))
        if call_exp is not None and call_exp < exp_dt:
            exp_dt = call_exp
        exp_iso = iso_utc(exp_dt)
        challenge_id = secrets.token_hex(16)
        challenge = b64url_encode(secrets.token_bytes(32))

        if clean_method == "webauthn":
            clean_rp = str(rp_id or "").strip().lower()
            clean_origin = str(origin or "").strip().rstrip("/")
            if not clean_rp or not clean_origin:
                raise SmartLockError("Passkey 验证需要在 HTTPS 域名下发起", code="WEBAUTHN_ORIGIN_REQUIRED", status_code=400)
            creds = [c for c in self.store.list_webauthn_credentials(pid) if c["rp_id"] == clean_rp]
            if not creds:
                raise SmartLockError("当前账号尚未绑定 Passkey，请先注册或使用登录密码验证", code="WEBAUTHN_NO_CREDENTIALS", status_code=400)

            self.store.create_webauthn_challenge(
                challenge_id=challenge_id,
                principal_id=pid,
                purpose="stepup",
                call_id=call_id,
                challenge=challenge,
                rp_id=clean_rp,
                expected_origin=clean_origin,
                expires_at=exp_iso,
            )
            self.store.mark_call_confirming(call_id, now_iso)
            return {
                "ok": True,
                "method": "webauthn",
                "call_id": call_id,
                "challenge_id": challenge_id,
                "expires_at": exp_iso,
                "publicKey": {
                    "challenge": challenge,
                    "rpId": clean_rp,
                    "timeout": STEPUP_CHALLENGE_TTL_SECONDS * 1000,
                    "userVerification": "required",
                    "allowCredentials": [{"type": "public-key", "id": c["credential_id"]} for c in creds],
                },
            }

        if clean_method == "password":
            self.store.create_webauthn_challenge(
                challenge_id=challenge_id,
                principal_id=pid,
                purpose="stepup_password",
                call_id=call_id,
                challenge=challenge,
                rp_id=str(rp_id or "").strip().lower(),
                expected_origin=str(origin or "").strip().rstrip("/"),
                expires_at=exp_iso,
            )
            self.store.mark_call_confirming(call_id, now_iso)
            return {
                "ok": True,
                "method": "password",
                "call_id": call_id,
                "challenge_id": challenge_id,
                "expires_at": exp_iso,
            }

        raise SmartLockError("不支持的二次验证方式", code="UNSUPPORTED_STEPUP_METHOD", status_code=400)

    def verify_stepup(
        self,
        principal: dict[str, Any],
        *,
        call_id: str,
        method: str,
        challenge_id: str = "",
        password: str | None = None,
        credential: dict[str, Any] | None = None,
        origin: str = "",
        rp_id: str = "",
        surface: str = "",
        client_ip: str = "",
    ) -> dict[str, Any]:
        pid, actor_name, _ = extract_principal_identity(principal)
        if not pid:
            raise SmartLockAuthError("缺少有效登录身份")

        now_dt = utc_now()
        now_iso = iso_utc(now_dt)
        self._assert_not_locked_out(pid, now_dt)

        call = self.store.get_doorbell_call(call_id)
        if call is None:
            raise SmartLockNotFoundError("门铃呼叫会话不存在", code="CALL_NOT_FOUND")

        allowed, code, reason = self.evaluate_unlock_eligibility(pid, call, principal=principal, now_dt=now_dt)
        if not allowed:
            self.record_audit(
                actor_id=pid,
                actor_name=actor_name,
                action="stepup_verify",
                device_id=call.get("device_id"),
                call_id=call_id,
                outcome="denied",
                failure_code=code,
                surface=surface,
                client_ip=client_ip,
            )
            status = 403 if code in ("policy_disabled", "grant_required") else (
                429 if code == "cooldown_active" else 409
            )
            raise SmartLockError(reason, code=code.upper(), status_code=status)

        clean_method = str(method or "").strip().lower()
        device_id = call.get("device_id")

        if clean_method == "webauthn":
            ch = self.store.consume_webauthn_challenge(
                challenge_id=challenge_id,
                principal_id=pid,
                purpose="stepup",
                call_id=call_id,
                now_iso=now_iso,
            )
            if ch is None:
                self._record_stepup_failure(pid, actor_name, device_id, call_id, "WEBAUTHN_CHALLENGE_INVALID", surface, client_ip, now_iso)
                raise WebAuthnError("Passkey 验证挑战已失效或已使用，请重试", code="WEBAUTHN_CHALLENGE_INVALID", status_code=401)

            bound_origin = ch["expected_origin"]
            bound_rp = ch["rp_id"]
            if origin and origin.strip().rstrip("/") != bound_origin:
                self._record_stepup_failure(pid, actor_name, device_id, call_id, "WEBAUTHN_ORIGIN_MISMATCH", surface, client_ip, now_iso)
                raise WebAuthnError("请求 Origin 与验证挑战不匹配", code="WEBAUTHN_ORIGIN_MISMATCH", status_code=401)
            if rp_id and rp_id.strip().lower() != bound_rp:
                self._record_stepup_failure(pid, actor_name, device_id, call_id, "WEBAUTHN_RP_ID_MISMATCH", surface, client_ip, now_iso)
                raise WebAuthnError("请求 RP ID 与验证挑战不匹配", code="WEBAUTHN_RP_ID_MISMATCH", status_code=401)

            try:
                cred_id, client_data_json, auth_data_b64, sig_b64 = _extract_assertion_fields(credential or {})
                stored_cred = self.store.get_webauthn_credential(cred_id)
                if stored_cred is None or stored_cred["principal_id"] != pid or stored_cred["rp_id"] != bound_rp:
                    raise WebAuthnError("未找到匹配的 Passkey 凭据", code="WEBAUTHN_CREDENTIAL_NOT_FOUND", status_code=401)

                new_sign_count = verify_assertion(
                    challenge_b64url=ch["challenge"],
                    expected_origin=bound_origin,
                    expected_rp_id=bound_rp,
                    stored_public_key_json=stored_cred["public_key_json"],
                    stored_sign_count=int(stored_cred["sign_count"]),
                    client_data_json_b64url=client_data_json,
                    authenticator_data_b64url=auth_data_b64,
                    signature_b64url=sig_b64,
                )
            except WebAuthnError as exc:
                self._record_stepup_failure(pid, actor_name, device_id, call_id, exc.code, surface, client_ip, now_iso)
                raise

            self.store.update_webauthn_sign_count(cred_id, new_sign_count, now_iso)

        elif clean_method == "password":
            if challenge_id:
                ch = self.store.consume_webauthn_challenge(
                    challenge_id=challenge_id,
                    principal_id=pid,
                    purpose="stepup_password",
                    call_id=call_id,
                    now_iso=now_iso,
                )
                if ch is None:
                    self._record_stepup_failure(pid, actor_name, device_id, call_id, "STEPUP_CHALLENGE_INVALID", surface, client_ip, now_iso)
                    raise SmartLockAuthError("二次验证挑战已过期或已使用，请重试", code="STEPUP_CHALLENGE_INVALID")

            if not _verify_smarthome_password(principal, password or ""):
                self._record_stepup_failure(pid, actor_name, device_id, call_id, "STEPUP_PASSWORD_INVALID", surface, client_ip, now_iso)
                raise SmartLockAuthError("SmartHome 账号密码验证失败", code="STEPUP_PASSWORD_INVALID")
        else:
            raise SmartLockError("不支持的二次验证方式", code="UNSUPPORTED_STEPUP_METHOD", status_code=400)

        # Success: clear lockout & mint 30s single-use stepup_token (stored hashed only!)
        self.store.clear_stepup_lockout(pid)
        raw_token = secrets.token_urlsafe(32)
        token_hash = _hash_secret_token(raw_token)
        tok_exp = now_dt + timedelta(seconds=STEPUP_TOKEN_TTL_SECONDS)
        call_exp = parse_iso_dt(call.get("expires_at"))
        if call_exp is not None and call_exp < tok_exp:
            tok_exp = call_exp
        tok_exp_iso = iso_utc(tok_exp)

        self.store.create_stepup_token(
            token_hash=token_hash,
            principal_id=pid,
            call_id=call_id,
            method=clean_method,
            expires_at=tok_exp_iso,
        )
        self.record_audit(
            actor_id=pid,
            actor_name=actor_name,
            action="stepup_verified",
            device_id=device_id,
            call_id=call_id,
            outcome="ok",
            surface=surface,
            client_ip=client_ip,
            detail={"method": clean_method},
        )
        ttl_left = max(1, int((tok_exp - now_dt).total_seconds()))
        return {
            "ok": True,
            "stepup_token": raw_token,
            "method": clean_method,
            "call_id": call_id,
            "expires_at": tok_exp_iso,
            "ttl_seconds": ttl_left,
        }

    def _record_stepup_failure(
        self,
        principal_id: str,
        actor_name: str,
        device_id: str | None,
        call_id: str,
        failure_code: str,
        surface: str,
        client_ip: str,
        now_iso: str,
    ) -> None:
        lockout = self.store.record_stepup_failure(
            principal_id,
            now_iso=now_iso,
            max_failures=STEPUP_MAX_FAILURES,
            lockout_seconds=STEPUP_LOCKOUT_SECONDS,
        )
        self.record_audit(
            actor_id=principal_id,
            actor_name=actor_name,
            action="stepup_failed",
            device_id=device_id,
            call_id=call_id,
            outcome="failed",
            failure_code=failure_code,
            surface=surface,
            client_ip=client_ip,
            detail={"fail_count": lockout["fail_count"], "locked": bool(lockout.get("locked_until"))},
        )

    def consume_stepup_token(
        self,
        token: str,
        principal_id: str,
        call_id: str,
        *,
        now_iso: str | None = None,
    ) -> tuple[bool, str, str]:
        """Atomically consume a single-use step-up token bound to ``(principal_id, call_id)``."""
        raw = str(token or "").strip()
        if not raw or not principal_id or not call_id:
            return False, "stepup_token_missing", ""
        token_hash = _hash_secret_token(raw)
        return self.store.consume_stepup_token(
            token_hash=token_hash,
            principal_id=principal_id,
            call_id=call_id,
            now_iso=now_iso or iso_utc(),
        )

    # --- Tamper-Evident Audit Logging + Admin Audit Mirror ---

    def record_audit(
        self,
        *,
        actor_id: str,
        actor_name: str,
        action: str,
        outcome: str,
        device_id: str | None = None,
        call_id: str | None = None,
        failure_code: str | None = None,
        surface: str = "",
        client_ip: str = "",
        detail: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Append to non-pruned hash-chained ``lock_audit_log`` and mirror sanitized summary to ``admin_audit``."""
        entry = self.store.append_audit(
            actor_id=actor_id,
            actor_name=actor_name,
            action=action,
            outcome=outcome,
            device_id=device_id,
            call_id=call_id,
            failure_code=failure_code,
            surface=surface,
            client_ip=client_ip,
            detail=detail,
        )

        # Best-effort mirror to global admin_audit (never loses or fails lock_audit_log)
        try:
            from app import admin_audit

            mapped_result = {
                "ok": "ok",
                "confirmed": "confirmed",
                "accepted": "accepted",
                "denied": "denied",
                "failed": "failed",
                "unconfirmed": "unknown",
                "attempting": "accepted",
            }.get(outcome, "unknown")
            clean_failure = (failure_code or "").upper().replace("-", "_")[:48]
            mirror_fn = getattr(admin_audit, "record", None) or getattr(admin_audit, "_write", None)
            if callable(mirror_fn):
                mirror_fn(
                    category="security",
                    action=f"lock.{action}",
                    result=mapped_result,
                    source=surface or "lock",
                    device_id=device_id or "lock",
                    failure=clean_failure,
                )
        except Exception as exc:
            logger.debug("admin_audit mirror skipped: %s", type(exc).__name__)

        return entry
