"""Real camera pipeline with simulated platform responses; no LAN, cloud or ffmpeg I/O."""
import time
import unittest
from unittest.mock import AsyncMock, Mock, PropertyMock, patch

from tests import _env
from app import realtime
from app.adapters.platform import EzvizCameraAdapter
from app.automation.device_hub import execute_device_action, read_device_state
from app.automation.ownership import guarded
from app.core.container import AppContainer
from app.domain.models import ActionCommand
from app.ezviz import CameraConfig, EzvizService
from app.ezviz_cloud import EzvizCloudClient, EzvizCloudError


class CameraPrivacy(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.cam = CameraConfig("room", "门口", "192.0.2.10", "")
        store = Mock()
        store.get_api_stats.return_value = {"today_calls": 0}
        store.list_presets.return_value = store.list_events.return_value = []
        self.cloud = EzvizCloudClient(store=store)
        self.enterContext(patch.object(EzvizCloudClient, "configured", new_callable=PropertyMock, return_value=True))
        self.enterContext(patch.object(self.cloud, "_parse_explicit_serial_map", return_value={}))
        self.enterContext(patch("app.ezviz.EzvizCloudClient", return_value=self.cloud))
        self.enterContext(patch("app.ezviz._camera_config", return_value=(self.cam,)))
        self.enterContext(patch.object(realtime, "observe"))
        self.enterContext(patch.object(realtime, "invalidate_privacy"))
        self.enterContext(patch("asyncio.create_subprocess_exec", side_effect=AssertionError("unexpected media I/O")))
        self.service = EzvizService()
        self.service._verified = AsyncMock(return_value=self.cam)
        self.adapter = EzvizCameraAdapter(self.service)
        self.serial = "fixture"
        self.online = 1
        self.flag = "0"
        self.fail_endpoint = None
        self.writes = []
        self.cloud.api_call = AsyncMock(side_effect=self.respond)

    async def respond(self, path, params, **kwargs):
        if path.endswith(self.fail_endpoint or "never"):
            raise TimeoutError()
        data = {}
        if path.endswith("/device/list"):
            data = [{"deviceSerial": self.serial, "deviceName": "门口", "status": self.online}]
        elif path.endswith("/capacity"):
            data = {"support_privacy": 1}
        elif path.endswith("/scene/switch/status"):
            data = {"enable": self.flag} if self.flag is not None else {}
        elif path.endswith("/scene/switch/set"):
            self.writes.append(params["enable"])
            data = {"enable": params["enable"]}
        return {"code": "200", "data": data}

    async def state(self):
        return self.adapter.automation_state("ezviz:room", await self.adapter.read_state("ezviz:room", force=True))

    async def write(self, value):
        return await self.adapter.execute(ActionCommand("ezviz:room", "device_set_value", "privacy_mask", value))

    async def test_receipt_has_no_observed_value_or_success_event_and_blocks_media(self):
        self.assertIs((await self.state())["privacy_mask"], False)
        ack = await self.cloud.set_privacy("room", "门口", True)
        self.assertTrue(ack["ok"])
        self.assertFalse(ack["confirmed"])
        self.assertIsNone(ack["privacy_mask"])
        self.assertIsNone(self.cloud.camera_cloud_info("room")["privacy_mask"])
        self.cloud.store.record_event.assert_not_called()
        self.assertTrue(self.cloud.is_privacy_enabled("room"))
        self.assertEqual(self.writes, [1])

    async def test_adapter_confirms_only_after_one_independent_read(self):
        before = await self.state()
        self.flag = 1
        self.cloud.api_call.reset_mock()
        result = await self.write(True)
        self.assertTrue(result.ok and result.confirmed)
        self.assertIs(result.state["privacy_mask"], True)
        self.assertEqual(result.state["privacy_revision"], before["privacy_revision"] + 1)
        self.assertNotIn(self.serial, str(result.state))
        self.assertEqual(self.writes, [1])
        paths = [c.args[0] for c in self.cloud.api_call.await_args_list]
        self.assertEqual(sum(p.endswith("/scene/switch/status") for p in paths), 1)
        self.assertTrue(paths[0].endswith("/scene/switch/set"))

    async def test_guarded_revision_roundtrip_through_shared_executor(self):
        services = AppContainer(ezviz=self.service)
        services.adapter_registry.register(self.adapter, prefixes=("ezviz:",))

        async def device(url, params, **kwargs):
            response = await self.respond(url, params, **kwargs)
            if url.endswith("/scene/switch/set"):
                self.flag = params["enable"]
            return response

        self.cloud.api_call.side_effect = device
        for target in (True, False):
            before = await read_device_state("ezviz:room", services, force=True)
            revision = before["privacy_revision"]
            self.assertIs(before["privacy_mask"], not target)
            with guarded(lambda: self.cloud.privacy_revision("room") == revision):
                result = await execute_device_action(device_id="ezviz:room", action_type="device_set_value",
                                                     prop="privacy_mask", value=target, params={}, main_module=services)
            self.assertTrue(result["confirmed"], result["code"])
            self.assertEqual(result["state"]["privacy_revision"], revision + 1)
            self.assertEqual(self.cloud.privacy_revision("room"), revision + 1)
        self.assertEqual(self.writes, [1, 0])

    async def test_integrated_light_to_cloud_and_back(self):
        """SQLite rule, physical adapter shapes, execution guard and the real readback path."""
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from app.adapters.platform import OppleLightAdapter
        from app.automation.engine import AutomationEngine
        from app.automation.store import AutomationStore
        from tests.test_scene_ownership import spec

        temp = self.enterContext(TemporaryDirectory())
        engine = AutomationEngine(AutomationStore(Path(temp) / "rules.db"))
        services = AppContainer(ezviz=self.service, automation_engine=engine)
        services.adapter_registry.register(self.adapter, prefixes=("ezviz:",))
        lamp = Mock()
        lamp.status = AsyncMock()
        services.adapter_registry.register(OppleLightAdapter(lamp), device_ids=("opple",))
        engine.bind_main(services)
        rule = spec()
        rule.actions[0].device_id = rule.exit_conditions.actions[0].device_id = "ezviz:room"
        engine.store.create_rule(rule)

        async def device(url, params, **kwargs):
            result = await self.respond(url, params, **kwargs)
            if url.endswith("/scene/switch/set"):
                self.flag = params["enable"]
            return result

        self.cloud.api_call.side_effect = device
        for lit in (False, True, False):
            lamp.status.return_value = {"online": True, "power": lit}
            await engine.on_device_state_event("opple", await read_device_state("opple", services))
            owner = engine.store.get_ownership("ezviz:room:privacy_mask")
            self.assertEqual(bool(owner), lit, engine.store.query_logs(automation_id="home"))
        self.assertEqual(self.writes, [1, 0])
        self.assertFalse(self.cloud.is_privacy_enabled("room"))

    async def test_unmask_mismatch_is_not_confirmed_and_does_not_open_media(self):
        self.flag = 1
        await self.state()
        result = await self.write(False)
        self.assertTrue(result.ok)
        self.assertFalse(result.confirmed)
        self.assertIs(result.state["privacy_mask"], True)
        self.assertTrue(self.cloud.is_privacy_enabled("room"))
        self.assertEqual(self.writes, [0])

    async def test_recheck_takeover_after_sync_and_cloud_lock(self):
        self.flag = 1
        await self.state()
        with guarded(lambda: False):
            result = await self.write(False)
        self.assertEqual(result.code, "STALE_ACTION")
        guard = Mock(side_effect=[True, False])
        with guarded(guard):
            result = await self.write(False)
        self.assertEqual(guard.call_count, 2)
        self.assertEqual(result.code, "STALE_ACTION")
        self.assertEqual(self.writes, [])
        self.assertTrue(self.cloud.is_privacy_enabled("room"))

    async def test_unverified_enable_does_not_release_media_on_initial_false(self):
        await self.state()
        result = await self.write(True)
        self.assertTrue(result.ok)
        self.assertFalse(result.confirmed)
        self.assertIs(result.state["privacy_mask"], False)
        self.assertTrue(self.cloud.is_privacy_enabled("room"))
        self.flag = 1
        await self.state()
        self.flag = 0
        result = await self.write(False)
        self.assertTrue(result.confirmed)
        self.assertFalse(self.cloud.is_privacy_enabled("room"))
        self.assertEqual(self.writes, [1, 0])

    async def test_missing_boolean_does_not_dispatch_an_unmask(self):
        for value in (None, 0, "false"):
            result = await self.write(value)
            self.assertFalse(result.ok)
        self.assertEqual(self.writes, [])

    async def test_unknown_must_not_fall_back_to_old_switch_or_status_cache(self):
        for fail, online, flag in (("/device/list", 1, 0), ("/scene/switch/status", 1, 0),
                                   (None, 0, 0), (None, None, 0), (None, 1, None),
                                   (None, 1, "off"), (None, 1, 0.0)):
            with self.subTest(fail=fail, online=online, flag=flag):
                self.fail_endpoint, self.online, self.flag = None, 1, 0
                self.assertIs((await self.state())["privacy_mask"], False)
                self.cloud._status_by_serial[self.serial] = {"privacyStatus": 0}
                self.fail_endpoint, self.online, self.flag = fail, online, flag
                failed = await self.state()
                self.assertIsNone(failed.get("privacy_mask"))
                self.assertIsNone(failed.get("privacy_revision"))
                self.assertTrue(self.cloud.is_privacy_enabled("room"))
                self.assertIsNone(self.cloud.camera_cloud_info("room")["privacy_mask"])
        self.assertEqual(self.writes, [])

    async def test_reject_errored_missing_or_contradictory_vendor_responses(self):
        for path, response in (
            ("/device/list", None),
            ("/device/list", {"code": "200", "data": []}),
            ("/device/list", {"code": "500", "data": [{"deviceSerial": self.serial, "status": 1}]}),
            ("/scene/switch/status", {"code": "500", "data": {"enable": 0}}),
            ("/scene/switch/status", {"code": "200", "data": {"deviceSerial": "other", "enable": 0}}),
            ("/status/get", {"code": "200", "data": {"privacyStatus": 1}}),
        ):
            with self.subTest(path=path, response=response):
                self.cloud.api_call.side_effect = self.respond
                self.assertIs((await self.state())["privacy_mask"], False)

                async def faulty(url, params, **kwargs):
                    return response if url.endswith(path) else await self.respond(url, params, **kwargs)

                self.cloud.api_call.side_effect = faulty
                self.assertIsNone((await self.state())["privacy_mask"])
                self.assertIsNone(self.cloud.privacy_revision("room"))
                self.assertTrue(self.cloud.is_privacy_enabled("room"))
        self.assertEqual(self.writes, [])

    async def test_manual_confirmation_needs_matching_real_unmask(self):
        self.flag = 1
        await self.state()
        ack = await self.cloud.set_privacy("room", "门口", False)
        self.assertTrue(self.cloud.is_privacy_enabled("room"))
        self.flag = "0"
        result = await self.service.confirm_privacy("room", False, ack)
        self.assertTrue(result["ok"] and result["confirmed"])
        self.assertIs(result["privacy_mask"], False)
        self.assertFalse(self.cloud.is_privacy_enabled("room"))
        self.cloud.store.record_event.assert_called_once()
        self.assertEqual(self.writes, [0])

    async def test_shutdown_request_during_failed_readback_cannot_leak_media(self):
        self.flag = 1
        await self.state()
        self.fail_endpoint = "/device/list"
        result = await self.write(False)
        self.assertTrue(result.ok)
        self.assertFalse(result.confirmed)
        self.assertTrue(self.cloud.is_privacy_enabled("room"))
        self.assertEqual(self.writes, [0])
        self.cloud.store.record_event.assert_not_called()

    async def test_no_automatic_unlock_on_failed_manual_confirmation(self):
        self.flag = 1
        await self.state()
        ack = await self.cloud.set_privacy("room", "门口", False)
        self.fail_endpoint = "/scene/switch/status"
        result = await self.service.confirm_privacy("room", False, ack)
        self.assertTrue(result["ok"])
        self.assertFalse(result["confirmed"])
        self.assertIsNone(result["privacy_mask"])
        for read in (self.service.snapshot("room"), self.service.probe_stream_info("room")):
            with self.assertRaises(PermissionError):
                await read
        for action in (self.cloud.cloud_capture_url("room"), self.cloud.ptz_start("room", "left"),
                       self.cloud.move_preset("room", 1), self.cloud.mirror_flip("room")):
            with self.assertRaises(EzvizCloudError) as guard:
                await action
            self.assertEqual(guard.exception.code, "PRIVACY_LOCKED")
        self.assertEqual(self.writes, [0])

    async def test_external_change_roundtrip_unknown_and_rebinding_break_continuity(self):
        initial = (await self.state())["privacy_revision"]
        self.assertEqual((await self.state())["privacy_revision"], initial)
        self.flag = "1"
        await self.cloud.sync((self.cam,), force=True)
        self.flag = "0"
        changed = (await self.state())["privacy_revision"]
        self.assertEqual(changed, initial + 2)
        self.flag = None
        await self.cloud.sync((self.cam,), force=True)
        self.flag = "0"
        resumed = (await self.state())["privacy_revision"]
        self.assertGreaterEqual(resumed, changed + 2)
        self.serial = "another"
        rebound = (await self.state())["privacy_revision"]
        self.assertGreaterEqual(rebound, resumed + 2)

    async def test_revision_covers_observations_only_not_vendor_history(self):
        self.flag = 1
        before = await self.state()
        self.cloud.api_call.reset_mock()
        self.flag = 0  # A vendor-app change between two polls.
        self.assertEqual(await self.cloud.sync((self.cam,), force=False), {})
        self.cloud.api_call.assert_not_awaited()
        self.flag = 1
        after = await self.state()
        # Both replies only say "enabled". The API supplies no change counter or actor.
        self.assertEqual(before["privacy_revision"], after["privacy_revision"])
        self.assertEqual(self.writes, [])

    async def test_offline_lan_cannot_confirm_cloud_state(self):
        await self.state()
        self.service._verified.side_effect = RuntimeError("offline")
        self.flag = 1
        result = await self.write(True)
        self.assertTrue(result.ok)
        self.assertFalse(result.confirmed)
        self.assertIsNone(result.state["privacy_mask"])
        self.assertEqual(self.writes, [1])

    async def test_closure_during_snapshot_does_not_return_previously_cached_bytes(self):
        await self.state()
        self.service._snapshot_cache[("room", "sub")] = (time.monotonic(), self.cam.ip, b"fixture")

        async def verify(*args):
            await self.cloud.set_privacy("room", "门口", True)
            return self.cam

        self.service._verified.side_effect = verify
        with self.assertRaises(PermissionError):
            await self.service.snapshot("room")

    async def test_real_c6cn_status_get_privacy_zero_does_not_veto_enable_and_full_cycle(self):
        """Reproduces production cam-living fault: /status/get returns privacyStatus=0 even when
        /scene/switch/status returns enable=1. Must confirm ON, claim ownership, and restore OFF."""
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from app.adapters.platform import OppleLightAdapter
        from app.automation.engine import AutomationEngine
        from app.automation.store import AutomationStore
        from tests.test_scene_ownership import spec

        temp = self.enterContext(TemporaryDirectory())
        engine = AutomationEngine(AutomationStore(Path(temp) / "rules.db"))
        light = Mock()
        light_state = {"online": True, "power": False}
        light.status = AsyncMock(side_effect=lambda *a, **k: dict(light_state))
        services = AppContainer(ezviz=self.service, automation_engine=engine)
        services.adapter_registry.register(OppleLightAdapter(light), device_ids=("opple",))
        services.adapter_registry.register(self.adapter, prefixes=("ezviz:",))
        engine.bind_main(services)
        rule_spec = spec()
        rule_spec.actions[0].device_id = rule_spec.exit_conditions.actions[0].device_id = "ezviz:room"
        rule = engine.store.create_rule(rule_spec)

        async def c6cn_cloud(url, params, **kwargs):
            if url.endswith("/status/get"):
                # Real C6CN behavior: privacyStatus stays 0 regardless of scene/switch/set
                return {"code": "200", "data": {"privacyStatus": 0, "diskNum": 1, "cloudStatus": 0}}
            res = await self.respond(url, params, **kwargs)
            if url.endswith("/scene/switch/set"):
                self.flag = params["enable"]
            return res

        self.cloud.api_call.side_effect = c6cn_cloud

        # Seed initial OFF state
        await engine.on_device_state_event("opple", {"online": True, "power": False}, source="poll")

        # 2 consecutive ON -> OFF cycles must both confirm, claim, and restore
        for cycle in range(2):
            light_state["power"] = True
            await engine.on_device_state_event("opple", {"online": True, "power": True}, source="poll")
            self.assertEqual(self.flag, 1, f"cycle {cycle}: mask should be enabled")
            owner = engine.store.get_ownership("ezviz:room:privacy_mask")
            self.assertIsNotNone(owner, f"cycle {cycle}: ownership must be claimed when enable=1 & privacyStatus=0")
            self.assertEqual(owner["owner_type"], "automation")
            self.assertEqual(owner["automation_id"], rule["automation_id"])

            diag_on = engine.rule_diagnostics(engine.store.get_rule(rule["automation_id"]))
            self.assertTrue(diag_on["is_active_linkage"])
            self.assertEqual(diag_on["ownership_status"], "automation")

            light_state["power"] = False
            await engine.on_device_state_event("opple", {"online": True, "power": False}, source="poll")
            self.assertEqual(self.flag, 0, f"cycle {cycle}: mask should be released on light OFF")
            self.assertIsNone(engine.store.get_ownership("ezviz:room:privacy_mask"))

            diag_off = engine.rule_diagnostics(engine.store.get_rule(rule["automation_id"]))
            self.assertFalse(diag_off["is_active_linkage"])
            self.assertIsNotNone(diag_off["last_exited_at"])

        self.assertEqual(self.writes, [1, 0, 1, 0])

    async def test_confirm_privacy_tolerates_cloud_propagation_lag_without_repeating_write(self):
        """Real Ezviz Cloud may take 1-2s after /scene/switch/set before /scene/switch/status updates.
        confirm_privacy must confirm on the follow-up read without ever repeating the write."""
        self.service.PRIVACY_CONFIRM_DELAYS = (0.0, 0.01, 0.01)
        before = await self.state()
        reads = 0

        async def lagged_cloud(url, params, **kwargs):
            nonlocal reads
            if url.endswith("/status/get"):
                return {"code": "200", "data": {"privacyStatus": 0}}
            if url.endswith("/scene/switch/status"):
                reads += 1
                # First read after write still returns stale 0; second read returns updated 1
                return {"code": "200", "data": {"enable": 0 if reads == 1 else 1}}
            return await self.respond(url, params, **kwargs)

        self.cloud.api_call.side_effect = lagged_cloud
        result = await self.write(True)
        self.assertTrue(result.ok and result.confirmed)
        self.assertIs(result.state["privacy_mask"], True)
        self.assertEqual(result.state["privacy_revision"], before["privacy_revision"] + 1)
        self.assertEqual(self.writes, [1])
        self.assertEqual(reads, 2)


class RuleDiagnosticsPolishTests(unittest.TestCase):
    def test_rule_diagnostics_friendly_name_and_no_stale_skip(self):
        from app.automation.engine import AutomationEngine

        class FakeStore:
            def __init__(self, logs):
                self._logs = logs

            def query_logs(self, automation_id=None, limit=30):
                return self._logs

            def list_delayed_tasks(self, automation_id=None, status=None, limit=20):
                return []

            def list_ownership(self):
                return []

        # Case 1: Latest run is ok -> stale older skip_reason must NOT appear
        eng = AutomationEngine()
        eng.store = FakeStore([
            {"phase": "readback", "status": "ok", "summary": "设备状态变化已确认，本规则取得控制权", "detail": {}, "created_at": "2026-12-30T21:00:00+08:00"},
            {"phase": "action", "status": "skipped", "summary": "设备已处于目标状态，无需重复操作", "detail": {"code": "already_active"}, "created_at": "2026-12-30T20:00:00+08:00"},
        ])
        eng._device_states = {"opple": {"online": True, "power": True}}
        rule = {
            "automation_id": "auto_test_1",
            "version": 1,
            "triggers": [{"device_id": "opple"}],
            "actions": [],
            "exit_conditions": {"actions": []},
            "last_status": "ok",
        }
        diag = eng.rule_diagnostics(rule)
        self.assertEqual(diag["latest_device_state_text"], "欧普照明: 已开启")
        self.assertIsNone(diag["skip_reason"])
        self.assertIn("已确认", diag["last_result_text"])

        # Case 2: Exit wrapper skipped + specific action skipped -> prefer specific code
        eng2 = AutomationEngine()
        eng2.store = FakeStore([
            {"phase": "exit", "status": "skipped", "summary": "退出动作有跳过项，请查看具体原因", "detail": {}, "created_at": "2026-12-30T21:05:00+08:00"},
            {"phase": "action", "status": "skipped", "summary": "未持有控制权", "detail": {"code": "missing_owner"}, "created_at": "2026-12-30T21:05:00+08:00"},
        ])
        eng2._device_states = {"aupu": {"online": True, "mode_name": "待机"}}
        rule2 = {
            "automation_id": "auto_test_2",
            "version": 1,
            "triggers": [{"device_id": "aupu"}],
            "actions": [],
            "exit_conditions": {"actions": []},
            "last_status": "skipped",
        }
        diag2 = eng2.rule_diagnostics(rule2)
        self.assertEqual(diag2["latest_device_state_text"], "奥普浴霸: 待机")
        self.assertEqual(diag2["skip_reason"], "本场景未持有设备控制权，暂未执行自动恢复")
        self.assertEqual(diag2["last_result_text"], "本场景未持有设备控制权，暂未执行自动恢复")
