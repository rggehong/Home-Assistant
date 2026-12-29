"""ASGI authorization is shared, independent of PC/H5 headers. Offline adapters only."""
import secrets
import time
from unittest.mock import AsyncMock, patch

from fastapi import HTTPException
from starlette.requests import Request

from app import admin_db, admin_identity, admin_policy, telemetry
from app.core import auth
from app.core.container import container
from app.control_context import control_context
from app.timers import TimerCenter
from tests._t05_asgi import RouteCase


class AccessTests(RouteCase):
    def setUp(self):
        super().setUp()
        admin_db.migrate(admin_db.database())
        self.secret = secrets.token_hex(12) + "Yv!"
        self.enterContext(patch.object(container, "timer_center", TimerCenter(self.root/"timers.db")))

    async def user(self, role, devices=(), scenes=(), rooms=()):
        uid = (await self.api("POST", "/api/admin/users", dict(
            username=role, name="家庭成员", role=role, devices=list(devices), scenes=list(scenes), rooms=list(rooms),
            password=self.secret)))["id"]
        _, cookie, _ = admin_identity.login(role, self.secret, 900)
        return uid, {"Cookie": f"{auth.SESSION_COOKIE}={cookie}", "Sec-Fetch-Site":"same-origin"}

    async def test_viewer_filters_aggregates_and_both_surfaces(self):
        uid, hdr = await self.user("viewer", ["plug"])
        now = int(time.time())-2
        telemetry.persist([*telemetry.extract("plug", {"power": True}, "lan", now),
                           *telemetry.extract("tv", {"power": False}, "lan", now)])
        for path, key in (("capabilities", "devices"), ("admin/resources", "devices"),
                          ("admin/analytics/history","items"), ("admin/analytics/catalog", "devices")):
            result = await self.api("GET", "/api/" + path, headers=hdr)
            self.assertEqual([r["device_id"] for r in result[key]], ["plug"])
        with patch.object(container.plug, "command", new_callable=AsyncMock) as command:
            for surface in ("desktop", "h5"):
                await self.api("POST", "/api/plug/command", {"on":True},
                               headers={**hdr,"X-Control-Surface":surface}, status=403)
            command.assert_not_awaited()
        for path in ("tv","admin/users","admin/audit","admin/analytics/history.csv","timers",
                     "system/diagnostics","automations","ezviz","xiaomi-scale", "admin/analytics/config"):
            await self.request("GET", "/api/"+path, headers=hdr, status=403)
        await self.api("PATCH", "/api/admin/users/"+uid, {"enabled":False})
        await self.api("GET", "/api/admin/me", headers=hdr, status=401)

    async def test_member_authorized_control_denies_schedule_and_mixed_scene(self):
        _, hdr = await self.user("member", ["plug","tv"], ["cinema"])
        with patch.object(container.plug, "command", new_callable=AsyncMock, return_value={"on":False}) as cmd, \
                patch.object(container.automation_engine, "on_manual_control"), \
                patch.object(container.scene_manager, "run_scene", new_callable=AsyncMock) as run:
            await self.api("POST","/api/plug/command", {"on":False}, headers=hdr)
            await self.api("POST","/api/plug/command", {"on":True}, status=403,
                           headers={**hdr,"Sec-Fetch-Site":"cross-site"})
            for path in ("timers","automations","scenes/cinema/run","schedules","discover","admin/export"):
                await self.api("POST","/api/"+path, {}, headers=hdr, status=403)
            self.assertEqual(await self.api("GET","/api/scenes", headers=hdr), [])
            run.assert_not_awaited()
            cmd.assert_awaited_once()

    async def test_job_owner_revalidated_and_recovery_off_preserved(self):
        uid, hdr = await self.user("manager")
        result = await self.api("POST","/api/timers",
                                dict(name="离线", schedule_kind="countdown", countdown_minutes=30,
                                     actions=[dict(device_id="plug",action_type="device_on")]), headers=hdr)
        job = result["id"]
        self.assertEqual(admin_policy.job_actor("timer",job)["id"], uid)
        await self.api("PATCH","/api/admin/users/"+uid, {"enabled":False})
        with patch("app.timers.execute_device_action", new_callable=AsyncMock) as cmd:
            res = await container.timer_center.run_now(job, container)
            self.assertFalse(res["confirmed"])
            self.assertEqual(res["status"], "skipped")
            cmd.assert_not_awaited()
        with control_context("workflow_resume", timer_id=job):
            self.assertFalse(admin_policy.permit_action("plug","device_on",None,None))
            self.assertTrue(admin_policy.permit_action("plug","device_off",None,None))

    async def test_bath_member_cannot_replace_legacy_shutoff(self):
        _, headers = await self.user("member", ["aupu"])
        with patch.object(container.aupu, "status", return_value={"online": True, "configured": True}), \
             patch.object(container.aupu, "command", return_value={"online": True}) as send, \
             patch.object(container.schedules, "add", return_value={"id": "test"}) as create, \
             patch.object(container.schedules, "cancel_aupu_timers") as cancel:
            await self.api("POST", "/api/aupu/timed-mode", {"mode": 1}, headers=headers, status=403)
            create.assert_not_called()
            send.assert_not_awaited()
            await self.api("POST", "/api/aupu/command", {"mode": 1}, headers=headers)
            cancel.assert_not_called()
            await self.api("POST", "/api/aupu/command", {"mode": 0})
            cancel.assert_called_once()

    async def test_revoked_resume_cannot_notify_or_cancel(self):
        from types import SimpleNamespace
        from unittest.mock import Mock
        from app.automation.engine import AutomationEngine
        from app.timer_workflow import execute_workflow_nodes
        uid, _ = await self.user("manager")
        with admin_db.connection(write=True) as db:
            for kind in ("automation", "timer"):
                db.execute("INSERT INTO job_grants VALUES (?, 'job', ?)", (kind, uid))
        await self.api("PATCH", "/api/admin/users/"+uid, {"enabled": False})
        notice = AsyncMock(return_value={"ok": True})
        system = SimpleNamespace(alert_monitor=SimpleNamespace(send_notice=notice))
        engine = AutomationEngine(store=Mock())
        engine.bind_main(system)
        engine.store.create_delayed_task.return_value = {"task_id": "isolated", "scheduled_at": "2030-01-01T00:00:00Z"}
        ctx = dict(rule={"automation_id": "job", "name": "test"}, execution_id="e", execution_version=1)
        msg = {"type": "notify", "title": "test", "message": "test"}
        with patch.object(engine, "cancel_tasks_for_automation") as cancel, \
             patch.object(engine, "_arm_delay_timer") as arm, control_context("delay", automation_id="job"):
            await engine._run_action_list([msg, {"type": "cancel_task"}, {"type": "delay"}], ctx)
            cancel.assert_not_called()
            arm.assert_not_called()
            self.assertTrue(ctx["had_failure"])
            self.assertTrue(admin_policy.permit_action("plug", "device_off", None, None))
        with control_context("workflow_resume", timer_id="job"):
            result = await execute_workflow_nodes([msg], system)
            self.assertEqual(result["status"], "failed")
        notice.assert_not_awaited()

    async def test_camera_policy_audio_and_scope(self):
        actor = dict(id="x", role="member", all_devices=False, permissions=["device.view","video.live"])
        def camera(leaf, query=b"", cid="a"):
            from types import SimpleNamespace
            path = "/api/ezviz/{camera_id}/"+leaf
            req = Request({"type":"http","method":"GET","headers":[],"path":path, "query_string":query,
                           "path_params":{"camera_id":cid}, "route":SimpleNamespace(path=path)})
            with patch.object(admin_identity, "visible_devices", return_value={"ezviz:a"}):
                admin_policy.authorize(req, actor)
        camera("live.mp4", b"audio=false")
        for leaf in ("privacy","capture","playback","live.mp3","live.mp4","ptz/start","snapshot"):
            with self.assertRaises(HTTPException):
                camera(leaf)
        with self.assertRaises(HTTPException):
            camera("live.mp4", b"audio=false&audio=1")
        with self.assertRaises(HTTPException):
            camera("live.mjpeg", cid="b")

    async def test_scene_actual_write_only_independent_ids(self):
        import asyncio
        from app.scenes import _send
        from app.control_context import native_command_id
        async def sample(on):
            await asyncio.sleep(0)
            native_command_id("isolated-on" if on else "isolated-off")
            return {"confirmed": on}
        with control_context("scene", scene_id="cinema"):
            await asyncio.gather(_send("tv", "power", sample, True),
                                 _send("opple", "power", sample, False))
        with admin_db.connection() as db:
            records = db.execute("SELECT device_id,command_id,result FROM admin_audit WHERE scene_id='cinema'").fetchall()
            self.assertCountEqual([tuple(r) for r in records],
                                  [("tv","isolated-on","confirmed"), ("opple","isolated-off","unknown")])

    async def test_automation_revoked_before_send(self):
        uid, _ = await self.user("manager")
        with admin_db.connection(write=True) as db:
            db.execute("INSERT INTO job_grants VALUES ('automation','rule-a',?)", (uid,))
        with control_context("automation", automation_id="rule-a"):
            self.assertTrue(admin_policy.permit_action("plug","device_on",None,None))
            self.assertFalse(admin_policy.permit_action("ezviz:demo","device_set_value","privacy_mask",False))
            await self.api("PATCH","/api/admin/users/"+uid, {"enabled":False})
            self.assertFalse(admin_policy.permit_action("plug","device_on",None,None))
        with control_context("delay", automation_id="rule-a"):
            self.assertTrue(admin_policy.permit_action("plug","device_off",None,None))

    async def test_delegate_cannot_run_superusers_camera_timer(self):
        _, hdr = await self.user("manager")
        from app import admin_policy as policy
        job = {"id": "protected", "name":"受保护",
               "actions":[{"device_id":"ezviz:test", "action_type":"device_set_value",
                           "property":"privacy_mask","value":False}]}
        self.assertTrue(policy.executable("timer", "protected", job))
        with patch.object(container.timer_center, "get_timer", return_value=job), \
                patch("app.timers.execute_device_action", new_callable=AsyncMock) as cmd:
            await self.api("POST","/api/timers/protected/run", {}, headers=hdr, status=403)
            cmd.assert_not_awaited()

    async def test_modified_legacy_timer_requires_editor_grant(self):
        timer = {"name":"演练","schedule_kind":"countdown","countdown_minutes":15,
                 "actions":[{"device_id":"plug","action_type":"device_on"}]}
        original = await self.api("POST","/api/timers",timer)
        job = original["id"]
        uid, hdr = await self.user("manager")
        await self.api("PUT", "/api/timers/"+job, {**timer, "name":"演练更新"}, headers=hdr)
        self.assertEqual(admin_policy.job_actor("timer",job)["id"], "legacy")
        self.assertTrue(admin_policy.executable("timer",job,timer))
        await self.api("PATCH","/api/admin/users/"+uid, {"enabled":False})
        self.assertFalse(admin_policy.executable("timer",job,timer))
