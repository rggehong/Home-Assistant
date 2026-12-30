"""Unit tests for Ezviz H.265 playback support, recording timeline query, and FFmpeg HLS session manager."""
from __future__ import annotations

import asyncio
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

from tests import _env  # noqa: F401
from app.ezviz_cloud import EzvizCloudClient
from app.ezviz_playback import PlaybackSessionManager


class EzvizPlaybackTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    async def test_get_playback_address_passes_support_h265_flag(self):
        store = MagicMock()
        cloud = EzvizCloudClient(store=store)
        cloud._cam_serial_map = {"cam-bedroom": "L29191784"}
        cloud.api_call = AsyncMock(return_value={"code": "200", "data": {"url": "https://open.ys7.com/test.m3u8", "expireTime": "2026-12-30 20:00:00"}})

        res = await cloud.get_playback_address("cam-bedroom", "2026-12-30 19:00:00", "2026-12-30 19:30:00", source="local")
        self.assertTrue(res["ok"])
        path, params = cloud.api_call.await_args.args
        self.assertEqual(path, "/api/lapp/v2/live/address/get")
        self.assertEqual(params["protocol"], 2)
        self.assertEqual(params["type"], 2)
        self.assertEqual(params["supportH265"], 1)

    async def test_list_recordings_sanitizes_serial_and_sorts_segments(self):
        store = MagicMock()
        cloud = EzvizCloudClient(store=store)
        cloud._cam_serial_map = {"cam-bedroom": "SECRET_SERIAL_999"}
        cloud.api_call = AsyncMock(return_value={
            "code": "200",
            "data": [
                {"startTime": 1798585773000, "endTime": 1798585817000, "deviceSerial": "SECRET_SERIAL_999", "localType": "ALARM", "crypt": 0},
                {"startTime": 1798585452000, "endTime": 1798585492000, "deviceSerial": "SECRET_SERIAL_999", "localType": "TIMING", "crypt": 1},
            ],
        })

        res = await cloud.list_recordings("cam-bedroom", "2026-12-30", source="local")
        self.assertTrue(res["ok"])
        self.assertEqual(res["count"], 2)
        self.assertNotIn("SECRET_SERIAL_999", str(res))
        self.assertLess(res["segments"][0]["start_ms"], res["segments"][1]["start_ms"])
        self.assertTrue(res["segments"][0]["encrypted"])
        self.assertFalse(res["segments"][1]["encrypted"])

    async def test_playback_session_manager_lifecycle_replacement_and_path_guard(self):
        mgr = PlaybackSessionManager(temp_root=Path(self.tmp.name) / "pb")
        mgr.STARTUP_WAIT_SEC = 2.0

        fake_procs: list[MagicMock] = []

        async def fake_exec(*cmd, **kwargs):
            # Create fake index.m3u8 and seg_00000.ts in the requested playlist dir
            pl_path = Path(cmd[-1])
            pl_path.write_text("#EXTM3U\n#EXTINF:2.0,\nseg_00000.ts\n", encoding="utf-8")
            (pl_path.parent / "seg_00000.ts").write_bytes(b"\x47" * 188)
            proc = MagicMock()
            proc.returncode = None
            proc.terminate = MagicMock(side_effect=lambda: setattr(proc, "returncode", 0))
            proc.kill = MagicMock(side_effect=lambda: setattr(proc, "returncode", -9))
            proc.wait = AsyncMock(return_value=0)
            fake_procs.append(proc)
            return proc

        with patch("asyncio.create_subprocess_exec", side_effect=fake_exec):
            s1 = await mgr.start_session("cam-bedroom", "https://open.ys7.com/secret_token_xyz.m3u8",
                                         start_time="2026-12-30 19:00:00", stop_time="2026-12-30 19:10:00")
            self.assertTrue(s1["ok"])
            self.assertEqual(s1["codec"], "h264+aac")
            self.assertNotIn("secret_token_xyz", str(s1))
            self.assertEqual(mgr.active_count(), 1)

            # Safe file read works; path traversal blocked
            found = mgr.get_file(s1["session_id"], "index.m3u8")
            self.assertIsNotNone(found)
            self.assertEqual(found[1], "application/vnd.apple.mpegurl")
            self.assertIsNone(mgr.get_file(s1["session_id"], "../etc/passwd"))
            self.assertIsNone(mgr.get_file("../bad", "index.m3u8"))

            # Starting a new session for same camera terminates old session
            s2 = await mgr.start_session("cam-bedroom", "https://open.ys7.com/secret2.m3u8",
                                         start_time="2026-12-30 19:10:00", stop_time="2026-12-30 19:20:00")
            self.assertEqual(mgr.active_count(), 1)
            fake_procs[0].terminate.assert_called_once()
            self.assertIsNone(mgr.get_file(s1["session_id"], "index.m3u8"))

            # Explicit stop cleans up process and directory
            stopped = await mgr.stop_session(s2["session_id"])
            self.assertTrue(stopped)
            self.assertEqual(mgr.active_count(), 0)
            fake_procs[1].terminate.assert_called_once()

        await mgr.shutdown()


if __name__ == "__main__":
    unittest.main()
