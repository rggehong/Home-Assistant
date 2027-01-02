"""LOCK-V2-P2 unit & ASGI tests: legacy interactive cookie session, WS RPC abilities/info, and dynamic control_mode."""
from __future__ import annotations

import asyncio
import json
import os
import pathlib
import secrets
import tempfile
import unittest
from datetime import timedelta
from unittest.mock import AsyncMock, patch

import tests._env  # noqa: F401
from tests._t05_asgi import RouteCase
from app.core import auth
from app.core.container import container
from app.domain.events import EventBus
from app.domain.models import ActionCommand
from app.smart_lock.adapter import SmartLockAdapter
from app.smart_lock.models import (
    ConnectionState,
    compute_control_mode,
    decode_lkset_features,
    iso_utc,
    parse_device_abilities,
    parse_device_info,
    stable_device_id,
    utc_now,
)
from app.smart_lock.service import SmartLockService
from app.smart_lock.ws_client import KiwiotWebSocketClient


class LockV2P2ModelsAndRpcTests(unittest.IsolatedAsyncioTestCase):
    def test_parse_device_abilities_multiple_shapes_and_lkset(self) -> None:
        did = "VENDOR_DID_65316"
        mask = (1 << 1) | (1 << 8) | (1 << 14) | (1 << 15)
        raw_map = {
            did: {
                "ability": {
                    "4102": {"status": 85},
                    "4106": {"status": 120},  # clamped to 100
                    "4103": {"status": -52},
                    "4618": {"status": mask},
                    "4361": {"status": 7},
                }
            }
        }
        parsed = parse_device_abilities(raw_map, did)
        self.assertEqual(parsed["battery_pct"], 85)
        self.assertEqual(parsed["battery_peephole_pct"], 100)
        self.assertEqual(parsed["wifi_rssi"], -52)
        self.assertEqual(parsed["lkset_mask"], mask)
        self.assertEqual(parsed["ulkway_mask"], 7)
        self.assertTrue(parsed["supports_door_sensor"])
        self.assertEqual(
            parsed["lkset_features"],
            ["volume", "delay_auto_lock", "door_unclosed_alert", "smart_mute"],
        )

        # List-of-devices with attrs array, no door sensor bit
        raw_list = {
            "devices": [
                {
                    "did": did,
                    "attrs": [
                        {"id": 4102, "value": 18},
                        {"code": "4103", "val": "-67"},
                        {"cmd": 4618, "status": (1 << 0) | (1 << 10)},
                    ],
                }
            ]
        }
        parsed2 = parse_device_abilities(raw_list, did)
        self.assertEqual(parsed2["battery_pct"], 18)
        self.assertIsNone(parsed2["battery_peephole_pct"])
        self.assertEqual(parsed2["wifi_rssi"], -67)
        self.assertFalse(parsed2["supports_door_sensor"])
        self.assertEqual(parsed2["lkset_features"], ["child_lock", "tamper_alarm"])
        self.assertEqual(decode_lkset_features(None), [])

    def test_parse_device_info_and_control_mode(self) -> None:
        info = parse_device_info(
            {
                "info": {
                    "fw_version": "2.4.18",
                    "product_model": "德川-K20",
                    "access_token": "SECRET_TOK_1234",
                }
            }
        )
        self.assertEqual(info["firmware_version"], "2.4.18")
        self.assertEqual(info["model"], "德川-K20")
        self.assertNotIn("SECRET_TOK_1234", json.dumps(info["sanitized_info"]))

        self.assertEqual(compute_control_mode({"remote_unlock_enabled": False, "hardware_verified": False}), ("monitor_only", True))
        self.assertEqual(compute_control_mode({"remote_unlock_enabled": True, "hardware_verified": False}), ("remote_unlock_ready", False))
        self.assertEqual(compute_control_mode({"remote_unlock_enabled": False, "hardware_verified": True}), ("monitor_only", True))
        self.assertEqual(compute_control_mode({"remote_unlock_enabled": True, "hardware_verified": True}), ("remote_unlock_ready", False))

    async def test_ws_rpc_correlation_error_and_disconnect(self) -> None:
        ws_client = KiwiotWebSocketClient(
            token_provider=AsyncMock(return_value="tok"),
            on_event=AsyncMock(),
        )
        # Disconnected returns {} cleanly
        self.assertEqual(await ws_client.get_devices_ability(["did1"]), {})
        self.assertEqual(await ws_client.get_device_info("did1"), {})

        sent_frames: list[dict] = []

        class _FakeWs:
            closed = False

            async def send_json(self, frame: dict) -> None:
                sent_frames.append(frame)
                hdr = frame["header"]
                mid = hdr["messageId"]
                name = hdr["name"]
                if name == "GetDevicesAbility":
                    resp = {
                        "header": {"namespace": "Iot.Device", "name": "GetDevicesAbilityResponse", "messageId": mid},
                        "payload": {"did1": {"4102": {"status": 76}, "4103": {"status": -48}}},
                    }
                    asyncio.get_running_loop().call_soon(
                        lambda: asyncio.create_task(ws_client.handle_text_frame(json.dumps(resp)))
                    )
                elif name == "GetDeviceInfo":
                    resp = {
                        "header": {"namespace": "Iot.Device", "name": "ErrorResponse", "messageId": mid},
                        "payload": {"errorCode": "FORBIDDEN"},
                    }
                    asyncio.get_running_loop().call_soon(
                        lambda: asyncio.create_task(ws_client.handle_text_frame(json.dumps(resp)))
                    )

        ws_client._active_ws = _FakeWs()  # type: ignore[assignment]
        ws_client.connected = True

        ab_res = await ws_client.get_devices_ability(["did1"], timeout_s=2.0)
        self.assertEqual(ab_res["did1"]["4102"]["status"], 76)

        err_res = await ws_client.get_device_info("did1", timeout_s=2.0)
        self.assertEqual(err_res, {})

        # Pending RPC resolves to {} cleanly on disconnect
        class _SilentWs:
            closed = False

            async def send_json(self, frame: dict) -> None:
                sent_frames.append(frame)

        ws_client._active_ws = _SilentWs()  # type: ignore[assignment]
        task = asyncio.create_task(ws_client.get_device_info("did1", timeout_s=5.0))
        await asyncio.sleep(0.02)
        ws_client._set_connected(False)
        self.assertEqual(await task, {})

    async def test_service_ability_refresh_low_battery_event_and_dynamic_control_mode(self) -> None:
        with tempfile.TemporaryDirectory(prefix="lock_v2_p2_svc_") as td:
            bus = EventBus()
            published = []

            async def _on_event(ev):
                published.append(ev)

            bus.subscribe("*", _on_event)
            svc = SmartLockService(data_dir=pathlib.Path(td), bus=bus)
            adapter = SmartLockAdapter(svc)
            vdid = "REAL_DID_DECHUAN"
            dev_id = stable_device_id(vdid)
            svc.store.upsert_device(
                device_id=dev_id,
                vendor_did=vdid,
                group_id="g1",
                group_name="我家",
                name="德川",
                connection_state=ConnectionState.SLEEPING.value,
            )

            svc.ws_client.connected = True
            lkset_mask = (1 << 1) | (1 << 13) | (1 << 14)
            with patch.object(
                svc.ws_client,
                "get_devices_ability",
                new=AsyncMock(
                    return_value={
                        vdid: {
                            "4102": {"status": 15},
                            "4106": {"status": 62},
                            "4103": {"status": -58},
                            "4618": {"status": lkset_mask},
                            "4361": {"status": 5},
                        }
                    }
                ),
            ), patch.object(
                svc.ws_client,
                "get_device_info",
                new=AsyncMock(return_value={"fw_version": "3.1.0", "model": "DC-Pro"}),
            ):
                res = await svc.refresh_device_abilities()
                self.assertTrue(res["ok"])
                self.assertEqual(res["updated"], 1)
                # Repeat refresh should NOT duplicate lock.battery_low
                await svc.refresh_device_abilities()

            low_events = [e for e in published if e.event_type == "lock.battery_low"]
            self.assertEqual(len(low_events), 1)
            self.assertEqual(low_events[0].payload["battery_pct"], 15)

            detail = svc.get_device_detail(dev_id)
            self.assertEqual(detail["battery_pct"], 15)
            self.assertEqual(detail["battery_peephole_pct"], 62)
            self.assertEqual(detail["wifi_rssi"], -58)
            self.assertEqual(detail["firmware_version"], "3.1.0")
            self.assertEqual(detail["model"], "DC-Pro")
            self.assertEqual(detail["lkset_mask"], lkset_mask)
            self.assertEqual(detail["ulkway_mask"], 5)
            self.assertTrue(detail["supports_door_sensor"])
            self.assertEqual(detail["lkset_features"], ["volume", "wandering_alert", "door_unclosed_alert"])
            self.assertEqual(detail["control_mode"], "monitor_only")
            self.assertTrue(detail["read_only"])
            self.assertTrue(detail["executor_read_only"])

            # Single home-first switch: monitor_only -> remote_unlock_ready (no hardware_verified gate)
            svc.store.update_unlock_policy(remote_unlock_enabled=True, hardware_verified=False, updated_by="qa")
            snap1 = svc.status_snapshot()
            self.assertEqual(snap1["control_mode"], "remote_unlock_ready")
            self.assertFalse(snap1["read_only"])
            self.assertTrue(snap1["executor_read_only"])
            self.assertEqual(snap1["devices"][0]["control_mode"], "remote_unlock_ready")
            self.assertFalse(snap1["devices"][0]["read_only"])

            svc.store.update_unlock_policy(remote_unlock_enabled=False, hardware_verified=True, updated_by="qa")
            snap_off = svc.status_snapshot()
            self.assertEqual(snap_off["control_mode"], "monitor_only")
            self.assertTrue(snap_off["read_only"])

            svc.store.update_unlock_policy(remote_unlock_enabled=True, hardware_verified=True, updated_by="qa")
            snap2 = svc.status_snapshot()
            self.assertEqual(snap2["control_mode"], "remote_unlock_ready")
            self.assertFalse(snap2["read_only"])
            self.assertTrue(snap2["executor_read_only"])
            self.assertEqual(snap2["devices"][0]["control_mode"], "remote_unlock_ready")
            self.assertFalse(snap2["devices"][0]["read_only"])

            # Adapter reflects dynamic mode while execute() stays permanently READ_ONLY
            ad_snap = await adapter.read_state(dev_id)
            self.assertEqual(ad_snap.cached["control_mode"], "remote_unlock_ready")
            self.assertFalse(ad_snap.cached["read_only"])
            self.assertTrue(ad_snap.cached["executor_read_only"])
            exec_res = await adapter.execute(ActionCommand(device_id=dev_id, action_type="custom", property="unlock", value=True))
            self.assertFalse(exec_res.ok)
            self.assertEqual(exec_res.code, "READ_ONLY")
            await svc.stop()


class LockV2P2LegacyCookieSessionTests(RouteCase):
    async def asyncSetUp(self) -> None:
        await super().asyncSetUp()
        self._tmp = tempfile.TemporaryDirectory(prefix="lock_v2_p2_http_")
        self.addCleanup(self._tmp.cleanup)
        self.lock_service = SmartLockService(data_dir=pathlib.Path(self._tmp.name), bus=EventBus())
        self.dev_id = stable_device_id("LEGACY_TEST_DID_01")
        self.lock_service.store.upsert_device(
            device_id=self.dev_id,
            vendor_did="LEGACY_TEST_DID_01",
            group_id="g1",
            group_name="我家",
            name="德川",
            connection_state=ConnectionState.SLEEPING.value,
        )
        self.enterContext(patch.object(container, "smart_lock", self.lock_service))

    async def asyncTearDown(self) -> None:
        await self.lock_service.stop()
        await super().asyncTearDown()

    def _seed_ringing_call(self) -> dict:
        now = utc_now()
        return self.lock_service.store.create_doorbell_call(
            call_id=secrets.token_hex(12),
            device_id=self.dev_id,
            device_name="德川",
            event_id="1",
            state="ringing",
            triggered_at=iso_utc(now),
            expires_at=iso_utc(now + timedelta(seconds=60)),
            ws_epoch_id="epoch_legacy_1",
            unlock_nonce=secrets.token_urlsafe(32),
        )

    async def test_legacy_cookie_session_policy_grants_and_stepup(self) -> None:
        admin_pw = "AdminSinglePass!2027"
        with patch.dict(os.environ, {"SMARTHOME_WEB_PASSWORD": admin_pw}), patch.dict(auth.login_failures, clear=True):
            hdrs_resp, _ = await self.request("POST", "/api/auth/login", {"password": admin_pw}, headers={})
            cookie_val = hdrs_resp["set-cookie"].split(";", 1)[0]
            legacy_hdr = {"Cookie": cookie_val, "Sec-Fetch-Site": "same-origin"}

            # 1) Static X-Api-Token & Bearer STILL strictly return 403 (even combined with legacy cookie!)
            tok = self.api_headers["X-Api-Token"]
            for bad_hdr in (
                {"X-Api-Token": tok},
                {"Authorization": f"Bearer {tok}"},
                {**legacy_hdr, "X-Api-Token": tok},
                {**legacy_hdr, "Authorization": f"Bearer {tok}"},
            ):
                await self.request("GET", "/api/lock/grants", headers=bad_hdr, status=403)
                await self.request("PUT", "/api/lock/policy", payload={"remote_unlock_enabled": True}, headers=bad_hdr, status=403)

            # 2) Legacy interactive cookie CAN access GET /api/lock/grants and sees clean auto-granted legacy entry
            grants_res = await self.api("GET", "/api/lock/grants", headers=legacy_hdr, status=200)
            legacy_rows = [r for r in grants_res["items"] if r["principal_id"] == "legacy"]
            self.assertEqual(len(legacy_rows), 1)
            self.assertEqual(legacy_rows[0]["username"], "admin")
            self.assertEqual(legacy_rows[0]["display_name"], "家庭管理员（单密码会话）")
            self.assertEqual(legacy_rows[0]["role"], "super")
            self.assertTrue(legacy_rows[0]["granted"])
            self.assertTrue(legacy_rows[0]["auto_granted"])

            # 3) Legacy cookie enables single remote_unlock_enabled switch (no hardware_verified or explicit grant needed!)
            pol = await self.api(
                "PUT",
                "/api/lock/policy",
                payload={"remote_unlock_enabled": True},
                headers=legacy_hdr,
                status=200,
            )
            self.assertTrue(pol["policy"]["remote_unlock_enabled"])
            self.assertFalse(pol["policy"]["hardware_verified"])

            # 4) Family admin (legacy) is immediately eligible for step-up on an active ringing call
            call = self._seed_ringing_call()
            cid = call["call_id"]
            begin = await self.api(
                "POST",
                f"/api/lock/calls/{cid}/stepup/begin",
                payload={"method": "password"},
                headers=legacy_hdr,
                status=200,
            )
            self.assertTrue(begin["ok"])

            # Wrong password rejected
            await self.request(
                "POST",
                f"/api/lock/calls/{cid}/stepup/verify",
                payload={"method": "password", "password": "WrongPassword!"},
                headers=legacy_hdr,
                status=401,
            )

            # Correct single admin password succeeds
            ver = await self.api(
                "POST",
                f"/api/lock/calls/{cid}/stepup/verify",
                payload={"method": "password", "password": admin_pw},
                headers=legacy_hdr,
                status=200,
            )
            self.assertTrue(ver["ok"])
            self.assertTrue(len(ver["stepup_token"]) >= 20)


if __name__ == "__main__":
    unittest.main()
