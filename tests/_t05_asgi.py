"""Shared ASGI fixture. Exercise production dependencies, never start the lifespan."""
from __future__ import annotations

import json
import os
import secrets
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from tests.test_p9_fixes_and_integration import _asgi_request
from app import main
from app.core import auth


class RouteCase(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        token = secrets.token_urlsafe()
        self.enterContext(patch.dict(os.environ, {
            "SMARTHOME_API_TOKEN": token,
            "SMARTHOME_SESSION_SECRET": secrets.token_urlsafe(),
            "SMARTHOME_DATA_DIR": str(self.root),
            "GREE_DATA_DIR": str(self.root),
            "FEISHU_WEBHOOK_URL": "",
            "FEISHU_WEBHOOK_SECRET": "",
        }))
        self.api_headers = {"X-Api-Token": token}

    def session(self, site="same-origin"):
        cookie = auth._session_value(int(time.time()) + 300)
        return {"Cookie": f"{auth.SESSION_COOKIE}={cookie}", "Sec-Fetch-Site": site}

    async def request(self, method, path, payload=None, *, status=200, headers=None):
        request_headers = dict(self.api_headers if headers is None else headers)
        body = b""
        if payload is not None:
            request_headers["Content-Type"] = "application/json"
            body = json.dumps(payload).encode()
        actual, response_headers, raw = await _asgi_request(
            main.app, method, path, headers=request_headers, body=body,
        )
        self.assertEqual(actual, status, f"{method} {path}")
        return response_headers, raw

    async def api(self, *args, **kwargs):
        headers, raw = await self.request(*args, **kwargs)
        self.assertIn("application/json", headers["content-type"])
        return json.loads(raw)
