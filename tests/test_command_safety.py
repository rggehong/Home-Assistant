import asyncio
import json
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import AsyncMock, patch

from fastapi import HTTPException
from pydantic import ValidationError

import tests._env  # noqa: F401
from app import main
from app.core.container import container
from app.aupu import AupuController


class CommandSafetyTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        folder = self.enterContext(tempfile.TemporaryDirectory())
        self.store = main.ScheduleStore.__new__(main.ScheduleStore)
        self.store.path = Path(folder) / "schedules.json"
        self.store.items = {}
        self.enterContext(patch.object(container, "schedules", self.store))
        self.enterContext(patch.object(main, "aupu_mode_lock", asyncio.Lock()))
        self.enterContext(patch.object(container, "aupu_mode_lock", main.aupu_mode_lock))
        self.enterContext(patch.object(main.aupu, "status", AsyncMock(
            return_value={"configured": True, "online": True, "mode": 0})))
        self.write = self.enterContext(patch.object(main.aupu, "command", AsyncMock(
            return_value={"mode": 2})))

    def payload(self, action="off", command=None):
        return main.ScheduleCreate(
            device_id=main.AUPU_DEVICE_ID, action=action, command=command,
            run_at=datetime.now(timezone.utc) + timedelta(minutes=15),
        )

    async def run_once(self):
        with patch.object(main.asyncio, "sleep", AsyncMock(side_effect=asyncio.CancelledError)):
            with self.assertRaises(asyncio.CancelledError):
                await self.store.run()

    async def test_normal_and_legacy_off_write_standby(self):
        item = await main.create_schedule(self.payload())
        self.assertEqual(item["command"], {"mode": 0})
        later = self.store.add(self.payload())
        item.pop("command")
        item["run_at"] = (datetime.now(timezone.utc) - timedelta(seconds=1)).isoformat()
        self.write.return_value = {"mode": 0}
        await self.run_once()
        self.write.assert_awaited_once_with(main.AupuCommand(mode=0))
        self.assertEqual(item["status"], "executed")
        self.assertNotIn(later["id"], self.store.items)

    async def test_failed_standby_is_not_reported_as_success(self):
        item = self.store.add(self.payload())
        item["run_at"] = (datetime.now(timezone.utc) - timedelta(seconds=1)).isoformat()
        later = self.store.add(self.payload())
        self.write.side_effect = main.AupuError("missing confirmation")
        await self.run_once()
        self.assertEqual(item["status"], "failed")
        self.assertIn(later["id"], self.store.items)

    async def test_no_implicit_heating_or_mismatched_command(self):
        for action, cmd in [("on", None), ("off", {"mode": 2}), ("on", {"mode": 2}),
                            ("off", {"light": True}), ("off", {"mode": 0, "light": True})]:
            with self.assertRaises(HTTPException) as error:
                await main.create_schedule(self.payload(action, cmd))
            self.assertEqual(error.exception.status_code, 422)
        for bad_mode in (0, 7, True, -1, 1.5):
            with self.assertRaises(ValidationError):
                main.AupuTimedMode(mode=bad_mode)
        self.assertFalse(self.store.items)
        self.write.assert_not_awaited()

    async def test_timed_start_is_protected_before_write_and_replaces_previous_timer(self):
        old = self.store.add(self.payload())
        async def check_timer(command):
            saved = json.loads(self.store.path.read_text(encoding="utf-8"))
            self.assertEqual(saved[-1]["command"], {"mode": 0})
            self.assertEqual(saved[-1]["status"], "pending")
            self.assertIn(old["id"], self.store.items)
            return {"mode": command.mode}
        self.write.side_effect = check_timer
        result = await main.aupu_timed_mode(main.AupuTimedMode(mode=2))
        item = result["schedule"]
        self.assertEqual(result["device"]["mode"], 2)
        self.assertEqual(list(self.store.items), [item["id"]])
        self.assertIn("模式2", item["label"])
        seconds = (datetime.fromisoformat(item["run_at"]) - datetime.now(timezone.utc)).total_seconds()
        self.assertAlmostEqual(seconds, 1800, delta=5)

    async def test_failed_timer_write_does_not_start_or_lose_existing_protection(self):
        old = self.store.add(self.payload())
        with patch.object(self.store, "save", side_effect=OSError("read only")):
            with self.assertRaises(HTTPException):
                await main.aupu_timed_mode(main.AupuTimedMode(mode=2))
        self.assertEqual(list(self.store.items), [old["id"]])
        self.write.assert_not_awaited()

    async def test_lost_ack_keeps_shutdown_timer(self):
        self.write.side_effect = main.AupuError("lost ack")
        with self.assertRaises(HTTPException) as error:
            await main.aupu_timed_mode(main.AupuTimedMode(mode=2))
        self.assertIn("已保留自动关闭", error.exception.detail)
        self.assertEqual(list(self.store.items.values())[0]["command"], {"mode": 0})

    async def test_voice_standby_cancels_timer_but_light_switch_does_not(self):
        self.store.add(self.payload())
        await main.aupu_command(main.AupuCommand(light=True))
        self.assertEqual(len(self.store.items), 1)
        await main._run_personal_command(main.parse_personal_command("关浴霸"))
        self.write.assert_awaited_with(main.AupuCommand(mode=0))
        self.assertFalse(self.store.items)

    async def test_cannot_report_deleted_during_dispatch(self):
        row = self.store.add(self.payload())
        row.update(device_id="fake-ac", run_at=(datetime.now(timezone.utc) - timedelta(seconds=1)).isoformat())
        async def blocked(target, command):
            with self.assertRaises(HTTPException) as error:
                await main.delete_schedule(row["id"])
            self.assertEqual(error.exception.status_code, 409)
            return {"id": target, "power": command.power}
        with patch.object(main.registry, "command", AsyncMock(side_effect=blocked)) as write:
            await self.run_once()
        write.assert_awaited_once()
        self.assertEqual(row["status"], "executed")

    async def test_voice_ac_mode_and_decimal_temperature(self):
        bedroom = {"id": "bedroom", "room": "主卧", "online": True}
        with patch.object(main.registry, "refresh", AsyncMock(return_value=[bedroom])), \
             patch.object(main.registry, "command", AsyncMock(return_value=bedroom)) as send:
            for phrase, expected in [("主卧空调制冷", main.Command(mode="cool")),
                                     ("关主卧空调", main.Command(power=False)),
                                     ("主卧空调调到25.5度", main.Command(target_temperature=25.5))]:
                result = await main._run_personal_command(main.parse_personal_command(phrase))
                self.assertIn("主卧", result)
                send.assert_awaited_with("bedroom", expected)
            self.assertEqual(send.await_count, 3)

    async def test_unrelated_light_stays_untouched(self):
        with patch.object(main.opple_light, "command", AsyncMock()) as write:
            for phrase in ("打开客厅灯", "关闭主卧灯", "打开小房间灯"):
                await main._run_personal_command(main.parse_personal_command(phrase))
            write.assert_not_awaited()

    async def test_aupu_refuses_empty_ack_and_unverified_standby(self):
        heater = AupuController()
        with patch.object(heater, "_load_config", return_value={"token": "mock"}), \
             patch.object(heater, "_miio_send", return_value=[]) as send, \
             patch.object(main.asyncio, "sleep", AsyncMock()):
            with self.assertRaises(main.AupuError):
                await heater.command(main.AupuCommand(mode=0))
            send.return_value = [{"code": 0}]
            with self.assertRaises(main.AupuError):
                await heater.command(main.AupuCommand(mode=0))
            with patch.object(heater, "_read", return_value={"mode": 2}):
                with self.assertRaises(main.AupuError):
                    await heater.command(main.AupuCommand(mode=0))
