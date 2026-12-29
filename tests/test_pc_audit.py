"""Use real ASGI routing on a private temporary database; never dispatch device I/O."""
import json
import os
import secrets
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from fastapi import Depends, FastAPI, HTTPException, Request
from tests.test_p9_fixes_and_integration import _asgi_request

from app import admin_audit as audit, admin_db
from app.control_context import audit_context, control_context
from app.core import auth
from app.domain.executor import DeviceExecutor
from app.domain.models import ActionCommand, ActionResult, DeviceStateSnapshot
from app.purifier_safety import PurifierSafety
from app.routers import audit as routes


class AuditTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.dict(os.environ, SMARTHOME_DATA_DIR=str(self.folder)))
        self.assertEqual(admin_db.database(), self.folder / "admin.db")
        admin_db.migrate(admin_db.database())
        self.secret = secrets.token_urlsafe(18)
        self.actor = {"id": "42", "username": "testuser", "role": "super"}

    def test_signed_scope_and_journal_dedupe(self):
        native = PurifierSafety(self.folder)
        with audit_context(request_state={"principal": self.actor}, request_id="req"):
            with control_context("timer", timer_id="timer-A", run_id="r"):
                cmd = native.command("heating", False, "control", 2)
                cmd.update(result="confirmed", after={"heating": False})
                self.assertTrue(audit.record_command(device_id="purifier", action="set", result="confirmed",
                                                     duration_ms=20, params={"password": self.secret}))
        with control_context("manual", surface="desktop"):
            other = native.command("heating", True, "control", 2)
            other.update(result="unconfirmed")
        # The native writer is POSIX-only. Test the read-through adapter with its actual file schema.
        native.path.write_text(json.dumps({"commands": [cmd, other], "history": [], "windows": {}}), encoding="utf-8")
        result = audit.query(task="timer-A", user="TEST", result="confirmed", device_id="purifier")
        self.assertEqual(result["total"], 1)
        self.assertEqual(result["items"][0]["command_id"], cmd["command_id"])
        detail = audit.detail(result["items"][0]["id"])
        self.assertEqual(detail["params"], {"heating": False})
        self.assertEqual(detail["after"]["heating"], False)
        self.assertEqual(audit.query()["total"], 2)
        self.assertEqual(audit.command_stats({"purifier"}, 0, int(time.time())+1)["confirmed_rate"], 50)
        self.assertNotIn(self.secret, json.dumps(detail))

    async def test_executor_source_stats_snapshot_and_missing_storage(self):
        device = "lamp:a"
        outcome = ActionResult(False, False, device, code="UNCONFIRMED", error=self.secret,
                               state={"power": False, "token": self.secret})
        adapter = SimpleNamespace(retry_writes=False, execute=AsyncMock(return_value=outcome),
                                  read_state=AsyncMock(return_value=DeviceStateSnapshot(online=True, reported={"power": True})))
        executor = DeviceExecutor(SimpleNamespace(resolve=lambda key: adapter), SimpleNamespace(publish=AsyncMock()))
        cmd = ActionCommand(device, "device_set_value", "power", False, params={"password": self.secret})
        with control_context("automation", automation_id="a1", execution_id="e1"):
            self.assertIs(await executor.execute(cmd), outcome)
        item = audit.query(source="automation", task="e1")["items"][0]
        self.assertEqual(item["result"], "unknown")
        detail = audit.detail(item["id"])
        self.assertEqual(detail["rule_id"], "a1")
        self.assertEqual(detail["failure"], "UNCONFIRMED")
        self.assertEqual(detail["before"], {"power": True})
        self.assertEqual(detail["after"], {"power": False})
        self.assertEqual(detail["params"], {"power": False})
        self.assertNotIn(self.secret, json.dumps(detail))
        with patch.object(admin_db, "database", return_value=self.folder / "absent.db"):
            self.assertIs(await executor.execute(cmd), outcome)
            self.assertFalse((self.folder / "absent.db").exists())
        self.assertEqual(adapter.execute.await_count, 2)
        self.assertEqual(audit.query()["total"], 1)
        self.assertEqual(audit.command_stats({device}, 0, int(time.time()) + 1)["confirmed_rate"], 0)

    async def test_api_exports_filters_and_redaction(self):
        app = FastAPI()
        app.add_middleware(audit.AuditMiddleware)
        app.include_router(routes.router)

        def principal(request: Request):
            request.state.principal = self.actor

        app.dependency_overrides[auth.require_token] = principal

        @app.post("/api/dummy/command", dependencies=[Depends(auth.require_token)])
        async def control(request: Request):
            request.state.device_id = "dummy"
            body = await request.json()
            return {"status": {"power": body["power"], "secret": self.secret}, "confirmed": False}

        @app.post("/api/auth/login")
        async def denied(request: Request):
            request.state.login_name = "unauthorized"
            raise HTTPException(401, self.secret)

        @app.get("/api/ezviz/{camera_id}/live.mp3")
        async def camera(camera_id: str):
            raise HTTPException(403, self.secret)

        headers = {"x-control-surface": "desktop", "content-type": "application/json", "Sec-Fetch-Site": "same-origin"}
        status, response_headers, _ = await _asgi_request(
            app, "POST", "/api/dummy/command", headers=headers,
            body=json.dumps({"power": False, "secret": self.secret}).encode())
        self.assertEqual(status, 200)
        request_id = response_headers["x-request-id"]
        await _asgi_request(app, "POST", "/api/auth/login", headers=headers, body=json.dumps({"password": self.secret}).encode())
        await _asgi_request(app, "GET", "/api/ezviz/" + self.secret + "/live.mp3")
        status, _, data = await _asgi_request(app, "GET", "/api/admin/audit?user=testuser&category=command")
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(data)["total"], 1)
        event = json.loads(data)["items"][0]
        self.assertEqual(event["request_id"], request_id)
        self.assertEqual(event["result"], "unknown")
        _, _, raw = await _asgi_request(app, "GET", "/api/admin/audit/" + event["id"])
        item = json.loads(raw)
        self.assertEqual(item["source"], "desktop")
        self.assertEqual(item["params"], {"power": False})
        self.assertEqual(len(item["timeline"]), 2)
        self.assertEqual(audit.query(result="denied")["total"], 2)
        status, _, exported = await _asgi_request(app, "GET", "/api/admin/audit.csv")
        self.assertEqual(status, 200)
        self.assertIn(request_id, exported.decode())
        self.assertEqual(audit.query(category="export")["total"], 1)
        self.assertNotIn(self.secret, exported.decode())
        self.assertNotIn(self.secret, json.dumps(item))
        self.assertNotIn(self.secret.encode(), admin_db.database().read_bytes())
        self.assertEqual((await _asgi_request(app, "GET", "/api/admin/audit?start=2&end=1"))[0], 422)
        self.assertEqual((await _asgi_request(app, "GET", "/api/admin/audit?limit=500"))[0], 422)
        status, _, _ = await _asgi_request(app, "POST", "/api/admin/export", headers=headers, body=b'{"kind":"devices"}')
        self.assertEqual(status, 200)
        self.assertEqual(audit.query(category="export")["total"], 2)

    def test_incomplete_journal_and_restricted_stats(self):
        (self.folder / "purifier_safety.json").write_text("{", encoding="utf-8")
        audit.record_command(device_id="other", action="switch", result="accepted")
        self.assertFalse(audit.query()["journal_available"])
        self.assertIsNone(audit.command_stats({"purifier"}, 0, int(time.time())+1)["commands"])
        self.assertEqual(audit.command_stats({"other"}, 0, int(time.time())+1)["commands"], 1)
        self.assertEqual(audit.command_stats({"third"}, 0, int(time.time())+1)["commands"], 0)
