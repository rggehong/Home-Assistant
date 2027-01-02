"""LOCK-P5 Independent 20-Scenario Fault, Security, WebAuthn, Concurrency & Hash-Chain Audit Suite.

Covers every mandatory scenario S01–S20 offline/loopback with zero real cloud calls or prod touches.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import os
import secrets
import sqlite3
import struct
import time
import unittest
from datetime import timedelta
from pathlib import Path
from unittest.mock import AsyncMock, patch

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec, padding, rsa

import tests._env  # noqa: F401
from tests._t05_asgi import RouteCase
from app import admin_db, admin_identity
from app.core import auth
from app.core.container import container
from app.smart_lock import (
    SmartLockAuthError,
    SmartLockError,
    SmartLockRateLimitError,
    SmartLockService,
    stable_device_id,
)
from app.smart_lock.models import iso_utc, utc_now
from app.smart_lock.webauthn import (
    COSE_ALG_ES256,
    COSE_ALG_RS256,
    COSE_CRV_P256,
    COSE_KTY_EC2,
    COSE_KTY_RSA,
    WebAuthnError,
    b64url_encode,
    verify_assertion,
    verify_registration,
)


# ---------------------------------------------------------------------------
# Minimal RFC 8949 CBOR encoder for authentic ES256 & RS256 WebAuthn fixtures
# ---------------------------------------------------------------------------

def _cbor_head(major: int, n: int) -> bytes:
    if n < 24:
        return bytes([(major << 5) | n])
    if n < 0x100:
        return bytes([(major << 5) | 24, n])
    if n < 0x10000:
        return struct.pack(">BH", (major << 5) | 25, n)
    if n < 0x100000000:
        return struct.pack(">BI", (major << 5) | 26, n)
    return struct.pack(">BQ", (major << 5) | 27, n)


def _cbor_encode(val) -> bytes:
    if isinstance(val, int) and not isinstance(val, bool):
        if val >= 0:
            return _cbor_head(0, val)
        return _cbor_head(1, -1 - val)
    if isinstance(val, (bytes, bytearray)):
        return _cbor_head(2, len(val)) + bytes(val)
    if isinstance(val, str):
        raw = val.encode("utf-8")
        return _cbor_head(3, len(raw)) + raw
    if isinstance(val, list):
        return _cbor_head(4, len(val)) + b"".join(_cbor_encode(x) for x in val)
    if isinstance(val, dict):
        return _cbor_head(5, len(val)) + b"".join(_cbor_encode(k) + _cbor_encode(v) for k, v in val.items())
    raise TypeError(f"Unsupported CBOR type: {type(val)}")


def _make_es256_key():
    priv = ec.generate_private_key(ec.SECP256R1())
    nums = priv.public_key().public_numbers()
    cose = {
        1: COSE_KTY_EC2,
        3: COSE_ALG_ES256,
        -1: COSE_CRV_P256,
        -2: nums.x.to_bytes(32, "big"),
        -3: nums.y.to_bytes(32, "big"),
    }
    return priv, cose


def _make_rs256_key():
    priv = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    nums = priv.public_key().public_numbers()
    n_bytes = nums.n.to_bytes((nums.n.bit_length() + 7) // 8, "big")
    e_bytes = nums.e.to_bytes((nums.e.bit_length() + 7) // 8, "big")
    cose = {
        1: COSE_KTY_RSA,
        3: COSE_ALG_RS256,
        -1: n_bytes,
        -2: e_bytes,
    }
    return priv, cose


def _build_registration_payload(
    *,
    challenge: str,
    origin: str,
    rp_id: str,
    cred_id: bytes,
    cose_map: dict,
    flags: int = 0x45,  # UP=1 | UV=1 | AT=1
    sign_count: int = 1,
) -> tuple[str, str]:
    client_data = json.dumps(
        {"type": "webauthn.create", "challenge": challenge, "origin": origin, "crossOrigin": False}
    ).encode("utf-8")
    rp_hash = hashlib.sha256(rp_id.encode("utf-8")).digest()
    aaguid = b"\x00" * 16
    cose_bytes = _cbor_encode(cose_map)
    auth_data = rp_hash + bytes([flags]) + struct.pack(">I", sign_count) + aaguid + struct.pack(">H", len(cred_id)) + cred_id + cose_bytes
    att_obj = _cbor_encode({"fmt": "none", "attStmt": {}, "authData": auth_data})
    return b64url_encode(client_data), b64url_encode(att_obj)


def _build_assertion_payload(
    *,
    priv_key,
    alg: int,
    cred_id_b64: str,
    challenge: str,
    origin: str,
    rp_id: str,
    flags: int = 0x05,  # UP=1 | UV=1
    sign_count: int = 2,
) -> dict:
    client_data = json.dumps(
        {"type": "webauthn.get", "challenge": challenge, "origin": origin, "crossOrigin": False}
    ).encode("utf-8")
    rp_hash = hashlib.sha256(rp_id.encode("utf-8")).digest()
    auth_data = rp_hash + bytes([flags]) + struct.pack(">I", sign_count)
    signed = auth_data + hashlib.sha256(client_data).digest()
    if alg == COSE_ALG_ES256:
        sig = priv_key.sign(signed, ec.ECDSA(hashes.SHA256()))
    else:
        sig = priv_key.sign(signed, padding.PKCS1v15(), hashes.SHA256())
    return {
        "id": cred_id_b64,
        "response": {
            "clientDataJSON": b64url_encode(client_data),
            "authenticatorData": b64url_encode(auth_data),
            "signature": b64url_encode(sig),
        },
    }


class LockP5TwentyScenarioSecurityTests(RouteCase):
    """Complete S01–S20 LOCK-P5 security, concurrency, WS epoch, restart, and audit verification."""

    def setUp(self) -> None:
        super().setUp()
        admin_db.migrate(admin_db.database())
        self.origin = "http://127.0.0.1:8765"
        self.rp_id = "127.0.0.1"
        self.lock_service = SmartLockService(data_dir=self.root, bus=container.event_bus)
        self.enterContext(patch.object(container, "smart_lock", self.lock_service))

        self.vendor_did = "DID_P5_SEC_100200001604"
        self.device_id = stable_device_id(self.vendor_did)
        self.lock_service.store.upsert_device(
            device_id=self.device_id,
            vendor_did=self.vendor_did,
            group_id="g1",
            group_name="我的家",
            name="德川",
            product_id="65316",
            product_key="100200001604",
            connection_state="sleeping",
        )
        # Seed local Fernet vault so remote unlock path can resolve master_uid/client_id/access_token
        self.lock_service._vault.save(
            {
                "identifier": "+8613912345678",
                "credential": "VaultKiwiotSecret!99",
                "client_id": "KIWI_CID_TEST",
                "master_uid": "12345678",
                "access_token": "KIWI_ACCESS_TOKEN_SECRET",
                "refresh_token": "KIWI_REFRESH_SECRET",
                "token_type": "secure",
                "expires_in": 7200,
                "expires_at": time.time() + 7200,
            }
        )
        # Simulate live connected WS epoch
        self.lock_service.ws_client.connected = True
        self.lock_service.ws_client._ws_epoch_id = "epoch-live-001"

    async def _create_named_user(
        self,
        role: str,
        *,
        username: str,
        devices: list[str] = (),
        password: str | None = None,
    ) -> tuple[str, dict, dict[str, str], str]:
        pw = password or (secrets.token_hex(10) + "Aa!1")
        payload: dict[str, object] = {
            "username": username,
            "name": f"成员-{username}",
            "role": role,
            "devices": list(devices),
            "scenes": [],
            "rooms": [],
            "password": pw,
        }
        if role == "guest":
            payload["expires_at"] = int(time.time()) + 3600
        uid = (await self.api("POST", "/api/admin/users", payload))["id"]
        principal, cookie, _ = admin_identity.login(username, pw, 900)
        headers = {
            "Cookie": f"{auth.SESSION_COOKIE}={cookie}",
            "Origin": self.origin,
            "Sec-Fetch-Site": "same-origin",
        }
        return uid, principal, headers, pw

    def _seed_ringing_call(self, *, ttl_seconds: int = 60, ws_epoch: str | None = None) -> dict:
        now = utc_now()
        call_id = secrets.token_hex(12)
        nonce = secrets.token_urlsafe(32)
        epoch = self.lock_service.ws_client.ws_epoch_id if ws_epoch is None else ws_epoch
        return self.lock_service.store.create_doorbell_call(
            call_id=call_id,
            device_id=self.device_id,
            device_name="德川",
            event_id=f"ev-{call_id[:6]}",
            state="ringing",
            triggered_at=iso_utc(now),
            expires_at=iso_utc(now + timedelta(seconds=ttl_seconds)),
            ws_epoch_id=epoch,
            unlock_nonce=nonce,
        )

    def _enable_triple_gate(self, principal_ids: list[str], *, cooldown_seconds: int = 0, require_vendor_pin: bool = False) -> None:
        self.lock_service.store.update_unlock_policy(
            remote_unlock_enabled=True,
            hardware_verified=True,
            cooldown_seconds=cooldown_seconds,
            require_vendor_pin=require_vendor_pin,
            updated_by="qa",
        )
        for pid in principal_ids:
            self.lock_service.store.set_unlock_grant(principal_id=pid, granted=True, granted_by="qa")

    # ------------------------------------------------------------------
    # S01, S02, S03: Home-First Single Switch, Admin Auto-Allow vs Non-Admin Explicit Grant, Single-Step Vendor PIN
    # ------------------------------------------------------------------
    async def test_s01_s02_s03_home_first_switch_role_aware_grant_and_single_step_pin(self) -> None:
        super_id, super_p, super_hdr, _ = await self._create_named_user("super", username="super1")
        mem_id, mem_p, mem_hdr, _ = await self._create_named_user("member", username="mem_s03", devices=["lock"])
        call = self._seed_ringing_call()

        # S01: Default-OFF global kill-switch -> policy_disabled (even for super!)
        allowed, code, _ = self.lock_service.unlock_security.evaluate_unlock_eligibility(super_id, call, principal=super_p)
        self.assertFalse(allowed)
        self.assertEqual(code, "policy_disabled")

        # S02: Single remote_unlock_enabled=True switch (hardware_verified stays False!) immediately enables family admins!
        pol_res = await self.api(
            "PUT",
            "/api/lock/policy",
            payload={"remote_unlock_enabled": True, "cooldown_seconds": 0, "require_vendor_pin": True},
            headers=super_hdr,
            status=200,
        )
        self.assertTrue(pol_res["policy"]["remote_unlock_enabled"])
        self.assertFalse(pol_res["policy"]["hardware_verified"])
        allowed_super, code_super, _ = self.lock_service.unlock_security.evaluate_unlock_eligibility(
            super_id, call, principal=super_p
        )
        self.assertTrue(allowed_super)
        self.assertEqual(code_super, "ok")

        # Active call API exposes unlock_nonce immediately for super without needing hardware_verified or grant row
        active_super = await self.api("GET", "/api/lock/calls/active", headers=super_hdr, status=200)
        self.assertTrue(active_super["remote_unlock_allowed"])
        self.assertEqual(active_super["call"]["unlock_nonce"], call["unlock_nonce"])

        # S03: Non-admin member WITHOUT explicit grant STILL blocked with grant_required (403)
        allowed_mem, code_mem, _ = self.lock_service.unlock_security.evaluate_unlock_eligibility(
            mem_id, call, principal=mem_p
        )
        self.assertFalse(allowed_mem)
        self.assertEqual(code_mem, "grant_required")
        await self.request(
            "POST",
            f"/api/lock/calls/{call['call_id']}/stepup/begin",
            payload={"method": "password"},
            headers=mem_hdr,
            status=403,
        )

        # Grant member explicitly -> allowed
        g_res = await self.api(
            "PUT",
            f"/api/lock/grants/{mem_id}",
            payload={"granted": True, "note": "family member grant"},
            headers=super_hdr,
            status=200,
        )
        self.assertTrue(g_res["grant"]["granted"])
        allowed_mem2, code_mem2, _ = self.lock_service.unlock_security.evaluate_unlock_eligibility(
            mem_id, call, principal=mem_p
        )
        self.assertTrue(allowed_mem2)
        self.assertEqual(code_mem2, "ok")

        # Single-step Vendor PIN unlock: omit stepup_token when require_vendor_pin=True & 6-digit vendor_pin given
        with (
            patch.object(self.lock_service.client, "request_mfa_token", AsyncMock(return_value="SINGLE_STEP_MFA_TOK")),
            patch.object(self.lock_service.ws_client, "send_ctrl_once", AsyncMock(return_value={"ok": True, "message_id": "m-pin1"})),
        ):
            pin_res = await self.api(
                "POST",
                f"/api/lock/calls/{call['call_id']}/unlock",
                payload={"unlock_nonce": call["unlock_nonce"], "vendor_pin": "654321"},
                headers=super_hdr,
                status=200,
            )
            self.assertTrue(pin_res["ok"])
            self.assertEqual(pin_res["state"], "accepted")
            self.assertIs(pin_res["confirmed"], False)

        # Single-step Vendor PIN lockout: 3 wrong vendor PIN MFA rejections -> 4th attempt returns 429 stepup_locked
        with patch.object(
            self.lock_service.client,
            "request_mfa_token",
            AsyncMock(side_effect=SmartLockAuthError("PIN错误", code="VENDOR_MFA_REJECTED")),
        ):
            for _ in range(3):
                c_bad = self._seed_ringing_call()
                await self.request(
                    "POST",
                    f"/api/lock/calls/{c_bad['call_id']}/unlock",
                    payload={"unlock_nonce": c_bad["unlock_nonce"], "vendor_pin": "000000"},
                    headers=mem_hdr,
                    status=401,
                )
        c_locked = self._seed_ringing_call()
        await self.request(
            "POST",
            f"/api/lock/calls/{c_locked['call_id']}/unlock",
            payload={"unlock_nonce": c_locked["unlock_nonce"], "vendor_pin": "654321"},
            headers=mem_hdr,
            status=429,
        )
        self.lock_service.store.clear_stepup_lockout(mem_id)

        # When require_vendor_pin=False, omitting stepup_token MUST still return 401 (NEVER unverified!)
        await self.api(
            "PUT",
            "/api/lock/policy",
            payload={"require_vendor_pin": False},
            headers=super_hdr,
            status=200,
        )
        c_nopin = self._seed_ringing_call()
        await self.request(
            "POST",
            f"/api/lock/calls/{c_nopin['call_id']}/unlock",
            payload={"unlock_nonce": c_nopin["unlock_nonce"]},
            headers=super_hdr,
            status=401,
        )
        await self.lock_service.stop()

    # ------------------------------------------------------------------
    # S04 & S05: Static X-Api-Token / Bearer -> 403; Cross-Origin / cross-site -> 403
    # ------------------------------------------------------------------
    async def test_s04_s05_static_tokens_and_cross_origin_rejected_with_403(self) -> None:
        super_id, _, super_hdr, _ = await self._create_named_user("super", username="super_s04")
        call = self._seed_ringing_call()
        cid = call["call_id"]
        token_val = self.api_headers["X-Api-Token"]

        static_header_variants = [
            {"X-Api-Token": token_val},
            {"Authorization": f"Bearer {token_val}"},
            {**super_hdr, "X-Api-Token": token_val},
            {**super_hdr, "Authorization": f"Bearer {token_val}"},
        ]
        p5_endpoints = [
            ("PUT", "/api/lock/policy", {"remote_unlock_enabled": True}),
            ("GET", "/api/lock/grants", None),
            ("PUT", f"/api/lock/grants/{super_id}", {"granted": True}),
            ("GET", "/api/lock/webauthn/credentials", None),
            ("POST", "/api/lock/webauthn/register/begin", {"label": "iPhone"}),
            ("POST", f"/api/lock/calls/{cid}/stepup/begin", {"method": "password"}),
            ("POST", f"/api/lock/calls/{cid}/stepup/verify", {"method": "password", "password": "x"}),
            ("POST", f"/api/lock/calls/{cid}/unlock", {"stepup_token": "a" * 24, "unlock_nonce": "b" * 24}),
        ]
        # S04: Every static token header rejected with 403 on all high-risk P5 endpoints
        for hdrs in static_header_variants:
            for method, path, payload in p5_endpoints:
                await self.request(method, path, payload=payload, headers=hdrs, status=403)

        # S05: Cross-origin Origin / Sec-Fetch-Site: cross-site rejected with 403
        cross_site_hdrs = {
            "Cookie": super_hdr["Cookie"],
            "Origin": "https://evil.example.com",
            "Sec-Fetch-Site": "cross-site",
        }
        for method, path, payload in p5_endpoints:
            if method != "GET":
                await self.request(method, path, payload=payload, headers=cross_site_hdrs, status=403)

    # ------------------------------------------------------------------
    # S06: WebAuthn Passkey ES256 & RS256 register + assert (UV=1, UV=0, origin/rpId, sign_count replay)
    # ------------------------------------------------------------------
    async def test_s06_webauthn_es256_and_rs256_register_assert_and_attack_rejections(self) -> None:
        uid, _, user_hdr, _ = await self._create_named_user("super", username="passkey_user")
        self._enable_triple_gate([uid])

        for label, key_gen, alg in (
            ("iPhone-ES256", _make_es256_key, COSE_ALG_ES256),
            ("Mac-RS256", _make_rs256_key, COSE_ALG_RS256),
        ):
            priv, cose = key_gen()
            cred_id_raw = secrets.token_bytes(24)
            cred_id_b64 = b64url_encode(cred_id_raw)

            # 1) Begin registration
            beg = await self.api(
                "POST",
                "/api/lock/webauthn/register/begin",
                payload={"label": label},
                headers=user_hdr,
                status=200,
            )
            ch_id = beg["challenge_id"]
            challenge = beg["publicKey"]["challenge"]

            # 2) Direct UV=0 / wrong origin / wrong rpId unit checks on verify_registration
            cd_uv0, att_uv0 = _build_registration_payload(
                challenge=challenge, origin=self.origin, rp_id=self.rp_id, cred_id=cred_id_raw, cose_map=cose, flags=0x41
            )
            with self.assertRaises(WebAuthnError) as cm_uv0:
                verify_registration(challenge, self.origin, self.rp_id, cd_uv0, att_uv0)
            self.assertEqual(cm_uv0.exception.code, "WEBAUTHN_UV_REQUIRED")

            cd_bad_orig, att_ok = _build_registration_payload(
                challenge=challenge, origin="https://evil.invalid", rp_id=self.rp_id, cred_id=cred_id_raw, cose_map=cose
            )
            with self.assertRaises(WebAuthnError) as cm_orig:
                verify_registration(challenge, self.origin, self.rp_id, cd_bad_orig, att_ok)
            self.assertEqual(cm_orig.exception.code, "WEBAUTHN_ORIGIN_MISMATCH")

            cd_ok, att_bad_rp = _build_registration_payload(
                challenge=challenge, origin=self.origin, rp_id="wrong.rp.invalid", cred_id=cred_id_raw, cose_map=cose
            )
            with self.assertRaises(WebAuthnError) as cm_rp:
                verify_registration(challenge, self.origin, self.rp_id, cd_ok, att_bad_rp)
            self.assertEqual(cm_rp.exception.code, "WEBAUTHN_RP_ID_MISMATCH")

            # 3) Complete valid UV=1 registration via ASGI
            cd_reg, att_reg = _build_registration_payload(
                challenge=challenge, origin=self.origin, rp_id=self.rp_id, cred_id=cred_id_raw, cose_map=cose, sign_count=5
            )
            comp = await self.api(
                "POST",
                "/api/lock/webauthn/register/complete",
                payload={
                    "challenge_id": ch_id,
                    "label": label,
                    "client_data_json": cd_reg,
                    "attestation_object": att_reg,
                },
                headers=user_hdr,
                status=200,
            )
            self.assertTrue(comp["ok"])
            self.assertEqual(comp["credential"]["credential_id"], cred_id_b64)
            self.assertEqual(comp["credential"]["alg"], alg)

            # 4) Valid WebAuthn assertion (UV=1, monotonic sign_count 5 -> 6) via ASGI step-up
            call = self._seed_ringing_call()
            sb = await self.api(
                "POST",
                f"/api/lock/calls/{call['call_id']}/stepup/begin",
                payload={"method": "webauthn"},
                headers=user_hdr,
                status=200,
            )
            assertion_ok = _build_assertion_payload(
                priv_key=priv,
                alg=alg,
                cred_id_b64=cred_id_b64,
                challenge=sb["publicKey"]["challenge"],
                origin=self.origin,
                rp_id=self.rp_id,
                flags=0x05,
                sign_count=6,
            )
            sv = await self.api(
                "POST",
                f"/api/lock/calls/{call['call_id']}/stepup/verify",
                payload={"method": "webauthn", "challenge_id": sb["challenge_id"], "credential": assertion_ok},
                headers=user_hdr,
                status=200,
            )
            self.assertTrue(sv["ok"])
            self.assertEqual(sv["method"], "webauthn")
            self.assertGreaterEqual(len(sv["stepup_token"]), 24)

            # 5) Assertion attacks: UV=0, wrong origin, wrong rpId, non-monotonic sign_count (6 -> 6 replay!)
            stored = self.lock_service.store.get_webauthn_credential(cred_id_b64)
            self.assertEqual(stored["sign_count"], 6)

            a_uv0 = _build_assertion_payload(
                priv_key=priv, alg=alg, cred_id_b64=cred_id_b64, challenge="ch1", origin=self.origin, rp_id=self.rp_id, flags=0x01, sign_count=7
            )
            with self.assertRaises(WebAuthnError) as cm_a_uv0:
                verify_assertion("ch1", self.origin, self.rp_id, stored["public_key_json"], 6,
                                 a_uv0["response"]["clientDataJSON"], a_uv0["response"]["authenticatorData"], a_uv0["response"]["signature"])
            self.assertEqual(cm_a_uv0.exception.code, "WEBAUTHN_UV_REQUIRED")

            a_replay = _build_assertion_payload(
                priv_key=priv, alg=alg, cred_id_b64=cred_id_b64, challenge="ch2", origin=self.origin, rp_id=self.rp_id, flags=0x05, sign_count=6
            )
            with self.assertRaises(WebAuthnError) as cm_rep:
                verify_assertion("ch2", self.origin, self.rp_id, stored["public_key_json"], 6,
                                 a_replay["response"]["clientDataJSON"], a_replay["response"]["authenticatorData"], a_replay["response"]["signature"])
            self.assertEqual(cm_rep.exception.code, "WEBAUTHN_SIGN_COUNT_REPLAY")

            a_bad_rp = _build_assertion_payload(
                priv_key=priv, alg=alg, cred_id_b64=cred_id_b64, challenge="ch3", origin=self.origin, rp_id="evil.rp", flags=0x05, sign_count=7
            )
            with self.assertRaises(WebAuthnError) as cm_brp:
                verify_assertion("ch3", self.origin, self.rp_id, stored["public_key_json"], 6,
                                 a_bad_rp["response"]["clientDataJSON"], a_bad_rp["response"]["authenticatorData"], a_bad_rp["response"]["signature"])
            self.assertEqual(cm_brp.exception.code, "WEBAUTHN_RP_ID_MISMATCH")

    # ------------------------------------------------------------------
    # S07: Password step-up + 3-failure / 10-minute lockout (429 stepup_locked)
    # ------------------------------------------------------------------
    async def test_s07_password_stepup_and_3_failure_lockout_429(self) -> None:
        uid, _, user_hdr, pw = await self._create_named_user("member", username="mem_s07", devices=["lock"])
        self._enable_triple_gate([uid])
        call = self._seed_ringing_call()

        # 3 wrong passwords -> 401 each, 3rd triggers 10-minute lockout
        for _ in range(3):
            await self.request(
                "POST",
                f"/api/lock/calls/{call['call_id']}/stepup/verify",
                payload={"method": "password", "password": "WrongPassword!999"},
                headers=user_hdr,
                status=401,
            )

        # 4th attempt (even with CORRECT password!) -> 429 stepup_locked
        await self.request(
            "POST",
            f"/api/lock/calls/{call['call_id']}/stepup/verify",
            payload={"method": "password", "password": pw},
            headers=user_hdr,
            status=429,
        )
        lockout = self.lock_service.store.get_stepup_lockout(uid)
        self.assertGreaterEqual(lockout["fail_count"], 3)
        self.assertIsNotNone(lockout["locked_until"])

        # Clear lockout -> valid password succeeds and issues 30s token
        self.lock_service.store.clear_stepup_lockout(uid)
        ok_res = await self.api(
            "POST",
            f"/api/lock/calls/{call['call_id']}/stepup/verify",
            payload={"method": "password", "password": pw},
            headers=user_hdr,
            status=200,
        )
        self.assertTrue(ok_res["ok"])
        self.assertLessEqual(ok_res["ttl_seconds"], 30)

    # ------------------------------------------------------------------
    # S08 & S09: Single-use stepup_token (reuse/wrong-call/wrong-user/expired) & single-use unlock_nonce
    # ------------------------------------------------------------------
    async def test_s08_s09_single_use_stepup_token_and_unlock_nonce(self) -> None:
        u1_id, u1_p, _, u1_pw = await self._create_named_user("member", username="mem_s08a", devices=["lock"])
        u2_id, u2_p, _, _ = await self._create_named_user("member", username="mem_s08b", devices=["lock"])
        self._enable_triple_gate([u1_id, u2_id])

        call1 = self._seed_ringing_call()
        call2 = self._seed_ringing_call()

        # Issue stepup token bound to (u1_id, call1)
        s_res = self.lock_service.verify_stepup(u1_p, call_id=call1["call_id"], method="password", password=u1_pw)
        tok = s_res["stepup_token"]

        # S08: wrong user & wrong call rejected without consuming
        ok_wu, _, _ = self.lock_service.unlock_security.consume_stepup_token(tok, u2_id, call1["call_id"])
        self.assertFalse(ok_wu)
        ok_wc, _, _ = self.lock_service.unlock_security.consume_stepup_token(tok, u1_id, call2["call_id"])
        self.assertFalse(ok_wc)

        # S08: expired (>30s) rejected
        future_iso = iso_utc(utc_now() + timedelta(seconds=35))
        ok_exp, _, _ = self.lock_service.unlock_security.consume_stepup_token(tok, u1_id, call1["call_id"], now_iso=future_iso)
        self.assertFalse(ok_exp)

        # Valid consumption succeeds once, reuse fails
        ok_1, _, _ = self.lock_service.unlock_security.consume_stepup_token(tok, u1_id, call1["call_id"])
        self.assertTrue(ok_1)
        ok_2, _, _ = self.lock_service.unlock_security.consume_stepup_token(tok, u1_id, call1["call_id"])
        self.assertFalse(ok_2)

        # S09: unlock_nonce mismatch rejected; valid nonce consumed once, reuse rejected
        s_res2 = self.lock_service.verify_stepup(u1_p, call_id=call1["call_id"], method="password", password=u1_pw)
        with self.assertRaises(SmartLockError) as cm_bad_nonce:
            await self.lock_service.execute_remote_unlock(
                call_id=call1["call_id"],
                principal=u1_p,
                stepup_token=s_res2["stepup_token"],
                unlock_nonce="wrong-nonce-" + ("x" * 24),
            )
        self.assertEqual(cm_bad_nonce.exception.code, "NONCE_INVALID")

        # Valid unlock burns nonce
        s_res3 = self.lock_service.verify_stepup(u1_p, call_id=call1["call_id"], method="password", password=u1_pw)
        with patch.object(self.lock_service.ws_client, "send_ctrl_once", AsyncMock(return_value={"ok": True, "message_id": "m1"})):
            u_ok = await self.lock_service.execute_remote_unlock(
                call_id=call1["call_id"],
                principal=u1_p,
                stepup_token=s_res3["stepup_token"],
                unlock_nonce=call1["unlock_nonce"],
            )
            self.assertTrue(u_ok["ok"])
            self.assertIsNone(self.lock_service.store.get_doorbell_call(call1["call_id"])["unlock_nonce"])

        # Reusing same nonce on claimed call fails
        claimed2, code2, _ = self.lock_service.store.claim_call_for_unlock(
            call_id=call1["call_id"],
            expected_nonce=call1["unlock_nonce"],
            actor_id=u1_id,
            actor_name="u1",
        )
        self.assertFalse(claimed2)
        self.assertEqual(code2, "handled_by_other")
        await self.lock_service.stop()

    # ------------------------------------------------------------------
    # S10 & S11: Expired doorbell call & Dismissed doorbell call rejected
    # ------------------------------------------------------------------
    async def test_s10_s11_expired_and_dismissed_calls_rejected(self) -> None:
        uid, u_p, _, u_pw = await self._create_named_user("member", username="mem_s10", devices=["lock"])
        self._enable_triple_gate([uid])

        # S10: Expired call
        expired_call = self._seed_ringing_call(ttl_seconds=-5)
        with self.assertRaises(SmartLockError) as cm_exp:
            await self.lock_service.execute_remote_unlock(
                call_id=expired_call["call_id"],
                principal=u_p,
                stepup_token="a" * 32,
                unlock_nonce=expired_call["unlock_nonce"],
            )
        self.assertEqual(cm_exp.exception.code, "CALL_EXPIRED")

        # S11: Dismissed call
        dismissed_call = self._seed_ringing_call(ttl_seconds=60)
        self.lock_service.dismiss_call(dismissed_call["call_id"], actor_name="mem_s10")
        with self.assertRaises(SmartLockError) as cm_dis:
            await self.lock_service.execute_remote_unlock(
                call_id=dismissed_call["call_id"],
                principal=u_p,
                stepup_token="a" * 32,
                unlock_nonce=dismissed_call["unlock_nonce"],
            )
        self.assertEqual(cm_dis.exception.status_code, 409)

    # ------------------------------------------------------------------
    # S12: Multi-member concurrent unlock race -> strictly 1 succeeds, 1 handled_by_other, strictly 1 WS Ctrl
    # ------------------------------------------------------------------
    async def test_s12_concurrent_multi_member_unlock_race_single_winner(self) -> None:
        u1_id, u1_p, _, u1_pw = await self._create_named_user("member", username="racer_a", devices=["lock"])
        u2_id, u2_p, _, u2_pw = await self._create_named_user("member", username="racer_b", devices=["lock"])
        self._enable_triple_gate([u1_id, u2_id])
        call = self._seed_ringing_call(ttl_seconds=60)

        tok1 = self.lock_service.verify_stepup(u1_p, call_id=call["call_id"], method="password", password=u1_pw)["stepup_token"]
        tok2 = self.lock_service.verify_stepup(u2_p, call_id=call["call_id"], method="password", password=u2_pw)["stepup_token"]

        ctrl_calls = 0

        async def slow_send_ctrl(**kwargs):
            nonlocal ctrl_calls
            ctrl_calls += 1
            await asyncio.sleep(0.05)
            return {"ok": True, "message_id": "race-msg-1"}

        barrier = asyncio.Barrier(2)

        async def run_racer(principal, tok):
            await barrier.wait()
            try:
                res = await self.lock_service.execute_remote_unlock(
                    call_id=call["call_id"],
                    principal=principal,
                    stepup_token=tok,
                    unlock_nonce=call["unlock_nonce"],
                )
                return ("ok", res)
            except SmartLockError as exc:
                return ("err", exc.code)

        with patch.object(self.lock_service.ws_client, "send_ctrl_once", side_effect=slow_send_ctrl):
            outcomes = await asyncio.gather(run_racer(u1_p, tok1), run_racer(u2_p, tok2))

        winners = [o for o in outcomes if o[0] == "ok"]
        losers = [o for o in outcomes if o[0] == "err"]
        self.assertEqual(len(winners), 1)
        self.assertEqual(len(losers), 1)
        self.assertEqual(losers[0][1], "HANDLED_BY_OTHER")
        self.assertEqual(ctrl_calls, 1, "Strictly ONE WS Ctrl frame may ever be sent!")
        await self.lock_service.stop()

    # ------------------------------------------------------------------
    # S13: Cross-call cooldown blocks rapid consecutive unlock
    # ------------------------------------------------------------------
    async def test_s13_cross_call_cooldown_blocks_rapid_consecutive_unlock(self) -> None:
        uid, u_p, _, u_pw = await self._create_named_user("member", username="mem_s13", devices=["lock"])
        self._enable_triple_gate([uid], cooldown_seconds=30)

        call1 = self._seed_ringing_call(ttl_seconds=60)
        tok1 = self.lock_service.verify_stepup(u_p, call_id=call1["call_id"], method="password", password=u_pw)["stepup_token"]
        with patch.object(self.lock_service.ws_client, "send_ctrl_once", AsyncMock(return_value={"ok": True, "message_id": "cd-1"})):
            await self.lock_service.execute_remote_unlock(
                call_id=call1["call_id"], principal=u_p, stepup_token=tok1, unlock_nonce=call1["unlock_nonce"]
            )

        # Immediately open 2nd doorbell call -> cooldown_active (429)
        call2 = self._seed_ringing_call(ttl_seconds=60)
        with self.assertRaises(SmartLockError) as cm_cd:
            self.lock_service.begin_stepup(u_p, call_id=call2["call_id"], method="password")
        self.assertEqual(cm_cd.exception.code, "COOLDOWN_ACTIVE")
        self.assertEqual(cm_cd.exception.status_code, 429)
        await self.lock_service.stop()

    # ------------------------------------------------------------------
    # S14 & S15: WS epoch change blocks post-reconnect replay; boot_invalidate_calls blocks restart replay
    # ------------------------------------------------------------------
    async def test_s14_s15_ws_epoch_reconnect_and_server_restart_zero_replay(self) -> None:
        uid, u_p, _, u_pw = await self._create_named_user("member", username="mem_s14", devices=["lock"])
        self._enable_triple_gate([uid])

        # S14: WS reconnects -> new ws_epoch_id -> WS_EPOCH_CHANGED (409), zero Ctrl sent!
        call_ws = self._seed_ringing_call(ttl_seconds=60, ws_epoch="epoch-old-111")
        tok_ws = self.lock_service.verify_stepup(u_p, call_id=call_ws["call_id"], method="password", password=u_pw)["stepup_token"]
        self.lock_service.ws_client._ws_epoch_id = "epoch-new-222"
        send_mock = AsyncMock()
        with patch.object(self.lock_service.ws_client, "send_ctrl_once", send_mock):
            with self.assertRaises(SmartLockError) as cm_ep:
                await self.lock_service.execute_remote_unlock(
                    call_id=call_ws["call_id"],
                    principal=u_p,
                    stepup_token=tok_ws,
                    unlock_nonce=call_ws["unlock_nonce"],
                )
        self.assertEqual(cm_ep.exception.code, "WS_EPOCH_CHANGED")
        send_mock.assert_not_awaited()

        # S15: Server restart boot sweep -> boot_invalidate_calls marks pre-restart calls expired & clears nonce
        call_boot = self._seed_ringing_call(ttl_seconds=60, ws_epoch="epoch-new-222")
        restarted_svc = SmartLockService(data_dir=self.root, bus=container.event_bus)
        restarted_svc.ws_client.connected = True
        restarted_svc.ws_client._ws_epoch_id = "epoch-new-222"
        with patch.object(restarted_svc.ws_client, "start"), patch.object(restarted_svc, "_initial_sync_safe", AsyncMock()):
            await restarted_svc.start()
        boot_row = restarted_svc.store.get_doorbell_call(call_boot["call_id"])
        self.assertEqual(boot_row["state"], "expired")
        self.assertEqual(boot_row["resolution"], "server_restarted")
        self.assertIsNone(boot_row["unlock_nonce"])

        with self.assertRaises(SmartLockError) as cm_boot:
            await restarted_svc.execute_remote_unlock(
                call_id=call_boot["call_id"],
                principal=u_p,
                stepup_token="a" * 32,
                unlock_nonce=call_boot["unlock_nonce"],
            )
        self.assertEqual(cm_boot.exception.code, "CALL_EXPIRED")
        await restarted_svc.stop()

    # ------------------------------------------------------------------
    # S16, S17, S18: Cloud ErrorResponse (zero retry), CtrlResponse accepted vs EventNotify UNLOCKED
    #   (CRITICAL REMOTE_UNLOCK never falsely confirms!), and confirmation timeout -> unconfirmed
    # ------------------------------------------------------------------
    async def test_s16_s17_s18_cloud_error_honest_confirmation_and_timeout(self) -> None:
        uid, u_p, _, u_pw = await self._create_named_user("member", username="mem_s16", devices=["lock"])
        self._enable_triple_gate([uid])

        # S16: Cloud ErrorResponse (DEVICE_ERROR_PARAMS) -> failed, ZERO auto-retry
        call_err = self._seed_ringing_call(ttl_seconds=60)
        tok_err = self.lock_service.verify_stepup(u_p, call_id=call_err["call_id"], method="password", password=u_pw)["stepup_token"]
        err_mock = AsyncMock(return_value={"ok": False, "type": "ErrorResponse", "error_code": "DEVICE_ERROR_PARAMS"})
        with patch.object(self.lock_service.ws_client, "send_ctrl_once", err_mock):
            with self.assertRaises(SmartLockError) as cm_err:
                await self.lock_service.execute_remote_unlock(
                    call_id=call_err["call_id"],
                    principal=u_p,
                    stepup_token=tok_err,
                    unlock_nonce=call_err["unlock_nonce"],
                )
        self.assertEqual(cm_err.exception.code, "DEVICE_ERROR_PARAMS")
        err_mock.assert_awaited_once()
        self.assertEqual(self.lock_service.store.get_doorbell_call(call_err["call_id"])["state"], "failed")

        # S17: CtrlResponse -> accepted (confirmed=False); CRITICAL REMOTE_UNLOCK prompt does NOT confirm;
        #      genuine EventNotify UNLOCKED upgrades accepted -> unlocked_confirmed!
        call_ok = self._seed_ringing_call(ttl_seconds=60)
        tok_ok = self.lock_service.verify_stepup(u_p, call_id=call_ok["call_id"], method="password", password=u_pw)["stepup_token"]
        with patch.object(self.lock_service.ws_client, "send_ctrl_once", AsyncMock(return_value={"ok": True, "message_id": "m-acc"})):
            res_acc = await self.lock_service.execute_remote_unlock(
                call_id=call_ok["call_id"],
                principal=u_p,
                stepup_token=tok_ok,
                unlock_nonce=call_ok["unlock_nonce"],
            )
        self.assertTrue(res_acc["ok"])
        self.assertEqual(res_acc["state"], "accepted")
        self.assertIs(res_acc["confirmed"], False)

        # Feed CRITICAL REMOTE_UNLOCK (with lock_user present so normalized_type='lock_unlocked', yet level='CRITICAL')
        now = utc_now()
        await self.lock_service.ingest_event(
            device_id=self.device_id,
            raw_event={
                "id": "crit-prompt-1",
                "did": self.vendor_did,
                "name": "REMOTE_UNLOCK",
                "level": "CRITICAL",
                "created_at": iso_utc(now - timedelta(seconds=1)),
                "data": {"lock_user": {"id": 5, "type": "REMOTE"}},
            },
            is_backfill=False,
            received_at=now,
        )
        self.assertEqual(
            self.lock_service.store.get_doorbell_call(call_ok["call_id"])["state"],
            "accepted",
            "CRITICAL REMOTE_UNLOCK prompt MUST NEVER falsely confirm unlock!",
        )

        # Now feed genuine EventNotify UNLOCKED -> upgrades accepted -> unlocked_confirmed
        await self.lock_service.ingest_event(
            device_id=self.device_id,
            raw_event={
                "id": "real-unlock-confirm-1",
                "did": self.vendor_did,
                "name": "UNLOCKED",
                "level": "INFO",
                "created_at": iso_utc(now),
                "data": {"lock_user": {"id": 5, "type": "REMOTE"}},
            },
            is_backfill=False,
            received_at=now + timedelta(milliseconds=100),
        )
        self.assertEqual(
            self.lock_service.store.get_doorbell_call(call_ok["call_id"])["state"],
            "unlocked_confirmed",
        )

        # S18: Confirmation timeout upgrades accepted -> unconfirmed honestly
        call_to = self._seed_ringing_call(ttl_seconds=60)
        tok_to = self.lock_service.verify_stepup(u_p, call_id=call_to["call_id"], method="password", password=u_pw)["stepup_token"]
        orig_timeout = self.lock_service.UNLOCK_CONFIRM_TIMEOUT_SEC
        self.lock_service.UNLOCK_CONFIRM_TIMEOUT_SEC = 0.5
        try:
            with patch.object(self.lock_service.ws_client, "send_ctrl_once", AsyncMock(return_value={"ok": True, "message_id": "m-to"})):
                await self.lock_service.execute_remote_unlock(
                    call_id=call_to["call_id"],
                    principal=u_p,
                    stepup_token=tok_to,
                    unlock_nonce=call_to["unlock_nonce"],
                )
            await asyncio.sleep(0.7)
            row_to = self.lock_service.store.get_doorbell_call(call_to["call_id"])
            self.assertEqual(row_to["state"], "unconfirmed")
            self.assertEqual(row_to["unlock_failure_code"], "CONFIRMATION_TIMEOUT")
        finally:
            self.lock_service.UNLOCK_CONFIRM_TIMEOUT_SEC = orig_timeout
            await self.lock_service.stop()

    # ------------------------------------------------------------------
    # S19: Hash-chained audit log integrity + tamper detection + ZERO secret leaks (DB/logs/422)
    # ------------------------------------------------------------------
    async def test_s19_hash_chained_audit_tamper_detection_and_zero_secret_leaks(self) -> None:
        uid, u_p, u_hdr, u_pw = await self._create_named_user("super", username="audit_super")
        self._enable_triple_gate([uid], require_vendor_pin=True)
        call = self._seed_ringing_call(ttl_seconds=60)

        secret_pin = "849271"
        secret_mfa_tok = "VENDOR_MFA_SECURE_TOKEN_SUPERSECRET"
        stepup_res = await self.api(
            "POST",
            f"/api/lock/calls/{call['call_id']}/stepup/verify",
            payload={"method": "password", "password": u_pw},
            headers=u_hdr,
            status=200,
        )
        stepup_tok = stepup_res["stepup_token"]

        # Also test 422 masked validation on /api/lock/calls/.../unlock (zero secret echo)
        _, raw_422 = await self.request(
            "POST",
            f"/api/lock/calls/{call['call_id']}/unlock",
            payload={"stepup_token": "short", "unlock_nonce": "bad", "vendor_pin": secret_pin},
            headers=u_hdr,
            status=422,
        )
        self.assertNotIn(secret_pin, raw_422.decode("utf-8"))

        with self.assertLogs("smarthome", level=logging.DEBUG) as cap:
            logging.getLogger("smarthome.smart_lock.service").debug("audit-s19")
            with (
                patch.object(self.lock_service.client, "request_mfa_token", AsyncMock(return_value=secret_mfa_tok)),
                patch.object(self.lock_service.ws_client, "send_ctrl_once", AsyncMock(return_value={"ok": True, "message_id": "m-s19"})),
            ):
                await self.api(
                    "POST",
                    f"/api/lock/calls/{call['call_id']}/unlock",
                    payload={
                        "stepup_token": stepup_tok,
                        "unlock_nonce": call["unlock_nonce"],
                        "vendor_pin": secret_pin,
                    },
                    headers=u_hdr,
                    status=200,
                )

        # Verify chain_valid=True via API and store
        audit_resp = await self.api("GET", "/api/lock/audit", headers=u_hdr, status=200)
        self.assertTrue(audit_resp["chain_valid"])
        self.assertGreaterEqual(audit_resp["chain_checked"], 3)

        # Verify ZERO plaintext secrets in SQLite DB, API audit response, or logs
        conn = sqlite3.connect(self.lock_service.store.db_path)
        try:
            tables = ["lock_audit_log", "lock_stepup_tokens", "lock_doorbell_calls", "lock_events"]
            db_dump = json.dumps(
                {t: conn.execute(f"SELECT * FROM {t}").fetchall() for t in tables},
                ensure_ascii=False,
            )
        finally:
            conn.close()
        log_dump = "\n".join(cap.output)
        api_dump = json.dumps(audit_resp, ensure_ascii=False)
        for surface, blob in (("DB", db_dump), ("API", api_dump), ("LOGS", log_dump)):
            for forbidden in (u_pw, secret_pin, stepup_tok, call["unlock_nonce"], secret_mfa_tok):
                self.assertNotIn(forbidden, blob, f"Plaintext secret leaked into {surface}: {forbidden}")

        # Tamper with a single audit row in SQLite -> verify_audit_chain() detects tampering!
        conn = sqlite3.connect(self.lock_service.store.db_path)
        try:
            conn.execute("UPDATE lock_audit_log SET outcome = 'tampered' WHERE seq = 1")
            conn.commit()
        finally:
            conn.close()
        valid_after, _ = self.lock_service.store.verify_audit_chain()
        self.assertFalse(valid_after, "Hash-chained audit log MUST detect SQL tampering!")
        tampered_api = await self.api("GET", "/api/lock/audit", headers=u_hdr, status=200)
        self.assertFalse(tampered_api["chain_valid"])
        await self.lock_service.stop()

    # ------------------------------------------------------------------
    # S20: Full ASGI RBAC matrix for policy, grants, webauthn, stepup, unlock, audit
    # ------------------------------------------------------------------
    async def test_s20_full_asgi_rbac_matrix(self) -> None:
        super_id, _, super_hdr, super_pw = await self._create_named_user("super", username="rbac_super")
        mem_id, _, mem_hdr, mem_pw = await self._create_named_user("member", username="rbac_member", devices=["lock"])
        _, _, viewer_hdr, _ = await self._create_named_user("viewer", username="rbac_viewer", devices=["lock"])

        # Unauthenticated -> 401 across all endpoints
        for method, path, payload in (
            ("GET", "/api/lock/policy", None),
            ("PUT", "/api/lock/policy", {"remote_unlock_enabled": False}),
            ("GET", "/api/lock/grants", None),
            ("PUT", f"/api/lock/grants/{mem_id}", {"granted": True}),
            ("GET", "/api/lock/webauthn/credentials", None),
            ("GET", "/api/lock/audit", None),
        ):
            await self.request(method, path, payload=payload, headers={}, status=401)

        # Viewer (default permissions: device.view, data.read — NO lock.view!) -> 403 on all lock endpoints
        for method, path, payload in (
            ("GET", "/api/lock/policy", None),
            ("PUT", "/api/lock/policy", {"remote_unlock_enabled": False}),
            ("GET", "/api/lock/grants", None),
            ("GET", "/api/lock/webauthn/credentials", None),
            ("GET", "/api/lock/audit", None),
        ):
            await self.request(method, path, payload=payload, headers=viewer_hdr, status=403)

        # Member (has lock.view + "lock" scope):
        # - Allowed: GET /policy (200), GET /webauthn/credentials (200), POST /webauthn/register/begin (200)
        # - Denied: PUT /policy (403), GET /grants (403), PUT /grants/{id} (403), GET /audit (403)
        await self.api("GET", "/api/lock/policy", headers=mem_hdr, status=200)
        await self.api("GET", "/api/lock/webauthn/credentials", headers=mem_hdr, status=200)
        await self.api("POST", "/api/lock/webauthn/register/begin", payload={"label": "MemPhone"}, headers=mem_hdr, status=200)
        await self.request("PUT", "/api/lock/policy", payload={"remote_unlock_enabled": True}, headers=mem_hdr, status=403)
        await self.request("GET", "/api/lock/grants", headers=mem_hdr, status=403)
        await self.request("PUT", f"/api/lock/grants/{mem_id}", payload={"granted": True}, headers=mem_hdr, status=403)
        await self.request("GET", "/api/lock/audit", headers=mem_hdr, status=403)

        # Super:
        # - Allowed: PUT /policy, GET /grants (lists real admin_users!), PUT /grants/{mem_id}, GET /audit
        await self.api(
            "PUT",
            "/api/lock/policy",
            payload={"remote_unlock_enabled": True, "hardware_verified": True, "require_vendor_pin": False},
            headers=super_hdr,
            status=200,
        )
        grants_list = await self.api("GET", "/api/lock/grants", headers=super_hdr, status=200)
        listed_usernames = {u["username"] for u in grants_list["items"]}
        self.assertIn("rbac_member", listed_usernames, "GET /api/lock/grants must include SmartHome admin_users!")
        await self.api("PUT", f"/api/lock/grants/{mem_id}", payload={"granted": True}, headers=super_hdr, status=200)
        await self.api("GET", "/api/lock/audit", headers=super_hdr, status=200)

        # Granted member can now complete step-up + remote unlock on active call
        call = self._seed_ringing_call(ttl_seconds=60)
        st = await self.api(
            "POST",
            f"/api/lock/calls/{call['call_id']}/stepup/verify",
            payload={"method": "password", "password": mem_pw},
            headers=mem_hdr,
            status=200,
        )
        with patch.object(self.lock_service.ws_client, "send_ctrl_once", AsyncMock(return_value={"ok": True, "message_id": "m-rbac"})):
            u_res = await self.api(
                "POST",
                f"/api/lock/calls/{call['call_id']}/unlock",
                payload={"stepup_token": st["stepup_token"], "unlock_nonce": call["unlock_nonce"]},
                headers=mem_hdr,
                status=200,
            )
            self.assertTrue(u_res["ok"])
            self.assertEqual(u_res["state"], "accepted")
            self.assertIs(u_res["confirmed"], False)
        await self.lock_service.stop()


if __name__ == "__main__":
    unittest.main()
