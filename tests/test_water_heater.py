"""Unit tests for Huawei SmartHome A.O. Smith gas water heater controller."""
from __future__ import annotations

import asyncio
import os
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

from pydantic import ValidationError

import tests._env  # noqa: F401
from app.huawei_cloud.auth.interface import ChallengeChannel, LoginChallenge, LoginStart
from app.huawei_cloud.domain.models import (
    AuthSession,
    RemoteDeviceDescriptor,
    RemoteDeviceState,
    RemoteDiscoverySnapshot,
    RemoteServiceState,
)
from app.water_heater import (
    HuaweiAuthBeginRequest,
    HuaweiAuthVerifyRequest,
    WaterHeaterCommand,
    WaterHeaterController,
    WaterHeaterError,
    _parse_services,
)


def _fake_session() -> AuthSession:
    future = datetime.now(timezone.utc) + timedelta(hours=2)
    return AuthSession(
        account="13900001111",
        user_id="uid-123",
        service_token="svc-tok",
        hms_access_token="hms-tok",
        hms_expires_at=future,
        oauth_access_token="oauth-tok",
        oauth_expires_at=future,
        device_id="a" * 64,
        device_name="gree-home",
        pushtmid="b" * 64,
    )


def _fake_device(*, online: bool = True, power: int = 1, target_temp: int = 43, fault: int = 0) -> RemoteDeviceDescriptor:
    return RemoteDeviceDescriptor(
        home_id="home-1",
        dev_id="dev-jsq31",
        name="燃气热水器",
        room_name="厨房",
        prod_id="PROD01",
        model="JSQ31-VJSAi",
        manufacturer="A.O.Smith",
        online=online,
        service_states={
            "switch": RemoteServiceState(sid="switch", data={"on": power}),
            "temperature": RemoteServiceState(sid="temperature", data={"targetTemperature": target_temp, "currentTemperature": 41}),
            "preheat": RemoteServiceState(sid="preheat", data={"on": 0}),
            "fault": RemoteServiceState(sid="fault", data={"faultCode": fault}),
        },
    )


class WaterHeaterTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.folder = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.dict(os.environ, {"GREE_DATA_DIR": self.folder}))
        self.ctrl = WaterHeaterController()

    def test_command_validation_single_field_and_safe_temp(self):
        self.assertEqual(WaterHeaterCommand(power=True).power, True)
        self.assertEqual(WaterHeaterCommand(target_temperature=45).target_temperature, 45)
        self.assertEqual(WaterHeaterCommand(preheat=False).preheat, False)
        for bad in ({}, {"power": True, "target_temperature": 45}, {"target_temperature": 70}, {"target_temperature": 20}):
            with self.assertRaises(ValidationError):
                WaterHeaterCommand.model_validate(bad)

    def test_parse_services_extracts_controls_and_faults(self):
        parsed = _parse_services({
            "switch": {"on": 1},
            "temperature": {"targetTemperature": 44, "currentTemperature": 42},
            "preheat": {"on": 0},
            "fault": {"faultCode": 0},
        })
        self.assertIs(parsed["power"], True)
        self.assertEqual(parsed["target_temperature"], 44)
        self.assertEqual(parsed["current_temperature"], 42)
        self.assertIs(parsed["preheat"], False)
        self.assertIsNone(parsed["fault_code"])
        self.assertEqual(parsed["power_map"], ("switch", "on", 1, 0))
        self.assertEqual(parsed["target_temp_map"], ("temperature", "targetTemperature"))

    async def test_unconfigured_status(self):
        st = await self.ctrl.status()
        self.assertFalse(st["cloud_authorized"])
        self.assertFalse(st["control_ready"])

    async def test_challenge_login_saves_session_0600_and_never_stores_password(self):
        provider = MagicMock()
        channel = ChallengeChannel(name="139****1111", account_type="2", kind="sms", sent=False)
        challenge = LoginChallenge(prompt="请验证短信", challenge_name="139****1111", challenge_type="2", channels=(channel,))
        provider.async_begin_login = AsyncMock(return_value=LoginStart(challenge=challenge))
        provider.async_complete_challenge = AsyncMock(return_value=_fake_session())

        snap = RemoteDiscoverySnapshot(homes=(), devices=(_fake_device(),), received_at=datetime.now(timezone.utc))
        with patch.object(self.ctrl, "_make_provider", return_value=provider), \
             patch.object(self.ctrl._api, "async_get_snapshot", AsyncMock(return_value=snap)), \
             patch.object(self.ctrl._api, "async_get_dynamic_states", AsyncMock(return_value=())), \
             patch.object(self.ctrl, "_fetch_profile_sync", return_value={}):
            res = await self.ctrl.begin_auth(HuaweiAuthBeginRequest(account="13900001111", password="secret-password"))
            self.assertEqual(res["status"], "challenge")
            sid = res["session_id"]

            done = await self.ctrl.verify_auth_code(HuaweiAuthVerifyRequest(session_id=sid, code="123456"))
            self.assertEqual(done["status"], "authenticated")
            self.assertTrue(done["water_heater"]["control_ready"])
            self.assertEqual(done["water_heater"]["target_temperature"], 43)

        store_file = Path(self.folder) / "huawei_water_heater.json"
        self.assertTrue(store_file.is_file())
        self.assertEqual(store_file.stat().st_mode & 0o777, 0o600)
        self.assertNotIn("secret-password", store_file.read_text(encoding="utf-8"))

    async def test_command_dispatches_single_mqtt_service_and_blocks_on_fault(self):
        store = self.ctrl._load_store()
        await self.ctrl._save_authenticated_session(store, _fake_session())

        dev_ok = _fake_device(online=True, power=1, target_temp=43, fault=0)
        dev_after = _fake_device(online=True, power=1, target_temp=46, fault=0)
        snap_ok = RemoteDiscoverySnapshot(homes=(), devices=(dev_ok,), received_at=datetime.now(timezone.utc))
        snap_after = RemoteDiscoverySnapshot(homes=(), devices=(dev_after,), received_at=datetime.now(timezone.utc))

        with patch.object(self.ctrl._api, "async_get_snapshot", AsyncMock(side_effect=[snap_ok, snap_after])), \
             patch.object(self.ctrl._api, "async_get_dynamic_states", AsyncMock(return_value=())), \
             patch.object(self.ctrl, "_fetch_profile_sync", return_value={}), \
             patch.object(self.ctrl, "_ensure_mqtt_connected", AsyncMock()), \
             patch.object(self.ctrl._gateway, "async_send", AsyncMock()) as send_mock, \
             patch("app.water_heater.asyncio.sleep", AsyncMock()):
            updated = await self.ctrl.command(WaterHeaterCommand(target_temperature=46))
            send_mock.assert_awaited_once_with(
                device_id="dev-jsq31", sid="temperature", body={"targetTemperature": 46}
            )
            self.assertEqual(updated["target_temperature"], 46)

        dev_fault = _fake_device(online=True, power=1, target_temp=43, fault="E2")
        snap_fault = RemoteDiscoverySnapshot(homes=(), devices=(dev_fault,), received_at=datetime.now(timezone.utc))
        with patch.object(self.ctrl._api, "async_get_snapshot", AsyncMock(return_value=snap_fault)), \
             patch.object(self.ctrl._api, "async_get_dynamic_states", AsyncMock(return_value=())), \
             patch.object(self.ctrl, "_fetch_profile_sync", return_value={}):
            with self.assertRaises(WaterHeaterError):
                await self.ctrl.command(WaterHeaterCommand(power=True))

    def test_parse_130O_profile_fields(self):
        parsed = _parse_services({
            "switch": {"on": 1},
            "temperature": {"inlet": 27, "target": 45},
            "noColdWater": {"on": 0},
            "boost": {"on": 1},
            "mode": {"mode": 2, "on": 1},
            "burningStatus": {"on": 0},
            "loopStatus": {"on": 0},
            "gasSafeStatus": {"status": 0},
            "machineSafeStatus": {"status": 0},
            "faultCode": {"code": 0, "status": 0},
        })
        self.assertEqual(parsed["target_temperature"], 45)
        self.assertEqual(parsed["current_temperature"], 27)
        self.assertEqual(parsed["target_temp_map"], ("temperature", "target"))
        self.assertIs(parsed["boost"], True)
        self.assertEqual(parsed["mode"], 2)
        self.assertIs(parsed["gas_safe"], True)
        self.assertIsNone(parsed["fault_code"])

    async def test_mqtt_message_handler_accepts_topic_and_payload(self):
        import json
        target = "/devices/dev-jsq31/services/noColdWater"
        fut = asyncio.get_running_loop().create_future()
        self.ctrl._gateway._pending[target] = fut
        ack = json.dumps({"header": {"notifyType": "commandRsp", "from": target}, "body": {"errcode": 0}}).encode()
        handler = self.ctrl._mqtt._on_message
        handler("/smartHome/signaltrans/v2/categories/command", ack)
        self.assertTrue(fut.done())
        self.assertEqual(fut.result(), 0)

    async def test_command_retries_readback_until_dynamic_state_confirms(self):
        store = self.ctrl._load_store()
        await self.ctrl._save_authenticated_session(store, _fake_session())

        dev_initial = _fake_device(online=True, power=1, target_temp=43, fault=0)
        snap = RemoteDiscoverySnapshot(homes=(), devices=(dev_initial,), received_at=datetime.now(timezone.utc))
        dyn_stale = (RemoteDeviceState(dev_id="dev-jsq31", online=True, services={"preheat": RemoteServiceState(sid="preheat", data={"on": 0})}),)
        dyn_confirmed = (RemoteDeviceState(dev_id="dev-jsq31", online=True, services={"preheat": RemoteServiceState(sid="preheat", data={"on": 1})}),)

        with patch.object(self.ctrl._api, "async_get_snapshot", AsyncMock(return_value=snap)),              patch.object(self.ctrl._api, "async_get_dynamic_states", AsyncMock(side_effect=[dyn_stale, dyn_stale, dyn_confirmed])),              patch.object(self.ctrl, "_fetch_profile_sync", return_value={}),              patch.object(self.ctrl, "_ensure_mqtt_connected", AsyncMock()),              patch.object(self.ctrl._gateway, "async_send", AsyncMock()),              patch("app.water_heater.asyncio.sleep", AsyncMock()):
            updated = await self.ctrl.command(WaterHeaterCommand(preheat=True))
            self.assertTrue(updated["preheat"])
            self.assertTrue(updated["command_confirmed"])

    async def test_unconfirmed_command_does_not_poison_cache(self):
        store = self.ctrl._load_store()
        await self.ctrl._save_authenticated_session(store, _fake_session())

        dev_initial = _fake_device(online=True, power=1, target_temp=43, fault=0)
        snap = RemoteDiscoverySnapshot(homes=(), devices=(dev_initial,), received_at=datetime.now(timezone.utc))
        dyn_stale = (RemoteDeviceState(dev_id="dev-jsq31", online=True, services={"preheat": RemoteServiceState(sid="preheat", data={"on": 0})}),)

        with patch.object(self.ctrl._api, "async_get_snapshot", AsyncMock(return_value=snap)),              patch.object(self.ctrl._api, "async_get_dynamic_states", AsyncMock(return_value=dyn_stale)),              patch.object(self.ctrl, "_fetch_profile_sync", return_value={}),              patch.object(self.ctrl, "_ensure_mqtt_connected", AsyncMock()),              patch.object(self.ctrl._gateway, "async_send", AsyncMock()),              patch("app.water_heater.asyncio.sleep", AsyncMock()):
            updated = await self.ctrl.command(WaterHeaterCommand(preheat=True))
            self.assertFalse(updated["preheat"])
            self.assertFalse(updated["command_confirmed"])
            self.assertIsNone(self.ctrl._cache)
            self.assertEqual(self.ctrl._cache_until, 0.0)

    async def test_mqtt_push_updates_live_state_and_confirms_command(self):
        import json
        store = self.ctrl._load_store()
        await self.ctrl._save_authenticated_session(store, _fake_session())

        dev_initial = _fake_device(online=True, power=1, target_temp=43, fault=0)
        snap = RemoteDiscoverySnapshot(homes=(), devices=(dev_initial,), received_at=datetime.now(timezone.utc))

        async def fake_send(*, device_id, sid, body):
            push = json.dumps({
                "header": {"notifyType": "deviceDataChanged", "from": f"/devices/{device_id}/services/{sid}"},
                "body": {"data": dict(body)},
            }).encode()
            self.ctrl._handle_mqtt_message("/smartHome/signaltrans/v2/categories/event", push)

        with patch.object(self.ctrl._api, "async_get_snapshot", AsyncMock(return_value=snap)),              patch.object(self.ctrl._api, "async_get_dynamic_states", AsyncMock(return_value=())),              patch.object(self.ctrl, "_fetch_profile_sync", return_value={}),              patch.object(self.ctrl, "_ensure_mqtt_connected", AsyncMock()),              patch.object(self.ctrl._gateway, "async_send", AsyncMock(side_effect=fake_send)),              patch("app.water_heater.asyncio.sleep", AsyncMock()):
            updated = await self.ctrl.command(WaterHeaterCommand(preheat=True))
            self.assertTrue(updated["preheat"])
            self.assertTrue(updated["command_confirmed"])

    def test_auto_off_minutes_validation(self):
        cmd = WaterHeaterCommand(preheat=True, auto_off_minutes=5)
        self.assertTrue(cmd.preheat)
        self.assertEqual(cmd.auto_off_minutes, 5)
        for bad in (
            {"preheat": False, "auto_off_minutes": 5},
            {"power": True, "auto_off_minutes": 5},
            {"preheat": True, "auto_off_minutes": 0},
            {"preheat": True, "auto_off_minutes": 90},
        ):
            with self.assertRaises(ValidationError):
                WaterHeaterCommand.model_validate(bad)

    async def test_preheat_auto_off_arms_countdown_and_cancels_on_manual_off(self):
        store = self.ctrl._load_store()
        await self.ctrl._save_authenticated_session(store, _fake_session())

        dev_initial = _fake_device(online=True, power=1, target_temp=43, fault=0)
        snap = RemoteDiscoverySnapshot(homes=(), devices=(dev_initial,), received_at=datetime.now(timezone.utc))
        dyn_on = (RemoteDeviceState(dev_id="dev-jsq31", online=True, services={"preheat": RemoteServiceState(sid="preheat", data={"on": 1})}),)
        dyn_off = (RemoteDeviceState(dev_id="dev-jsq31", online=True, services={"preheat": RemoteServiceState(sid="preheat", data={"on": 0})}),)

        hold = asyncio.Event()
        async def _hold_auto_off(_deadline):
            await hold.wait()

        with patch.object(self.ctrl._api, "async_get_snapshot", AsyncMock(return_value=snap)), \
             patch.object(self.ctrl._api, "async_get_dynamic_states", AsyncMock(side_effect=[dyn_on, dyn_on, dyn_off])), \
             patch.object(self.ctrl, "_fetch_profile_sync", return_value={}), \
             patch.object(self.ctrl, "_ensure_mqtt_connected", AsyncMock()), \
             patch.object(self.ctrl._gateway, "async_send", AsyncMock()), \
             patch.object(self.ctrl, "_run_auto_off", side_effect=_hold_auto_off), \
             patch("app.water_heater.asyncio.sleep", AsyncMock()):
            res_on = await self.ctrl.command(WaterHeaterCommand(preheat=True, auto_off_minutes=5))
            self.assertTrue(res_on["preheat"])
            self.assertIsNotNone(res_on["preheat_auto_off_at"])
            self.assertGreater(res_on["preheat_auto_off_remaining"], 250)
            self.assertIsNotNone(self.ctrl._auto_off_task)

            res_off = await self.ctrl.command(WaterHeaterCommand(preheat=False))
            self.assertFalse(res_off["preheat"])
            self.assertIsNone(res_off["preheat_auto_off_at"])
            self.assertIsNone(res_off["preheat_auto_off_remaining"])
            self.assertIsNone(self.ctrl._auto_off_task)

    async def test_preheat_auto_off_executes_turn_off_when_deadline_elapses(self):
        store = self.ctrl._load_store()
        await self.ctrl._save_authenticated_session(store, _fake_session())

        self.ctrl._auto_off_deadline = 12345.0
        with patch.object(self.ctrl, "status", AsyncMock(return_value={"preheat": True})), \
             patch.object(self.ctrl, "command", AsyncMock(return_value={"preheat": False})) as cmd_mock, \
             patch("app.water_heater.asyncio.sleep", AsyncMock()):
            await self.ctrl._run_auto_off(12345.0)
            cmd_mock.assert_awaited_once()
            arg = cmd_mock.call_args.args[0]
            self.assertIs(arg.preheat, False)
            self.assertIsNone(arg.auto_off_minutes)
