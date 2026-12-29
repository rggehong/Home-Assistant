"""T-13: exercise real stores, adapters, executor and bus; no device/network access."""
from __future__ import annotations

import asyncio
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, patch

import tests._env  # noqa: F401
from app import main
from app.adapters.gree.ac import GreeACAdapter
from app.adapters.platform import register_platform_adapters
from app.core.container import AppContainer
from app.domain.models import ActionCommand
from app.oven_schedules import OvenScheduleCreate, OvenScheduleStore
from app.purifier_schedules import PurifierScheduleCreate, PurifierScheduleStore, PurifierScheduleUpdate
from app.scheduling import ScheduleCoordinator, run_periodic
from app.timers import TimerCenter, TimerCreateRequest
from app.water_heater_schedules import CHINA_TZ, ZeroColdScheduleCreate, ZeroColdScheduleStore


class ScheduleTests(IsolatedAsyncioTestCase):
    now = datetime(2026, 12, 28, 7, 30, 10, tzinfo=CHINA_TZ)

    def setUp(self):
        root = self.enterContext(TemporaryDirectory())
        self.enterContext(patch.dict(os.environ, {"GREE_DATA_DIR": root}))
        self.s = AppContainer(
            registry=SimpleNamespace(cached=lambda: [], command=AsyncMock(return_value={"power": False})),
            aupu=SimpleNamespace(command=AsyncMock(return_value={"mode": 0})),
            sony_tv=SimpleNamespace(status=AsyncMock(return_value={"reachable": False}),
                                    set_power_verified=AsyncMock(return_value={"power": True})),
            plug=SimpleNamespace(status=AsyncMock(return_value={"online": True, "on": True}),
                                 command=AsyncMock(return_value={"on": False})),
            water_heater=SimpleNamespace(command=AsyncMock(return_value={"preheat": True})),
            purifier=SimpleNamespace(set_heating=AsyncMock(return_value={"result": "confirmed"})),
            steam_oven=SimpleNamespace(command=AsyncMock(return_value={"device_status": 1})),
            schedules=main.ScheduleStore(), timer_center=TimerCenter(Path(root) / "timers.db"),
            zero_cold_schedules=ZeroColdScheduleStore(), purifier_schedules=PurifierScheduleStore(),
            oven_schedules=OvenScheduleStore(),
        )
        register_platform_adapters(self.s)
        self.s.adapter_registry.register(GreeACAdapter(self.s.registry), prefixes=("ac:",))
        self.events = []
        self.s.event_bus.subscribe("action_executed", self.events.append)
        self.executor = self.s.device_executor
        self.enterContext(patch.object(main, "aupu_mode_lock", self.s.aupu_mode_lock))

    def power(self, target, action="off"):
        row = {"id": target, "device_id": target, "action": action, "status": "pending",
               "run_at": (datetime.now(timezone.utc) - timedelta(seconds=10)).isoformat()}
        self.s.schedules.items[target] = row
        return row

    def cook(self):
        return self.s.oven_schedules.add_rule(OvenScheduleCreate(start_time="07:30", work_model=4))

    def heat(self, start="07:30", end="09:00"):
        return self.s.purifier_schedules.add_rule(PurifierScheduleCreate(start_time=start, end_time=end))

    async def test_all_five_stores_share_executor_and_emit_one_final_event_per_write(self):
        s = self.s
        self.power("living")
        self.power(main.SONY_TV_DEVICE_ID, "on")
        self.power(main.AUPU_DEVICE_ID)
        self.power(main.MIJIA_PLUG_DEVICE_ID)
        self.heat()
        self.cook()
        s.zero_cold_schedules.add_rule(ZeroColdScheduleCreate(start_time="07:30", end_time="08:00"))
        timer = s.timer_center.create_timer(TimerCreateRequest(
            name="test", schedule_kind="daily", time_of_day="21:00",
            actions=[{"device_id": "plug", "action_type": "device_off"}]), s)
        with patch.object(self.executor, "execute", wraps=self.executor.execute) as execute:
            await s.schedules.tick(self.executor)
            await s.zero_cold_schedules.tick(None, executor=self.executor, now_cn=self.now)
            await s.purifier_schedules.tick(None, executor=self.executor, now_cn=self.now)
            await s.oven_schedules.tick(None, executor=self.executor, now=self.now)
            await s.timer_center.run_now(timer["id"], s)
        self.assertEqual(execute.await_count, 8)
        self.assertCountEqual([e.device_id for e in self.events],
                              ["ac:living", "tv", "aupu", "plug", "water-heater", "purifier", "oven", "plug"])
        self.assertEqual([e.source for e in self.events], ["schedule"] * 7 + ["timer"])
        self.assertTrue(all(e.payload["confirmed"] and e.payload["attempts"] == 1 for e in self.events))
        s.sony_tv.status.assert_not_awaited()
        s.sony_tv.set_power_verified.assert_awaited_once_with(True)
        self.assertEqual(s.plug.status.await_count, 1)  # V2 preflight still runs.
        await main.ScheduleStore().tick(self.executor)
        self.assertEqual(await OvenScheduleStore().tick(None, executor=self.executor, now=self.now), [])
        self.assertEqual(len(self.events), 8)

    async def test_no_readback_or_mismatch_never_claims_success(self):
        for index, reply in enumerate((None, {}, {"power": True})):
            row = self.power(str(index))
            self.s.registry.command.return_value = reply
            await self.s.schedules.tick(self.executor)
            self.assertEqual(row["status"], "failed")
            self.assertEqual(self.events[-1].payload["code"], "UNCONFIRMED")
        self.assertEqual(self.s.registry.command.await_count, 3)

    async def test_legacy_claim_is_not_retried_on_ambiguous_failure(self):
        row = self.power("bedroom", "on")
        self.s.registry.command.side_effect = TimeoutError()
        await self.s.schedules.tick(self.executor)
        await main.ScheduleStore().tick(self.executor)
        self.s.registry.command.assert_awaited_once()
        self.assertEqual(row["status"], "failed")
        self.assertEqual(len(self.events), 1)
        self.assertFalse(self.events[0].payload["confirmed"])

    async def test_untrusted_source_cannot_cook_or_skip_preflight(self):
        command = ActionCommand("oven", "scheduled_cook", source="schedule",
                                params={"work_model": 4, "temperature": 100, "minutes": 15})
        self.s.steam_oven.status = AsyncMock(return_value={"online": True})
        result = await self.executor.execute(command)
        self.assertEqual(result.code, "UNSUPPORTED_ACTION")
        self.s.steam_oven.status.assert_awaited_once()
        self.s.steam_oven.command.assert_not_awaited()

    async def test_missing_cooking_parameters_cannot_fall_back_to_driver_defaults(self):
        self.cook()
        oven = self.s.oven_schedules
        jobs = oven._load()
        jobs[0]["minutes"] = None
        oven._save(jobs)
        fired = await oven.tick(None, executor=self.executor, now=self.now)
        self.assertEqual(fired[0]["last_status"], "failed")
        self.s.steam_oven.command.assert_not_awaited()

    async def test_cooking_wrong_mode_does_not_confirm_or_retry(self):
        self.cook()
        self.s.steam_oven.command.return_value = {"device_status": 1, "work_model": 2}
        fired = await self.s.oven_schedules.tick(None, executor=self.executor, now=self.now)
        self.assertEqual(fired[0]["last_status"], "failed")
        self.assertFalse(self.events[-1].payload["confirmed"])
        self.s.steam_oven.command.assert_awaited_once()

    async def test_durable_oven_claim_blocks_replay_after_cancellation(self):
        self.cook()
        self.s.steam_oven.command.side_effect = asyncio.CancelledError
        with self.assertRaises(asyncio.CancelledError):
            await self.s.oven_schedules.tick(None, executor=self.executor, now=self.now)
        fresh = OvenScheduleStore()
        self.assertFalse(fresh.list_rules()[0]["enabled"])
        self.assertEqual(await fresh.tick(None, executor=self.executor, now=self.now), [])
        self.s.steam_oven.command.assert_awaited_once()

    async def test_deleted_oven_jobs_not_resurrected_or_sent(self):
        first, second = self.cook(), self.cook()
        oven = self.s.oven_schedules

        async def remove_while_waiting(cmd):
            oven.delete_rule(first["id"])
            oven.delete_rule(second["id"])
            self.cook()
            return {"device_status": 1}

        self.s.steam_oven.command.side_effect = remove_while_waiting
        await oven.tick(None, executor=self.executor, now=self.now)
        self.s.steam_oven.command.assert_awaited_once()
        remaining = oven.list_rules()
        self.assertEqual(len(remaining), 1)
        self.assertTrue(remaining[0]["enabled"])
        self.assertNotIn(remaining[0]["id"], [first["id"], second["id"]])

    async def test_delayed_heating_confirmation_single_event_and_concurrent_edit(self):
        rule = self.heat("06:00", "07:30")
        store = self.s.purifier_schedules
        reads = []

        async def status(*, refresh, force):
            self.assertFalse(self.events)
            reads.append((refresh, force))
            if len(reads) == 1:
                store.update_rule(rule["id"], PurifierScheduleUpdate(end_time="08:10"))
            return {"control": {"heating": len(reads) < 4}}

        self.s.purifier.status = status
        self.s.purifier.set_heating.return_value = {"result": "unconfirmed"}
        with patch("asyncio.sleep", new_callable=AsyncMock) as sleep:
            fired = await store.tick(None, executor=self.executor, now_cn=self.now)
        self.assertEqual([c.args[0] for c in sleep.await_args_list], [3, 4, 6, 7])
        self.assertEqual(reads, [(True, True)] * 4)
        self.assertEqual(fired[0]["last_off_status"], "ok")
        self.assertEqual(store.list_rules()[0]["end_time"], "08:10")
        self.assertEqual(len(self.events), 1)
        self.assertTrue(self.events[0].payload["confirmed"])
        self.s.purifier.set_heating.assert_awaited_once_with(False)

    async def test_legacy_preheat_requires_confirmation_and_never_powers_on(self):
        store = self.s.zero_cold_schedules
        store._save([{"id": "old", "repeat": "daily", "time": "07:30", "action": "on"}])
        self.s.water_heater.command.return_value = {"preheat": True, "command_confirmed": False}
        fired = await store.tick(None, executor=self.executor, now_cn=self.now)
        self.assertEqual(fired[0]["last_status"], "failed")
        self.assertEqual(await store.tick(None, executor=self.executor, now_cn=self.now), [])
        cmd = self.s.water_heater.command.await_args.args[0]
        self.assertEqual(cmd.model_dump(exclude_none=True), {"preheat": True})
        self.assertFalse(self.events[0].payload["confirmed"])

    async def test_queued_cooking_start_expires_while_first_command_waits(self):
        self.cook()
        self.cook()
        with patch("app.oven_schedules.datetime", wraps=datetime) as clock:
            clock.now.side_effect = [self.now, self.now, self.now + timedelta(minutes=2)]
            fired = await self.s.oven_schedules.tick(None, executor=self.executor)
        self.s.steam_oven.command.assert_awaited_once()
        self.assertEqual([r["last_status"] for r in fired], ["ok", "skipped"])
        self.assertEqual(len(self.events), 1)

    async def test_result_save_error_does_not_block_already_claimed_off(self):
        store = self.s.zero_cold_schedules
        store.add_rule(ZeroColdScheduleCreate(start_time="07:29", end_time="07:30"))
        write = store._save
        count = 0

        def fail_second(items):
            nonlocal count
            count += 1
            if count == 2:
                raise OSError("transient save error")
            write(items)

        async def confirm(cmd):
            return {"preheat": cmd.preheat}

        self.s.water_heater.command.side_effect = confirm
        with patch.object(store, "_save", side_effect=fail_second):
            await store.tick(None, executor=self.executor, now_cn=self.now)
        self.assertEqual([call.args[0].preheat for call in self.s.water_heater.command.await_args_list],
                         [True, False])
        self.assertEqual(store.list_rules()[0]["last_off_status"], "ok")

    async def test_coordinator_isolates_workers_and_drains_on_shutdown(self):
        coordinator = ScheduleCoordinator()
        blocked, done = asyncio.Event(), asyncio.Event()
        seen = []

        async def slow(*args, **kwargs):
            blocked.set()
            try:
                await asyncio.Event().wait()
            finally:
                done.set()

        async def tick():
            await blocked.wait()
            seen.append(True)
            if len(seen) == 1:
                raise RuntimeError("tick")
            await asyncio.Event().wait()

        async def power(*, executor):
            await run_periodic("power", tick, interval=0)

        self.s.schedules.run = power
        self.s.purifier_schedules.run_loop = slow
        self.s.timer_center.run_loop = AsyncMock()
        self.s.zero_cold_schedules.run_loop = AsyncMock()
        self.s.oven_schedules.run_loop = AsyncMock()
        coordinator.start(self.s)
        try:
            with self.assertRaises(RuntimeError):
                coordinator.start(self.s)
            async with asyncio.timeout(1):
                while len(seen) < 2:
                    await asyncio.sleep(0)
            self.s.timer_center.run_loop.assert_awaited_once_with(self.s)
            self.s.oven_schedules.run_loop.assert_awaited_once_with(executor=self.executor)
        finally:
            await coordinator.stop()
        self.assertTrue(done.is_set())
        await coordinator.stop()
        self.assertFalse(any(t.get_name().startswith("schedule:") for t in asyncio.all_tasks()))
