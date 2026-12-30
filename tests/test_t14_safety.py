"""Offline DR1600HF2 control + scheduler integration; no real API/network."""
import json
from datetime import datetime, timedelta
from unittest.mock import AsyncMock, patch

from app.automation.device_hub import resource_key_for
from app.automation.engine import AutomationEngine
from app.automation.store import AutomationStore
from app.control_context import control_context, provenance
from app.core.container import container
from app.purifier import PurifierControlError
from tests._t05_asgi import RouteCase

from app.adapters.platform import AOSmithPurifierAdapter
from app.domain.models import ActionCommand
from app.purifier_schedules import PurifierScheduleCreate, PurifierScheduleStore, PurifierScheduleUpdate
from tests import test_purifier_control as fixtures


class SafetyTests(RouteCase):
    def setUp(self):
        super().setUp()
        self.enterContext(patch("asyncio.sleep", new_callable=AsyncMock))
        self.mock = fixtures.PurifierControlTests()
        self.mock.setUp()
        self.addCleanup(self.mock.doCleanups)
        self.ctrl = self.mock.ctrl
        self.ctrl.path = self.root / "purifier.json"
        self.store = PurifierScheduleStore()
        engine = AutomationEngine(AutomationStore(self.root / "automation.db"))
        self.enterContext(patch.multiple(container, purifier=self.ctrl, purifier_schedules=self.store,
                                         device_executor=None, automation_engine=engine))
        self.now = datetime(2026, 12, 29, 9, tzinfo=fixtures.CHINA)
        self.rule = self.store.add_rule(PurifierScheduleCreate(start_time="09:00", end_time="11:00"))
        self.rid = self.rule["id"]

    def send(self, on):
        m = self.mock
        m.t += timedelta(seconds=6)
        m.cloud.side_effect = [m.home(), m.detail(int(not on)), ({"status": 200}, ""), m.detail(int(on), age=0)]

    async def start(self):
        self.send(True)
        result = await self.store.tick(self.ctrl, now_cn=self.now)
        self.assertEqual(result[0]["last_on_status"], "ok")
        self.assertTrue(self.store.list_rules()[0]["heating_owned"])

    async def test_removed_rule_still_protects_after_restart_once(self):
        await self.start()
        self.store.delete_rule(self.rid)
        self.send(False)
        for _ in range(2):
            await PurifierScheduleStore().tick(self.ctrl, now_cn=self.now + timedelta(hours=2))
        self.assertEqual(self.mock.paths().count(fixtures.WRITE), 2)
        audit = (self.root / "purifier_safety.json").read_text()
        for sensitive in ("fixture-device", "mock-auth", "mock-family", "mock-user"):
            self.assertNotIn(sensitive, audit)
        commands = json.loads(audit)["commands"]
        self.assertEqual([c["source"] for c in commands], ["schedule", "protection"])
        self.assertEqual(commands[0]["schedule_id"], self.rid)
        self.assertNotEqual(commands[0]["command_id"], commands[1]["command_id"])
        self.assertIs(commands[0]["before"]["heating"], False)
        self.assertIs(commands[1]["after"]["heating"], False)

    async def test_manual_override_cancels_old_end(self):
        await self.start()
        self.mock.cloud.side_effect = [self.mock.home(), self.mock.detail(1, age=0)]
        await self.ctrl.set_heating(True)
        self.assertFalse(self.store.list_rules()[0]["heating_owned"])
        self.send(False)
        await self.store.tick(self.ctrl, now_cn=self.now + timedelta(hours=2))
        self.assertEqual(self.mock.paths().count(fixtures.WRITE), 1)

    async def test_boolean_and_power(self):
        self.mock.cloud.side_effect = [self.mock.home(), self.mock.detail(0)]
        adapter = AOSmithPurifierAdapter(self.ctrl)
        snapshot = (await adapter.read_state("purifier", force=True)).reported
        self.assertIs(snapshot["power"], True)
        self.assertIs(snapshot["heating"], False)
        self.ctrl.set_heating = AsyncMock()
        res = await adapter.execute(ActionCommand("purifier", "device_set_value", property="heating", value="false"))
        self.assertFalse(res.ok)
        self.ctrl.set_heating.assert_not_awaited()

    async def test_explicit_pause_and_stop_requires_origin_and_does_not_retry(self):
        await self.start()
        route = "/api/purifier/schedules/" + self.rid + "?stop_heating=true"
        await self.request("PUT", route, {"enabled": False}, headers=self.session("cross-site"), status=403)
        await self.request("PUT", route, {"enabled": True}, status=422)
        self.assertTrue(self.store.list_rules()[0]["enabled"])
        self.send(False)
        result = await self.api("PUT", route, {"enabled": False}, headers=self.session())
        self.assertFalse(result["enabled"])
        self.assertEqual(result["heating_stop"]["status"], "confirmed")
        self.assertEqual((await self.api("DELETE", route))["heating_stop"]["status"], "skipped")
        self.assertEqual(self.mock.paths().count(fixtures.WRITE), 2)

    async def test_overlapping_pause_must_not_end_other_rule(self):
        await self.start()
        other = self.store.add_rule(PurifierScheduleCreate(start_time="10:00", end_time="12:00"))
        self.mock.cloud.side_effect = [self.mock.home(), self.mock.detail(1, age=0)]
        await self.store.tick(self.ctrl, now_cn=self.now + timedelta(hours=1))
        reply = await self.api("DELETE", "/api/purifier/schedules/" + self.rid + "?stop_heating=true")
        self.assertEqual(reply["heating_stop"]["status"], "skipped")
        self.send(False)
        await self.store.tick(self.ctrl, now_cn=self.now + timedelta(hours=2))
        self.assertEqual(self.mock.paths().count(fixtures.WRITE), 1)
        await self.store.tick(self.ctrl, now_cn=self.now + timedelta(hours=3))
        self.assertEqual(self.mock.paths().count(fixtures.WRITE), 2)
        self.assertEqual(self.ctrl.safety.load()["commands"][-1]["schedule_id"], other["id"])

    async def test_overnight_pause_keeps_deadline_only(self):
        self.store.update_rule(self.rid, PurifierScheduleUpdate(start_time="23:00", end_time="06:00"))
        self.now = self.now.replace(hour=23)
        await self.start()
        result = await self.api("PUT", "/api/purifier/schedules/" + self.rid, {"enabled": False})
        self.assertTrue(result["heating_owned"])
        self.assertIn("2026-12-30T06:00", result["protection_until"])
        self.send(False)
        await self.store.tick(self.ctrl, now_cn=self.now + timedelta(hours=7))
        self.assertEqual(self.mock.paths().count(fixtures.WRITE), 2)

    async def test_expired_protection_warns_without_replay(self):
        await self.start()
        self.store.delete_rule(self.rid)
        await self.store.tick(self.ctrl, now_cn=self.now + timedelta(hours=2, seconds=301))
        self.assertTrue(self.ctrl.safety.alerts())
        self.assertEqual(self.mock.paths().count(fixtures.WRITE), 1)

    async def test_different_device_not_closed(self):
        await self.start()
        self.mock.cloud.side_effect = [self.mock.home("replacement"), self.mock.detail(1, dev_id="replacement")]
        result = await self.api("DELETE", "/api/purifier/schedules/" + self.rid + "?stop_heating=true")
        self.assertEqual(result["heating_stop"]["status"], "failed")
        self.assertEqual(self.mock.paths().count(fixtures.WRITE), 1)
        self.assertTrue(self.ctrl.safety.alerts())

    async def test_corrupt_journal_blocks_start_but_not_manual_off(self):
        self.ctrl.safety.path.write_text("{", encoding="utf-8")
        self.send(True)
        with self.assertRaises(PurifierControlError):
            await self.ctrl.set_heating(True)
        self.send(False)
        self.assertEqual((await self.ctrl.set_heating(False))["result"], "confirmed")
        self.assertEqual(self.mock.paths().count(fixtures.WRITE), 1)
        self.assertEqual(self.ctrl.safety.path.read_text(), "{")

    async def test_unconfirmed_close_ignores_old_timestamp_and_never_resends(self):
        await self.start()
        m = self.mock
        m.cloud.side_effect = [m.home(), m.detail(1, age=0), ({"status": 200}, ""),
                               *[m.detail(0, age=0)] * 3, *[m.home(), m.detail(0, age=0)] * 4]
        res = await self.api("DELETE", "/api/purifier/schedules/" + self.rid + "?stop_heating=true")
        self.assertEqual(res["heating_stop"]["status"], "unconfirmed")
        await self.store.tick(self.ctrl, now_cn=self.now + timedelta(hours=2))
        self.assertEqual(m.paths().count(fixtures.WRITE), 2)
        self.assertTrue(self.ctrl.safety.alerts())

    async def test_observed_rise_warns_but_read_only(self):
        m = self.mock
        m.cloud.side_effect = [m.home(), m.detail(0), m.home(), m.detail(1, age=1),
                               m.home(), m.detail(0, age=0)]
        for active in (False, True, False):
            await self.ctrl.status(force=True)
            self.assertEqual(bool(self.ctrl.safety.alerts()), active)
        self.assertNotIn(fixtures.WRITE, m.paths())
        self.assertEqual(self.ctrl.safety.load()["history"][0]["water_c"], 42)

    async def test_nested_context_and_manual_header(self):
        self.send(True)
        with control_context("timer", timer_id="tm", run_id="run"):
            with control_context("scene", scene_id="cooking"):
                await self.ctrl.set_heating(True)
        self.assertEqual(provenance(), {})
        self.send(False)
        result = await self.api("POST", "/api/purifier/command", {"heating": False},
                                headers={**self.session(), "X-Control-Surface": "detail"})
        a, b = self.ctrl.safety.load()["commands"]
        self.assertEqual((a["source"], a["timer_id"], a["scene_id"]), ("timer", "tm", "cooking"))
        self.assertEqual(b["actor"], "household_session")
        self.assertEqual(container.automation_engine.store.get_ownership("purifier:heating")["owner_type"], "manual")
        self.assertEqual((b["source"], b["surface"], b["command_id"]), ("manual", "detail", result["command_id"]))

    def test_legacy_alias_is_not_power(self):
        self.assertEqual(resource_key_for("purifier", None, "device_on"), "purifier:heating")
        self.assertEqual(resource_key_for("tv", None, "device_on"), "tv:power")

    async def test_no_reopening_one_minute_window_after_end(self):
        self.store.update_rule(self.rid, PurifierScheduleUpdate(end_time="09:01"))
        m = self.mock
        m.cloud.side_effect = [m.home(), m.detail(0), ({"status": 200}, ""), m.detail(1, age=0)]
        await self.store.tick(self.ctrl, now_cn=self.now + timedelta(seconds=70))
        self.assertNotIn(fixtures.WRITE, m.paths())

    async def test_late_confirmation_keeps_initial_evidence(self):
        await self.start()
        m = self.mock
        m.t += timedelta(seconds=6)
        m.cloud.side_effect = [m.home(), m.detail(1), ({"status": 200}, ""),
                               *[m.detail(1)] * 3, m.home(), m.detail(0, age=0)]
        reply = await self.api("DELETE", "/api/purifier/schedules/" + self.rid + "?stop_heating=true")
        self.assertEqual(reply["heating_stop"]["status"], "confirmed")
        last = self.ctrl.safety.load()["commands"][-1]
        self.assertEqual((last["initial_result"], last["result"]), ("unconfirmed", "confirmed"))
        self.assertFalse(self.ctrl.safety.alerts())
        self.assertEqual(m.paths().count(fixtures.WRITE), 2)

    async def test_does_not_claim_preexisting_manual_enable(self):
        self.mock.cloud.side_effect = [self.mock.home(), self.mock.detail(1)]
        await self.store.tick(self.ctrl, now_cn=self.now)
        self.assertFalse(self.store.list_rules()[0]["heating_owned"])
        self.send(False)
        await self.store.tick(self.ctrl, now_cn=self.now + timedelta(hours=2))
        self.assertNotIn(fixtures.WRITE, self.mock.paths())

    async def test_interrupted_close_is_not_replayed(self):
        await self.start()
        self.assertTrue(self.ctrl.safety.claim_close(self.rid))
        await PurifierScheduleStore().tick(self.ctrl, now_cn=self.now + timedelta(hours=2))
        self.assertTrue(self.ctrl.safety.alerts())
        self.assertEqual(self.mock.paths().count(fixtures.WRITE), 1)

    async def test_older_off_does_not_revoke_guard(self):
        await self.start()
        m = self.mock
        m.cloud.side_effect = [m.home(), m.detail(0, age=10)]
        await self.ctrl.status(force=True)
        self.assertTrue(self.store.list_rules()[0]["heating_owned"])

    async def test_regressed_read_cannot_report_unchanged_or_allow_new_start(self):
        await self.start()
        m = self.mock
        m.cloud.side_effect = [m.home(), m.detail(0, age=30)]
        with self.assertRaises(PurifierControlError):
            await self.ctrl.set_heating(False)
        self.assertTrue(self.store.list_rules()[0]["heating_owned"])
        self.assertEqual(m.paths().count(fixtures.WRITE), 1)

    async def test_crash_between_intent_and_reply_alerts_without_replay(self):
        await self.start()
        store = self.ctrl.safety
        data = store.load()
        data["commands"][-1].update(result="in_flight", at=(self.mock.t - timedelta(minutes=5)).isoformat())
        store.save(data)
        self.assertTrue(store.alerts())
        await PurifierScheduleStore().tick(self.ctrl, now_cn=self.now)
        self.assertEqual(self.mock.paths().count(fixtures.WRITE), 1)

    async def test_uncertain_manual_off_prevents_duplicate_scheduled_off(self):
        await self.start()
        m = self.mock
        m.cloud.side_effect = [m.home(), m.detail(1, age=0), ({"status": 200}, ""), *[m.detail(1, age=0)] * 3]
        self.assertEqual((await self.ctrl.set_heating(False))["result"], "unconfirmed")
        self.ctrl._control_wait_until = 0
        self.send(False)
        await self.store.tick(self.ctrl, now_cn=self.now + timedelta(hours=2))
        self.assertEqual(m.paths().count(fixtures.WRITE), 2)
        self.assertTrue(self.ctrl.safety.alerts())

    async def test_older_reply_cannot_resolve_uncertain_manual_off(self):
        await self.start()
        m = self.mock
        m.cloud.side_effect = [m.home(), m.detail(1, age=0), ({"status": 200}, ""), *[m.detail(1, age=0)] * 3,
                               m.home(), m.detail(0, age=10)]
        await self.ctrl.set_heating(False)
        self.assertTrue((await self.ctrl.status(force=True))["stale"])
        self.assertTrue(self.ctrl.safety.alerts())
