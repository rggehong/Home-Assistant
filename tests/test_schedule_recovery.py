"""Exercise the durable scheduler with temporary files and isolated fake devices."""

import asyncio
import json
import os
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, patch

import tests._env  # noqa: F401
from app import main


class RecoveryTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        folder = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.dict(os.environ, {"GREE_DATA_DIR": folder}))
        self.store = main.ScheduleStore()
        self.now = datetime.now(timezone.utc)
        self.send = self.enterContext(patch.object(main.registry, "command", AsyncMock(
            side_effect=lambda target, cmd: {"id": target, "power": cmd.power})))
        self.plug = self.enterContext(patch.object(main.plug, "command", AsyncMock(return_value={"on": False})))
        self.tv = self.enterContext(patch.object(main.sony_tv, "set_power_verified", AsyncMock()))
        self.bath = self.enterContext(patch.object(main.aupu, "command", AsyncMock(return_value={"mode": 0})))
        self.enterContext(patch.object(main, "aupu_mode_lock", asyncio.Lock()))

    def task(self, action, seconds_ago, device="bedroom"):
        row = {
            "id": str(len(self.store.items)),
            "device_id": device,
            "run_at": (self.now - timedelta(seconds=seconds_ago)).isoformat(),
            "action": action,
            "status": "pending",
        }
        self.store.items[row["id"]] = row
        return row

    async def tick(self):
        with patch.object(main.asyncio, "sleep", AsyncMock(side_effect=asyncio.CancelledError)):
            with self.assertRaises(asyncio.CancelledError):
                await self.store.run()

    def disk(self):
        return json.loads(self.store.path.read_text(encoding="utf-8"))

    @unittest.skipUnless(hasattr(os, "O_DIRECTORY"), "directory sync is POSIX-only")
    async def test_post_replace_error_keeps_committed_job_visible_and_retries(self):
        with self.assertLogs(main.scheduler_logger, "ERROR"), \
             patch.object(main.os, "fsync", side_effect=[None, OSError("directory sync")]):
            item = self.store.add(main.ScheduleCreate(device_id="bedroom", action="on",
                                                      run_at=self.now + timedelta(minutes=10)))
        self.assertEqual(self.disk(), [item])
        self.assertIn(item["id"], self.store.items)
        self.assertTrue(self.store._directory_pending)
        await self.tick()
        self.assertFalse(self.store._directory_pending)
        self.send.assert_not_awaited()

    async def test_out_of_order_backlog_uses_scheduled_time_not_creation_order(self):
        latest = self.task("on", 20)
        old = self.task("off", 3600)
        future = self.task("off", -600)
        await self.tick()
        self.send.assert_awaited_once_with("bedroom", main.Command(power=True))
        self.assertEqual([r["status"] for r in (latest, old, future)], ["executed", "skipped", "pending"])

    async def test_simultaneous_and_later_shutdown_take_priority(self):
        self.task("off", 5)
        self.task("on", 5)
        self.task("on", 60, main.MIJIA_PLUG_DEVICE_ID)
        self.task("off", 30, main.MIJIA_PLUG_DEVICE_ID)
        await self.tick()
        self.send.assert_awaited_once_with("bedroom", main.Command(power=False))
        self.plug.assert_awaited_once_with(main.PlugCommand(on=False))

    async def test_late_start_is_skipped_but_old_shutoff_is_not(self):
        old = self.task("off", 3600)
        expired = self.task("on", 121)
        tv = self.task("on", 600, main.SONY_TV_DEVICE_ID)
        self.task("off", 3600, main.AUPU_DEVICE_ID)
        await self.tick()
        self.assertEqual((old["status"], expired["status"], tv["status"]), ("executed", "skipped", "skipped"))
        self.send.assert_awaited_once_with("bedroom", main.Command(power=False))
        self.tv.assert_not_awaited()
        self.bath.assert_awaited_once_with(main.AupuCommand(mode=0))

    async def test_claim_precedes_gateway_and_restart_never_replays_uncertain_start(self):
        self.task("on", 5)
        seen = []

        async def interrupt(*args):
            seen.append(self.disk()[0]["status"])
            raise asyncio.CancelledError()

        self.send.side_effect = interrupt
        with self.assertRaises(asyncio.CancelledError):
            await self.store.run()
        self.assertEqual(seen, ["executing"])
        self.store = main.ScheduleStore()
        await self.tick()
        self.assertEqual(self.send.await_count, 1)
        self.assertEqual(self.disk()[0]["status"], "failed")

    async def test_restart_resumes_interrupted_shutdown(self):
        self.task("off", 3600)["status"] = "executing"
        self.store.save()
        self.store = main.ScheduleStore()
        await self.tick()
        self.send.assert_awaited_once_with("bedroom", main.Command(power=False))
        self.assertEqual(self.disk()[0]["status"], "executed")

    async def test_failed_persistence_blocks_start_not_shutdown_and_retries_only_save(self):
        self.task("on", 3)
        self.task("off", 3, "living")
        with patch.object(self.store, "save", side_effect=OSError("full")), \
             self.assertLogs(main.scheduler_logger, level="ERROR"):
            await self.tick()
        await self.tick()
        self.send.assert_awaited_once_with("living", main.Command(power=False))
        self.assertEqual([row["status"] for row in self.disk()], ["failed", "executed"])

    async def test_outcome_is_persisted_before_starting_next_command(self):
        self.task("on", 20, "earlier")
        self.task("on", 10, "later")
        seen = []

        async def record(target, command):
            seen.append([row["status"] for row in self.disk()])
            return {"id": target, "power": command.power}

        self.send.side_effect = record
        await self.tick()
        self.assertEqual(seen, [["executing", "pending"], ["executed", "executing"]])
        self.assertEqual([row["status"] for row in self.disk()], ["executed", "executed"])

    async def test_newly_due_shutoff_displaces_start_while_other_device_is_slow(self):
        self.task("off", 10, "living")
        self.task("on", 5)
        later = self.task("off", -30)

        async def advance(target, command):
            later["run_at"] = (self.now - timedelta(seconds=1)).isoformat()
            return {"id": target, "power": command.power}

        self.send.side_effect = advance
        await self.tick()
        self.assertEqual([(x.args[0], x.args[1].power) for x in self.send.await_args_list],
                         [("living", False), ("bedroom", False)])

    async def test_cancelling_newer_start_during_other_device_preserves_shutdown(self):
        self.task("off", 10, "living")
        off = self.task("off", 60)
        start = self.task("on", 5)

        async def cancel(target, command):
            if target == "living":
                self.store.remove([start["id"]])
            return {"id": target, "power": command.power}

        self.send.side_effect = cancel
        await self.tick()
        self.assertEqual(off["status"], "executed")
        self.assertEqual([(x.args[0], x.args[1].power) for x in self.send.await_args_list],
                         [("living", False), ("bedroom", False)])
