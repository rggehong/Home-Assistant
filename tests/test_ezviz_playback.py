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
            proc.stderr = None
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


    def test_admin_policy_authorizes_playback_routes_and_enforces_scope(self):
        from types import SimpleNamespace
        from fastapi import HTTPException
        from app import admin_policy
        from app.core.container import container

        def make_req(method, route_path, path_params=None):
            return SimpleNamespace(
                method=method,
                path_params=path_params or {},
                query_params=SimpleNamespace(get=lambda k, d=None: d, getlist=lambda k: []),
                scope={"route": SimpleNamespace(path=route_path)},
                state=SimpleNamespace(),
            )

        super_actor = {"id": "legacy", "role": "super", "all_devices": True, "permissions": []}
        viewer_only = {"id": "u1", "role": "member", "all_devices": False, "devices": ["ezviz:cam-bedroom"], "permissions": ["device.view", "video.live"]}
        pb_actor = {"id": "u2", "role": "member", "all_devices": False, "devices": ["ezviz:cam-bedroom"], "permissions": ["device.view", "video.playback", "video.audio"]}

        from app import admin_identity
        with patch.object(admin_policy, "available", return_value=True), patch.object(admin_identity, "visible_devices", side_effect=lambda a: None if a.get("all_devices") else set(a.get("devices") or [])):
            self._run_policy_assertions(admin_policy, make_req, super_actor, viewer_only, pb_actor, container)

    def _run_policy_assertions(self, admin_policy, make_req, super_actor, viewer_only, pb_actor, container):
        from fastapi import HTTPException
        # Superuser allowed on recordings & playback/session
        admin_policy.authorize(make_req("GET", "/api/ezviz/{camera_id}/recordings", {"camera_id": "cam-bedroom"}), super_actor)
        admin_policy.authorize(make_req("POST", "/api/ezviz/{camera_id}/playback/session", {"camera_id": "cam-bedroom"}), super_actor)

        # Member without video.playback denied (403)
        with self.assertRaises(HTTPException) as ctx:
            admin_policy.authorize(make_req("GET", "/api/ezviz/{camera_id}/recordings", {"camera_id": "cam-bedroom"}), viewer_only)
        self.assertEqual(ctx.exception.status_code, 403)

        # Member with video.playback + video.audio allowed on scoped camera, denied on other camera
        admin_policy.authorize(make_req("GET", "/api/ezviz/{camera_id}/recordings", {"camera_id": "cam-bedroom"}), pb_actor)
        admin_policy.authorize(make_req("POST", "/api/ezviz/{camera_id}/playback/session", {"camera_id": "cam-bedroom"}), pb_actor)
        with self.assertRaises(HTTPException) as ctx2:
            admin_policy.authorize(make_req("POST", "/api/ezviz/{camera_id}/playback/session", {"camera_id": "cam-living"}), pb_actor)
        self.assertEqual(ctx2.exception.status_code, 403)

        # Session media file route enforces per-camera ownership via session_owner()
        from types import SimpleNamespace
        stub_ezviz = container.ezviz or SimpleNamespace(playback=SimpleNamespace(session_owner=lambda sid: None))
        with patch.object(container, "ezviz", stub_ezviz):
            with patch.object(stub_ezviz.playback, "session_owner", return_value="cam-bedroom"):
                admin_policy.authorize(make_req("GET", "/api/ezviz/playback/sessions/{session_id}/{filename}", {"session_id": "a" * 24, "filename": "index.m3u8"}), pb_actor)
                admin_policy.authorize(make_req("DELETE", "/api/ezviz/playback/sessions/{session_id}", {"session_id": "a" * 24}), pb_actor)
            with patch.object(stub_ezviz.playback, "session_owner", return_value="cam-living"):
                with self.assertRaises(HTTPException) as ctx3:
                    admin_policy.authorize(make_req("GET", "/api/ezviz/playback/sessions/{session_id}/{filename}", {"session_id": "a" * 24, "filename": "index.m3u8"}), pb_actor)
                self.assertEqual(ctx3.exception.status_code, 403)

    async def test_9048_slate_detection_on_single_ffmpeg_stderr_and_zero_double_pull(self):
        from app.ezviz_cloud import EzvizCloudError

        mgr = PlaybackSessionManager(temp_root=Path(self.tmp.name) / "pb_slate")
        mgr.STARTUP_WAIT_SEC = 2.0
        spawn_count = 0

        async def fake_slate_ffmpeg(*cmd, **kwargs):
            nonlocal spawn_count
            spawn_count += 1
            self.assertEqual(cmd[0], "ffmpeg")
            lines = [
                b"  Stream #0:0: Video: h264 (High), yuv420p, 512x288, 2.0 fps, 5 tbr\n",
                b"Output #0, hls, to 'index.m3u8':\n",
                b"",
            ]
            it = iter(lines)
            proc = MagicMock()
            proc.returncode = None
            proc.stderr = None
            proc.stderr = MagicMock()
            proc.stderr.readline = AsyncMock(side_effect=lambda: next(it, b""))
            proc.terminate = MagicMock(side_effect=lambda: setattr(proc, "returncode", 0))
            proc.kill = MagicMock(side_effect=lambda: setattr(proc, "returncode", -9))
            proc.wait = AsyncMock(return_value=0)
            return proc

        with patch("asyncio.create_subprocess_exec", side_effect=fake_slate_ffmpeg):
            with self.assertRaises(EzvizCloudError) as ctx:
                await mgr.start_session("cam-bedroom", "https://open.ys7.com/slate.m3u8",
                                        start_time="2026-12-30 17:40:28", stop_time="2026-12-30 17:41:10")
            self.assertEqual(ctx.exception.status_code, 429)
            self.assertEqual(ctx.exception.code, "CLOUD_CONCURRENCY_9048")
            self.assertEqual(spawn_count, 1)
            self.assertEqual(mgr.active_count(), 0)
            diag = mgr.list_sessions()
            self.assertEqual(diag["recent"][0]["exit_reason"], "cloud_concurrency_9048_slate")
        await mgr.shutdown()

    async def test_20x_rapid_switch_stress_and_same_window_reuse_zero_leaks(self):
        mgr = PlaybackSessionManager(temp_root=Path(self.tmp.name) / "pb_stress")
        mgr.STARTUP_WAIT_SEC = 2.0
        spawned: list[MagicMock] = []

        async def fake_exec(*cmd, **kwargs):
            pl_path = Path(cmd[-1])
            pl_path.write_text("#EXTM3U\n#EXTINF:2.0,\nseg_00000.ts\n", encoding="utf-8")
            (pl_path.parent / "seg_00000.ts").write_bytes(b"\x47" * 188)
            proc = MagicMock()
            proc.returncode = None
            proc.stderr = None
            proc.terminate = MagicMock(side_effect=lambda: setattr(proc, "returncode", 0))
            proc.kill = MagicMock(side_effect=lambda: setattr(proc, "returncode", -9))
            proc.wait = AsyncMock(return_value=0)
            spawned.append(proc)
            return proc

        with patch("asyncio.create_subprocess_exec", side_effect=fake_exec):
            last = None
            for i in range(20):
                cam = "cam-bedroom" if i % 2 == 0 else "cam-living"
                last = await mgr.start_session(
                    cam, f"https://open.ys7.com/clip_{i}.m3u8",
                    start_time=f"2026-12-30 10:{i:02d}:00", stop_time=f"2026-12-30 10:{i:02d}:40",
                )
                self.assertEqual(mgr.active_count(), 1)
                self.assertFalse(last["reused"])

            reused = await mgr.start_session(
                "cam-living", "https://open.ys7.com/clip_19.m3u8",
                start_time="2026-12-30 10:19:00", stop_time="2026-12-30 10:19:40",
            )
            self.assertTrue(reused["reused"])
            self.assertEqual(reused["session_id"], last["session_id"])
            self.assertEqual(len(spawned), 20)

            for p in spawned[:-1]:
                self.assertEqual(p.returncode, 0)
            self.assertIsNone(spawned[-1].returncode)

            await mgr.stop_session(last["session_id"])
            self.assertEqual(mgr.active_count(), 0)
            self.assertEqual(spawned[-1].returncode, 0)
            self.assertEqual(list(mgr.temp_root.iterdir()), [])
        await mgr.shutdown()





    async def test_local_rtsp_transport_uses_rtsp_flags_and_skips_cloud_slate(self):
        from app.ezviz_playback import PlaybackSessionManager
        import tempfile, shutil
        from pathlib import Path
        from unittest.mock import patch

        tmp = Path(tempfile.mkdtemp(prefix="pb_rtsp_test_"))
        mgr = PlaybackSessionManager(temp_root=tmp)
        captured_cmds = []

        class FakeProc:
            def __init__(self, work_dir):
                self.returncode = None
                self.stderr = None
                (work_dir / "index.m3u8").write_text("#EXTM3U\n#EXTINF:2.0,\nseg_00000.ts\n", encoding="utf-8")
                (work_dir / "seg_00000.ts").write_bytes(b"tsdata")

            def terminate(self):
                self.returncode = 0

            def kill(self):
                self.returncode = -9

            async def wait(self):
                self.returncode = 0
                return 0

        async def fake_exec(*cmd, **kwargs):
            captured_cmds.append(list(cmd))
            playlist = Path(cmd[-1])
            return FakeProc(playlist.parent)

        try:
            with patch("asyncio.create_subprocess_exec", side_effect=fake_exec):
                res = await mgr.start_session(
                    "cam-bedroom",
                    "rtsp://admin:test@192.168.0.117:554/Streaming/tracks/101?starttime=20261230T174028Z&endtime=20261230T174110Z",
                    start_time="2026-12-30 17:40:28",
                    stop_time="2026-12-30 17:41:10",
                    source="local",
                    transport="local_rtsp",
                )
            self.assertEqual(res["transport"], "local_rtsp")
            self.assertEqual(len(captured_cmds), 1)
            cmd = captured_cmds[0]
            self.assertIn("-rtsp_transport", cmd)
            self.assertIn("tcp", cmd)
            self.assertNotIn("-reconnect", cmd)
            await mgr.stop_session(res["session_id"])
        finally:
            await mgr.shutdown()
            shutil.rmtree(tmp, ignore_errors=True)


class LiveStreamReaperTests(unittest.IsolatedAsyncioTestCase):
    async def test_reap_process_falls_back_to_kill_on_stubborn_ffmpeg(self):
        from app.ezviz import EzvizService

        class StubbornProc:
            def __init__(self):
                self.returncode = None
                self.terminated = False
                self.killed = False

            def terminate(self):
                self.terminated = True

            def kill(self):
                self.killed = True
                self.returncode = -9

            async def wait(self):
                while self.returncode is None:
                    await asyncio.sleep(0.05)
                return self.returncode

        svc = EzvizService()
        proc = StubbornProc()
        svc._register_stream(("cam-living", "video"), proc)
        await svc._reap_process(proc, timeout=0.05)
        svc._unregister_stream(("cam-living", "video"), proc)

        self.assertTrue(proc.terminated)
        self.assertTrue(proc.killed)
        self.assertEqual(proc.returncode, -9)
        self.assertEqual(len(svc._active_by_key), 0)
        self.assertEqual(len(svc._active_streams), 0)

    async def test_stop_camera_streams_terminates_matching_camera_only(self):
        from app.ezviz import EzvizService

        class DummyProc:
            def __init__(self):
                self.returncode = None
                self.terminated = False
                self.killed = False

            def terminate(self):
                self.terminated = True

            def kill(self):
                self.killed = True
                self.returncode = -9

        svc = EzvizService()
        p1 = DummyProc()
        p2 = DummyProc()
        svc._register_stream(("cam-living", "video"), p1)
        svc._register_stream(("cam-bedroom", "video"), p2)

        stopped = svc.stop_camera_streams("cam-living")
        self.assertEqual(stopped, 1)
        self.assertTrue(p1.terminated)
        self.assertFalse(p2.terminated)
        # Clean up p2
        p1.returncode = 0
        p2.returncode = 0




    def test_start_session_cyclomatic_complexity_reduced(self):
        import ast
        from pathlib import Path
        src = (Path(__file__).resolve().parents[1] / "app" / "ezviz_playback.py").read_text(encoding="utf-8")
        tree = ast.parse(src)
        for node in ast.walk(tree):
            if isinstance(node, ast.AsyncFunctionDef) and node.name == "start_session":
                cc = 1
                for sub in ast.walk(node):
                    if isinstance(sub, (ast.If, ast.For, ast.AsyncFor, ast.While, ast.ExceptHandler, ast.With, ast.AsyncWith, ast.IfExp, ast.comprehension)):
                        cc += 1
                    elif isinstance(sub, ast.BoolOp):
                        cc += len(sub.values) - 1
                self.assertLessEqual(cc, 15, f"start_session CC too high: {cc}")
                return
        self.fail("start_session not found")


if __name__ == "__main__":
    unittest.main()
