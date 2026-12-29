"""Offline PC-11 resource lifecycle. No app.main or live device controller."""
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace as NS
import json
import time
import unittest
from unittest.mock import patch

from fastapi import HTTPException
from pydantic import ValidationError

from app import admin_db, admin_resources
from app.core.container import AppContainer
from app.routers import resources as api


class ResourceTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "admin.db"
        self.enterContext(patch.object(admin_db, "database", return_value=self.path))
        self.ctx = AppContainer()
        self.ctx.registry = NS(cached=lambda: [])
        self.enterContext(patch.object(admin_resources, "container", self.ctx))
        admin_db.migrate(self.path)
        row = dict(automation_id="rule1", enabled=False, name="条件引用", conditions={"device_id": "purifier"})
        self.ctx.automation_engine = NS(store=NS(list_rules=lambda: [row], list_delayed_tasks=lambda **kw: []))
        self.ctx.timer_center = NS(
            list_timers=lambda: [dict(id="t1", name="到家", enabled=True, workflow_nodes=[
                {"branches": [{"nodes": [{"scene_id": "home_cool"}]}]}])],
            list_checkpoints=lambda **kw: [dict(id="c", timer_name="后半程", remaining_nodes=[{"device_id": "tv"}])],
            list_followups=lambda **kw: [],
        )
        self.ctx.schedules = NS(items={"s": dict(id="s", device_id="sony-living-tv", status="pending")})
        self.ctx.purifier_schedules = NS(list_rules=lambda: [dict(id="p", enabled=True)])

    def device(self, did="purifier"):
        return next(x for x in api.overview()["devices"] if x["device_id"] == did)

    def test_missing_db_does_not_initialize(self):
        path = self.path.with_name("absent.db")
        with patch.object(admin_db, "database", return_value=path):
            with self.assertRaises(HTTPException) as caught:
                api.overview()
            self.assertEqual(503, caught.exception.status_code)
            self.assertFalse(path.exists())

    def test_read_only_catalog_and_auth_sanitization(self):
        marker = "not-for-display"
        self.ctx.dreame = NS(_load=lambda: dict(access_token=marker, expires_at=1))
        self.ctx.alert_monitor = NS(cached_connectivity=lambda: {"dreame": True},
                                    _connectivity={"dreame": (time.monotonic(), True)})
        result = api.overview()
        self.assertNotIn(marker, json.dumps(result))
        self.assertIn("gree", {b["id"] for b in result["brands"]})
        brand = next(b for b in result["brands"] if b["id"] == "dreame")
        self.assertEqual(("expired", "online"), (brand["token_status"], brand["connection"]))
        self.assertTrue(brand["last_connection"])
        tables = admin_db.inspect(self.path)["tables"]
        for table in ("admin_devices", "admin_rooms", "admin_categories", "admin_brand_aliases"):
            self.assertEqual(0, tables[table])
        api.edit_alias("dreame", api.Alias(alias="家庭"))
        self.assertIn("家庭", [b["alias"] for b in api.overview()["brands"]])

    def test_lifecycle_identity_and_policy(self):
        self.assertFalse(self.device()["registered"])
        cat = api.create_category(api.Category(name="厨房设备"))["id"]
        api.edit_category(cat, api.CategoryEdit(icon="home", sort_order=4))
        api.register(api.Register(device_id="purifier", category_id=cat, name="饮用水", favorite=True))
        api.edit_device("purifier", api.DeviceEdit(enabled=False, notes="厨房"))
        self.assertFalse(admin_resources.get_policy()["purifier"]["enabled"])
        with self.assertRaises(HTTPException):
            api.register(api.Register(device_id="purifier"))
        api.remove_device("purifier", api.Remove(confirm=True))
        self.assertTrue(self.device()["removed"])
        self.assertFalse(self.device()["registered"])
        with self.assertRaises(HTTPException):
            api.edit_device("purifier", api.DeviceEdit(enabled=True))
        api.register(api.Register(device_id="purifier"))
        row = self.device()
        self.assertFalse(row["hidden"])
        self.assertTrue(row["enabled"] and row["favorite"])
        self.assertEqual((row["name"], row["category_id"], row["device_type"]), ("饮用水", cat, "purifier"))

    def test_room_move_atomic_and_tombstone(self):
        old = self.device()["room_id"]
        new = api.create_room(api.Room(name="新厨房"))["id"]
        api.edit_room(old, api.RoomEdit(name="原厨房"))
        self.assertEqual("原厨房", self.device()["room"])
        with self.assertRaises(HTTPException):
            api.move(api.Move(device_ids=["purifier", "unknown"], room_id=new))
        self.assertEqual({}, admin_resources.get_policy())
        api.remove_room(old, api.RemoveRoom(target_id=new))
        self.assertEqual("新厨房", self.device()["room"])
        self.assertNotIn(old, {r["id"] for r in api.overview()["rooms"]})
        api.edit_room(new, api.RoomEdit(enabled=False))
        with self.assertRaises(HTTPException):
            api.move(api.Move(device_ids=["tv"], room_id=new))
        api.remove_room(new, api.RemoveRoom(target_id=None))
        self.assertIsNone(self.device()["room_id"])

    def test_impact_including_indirect_and_pending(self):
        refs = api.impact("purifier")
        self.assertEqual(["t1"], [r["id"] for r in refs["workflows"]])
        self.assertEqual({"t1", "purifier:p"}, {r["id"] for r in refs["timers"]})
        self.assertFalse(refs["rules"][0]["enabled"])
        self.assertIn("home_heat", {s["id"] for s in refs["scenes"]})
        self.assertEqual("legacy:s", api.impact("tv")["timers"][0]["id"])
        self.assertEqual("checkpoint:c", api.impact("tv")["workflows"][0]["id"])
        self.ctx.timer_center = None
        with self.assertRaises(HTTPException) as ex:
            api.remove_device("purifier", api.Remove(confirm=True))
        self.assertEqual(503, ex.exception.status_code)
        self.assertEqual({}, admin_resources.get_policy())

    def test_scene_targets_use_original_rooms(self):
        self.ctx.registry = NS(cached=lambda: [dict(id="aa", room="客厅"), dict(id="bb", room="主卧")])
        self.assertIn("ac:aa", admin_resources.scene_targets("sleep"))
        self.assertNotIn("ac:bb", admin_resources.scene_targets("home_cool"))
        self.assertIn("ac:bb", admin_resources.scene_targets("away"))

    def test_cold_dynamic_catalog_retains_metadata(self):
        api.create_category(api.Category(name="空调"))
        room = api.create_room(api.Room(name="影音室"))["id"]
        self.ctx.registry = NS(cached=lambda: [dict(id="aa", room="影音室", online=True)])
        self.assertEqual(room, self.device("ac:aa")["room_id"])
        api.register(api.Register(device_id="ac:aa", name="我的空调"))
        self.ctx.registry = NS(cached=lambda: [])
        device = self.device("ac:aa")
        self.assertEqual("我的空调", device["name"])
        self.assertFalse(device["available"])
        self.assertEqual("unknown", device["connection"])

    def test_reject_arbitrary_metadata(self):
        for payload in (dict(enabled="false"), dict(device_id="tv"), dict(name=" "), dict(sort_order=-1)):
            with self.assertRaises(ValidationError):
                api.DeviceEdit(**payload)
        with self.assertRaises(HTTPException):
            api.register(api.Register(device_id="not-in-catalogue"))
        with self.assertRaises(HTTPException):
            api.remove_device("tv", api.Remove(confirm=False))
        with self.assertRaises(HTTPException):
            api.create_category(api.Category(name="照明"))
        with self.assertRaises(HTTPException):
            api.edit_device("tv", api.DeviceEdit(name=None))
        self.assertEqual({}, admin_resources.get_policy())
