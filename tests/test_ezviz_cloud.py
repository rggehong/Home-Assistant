"""Unit tests for Ezviz Open Platform client, capability normalizer, PTZ watchdog, privacy guard, and SQLite store."""
from __future__ import annotations

import asyncio
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from app.automation.capabilities import build_ezviz_camera_spec
from app.ezviz import EzvizService
from app.ezviz_cloud import (
    EzvizCloudClient,
    EzvizCloudError,
    EzvizStore,
    mask_serial,
    normalize_capabilities,
)


class EzvizCloudTests(unittest.TestCase):
    def test_mask_serial(self):
        self.assertEqual(mask_serial("J40545985"), "J40***985")
        self.assertEqual(mask_serial("12345"), "***")
        self.assertEqual(mask_serial(""), "")
        self.assertEqual(mask_serial(None), "")

    def test_normalize_capabilities_honest_boundaries(self):
        raw_cap = {
            "support_ptz": "1",
            "ptz_left_right": "1",
            "ptz_top_bottom": "1",
            "support_preset_alarm": "1",
            "ptz_center_mirror": "1",
            "support_privacy": "1",
            "support_defence": "1",
            "support_capture": "1",
            "support_disk": "1",
            "support_human_filter": "1",
        }
        st = {"diskNum": 1, "cloudStatus": 2}
        caps = normalize_capabilities(raw_cap, st, has_local_rtsp=True, has_onvif_events=True, light_supported=True)
        self.assertTrue(caps["live_hd"])
        self.assertTrue(caps["audio_listen"])
        self.assertTrue(caps["ptz"])
        self.assertTrue(caps["ptz_presets"])
        self.assertTrue(caps["privacy_mask"])
        self.assertTrue(caps["defence"])
        self.assertTrue(caps["indicator_light"])
        self.assertTrue(caps["sd_storage"])
        self.assertTrue(caps["local_playback"])
        self.assertFalse(caps["cloud_storage"])
        self.assertFalse(caps["cloud_playback"])
        self.assertFalse(caps["zoom"])

        unknown_caps = normalize_capabilities(None, None, has_local_rtsp=True, has_onvif_events=False)
        self.assertTrue(unknown_caps["live_hd"])
        self.assertIsNone(unknown_caps["ptz"])
        self.assertIsNone(unknown_caps["privacy_mask"])
        self.assertIsNone(unknown_caps["defence"])

    def test_store_presets_captures_events_and_stats(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            store = EzvizStore(db_path=tmp_path / "ezviz.db", capture_dir=tmp_path / "caps")

            p1 = store.upsert_preset("cam-living", 1, "门口")
            self.assertEqual(p1["preset_index"], 1)
            self.assertEqual(p1["name"], "门口")
            store.upsert_preset("cam-living", 1, "玄关")
            self.assertEqual(store.list_presets("cam-living")[0]["name"], "玄关")
            self.assertTrue(store.delete_preset("cam-living", 1))
            self.assertEqual(store.list_presets("cam-living"), [])

            cap = store.save_capture("cam-living", "客厅摄像头", b"\xff\xd8\xff\xe0testjpeg", note="测试")
            self.assertTrue(cap["image_url"].endswith("/image"))
            f = store.get_capture_file(cap["id"])
            self.assertIsNotNone(f)
            self.assertTrue(f.read_bytes().startswith(b"\xff\xd8"))
            self.assertEqual(len(store.list_captures("cam-living")), 1)
            self.assertTrue(store.delete_capture(cap["id"]))
            self.assertIsNone(store.get_capture_file(cap["id"]))

            ev1 = store.record_event(
                event_key="alarm:1001",
                camera_id="cam-living",
                camera_name="客厅摄像头",
                event_type="motion_detected",
                summary="移动侦测告警",
                severity="warning",
            )
            ev_dup = store.record_event(
                event_key="alarm:1001",
                camera_id="cam-living",
                camera_name="客厅摄像头",
                event_type="motion_detected",
                summary="移动侦测告警",
            )
            self.assertIsNotNone(ev1)
            self.assertIsNone(ev_dup)
            self.assertEqual(len(store.list_events("cam-living")), 1)
            self.assertEqual(store.ack_events(), 1)
            self.assertTrue(store.list_events("cam-living")[0]["acknowledged"])

            store.record_api_call("/api/lapp/device/list", ok=True)
            store.record_api_call("/api/lapp/device/list", ok=False, error="10002:expired")
            stats = store.get_api_stats(days=1)
            self.assertEqual(stats["today_calls"], 2)
            self.assertEqual(stats["today_errors"], 1)

    def test_privacy_guard_and_ptz_watchdog(self):
        async def _run():
            with tempfile.TemporaryDirectory() as tmp:
                tmp_path = Path(tmp)
                store = EzvizStore(db_path=tmp_path / "ezviz.db", capture_dir=tmp_path / "caps")
                client = EzvizCloudClient(store=store)
                client._cam_serial_map = {"cam-living": "J40545985"}
                client._privacy_by_serial = {"J40545985": True}

                with self.assertRaises(EzvizCloudError) as cm:
                    await client.ptz_start("cam-living", "left")
                self.assertEqual(cm.exception.status_code, 409)
                self.assertEqual(cm.exception.code, "PRIVACY_LOCKED")

                with self.assertRaises(EzvizCloudError) as cm2:
                    await client.move_preset("cam-living", 1)
                self.assertEqual(cm2.exception.status_code, 409)

                svc = EzvizService()
                svc.cloud = client
                with self.assertRaises(PermissionError):
                    svc._assert_not_private("cam-living")

                client._privacy_by_serial["J40545985"] = False
                calls: list[tuple[str, dict]] = []

                async def fake_api(path: str, params=None, *, allow_error: bool = False):
                    calls.append((path, dict(params or {})))
                    return {"code": "200", "data": {}}

                client.api_call = fake_api  # type: ignore[method-assign]
                res = await client.ptz_start("cam-living", "left", speed=1, max_seconds=0.5)
                self.assertTrue(res["ok"])
                await asyncio.sleep(0.65)
                paths = [p for p, _ in calls]
                self.assertIn("/api/lapp/device/ptz/start", paths)
                self.assertIn("/api/lapp/device/ptz/stop", paths)
                await client.stop_all_watchdogs()

        asyncio.run(_run())

    def test_rate_limit_enforced(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            store = EzvizStore(db_path=tmp_path / "ezviz.db", capture_dir=tmp_path / "caps")
            client = EzvizCloudClient(store=store)
            for _ in range(3):
                client._check_rate_limit("test_bucket", 3, 60.0)
            with self.assertRaises(EzvizCloudError) as cm:
                client._check_rate_limit("test_bucket", 3, 60.0)
            self.assertEqual(cm.exception.status_code, 429)

    def test_build_ezviz_camera_spec(self):
        cam = SimpleNamespace(camera_id="cam-living", name="客厅摄像头", protocol="onvif")
        cinfo = {
            "capabilities": {
                "privacy_mask": True,
                "defence": True,
                "indicator_light": True,
                "ptz_presets": True,
            }
        }
        spec = build_ezviz_camera_spec(cam, cinfo)
        self.assertEqual(spec.device_id, "ezviz:cam-living")
        self.assertTrue(spec.schedule_supported)
        cap_names = {c.capability for c in spec.capabilities}
        self.assertTrue(
            {"online", "last_event_type", "capture", "privacy_mask", "defence", "indicator_light", "preset_index"} <= cap_names
        )


if __name__ == "__main__":
    unittest.main()
