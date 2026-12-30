"""Real engine and SQLite, synthetic inputs only. No driver, network or media."""
import asyncio
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import IsolatedAsyncioTestCase
from unittest.mock import patch

import tests._env
from app.automation.engine import AutomationEngine
from app.automation.models import AutomationRuleCreate, AutomationRuleUpdate
from app.automation.store import AutomationStore

CAM = "ezviz:cam-living"
KEY = CAM + ":privacy_mask"


def spec(name="home", claim=True):
    trigger = dict(type="device_state", device_id="opple", property="power", operator="EQ", value=True)
    end = dict(trigger, value=False)
    protect = dict(type="device_set_value", device_id=CAM, property="privacy_mask", value=True,
                   claim_ownership=claim, skip_if_already_active=claim)
    return AutomationRuleCreate(
        name=name, automation_id=name, triggers=[trigger], actions=[protect],
        exit_conditions=dict(enabled=True, triggers=[end], verify_real_state=True,
                             conditions={k: v for k, v in end.items() if k != 'type'},
                             actions=[dict(protect, value=False, claim_ownership=False,
                                           skip_if_already_active=False, require_ownership=True)]))


class Ownership(IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        tmp = self.enterContext(TemporaryDirectory())
        self.store = AutomationStore(Path(tmp)/"a.db")
        self.engine = AutomationEngine(self.store)
        self.engine.bind_main(object())
        self.rule = self.store.create_rule(spec())
        self.camera = dict(online=True, cloud_online=True, privacy_mask=False, privacy_revision=1)
        self.calls = []
        self.confirm = True
        self.enterContext(patch("app.automation.engine.read_device_state", self.read))
        self.enterContext(patch("app.automation.engine.execute_device_action", self.send))
        await self.light(False)

    async def read(self, device_id, *args, **kw):
        if device_id == CAM:
            return dict(self.camera)
        self.assertEqual(device_id, "opple")
        return {"online": True, "power": self.lit}

    async def send(self, **kw):
        self.assertEqual(kw["device_id"], CAM)
        value = kw["value"]
        self.calls.append(value)
        if self.confirm:
            self.camera.update(privacy_mask=value, privacy_revision=self.camera["privacy_revision"] + 1)
        return {"ok": True, "confirmed": self.confirm, "state": dict(self.camera)}

    async def light(self, value):
        self.lit = value
        return await self.engine.on_device_state_event("opple", {"online": True, "power": value})

    def codes(self):
        return [(r["detail"] or {}).get("code") for r in self.store.query_logs(automation_id="home")]

    async def test_cycle(self):
        await self.light(True)
        self.assertEqual(self.store.get_ownership(KEY)["automation_id"], "home")
        await self.light(False)
        self.assertEqual(self.calls, [True, False])
        self.assertIsNone(self.store.get_ownership(KEY))
        self.assertIn("released", self.codes())

    async def test_already_masked(self):
        self.camera["privacy_mask"] = True
        await self.light(True)
        await self.light(False)
        self.assertEqual(self.calls, [])
        self.assertIn("already_active", self.codes())

    async def test_manual_reenable_survives(self):
        await self.light(True)
        self.engine.on_manual_control(CAM, ["privacy_mask"])
        await self.light(False)
        self.assertEqual(self.calls, [True])
        self.assertIn("manual_override", self.codes())

    async def test_manual_removal_does_not_retrigger(self):
        await self.light(True)
        self.camera["privacy_mask"] = False
        self.engine.on_manual_control(CAM, ["privacy_mask"])
        await self.light(False)
        self.assertEqual(self.calls, [True])

    async def test_different_property_independent(self):
        await self.light(True)
        self.engine.on_manual_control(CAM, ["indicator_light"])
        await self.light(False)
        self.assertEqual(self.calls, [True, False])

    async def test_ack_is_not_evidence(self):
        self.confirm = False
        await self.light(True)
        self.assertIsNone(self.store.get_ownership(KEY))
        self.assertIn("unconfirmed", self.codes())
        await self.light(False)
        self.assertEqual(self.calls, [True])

    async def test_release_failure_keeps_owner(self):
        await self.light(True)
        self.confirm = False
        await self.light(False)
        self.assertEqual(self.store.get_ownership(KEY)["automation_id"], "home")
        self.assertIn("restore_failed", self.codes())

    async def test_external_interruption(self):
        await self.light(True)
        self.camera["privacy_revision"] += 2
        await self.light(False)
        self.assertEqual(self.calls, [True])
        self.assertIn("state_changed", self.codes())

    async def test_offline_and_recovery(self):
        await self.light(True)
        self.camera["online"] = False
        await self.light(False)
        self.camera["online"] = True
        await self.light(False)
        self.assertEqual(self.calls, [True])
        self.assertIn("offline", self.codes())

    async def test_restart_no_privacy_inheritance(self):
        await self.light(True)
        self.engine = AutomationEngine(self.store)
        self.engine.bind_main(object())
        self.engine.recover_pending_tasks()
        await self.light(True)
        await self.light(False)
        self.assertEqual(self.calls, [True])
        self.assertIsNone(self.store.get_ownership(KEY))

    async def test_rules_contend(self):
        self.store.create_rule(spec("guest"))
        await self.light(True)
        await self.light(False)
        self.assertEqual(self.calls, [True])

    async def test_edit_invalidates_version(self):
        await self.light(True)
        self.store.update_rule("home", AutomationRuleUpdate(actions=spec().actions))
        self.assertIsNone(self.store.get_ownership(KEY))
        await self.light(False)
        self.assertEqual(self.calls, [True])

    async def test_disable_then_enable_then_delete(self):
        await self.light(True)
        self.store.update_rule("home", AutomationRuleUpdate(enabled=False))
        self.assertIsNone(self.store.get_ownership(KEY))
        self.store.update_rule("home", AutomationRuleUpdate(enabled=True))
        await self.light(False)
        self.assertEqual(self.calls, [True])
        self.store.delete_rule("home")
        self.assertIsNone(self.store.get_ownership(KEY))

    async def test_exit_missing_owner_logged(self):
        self.store.update_rule("home", AutomationRuleUpdate(actions=spec(claim=False).actions))
        await self.light(True)
        await self.light(False)
        self.assertNotIn(False, self.calls)
        self.assertIn("missing_owner", self.codes())

    async def test_manual_during_ack(self):
        async def takeover(**kw):
            data = await self.send(**kw)
            self.engine.on_manual_control(CAM, ["privacy_mask"])
            return data
        with patch("app.automation.engine.execute_device_action", takeover):
            await self.light(True)
        await self.light(False)
        self.assertEqual(self.calls, [True])
        self.assertEqual(self.store.get_ownership(KEY)["owner_type"], "manual")

    async def test_protect_again_after_fast_completed_off_inside_cooldown(self):
        await self.light(True)
        await self.light(False)
        await self.light(True)
        self.assertEqual(self.calls, [True, False, True])
        self.assertIs(self.camera["privacy_mask"], True)

    async def test_unknown_or_stale_light_cannot_unmask(self):
        await self.light(True)
        async def stale(device_id, *args, **kwargs):
            if device_id == CAM:
                return dict(self.camera)
            return {"online": True, "power": False, "stale": True}
        with patch("app.automation.engine.read_device_state", stale):
            await self.light(False)
        self.assertEqual(self.calls, [True])
        self.assertIn("stale_task", self.codes())

    async def test_lamp_manual_intent_while_exit_is_reading(self):
        await self.light(True)
        async def interrupt(device_id, *args, **kwargs):
            if device_id == CAM:
                self.engine.on_manual_control("opple", ["power"])
            return await self.read(device_id)
        with patch("app.automation.engine.read_device_state", interrupt):
            await self.light(False)
        self.assertEqual(self.calls, [True])

    async def test_multi_delay_cannot_override_user_without_top_level_resource(self):
        task = self.store.create_delayed_task(
            automation_id="home", execution_id="delay_run", execution_version=1,
            device_id="multi", resource_key=None, delay_seconds=30,
            action={"actions": [dict(type="device_set_value", device_id=CAM,
                                     property="privacy_mask", value=True)]})
        self.engine.on_manual_control(CAM, ["privacy_mask"])
        result = await self.engine.execute_delayed_task(task["task_id"])
        self.assertEqual(result["status"], "cancelled")
        self.assertIn("manual_override", self.codes())
        self.assertEqual(self.calls, [])

    async def test_delay_group_settles_only_after_last_branch(self):
        eid = self.store.create_execution(automation_id="home", execution_version=1,
                                          trigger_device="opple", trigger_state={}, trigger_reason="test")
        self.store.finish_execution(eid, "waiting_delay")
        def delay():
            return self.store.create_delayed_task(automation_id="home", execution_id=eid,
                device_id="multi", resource_key=None, action={"actions": []}, delay_seconds=30,
                execution_version=1)["task_id"]
        first, second = delay(), delay()
        def status():
            with self.store._connect() as conn:
                return conn.execute("SELECT status FROM automation_executions WHERE execution_id=?", (eid,)).fetchone()[0]
        await self.engine.execute_delayed_task(first)
        self.assertEqual(status(), "waiting_delay")
        self.engine.cancel_delayed_task(second)
        self.assertEqual(status(), "cancelled")

    async def test_interrupted_delay_is_not_replayed(self):
        task = self.store.create_delayed_task(automation_id="home", execution_id="interrupted",
            device_id="multi", resource_key=None, action={"actions": []}, delay_seconds=30, execution_version=1)
        self.assertTrue(self.store.claim_pending_task_for_run(task["task_id"]))
        self.engine.recover_pending_tasks()
        self.assertEqual(self.store.get_delayed_task(task["task_id"])["status"], "failed")
        self.assertIn("stale_task", self.codes())
        self.assertEqual(self.calls, [])

    async def test_external_write_boundary_and_channel(self):
        from app.automation.ownership import command_reservation, external_write
        from app.domain.models import ActionCommand
        from app.automation.device_hub import resource_key_for
        await self.light(True)
        async with external_write(self.engine, "ezviz:cam-bedroom", ["privacy_mask"]):
            self.assertEqual(self.store.get_ownership(KEY)["automation_id"], "home")
        cmd = ActionCommand(CAM, "device_set_value", property="privacy_mask", value=False, source="automation")
        async with command_reservation(self.engine, cmd) as allowed:
            self.assertFalse(allowed)
        async with external_write(self.engine, CAM, ["privacy_mask"], source="scene"):
            self.assertNotIn(KEY, self.engine.fences.proofs)
        await self.light(False)
        self.assertIn("other_owner", self.codes())
        self.assertEqual(self.calls, [True])
        self.assertEqual(resource_key_for("aupu", None, "device_off"), "aupu:mode")
        self.assertEqual(resource_key_for("purifier", None, "device_off"), "purifier:heating")

    async def test_fast_off_on_while_refreshing(self):
        await self.light(True)
        entered, resume = asyncio.Event(), asyncio.Event()
        async def pause(did, *args, **kw):
            if did == "opple":
                entered.set()
                await resume.wait()
                return {"online": True, "power": False}
            return await self.read(did)
        with patch("app.automation.engine.read_device_state", pause):
            off = asyncio.create_task(self.light(False))
            await asyncio.wait_for(entered.wait(), 2)
            on = asyncio.create_task(self.light(True))
            await asyncio.sleep(0)
            resume.set()
            await asyncio.gather(off, on)
        self.assertEqual(self.calls, [True])
