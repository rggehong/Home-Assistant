"""Media routes: isolated event/capture store, no network, ffmpeg or real images."""
from __future__ import annotations

import unittest
from pathlib import Path
from unittest.mock import patch

from tests._env import ensure_isolated_data_dir
from tests._t05_asgi import RouteCase
from app.core.container import container
from app.ezviz import CameraConfig, EzvizService
from app.ezviz_cloud import EzvizCloudClient, EzvizStore


class VendorStorageIsolation(unittest.TestCase):
    def test_import_time_singletons_use_the_test_directory(self):
        root = Path(ensure_isolated_data_dir()).resolve()
        store = container.ezviz.cloud.store
        for path in (store.db_path, store.capture_dir, container.xiaomi_scale.history_path,
                     container.xiaomi_scale.preferences_path):
            with self.subTest(name=path.name):
                self.assertTrue(path.resolve().is_relative_to(root))


class CameraRoutes(RouteCase):
    def setUp(self):
        super().setUp()
        self.store = EzvizStore(self.root / "events.db", self.root / "captures")
        self.cloud = EzvizCloudClient(store=self.store)
        with patch("app.ezviz.EzvizCloudClient", return_value=self.cloud):
            self.camera = EzvizService()
        config = CameraConfig("test", "门口", "192.0.2.1", "")
        self.enterContext(patch("app.ezviz._camera_config", return_value=(config,)))
        self.enterContext(patch.object(container, "ezviz", self.camera))
        self.sync = self.enterContext(patch.object(self.cloud, "sync"))
        self.call = self.enterContext(patch.object(self.cloud, "api_call", side_effect=AssertionError("unexpected cloud I/O")))
        self.verify = self.enterContext(patch.object(self.camera, "_verified", side_effect=AssertionError("unexpected camera I/O")))

    async def test_privacy_blocks_all_live_formats_and_local_and_cloud_snapshots(self):
        with patch.object(self.cloud, "is_privacy_enabled", return_value=True):
            for endpoint in ("live.mjpeg", "live.mp4", "live.mp3", "snapshot"):
                with self.subTest(endpoint=endpoint):
                    await self.api("GET", "/api/ezviz/test/" + endpoint, status=423)
            await self.api("POST", "/api/ezviz/test/capture", {}, status=423)
            await self.api("POST", "/api/ezviz/test/capture", {"source": "cloud"}, status=409)
            for path in ("ptz/start", "presets", "presets/3/move"):
                await self.api("POST", "/api/ezviz/test/" + path, {}, status=409)
        self.verify.assert_not_awaited()
        self.call.assert_not_awaited()
        self.assertEqual(self.store.list_captures(), [])

    async def test_privacy_status_also_blocks_stream_metadata(self):
        with patch.object(self.cloud, "serial_for", return_value="test"):
            self.cloud._status_by_serial["test"] = {"privacyStatus": 1}
            self.assertTrue(self.cloud.is_privacy_enabled("test"))
            await self.api("GET", "/api/ezviz/test/stream-info", status=423)
            self.verify.assert_not_awaited()
            self.cloud._status_by_serial["test"] = {"privacyStatus": 0}
            self.assertFalse(self.cloud.is_privacy_enabled("test"))

    async def test_snapshot_and_capture_lifecycle_in_private_store(self):
        jpeg = b"\xff\xd8\xff\xd9"
        with patch.object(self.camera, "snapshot", return_value=jpeg) as snapshot:
            headers, raw = await self.request("GET", "/api/ezviz/test/snapshot?quality=hd")
            snapshot.assert_awaited_once_with("test", quality="hd")
            self.assertIn("no-store", headers["cache-control"])
            self.assertEqual((headers["content-type"], raw), ("image/jpeg", jpeg))
            result = await self.api("POST", "/api/ezviz/test/capture", {"note": "测试"})
            snapshot.assert_awaited_with("test", quality="hd", bypass_cache=True)
        item = result["capture"]
        listing = await self.api("GET", "/api/ezviz/captures?camera_id=test")
        self.assertEqual([c["id"] for c in listing["captures"]], [item["id"]])
        await self.api("GET", item["image_url"], headers={}, status=401)
        headers, raw = await self.request("GET", item["image_url"])
        self.assertIn("private", headers["cache-control"])
        self.assertEqual(raw, jpeg)
        path = "/api/ezviz/captures/" + item["id"]
        await self.api("DELETE", path, headers=self.session("cross-site"), status=403)
        self.assertTrue((await self.api("DELETE", path))["ok"])
        await self.api("GET", item["image_url"], status=404)
        await self.api("DELETE", path, status=404)

    async def test_event_acknowledgement_is_scoped_and_default_read_never_syncs(self):
        for key in ("test", "other"):
            self.store.record_event(event_key=key, camera_id=key, camera_name=key,
                                    event_type="motion", summary="活动")
        listing = await self.api("GET", "/api/ezviz/events?camera_id=test")
        self.assertEqual(listing["unread_count"], 1)
        event, = listing["events"]
        ack = await self.api("POST", "/api/ezviz/events/ack", {"event_id": event["id"]})
        self.assertEqual(ack["acknowledged"], 1)
        self.assertEqual((await self.api("GET", "/api/ezviz/events"))["unread_count"], 1)
        self.assertEqual((await self.api("GET", "/api/ezviz/events?camera_id=test"))["unread_count"], 0)
        self.sync.assert_not_awaited()
        self.assertEqual((await self.api("GET", "/api/ezviz/stats"))["today_calls"], 0)

    async def test_templates_require_opt_in_and_status_refresh_is_explicit(self):
        templates = (await self.api("GET", "/api/ezviz/templates"))["templates"]
        self.assertTrue(templates)
        for template in templates:
            self.assertIs(template["rule"]["enabled"], False)
        with patch.object(self.camera, "status", return_value={"cameras": []}) as status:
            await self.api("GET", "/api/ezviz?force=true")
            status.assert_awaited_once_with(force_cloud=True)
        with patch.object(self.camera, "probe_stream_info", side_effect=TimeoutError("offline")) as probe:
            await self.api("GET", "/api/ezviz/test/stream-info?quality=hd", status=503)
            probe.assert_awaited_once_with("test", quality="hd")

    async def test_camera_commands_keep_explicit_false_and_ptz_parameters(self):
        await self.api("POST", "/api/ezviz/unknown/privacy", {"enabled": True}, status=404)
        await self.api("POST", "/api/ezviz/test/privacy", {"enabled": False},
                       headers=self.session("cross-site"), status=403)
        self.sync.assert_not_awaited()
        for path, method, args, kwargs in (
            ("privacy", "set_privacy", ("test", "门口", False), {}),
            ("defence", "set_defence", ("test", "门口", False), {}),
            ("indicator-light", "set_indicator_light", ("test", False), {}),
            ("mirror", "mirror_flip", ("test", "center"), {}),
            ("ptz/start", "ptz_start", ("test", "right"), {"speed": 2, "max_seconds": 1.5}),
            ("ptz/stop", "ptz_stop", ("test",), {"direction": "right"}),
        ):
            with self.subTest(path=path), patch.object(self.cloud, method, return_value={"ok": True}) as op:
                payload = {"direction": "right", "speed": 2, "max_seconds": 1.5} if path.startswith("ptz") else {"enabled": False}
                self.assertTrue((await self.api("POST", "/api/ezviz/test/" + path, payload))["ok"])
                op.assert_awaited_once_with(*args, **kwargs)

    async def test_preset_index_and_local_label(self):
        path = "/api/ezviz/test/presets"
        with patch.object(self.cloud, "add_preset", return_value={"ok": True}) as add:
            await self.api("POST", path, {"name": "门口"})
            add.assert_awaited_once_with("test", "门口")
        await self.api("PATCH", path + "/3", {"name": "窗边"})
        preset, = (await self.api("GET", path))["presets"]
        self.assertEqual((preset["preset_index"], preset["name"]), (3, "窗边"))
        for method, suffix, operation in (("POST", "/3/move", "move_preset"), ("DELETE", "/3", "delete_preset")):
            with patch.object(self.cloud, operation, return_value={"ok": True}) as op:
                await self.api(method, path + suffix)
                op.assert_awaited_once_with("test", 3)

    async def test_playback_requires_both_times_before_address_request(self):
        path = "/api/ezviz/test/playback"
        self.call.side_effect = None
        self.call.return_value = {"data": {"url": "https://media.example.invalid/stream.m3u8"}}
        with patch.object(self.cloud, "_require_serial", return_value="fixture"):
            await self.api("POST", path, {"start_time": "10:00"}, status=422)
            self.call.assert_not_awaited()
            result = await self.api("POST", path, {"start_time": "10:00", "stop_time": "10:30"})
        self.assertEqual(result["source"], "local")
        self.assertEqual(result["url"], self.call.return_value["data"]["url"])
        self.call.assert_awaited_once()
        params = self.call.await_args.args[1]
        self.assertEqual((params["type"], params["startTime"], params["stopTime"]), (2, "10:00", "10:30"))
