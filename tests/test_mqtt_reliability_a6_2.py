"""A6-2 unit tests: Huawei MQTT dedup, ordering, retain guard, restart reset, and diagnostics."""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
import json
import tempfile
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, patch

import tests._env  # noqa: F401
from app.huawei_cloud.domain.models import (
    AuthSession,
    ConnectionState,
    MqttConnectionSettings,
    RemoteDeviceDescriptor,
    RemoteDeviceState,
    RemoteDiscoverySnapshot,
    RemoteServiceState,
)
from app.huawei_cloud.mqtt.protocol import decode_message, parse_protocol_timestamp
from app.huawei_cloud.mqtt_client import HuaweiMqttClient
from app.water_heater import WaterHeaterCommand, WaterHeaterController


def _encode(header: dict, body: dict) -> bytes:
    return json.dumps({"header": header, "body": body}).encode("utf-8")


def _fake_device(dev_id: str = "dev-jsq31", online: bool = True, preheat: int = 0) -> RemoteDeviceDescriptor:
    return RemoteDeviceDescriptor(
        home_id="home-1",
        dev_id=dev_id,
        name="史密斯燃气热水器",
        room_name="厨房",
        prod_id="PROD01",
        model="JSQ31-VJSAi",
        manufacturer="A.O.Smith",
        online=online,
        service_states={
            "switch": RemoteServiceState(sid="switch", data={"on": 1}),
            "preheat": RemoteServiceState(sid="preheat", data={"on": preheat}),
            "temperature": RemoteServiceState(sid="temperature", data={"targetTemperature": 43, "currentTemperature": 41}),
        },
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


class _FakeTransport:
    def __init__(self) -> None:
        self.connect_calls = 0
        self.subscribe_calls = 0
        self.disconnect_calls = 0
        self.lost_handler = None
        self.msg_handler = None
        self.msg_meta_handler = None
        self.fail_next_connect = False

    async def connect(self, settings: MqttConnectionSettings) -> None:
        self.connect_calls += 1
        if self.fail_next_connect:
            self.fail_next_connect = False
            raise RuntimeError(f"boom password={settings.password}")

    async def subscribe(self, filters, qos: int) -> None:
        self.subscribe_calls += 1

    async def disconnect(self) -> None:
        self.disconnect_calls += 1

    async def publish(self, topic: str, payload: bytes, qos: int) -> None:
        return None

    def set_connection_lost_handler(self, handler) -> None:
        self.lost_handler = handler

    def set_message_handler(self, handler) -> None:
        self.msg_handler = handler

    def set_message_meta_handler(self, handler) -> None:
        self.msg_meta_handler = handler


def _mqtt_settings() -> MqttConnectionSettings:
    return MqttConnectionSettings(
        broker_host="mqtt.example.test",
        broker_port=8883,
        client_id="client-1",
        subscription_filters=("/smartHome/signaltrans/v2/categories/event",),
        subscription_qos=1,
        username="user-secret-1234",
        password="super-secret-password",
        control_source="gree-home",
        use_tls=True,
        keepalive=60,
        clean_session=True,
    )


class HuaweiMqttProtocolA62Tests(unittest.TestCase):
    def test_timestamp_normalization_and_event_kind(self):
        self.assertEqual(parse_protocol_timestamp(1700000000), 1700000000.0)
        self.assertEqual(parse_protocol_timestamp(1700000000000), 1700000000.0)
        self.assertIsNotNone(parse_protocol_timestamp("20261227T120000Z"))
        self.assertIsNone(parse_protocol_timestamp(True))
        self.assertIsNone(parse_protocol_timestamp("not-a-ts"))

        ack = decode_message(
            _encode(
                {"notifyType": "commandRsp", "requestId": "r1", "seq": -1},
                {"errcode": 0},
            )
        )
        self.assertIsNotNone(ack)
        assert ack is not None
        self.assertEqual(ack.event_kind, "command_ack")
        self.assertIsNone(ack.sequence)  # -1 sentinel ignored
        self.assertEqual(ack.request_id, "r1")

        report = decode_message(
            _encode(
                {
                    "notifyType": "deviceDataChanged",
                    "from": "/devices/dev-1/services/preheat",
                    "msgId": "m-42",
                    "seq": 12,
                },
                {"data": {"on": 1}},
            )
        )
        assert report is not None
        self.assertEqual(report.event_kind, "state_report")
        self.assertEqual(report.message_id, "m-42")
        self.assertEqual(report.sequence, 12)


class HuaweiMqttReliabilityA62Tests(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self._data_patch = patch("app.water_heater._data_dir", return_value=Path(self._tmp.name))
        self._data_patch.start()
        self.ctrl = WaterHeaterController()
        self.ctrl._last_device = _fake_device()
        self.ctrl._last_services = {"preheat": {"on": 0}, "switch": {"on": 1}}
        self.ctrl._last_online = True

    def tearDown(self) -> None:
        self.ctrl.cancel_auto_off()
        self._data_patch.stop()
        self._tmp.cleanup()

    def test_01_normal_state_report_updates_state_and_diagnostics(self):
        payload = _encode(
            {
                "notifyType": "deviceDataChanged",
                "from": "/devices/dev-jsq31/services/preheat",
                "msgId": "msg-1",
                "timestamp": 1700000100,
                "seq": 1,
            },
            {"data": {"on": 1}},
        )
        self.ctrl._handle_mqtt_message("/t", payload)
        self.assertEqual(self.ctrl._last_services["preheat"]["on"], 1)
        diag = self.ctrl.mqtt_diagnostics()
        self.assertEqual(diag["last_event_kind"], "state_report")
        self.assertIsNotNone(diag["last_message_at"])
        self.assertIsNotNone(diag["last_state_update_at"])
        self.assertEqual(diag["duplicate_count"], 0)
        self.assertEqual(diag["out_of_order_count"], 0)

    def test_02_duplicate_by_msgid_and_burst_fingerprint_and_preserves_toggle(self):
        p1 = _encode(
            {
                "notifyType": "deviceDataChanged",
                "from": "/devices/dev-jsq31/services/preheat",
                "msgId": "dup-1",
                "timestamp": 1700000100,
            },
            {"data": {"on": 1}},
        )
        self.ctrl._handle_mqtt_message("/t", p1)
        self.ctrl._handle_mqtt_message("/t", p1)
        self.assertEqual(self.ctrl.mqtt_diagnostics()["duplicate_count"], 1)

        # No msgId / ts / seq: identical back-to-back burst is deduped,
        # but legitimate on -> off -> on toggle is NOT dropped.
        no_id_on = _encode(
            {"notifyType": "deviceDataChanged", "from": "/devices/dev-jsq31/services/preheat"},
            {"data": {"on": 1}},
        )
        no_id_off = _encode(
            {"notifyType": "deviceDataChanged", "from": "/devices/dev-jsq31/services/preheat"},
            {"data": {"on": 0}},
        )
        self.ctrl._handle_mqtt_message("/t", no_id_on)
        self.ctrl._handle_mqtt_message("/t", no_id_on)
        self.assertEqual(self.ctrl.mqtt_diagnostics()["duplicate_count"], 2)
        self.ctrl._handle_mqtt_message("/t", no_id_off)
        self.assertEqual(self.ctrl._last_services["preheat"]["on"], 0)
        self.ctrl._handle_mqtt_message("/t", no_id_on)
        self.assertEqual(self.ctrl._last_services["preheat"]["on"], 1)

    def test_03_out_of_order_sequence_and_timestamp_ignored(self):
        newer = _encode(
            {
                "notifyType": "deviceDataChanged",
                "from": "/devices/dev-jsq31/services/preheat",
                "msgId": "seq-10",
                "seq": 10,
                "timestamp": 1700000200,
            },
            {"data": {"on": 1}},
        )
        older_seq = _encode(
            {
                "notifyType": "deviceDataChanged",
                "from": "/devices/dev-jsq31/services/preheat",
                "msgId": "seq-8",
                "seq": 8,
                "timestamp": 1700000190,
            },
            {"data": {"on": 0}},
        )
        older_ts_no_seq = _encode(
            {
                "notifyType": "deviceDataChanged",
                "from": "/devices/dev-jsq31/services/preheat",
                "msgId": "ts-old",
                "timestamp": 1700000150,
            },
            {"data": {"on": 0}},
        )
        self.ctrl._handle_mqtt_message("/t", newer)
        self.ctrl._handle_mqtt_message("/t", older_seq)
        self.ctrl._handle_mqtt_message("/t", older_ts_no_seq)
        self.assertEqual(self.ctrl._last_services["preheat"]["on"], 1)
        self.assertEqual(self.ctrl.mqtt_diagnostics()["out_of_order_count"], 2)

    def test_04_retain_old_message_ignored_after_live_state_accepted_on_cold_start(self):
        # Cold start: retained snapshot initializes state
        cold_retained = _encode(
            {
                "notifyType": "deviceDataChanged",
                "from": "/devices/dev-jsq31/services/preheat",
                "msgId": "ret-1",
                "timestamp": 1700000100,
            },
            {"data": {"on": 1}},
        )
        self.ctrl._handle_mqtt_message("/t", cold_retained, retained=True)
        self.assertEqual(self.ctrl._last_services["preheat"]["on"], 1)

        # Live message updates state
        live_off = _encode(
            {
                "notifyType": "deviceDataChanged",
                "from": "/devices/dev-jsq31/services/preheat",
                "msgId": "live-2",
                "timestamp": 1700000200,
            },
            {"data": {"on": 0}},
        )
        self.ctrl._handle_mqtt_message("/t", live_off, retained=False)
        self.assertEqual(self.ctrl._last_services["preheat"]["on"], 0)

        # Old retained snapshot must NOT overwrite live state
        stale_retained = _encode(
            {
                "notifyType": "deviceDataChanged",
                "from": "/devices/dev-jsq31/services/preheat",
                "msgId": "ret-old",
                "timestamp": 1700000150,
            },
            {"data": {"on": 1}},
        )
        self.ctrl._handle_mqtt_message("/t", stale_retained, retained=True)
        self.assertEqual(self.ctrl._last_services["preheat"]["on"], 0)
        self.assertEqual(self.ctrl.mqtt_diagnostics()["retained_ignored_count"], 1)

    def test_05_device_restart_sequence_reset_accepted(self):
        high_seq = _encode(
            {
                "notifyType": "deviceDataChanged",
                "from": "/devices/dev-jsq31/services/preheat",
                "msgId": "hi-1",
                "seq": 1500,
                "timestamp": 1700001000,
            },
            {"data": {"on": 1}},
        )
        after_reboot = _encode(
            {
                "notifyType": "deviceDataChanged",
                "from": "/devices/dev-jsq31/services/preheat",
                "msgId": "reb-1",
                "seq": 2,
                "timestamp": 1700001010,
            },
            {"data": {"on": 0}},
        )
        self.ctrl._handle_mqtt_message("/t", high_seq)
        self.ctrl._handle_mqtt_message("/t", after_reboot)
        self.assertEqual(self.ctrl._last_services["preheat"]["on"], 0)
        self.assertEqual(self.ctrl.mqtt_diagnostics()["restart_reset_count"], 1)

    async def test_06_delayed_command_ack_does_not_overwrite_state(self):
        # Delayed ACK with no pending future is cleanly ignored and never corrupts state
        delayed_ack = _encode(
            {
                "notifyType": "commandRsp",
                "from": "/devices/dev-jsq31/services/preheat",
                "requestId": "late-req-1",
            },
            {"errcode": 0},
        )
        self.ctrl._handle_mqtt_message("/t", delayed_ack)
        self.assertEqual(self.ctrl._last_services["preheat"]["on"], 0)
        self.assertIsNone(self.ctrl.mqtt_diagnostics()["last_command_confirmed_at"])
        self.assertEqual(self.ctrl.mqtt_diagnostics()["command_ack_count"], 0)

        # Active pending ACK resolves gateway future and records gateway_acked (not state_confirmed)
        target = "/devices/dev-jsq31/services/preheat"
        fut = asyncio.get_running_loop().create_future()
        self.ctrl._gateway._pending[target] = fut
        try:
            self.ctrl._handle_mqtt_message("/t", delayed_ack)
            self.assertTrue(fut.done())
            self.assertEqual(fut.result(), 0)
            diag = self.ctrl.mqtt_diagnostics()
            self.assertEqual(diag["command_ack_count"], 1)
            self.assertEqual(diag["last_command_phase"], "gateway_acked")
            self.assertIsNone(diag["last_command_confirmed_at"])
        finally:
            self.ctrl._gateway._pending.pop(target, None)

    async def test_07_broker_disconnect_reconnect_and_sanitized_diagnostics(self):
        transport = _FakeTransport()
        client = HuaweiMqttClient(transport=transport)
        settings = _mqtt_settings()

        # First connect fails and must NOT leak password in reason
        transport.fail_next_connect = True
        with self.assertRaises(Exception):
            await client.async_start(settings)
        diag_fail = client.diagnostics()
        self.assertFalse(diag_fail["connected"])
        self.assertFalse(diag_fail["subscribed"])
        self.assertNotIn("super-secret-password", str(diag_fail))
        self.assertIn("***", diag_fail["last_disconnect_reason"] or "")

        # Connect succeeds
        await client.async_start(settings)
        d1 = client.diagnostics()
        self.assertTrue(d1["connected"])
        self.assertTrue(d1["subscribed"])
        self.assertEqual(d1["reconnect_count"], 0)
        self.assertIsNotNone(d1["last_connected_at"])

        # Unexpected broker disconnect
        transport.lost_handler("Server shutting down (code=139)")
        await asyncio.sleep(0)
        await asyncio.sleep(0)
        d2 = client.diagnostics()
        self.assertFalse(d2["connected"])
        self.assertFalse(d2["subscribed"])
        self.assertIn("139", d2["last_disconnect_reason"] or "")
        self.assertIsNotNone(d2["last_disconnected_at"])

        # Reconnect increments reconnect_count and re-subscribes
        await client.async_start(settings)
        d3 = client.diagnostics()
        self.assertTrue(d3["connected"])
        self.assertTrue(d3["subscribed"])
        self.assertEqual(d3["reconnect_count"], 1)
        self.assertEqual(transport.subscribe_calls, 2)

        # Ensure zero secrets anywhere in diagnostics JSON
        dumped = json.dumps(d3)
        for forbidden in ("super-secret-password", "user-secret-1234", "password", "token", "accessToken"):
            self.assertNotIn(forbidden, dumped)

        await client.async_stop()

    async def test_08_device_offline_blocks_command_and_continuous_commands_distinguish_phases(self):
        store = self.ctrl._load_store()
        await self.ctrl._save_authenticated_session(store, _fake_session())

        offline_dev = _fake_device(online=False, preheat=0)
        snap_off = RemoteDiscoverySnapshot(
            homes=(),
            devices=(offline_dev,),
            received_at=datetime.now(timezone.utc),
        )
        with patch.object(self.ctrl._api, "async_get_snapshot", AsyncMock(return_value=snap_off)), \
             patch.object(self.ctrl, "_fetch_profile_sync", return_value={}):
            with self.assertRaises(Exception):
                await self.ctrl.command(WaterHeaterCommand(preheat=True))

        # Now online: first command gateway-acked but NOT state-confirmed,
        # second command confirmed via MQTT live state push.
        online_dev = _fake_device(online=True, preheat=0)
        snap_on = RemoteDiscoverySnapshot(
            homes=(),
            devices=(online_dev,),
            received_at=datetime.now(timezone.utc),
        )
        dyn_stale = (RemoteDeviceState(dev_id="dev-jsq31", online=True, services={"preheat": RemoteServiceState(sid="preheat", data={"on": 0})}),)

        with patch.object(self.ctrl._api, "async_get_snapshot", AsyncMock(return_value=snap_on)), \
             patch.object(self.ctrl._api, "async_get_dynamic_states", AsyncMock(return_value=dyn_stale)), \
             patch.object(self.ctrl, "_fetch_profile_sync", return_value={}), \
             patch.object(self.ctrl, "_ensure_mqtt_connected", AsyncMock()), \
             patch.object(self.ctrl._gateway, "async_send", AsyncMock()), \
             patch("app.water_heater.asyncio.sleep", AsyncMock()):
            res1 = await self.ctrl.command(WaterHeaterCommand(preheat=True))
            self.assertFalse(res1["command_confirmed"])
            self.assertEqual(res1["mqtt_diagnostics"]["last_command_phase"], "unconfirmed")
            self.assertIsNone(res1["mqtt_diagnostics"]["last_command_confirmed_at"])

        async def push_confirm(*, device_id, sid, body):
            msg = _encode(
                {
                    "notifyType": "deviceDataChanged",
                    "from": f"/devices/{device_id}/services/{sid}",
                    "msgId": "confirm-2",
                    "seq": 2,
                    "timestamp": 1700002000,
                },
                {"data": dict(body)},
            )
            self.ctrl._handle_mqtt_message("/t", msg)

        with patch.object(self.ctrl._api, "async_get_snapshot", AsyncMock(return_value=snap_on)), \
             patch.object(self.ctrl._api, "async_get_dynamic_states", AsyncMock(return_value=())), \
             patch.object(self.ctrl, "_fetch_profile_sync", return_value={}), \
             patch.object(self.ctrl, "_ensure_mqtt_connected", AsyncMock()), \
             patch.object(self.ctrl._gateway, "async_send", AsyncMock(side_effect=push_confirm)), \
             patch("app.water_heater.asyncio.sleep", AsyncMock()):
            res2 = await self.ctrl.command(WaterHeaterCommand(preheat=True))
            self.assertTrue(res2["command_confirmed"])
            self.assertEqual(res2["mqtt_diagnostics"]["last_command_phase"], "state_confirmed")
            self.assertIsNotNone(res2["mqtt_diagnostics"]["last_command_confirmed_at"])

    def test_09_dedup_cache_is_bounded(self):
        total = self.ctrl.DEDUP_MAX_SIZE + 50
        for i in range(total):
            p = _encode(
                {
                    "notifyType": "deviceDataChanged",
                    "from": "/devices/dev-jsq31/services/preheat",
                    "msgId": f"cap-{i}",
                },
                {"data": {"on": i % 2}},
            )
            self.ctrl._handle_mqtt_message("/t", p)
        self.assertLessEqual(len(self.ctrl._dedup_cache), self.ctrl.DEDUP_MAX_SIZE)

    def test_10_clock_jump_back_reset_and_unsequenced_accepted(self):
        future_ts = _encode(
            {
                "notifyType": "deviceDataChanged",
                "from": "/devices/dev-jsq31/services/preheat",
                "msgId": "clk-1",
                "timestamp": 1700010000,
            },
            {"data": {"on": 1}},
        )
        # Jump back by > 3600s indicates clock/device restart
        reset_ts = _encode(
            {
                "notifyType": "deviceDataChanged",
                "from": "/devices/dev-jsq31/services/preheat",
                "msgId": "clk-2",
                "timestamp": 1700000000,
            },
            {"data": {"on": 0}},
        )
        # Message without seq or timestamp must not be dropped by ordering guard
        no_order = _encode(
            {
                "notifyType": "deviceDataChanged",
                "from": "/devices/dev-jsq31/services/preheat",
                "msgId": "no-ord-1",
            },
            {"data": {"on": 1}},
        )
        self.ctrl._handle_mqtt_message("/t", future_ts)
        self.ctrl._handle_mqtt_message("/t", reset_ts)
        self.assertEqual(self.ctrl._last_services["preheat"]["on"], 0)
        self.assertEqual(self.ctrl.mqtt_diagnostics()["restart_reset_count"], 1)
        self.ctrl._handle_mqtt_message("/t", no_order)
        self.assertEqual(self.ctrl._last_services["preheat"]["on"], 1)


if __name__ == "__main__":
    unittest.main()
