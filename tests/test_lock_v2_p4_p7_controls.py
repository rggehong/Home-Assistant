"""LOCK-V2-P4/P5/P6/P7 tests: device settings, temporary passwords, active snapshot, federal users & alias sync."""
from __future__ import annotations

import asyncio
import json
import os
import pathlib
import tempfile
import unittest
from datetime import timedelta
from unittest.mock import AsyncMock, patch

import tests._env  # noqa: F401
from tests._t05_asgi import RouteCase
from app.core import auth
from app.core.container import container
from app.domain.events import EventBus
from app.smart_lock.client import (
    KiwiotReadOnlyClient,
    _assert_authorized_write_request,
    build_selfview_ctrl_payload,
)
from app.smart_lock.models import (
    ConnectionState,
    SmartLockError,
    iso_utc,
    parse_device_abilities,
    parse_device_info,
    stable_device_id,
    utc_now,
)
from app.smart_lock.passcodes import (
    build_genpcd_payload,
    build_usrmng_payload,
    mask_passcode,
    supports_temp_passwords,
)
from app.smart_lock.service import SmartLockService
from app.smart_lock.settings_codec import (
    build_device_settings_view,
    build_setting_ctrl_payload,
    is_security_lowering_change,
)


class LockV2P4ToP7UnitTests(unittest.TestCase):
    def test_real_dechuan_device_info_and_abilities_parsing(self) -> None:
        raw_info = {"pk": "100200001604", "type": "LOCK", "model": "4", "hVer": 49, "sVer": 16, "sVerOTA": 23}
        info = parse_device_info(raw_info)
        self.assertEqual(info["firmware_version"], "v16 (HW 49)")
        self.assertEqual(info["model"], "4")
        self.assertEqual(info["sanitized_info"]["sVerOTA"], 23)

        raw_ab = {
            "DECHUAN_DID": {
                "2063": {},
                "2065": 1,
                "2069": {},
                "3085": {},
                "4102": {},
                "4103": 58,
                "4105": {},
                "4361": {},
                "4362": {},
                "4364": 1,
                "4366": {},
                "4615": 16777216,
                "4620": 1106874916,
                "4621": 1123243270,
                "4622": 156310115,
            }
        }
        parsed = parse_device_abilities(raw_ab, "DECHUAN_DID")
        self.assertIsNone(parsed["battery_pct"])
        self.assertEqual(parsed["wifi_rssi"], 58)
        self.assertEqual(parsed["cmrfunc_mask"], 1)
        self.assertEqual(parsed["lowpwr_mask"], 16777216)
        self.assertTrue(parsed["supports_peephole_snapshot"])
        self.assertIn("4105", parsed["sanitized_abilities"])
        self.assertIn("3085", parsed["sanitized_abilities"])
        self.assertEqual(parsed["decoded_abilities"]["camera_func_mask"], 1)

        # Settings view marks 4105 (human_detect_distance) & 3085 (video_resolution) supported,
        # while unadvertised settings (e.g. volume 4108) are honestly marked supported=False
        dev_dict = {"abilities": parsed["sanitized_abilities"], "lkset_mask": None}
        view = {item["key"]: item for item in build_device_settings_view(dev_dict)}
        self.assertTrue(view["human_detect_distance"]["supported"])
        self.assertTrue(view["video_resolution"]["supported"])
        self.assertFalse(view["volume"]["supported"])
        self.assertTrue(bool(view["volume"]["unsupported_reason"]))

    def test_settings_payload_builder_and_security_downgrade_detection(self) -> None:
        raw_1002, opcode, stored = build_setting_ctrl_payload("100200001604", "volume", 2)
        self.assertEqual(opcode, 4108)
        self.assertEqual(stored, 67)
        # Wrapped in CMD_CMDCACHE (0x1606)
        self.assertEqual(raw_1002[:2], b"\x16\x06")

        raw_legacy, opcode2, stored2 = build_setting_ctrl_payload("200100000001", "tamper_alarm", True)
        self.assertEqual(opcode2, 2071)
        self.assertEqual(stored2, 1)
        self.assertEqual(raw_legacy[:2], b"\x08\x17")

        self.assertTrue(is_security_lowering_change("tamper_alarm", False))
        self.assertTrue(is_security_lowering_change("two_factor", 0))
        self.assertTrue(is_security_lowering_change("away_guard", False))
        self.assertTrue(is_security_lowering_change("door_unclosed_alert", 0))
        self.assertTrue(is_security_lowering_change("delay_auto_lock", 0))
        self.assertFalse(is_security_lowering_change("tamper_alarm", True))
        self.assertFalse(is_security_lowering_change("volume", 0))

    def test_passcode_masking_and_payloads_and_write_allowlist(self) -> None:
        self.assertEqual(mask_passcode("123489"), "****89")
        self.assertEqual(mask_passcode("99"), "****")

        gp = build_genpcd_payload("100200001604", passcode_type="one_time", pin="123489", slot_id=2)
        self.assertEqual(gp[:2], b"\x16\x06")
        um = build_usrmng_payload("100200001604", action=1, user_type=9, slot_id=2, pin="123489")
        self.assertEqual(um[:2], b"\x16\x06")

        sv = build_selfview_ctrl_payload("uid_abc123")
        self.assertEqual(sv[:2], b"\x14\x0e")

        # Write allowlist ONLY permits PUT /api/locks/{did}/users/{type}/{number}/alias
        _assert_authorized_write_request("PUT", "/api/locks/d123/users/FACE/1/alias")
        for bad_m, bad_p in (
            ("POST", "/api/locks/d123/users/FACE/1/alias"),
            ("DELETE", "/api/locks/d123/users/FACE/1"),
            ("PUT", "/api/locks/d123/unlock"),
        ):
            with self.assertRaises(SmartLockError):
                _assert_authorized_write_request(bad_m, bad_p)

        ok, _ = supports_temp_passwords({"abilities": {"4361": {}}, "ulkway_mask": None})
        self.assertTrue(ok)
        ok_no, reason = supports_temp_passwords({"abilities": {}, "ulkway_mask": 0})
        self.assertFalse(ok_no)
        self.assertTrue(bool(reason))


class LockV2P4ToP7HttpTests(RouteCase):
    async def asyncSetUp(self) -> None:
        await super().asyncSetUp()
        self._tmp = tempfile.TemporaryDirectory(prefix="lock_v2_p4_p7_")
        self.addCleanup(self._tmp.cleanup)
        self.lock_service = SmartLockService(data_dir=pathlib.Path(self._tmp.name), bus=EventBus())
        self.vdid = "DECHUAN_REAL_DID_99"
        self.dev_id = stable_device_id(self.vdid)
        self.lock_service.store.upsert_device(
            device_id=self.dev_id,
            vendor_did=self.vdid,
            group_id="gid_home_1",
            group_name="我家",
            name="德川",
            product_id="65316",
            product_key="100200001604",
            verify_flag=True,
            connection_state=ConnectionState.SLEEPING.value,
        )
        # Seed realistic capabilities (tamper_alarm bit 10, volume bit 1, CMRFUNC=1, ULKWAY={})
        self.lock_service.store.update_device_abilities(
            self.dev_id,
            wifi_rssi=58,
            lkset_mask=(1 << 1) | (1 << 10) | (1 << 14),
            abilities={"4103": 58, "4361": {}, "4364": 1, "4105": {}, "3085": {}, "2071": 1},
        )
        self.lock_service.store.upsert_users(
            self.dev_id,
            [
                {"auth_method": "FACE", "user_slot_id": "1", "vendor_alias": "F1", "federal_user_id": "fed_1"},
                {"auth_method": "PASSWORD", "user_slot_id": "2", "vendor_alias": "P2", "federal_user_id": "fed_1"},
                {"auth_method": "CARD", "user_slot_id": "3", "vendor_alias": "C3"},
            ],
        )
        self.lock_service.store.upsert_federal_users(self.dev_id, [{"id": "fed_1", "alias": "爸爸"}])
        self.lock_service._vault.save(
            {
                "identifier": "+8613800138000",
                "credential": "pw",
                "access_token": "tok_v2",
                "expires_at": 9999999999,
                "master_uid": "master_uid_001",
            }
        )
        self.enterContext(patch.object(container, "smart_lock", self.lock_service))

    async def asyncTearDown(self) -> None:
        await self.lock_service.stop()
        await super().asyncTearDown()

    async def _legacy_cookie_headers(self, pw: str) -> dict[str, str]:
        hdrs_resp, _ = await self.request("POST", "/api/auth/login", {"password": pw}, headers={})
        cookie_val = hdrs_resp["set-cookie"].split(";", 1)[0]
        return {"Cookie": cookie_val, "Sec-Fetch-Site": "same-origin"}

    async def test_p4_settings_read_write_and_security_downgrade_gate(self) -> None:
        admin_pw = "AdminV2P4Pass!2027"
        with patch.dict(os.environ, {"SMARTHOME_WEB_PASSWORD": admin_pw}), patch.dict(auth.login_failures, clear=True):
            hdr = await self._legacy_cookie_headers(admin_pw)

            # GET settings
            res = await self.api("GET", f"/api/lock/devices/{self.dev_id}/settings", headers=hdr, status=200)
            by_key = {i["key"]: i for i in res["items"]}
            self.assertTrue(by_key["volume"]["supported"])
            self.assertTrue(by_key["tamper_alarm"]["supported"])
            self.assertFalse(by_key["child_lock"]["supported"])

            # Static API token rejected on PUT settings
            await self.request(
                "PUT",
                f"/api/lock/devices/{self.dev_id}/settings",
                payload={"key": "volume", "value": 2},
                headers={"X-Api-Token": self.api_headers["X-Api-Token"]},
                status=403,
            )

            # Unsupported setting -> 400
            await self.request(
                "PUT",
                f"/api/lock/devices/{self.dev_id}/settings",
                payload={"key": "child_lock", "value": True},
                headers=hdr,
                status=400,
            )

            # Security-lowering change without confirm -> 400
            await self.request(
                "PUT",
                f"/api/lock/devices/{self.dev_id}/settings",
                payload={"key": "tamper_alarm", "value": False},
                headers=hdr,
                status=400,
            )

            # Security-lowering change with confirm but wrong password -> 401
            await self.request(
                "PUT",
                f"/api/lock/devices/{self.dev_id}/settings",
                payload={
                    "key": "tamper_alarm",
                    "value": False,
                    "confirm_security_downgrade": True,
                    "account_password": "wrong",
                },
                headers=hdr,
                status=401,
            )

            # Security-lowering change with confirm + valid password -> 200
            self.lock_service.ws_client.connected = True
            self.lock_service.ws_client._ws_epoch_id = "ep_set_1"
            with patch.object(
                self.lock_service.ws_client,
                "send_ctrl_once",
                new=AsyncMock(return_value={"ok": True, "type": "CtrlResponse", "payload": {}}),
            ) as mock_ctrl:
                ok_res = await self.api(
                    "PUT",
                    f"/api/lock/devices/{self.dev_id}/settings",
                    payload={
                        "key": "tamper_alarm",
                        "value": False,
                        "confirm_security_downgrade": True,
                        "account_password": admin_pw,
                    },
                    headers=hdr,
                    status=200,
                )
                self.assertTrue(ok_res["ok"])
                self.assertTrue(ok_res["security_downgrade"])
                mock_ctrl.assert_awaited_once()

    async def test_p5_temp_passwords_lifecycle_and_zero_plaintext_persistence(self) -> None:
        admin_pw = "AdminV2P5Pass!2027"
        with patch.dict(os.environ, {"SMARTHOME_WEB_PASSWORD": admin_pw}), patch.dict(auth.login_failures, clear=True):
            hdr = await self._legacy_cookie_headers(admin_pw)

            self.lock_service.ws_client.connected = True
            self.lock_service.ws_client._ws_epoch_id = "ep_pw_1"
            with patch.object(
                self.lock_service.ws_client,
                "send_ctrl_once",
                new=AsyncMock(return_value={"ok": True, "type": "CtrlResponse", "payload": {}}),
            ):
                resp_hdrs, raw_created = await self.request(
                    "POST",
                    f"/api/lock/devices/{self.dev_id}/temp-passwords",
                    payload={"passcode_type": "one_time", "label": "保洁阿姨", "pin": "246819"},
                    headers=hdr,
                    status=200,
                )
            created = json.loads(raw_created.decode("utf-8"))
            self.assertIn("no-store", resp_hdrs.get("cache-control", ""))
            self.assertEqual(created["one_time_pin_preview"], "246819")
            self.assertEqual(created["item"]["masked_pin"], "****19")
            self.assertEqual(created["item"]["status"], "active")
            pid = created["item"]["passcode_id"]

            # Verify ZERO plaintext PIN stored in SQLite or returned by GET
            listed = await self.api("GET", f"/api/lock/devices/{self.dev_id}/temp-passwords", headers=hdr, status=200)
            self.assertNotIn("246819", json.dumps(listed))
            self.assertEqual(listed["items"][0]["masked_pin"], "****19")

            # Verify audit log also contains ZERO plaintext PIN
            audits = self.lock_service.list_audit_log(limit=10)
            self.assertNotIn("246819", json.dumps(audits))

            # Revoke temp password
            with patch.object(
                self.lock_service.ws_client,
                "send_ctrl_once",
                new=AsyncMock(return_value={"ok": True, "type": "CtrlResponse", "payload": {}}),
            ):
                rev = await self.api(
                    "DELETE",
                    f"/api/lock/devices/{self.dev_id}/temp-passwords/{pid}",
                    headers=hdr,
                    status=200,
                )
            self.assertTrue(rev["cloud_revoked"])
            self.assertEqual(rev["item"]["status"], "revoked")

    async def test_p6_active_snapshot_ready_and_30s_cooldown(self) -> None:
        admin_pw = "AdminV2P6Pass!2027"
        with patch.dict(os.environ, {"SMARTHOME_WEB_PASSWORD": admin_pw}), patch.dict(auth.login_failures, clear=True):
            hdr = await self._legacy_cookie_headers(admin_pw)

            self.lock_service.ws_client.connected = True
            self.lock_service.ws_client._ws_epoch_id = "ep_snap_1"

            async def _fake_ctrl(**kwargs):
                asyncio.get_running_loop().call_soon(
                    lambda: self.lock_service._resolve_snapshot_waiters(
                        self.dev_id,
                        {
                            "media_id": "m_snap_01",
                            "url": "/api/lock/media/m_snap_01",
                            "thumb_url": "/api/lock/media/m_snap_01?thumb=1",
                            "captured_at": iso_utc(),
                        },
                    )
                )
                return {"ok": True, "type": "CtrlResponse", "payload": {}}

            with patch.object(self.lock_service.ws_client, "send_ctrl_once", new=AsyncMock(side_effect=_fake_ctrl)):
                snap_res = await self.api("POST", f"/api/lock/devices/{self.dev_id}/snapshot", headers=hdr, status=200)
            self.assertEqual(snap_res["status"], "ready")
            self.assertEqual(snap_res["media_id"], "m_snap_01")

            # Immediate second trigger blocked by 30s battery-protection cooldown (429)
            await self.request("POST", f"/api/lock/devices/{self.dev_id}/snapshot", headers=hdr, status=429)

    async def test_p7_members_grouping_ringtones_and_cloud_alias_sync(self) -> None:
        admin_pw = "AdminV2P7Pass!2027"
        with patch.dict(os.environ, {"SMARTHOME_WEB_PASSWORD": admin_pw}), patch.dict(auth.login_failures, clear=True):
            hdr = await self._legacy_cookie_headers(admin_pw)

            with patch.object(
                self.lock_service.client,
                "get_group_memberships",
                new=AsyncMock(return_value=[{"id": "m1", "role": "owner", "phone": "+8613800138000"}]),
            ):
                mem = await self.api("GET", f"/api/lock/devices/{self.dev_id}/members", headers=hdr, status=200)
            self.assertEqual(len(mem["federal_users"]), 1)
            self.assertEqual(mem["federal_users"][0]["alias"], "爸爸")
            self.assertEqual(len(mem["federal_users"][0]["credentials"]), 2)
            self.assertEqual(len(mem["ungrouped_users"]), 1)
            self.assertNotIn("13800138000", json.dumps(mem))

            with patch.object(
                self.lock_service.client,
                "get_device_ringtones",
                new=AsyncMock(return_value=[{"id": "r1", "name": "清脆门铃"}]),
            ):
                rings = await self.api("GET", f"/api/lock/devices/{self.dev_id}/ringtones", headers=hdr, status=200)
            self.assertEqual(rings["count"], 1)

            with patch.object(
                self.lock_service.client,
                "update_lock_user_alias",
                new=AsyncMock(return_value=True),
            ) as mock_alias:
                synced = await self.api(
                    "POST",
                    f"/api/lock/devices/{self.dev_id}/users/FACE/1/sync-alias",
                    payload={"alias": "老爸刷脸"},
                    headers=hdr,
                    status=200,
                )
            self.assertTrue(synced["ok"])
            self.assertEqual(synced["synced_alias"], "老爸刷脸")
            self.assertEqual(synced["user"]["vendor_alias"], "老爸刷脸")
            mock_alias.assert_awaited_once()


if __name__ == "__main__":
    unittest.main()
