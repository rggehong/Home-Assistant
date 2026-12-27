"""A6-1 Security Regression Tests: Origin/CSRF, Proxy Trust, Secret Masking, Webhook Auth."""
from __future__ import annotations

import os
import unittest
from unittest.mock import patch

from fastapi import HTTPException, Response
from starlette.requests import Request

import tests._env  # noqa: F401
from app import main
from app.routers import aligenie as ali_r


def _req(
    method: str,
    path: str,
    *,
    headers: dict[str, str] | None = None,
    scheme: str = "http",
    server: tuple[str, int] = ("127.0.0.1", 8765),
    client: tuple[str, int] = ("127.0.0.1", 51234),
) -> Request:
    raw = [(k.lower().encode(), v.encode()) for k, v in (headers or {}).items()]
    return Request({
        "type": "http",
        "method": method,
        "path": path,
        "scheme": scheme,
        "server": server,
        "client": client,
        "headers": raw,
    })


class SecurityA61Tests(unittest.IsolatedAsyncioTestCase):
    def test_exact_same_origin_allowed(self):
        r = _req("POST", "/api/plug/command", headers={"origin": "http://127.0.0.1:8765", "sec-fetch-site": "same-origin"})
        main.require_same_origin(r)

    def test_cross_origin_host_scheme_port_and_substring_blocked(self):
        cases = [
            {"origin": "https://evil.example"},
            {"origin": "https://127.0.0.1:8765"},               # wrong scheme
            {"origin": "http://127.0.0.1:9999"},                # wrong port
            {"origin": "http://127.0.0.1:8765.evil.example"},   # substring spoof
            {"origin": "http://user:pass@127.0.0.1:8765"},      # userinfo rejected
            {"sec-fetch-site": "cross-site"},
        ]
        for hdrs in cases:
            with self.subTest(hdrs=hdrs):
                with self.assertRaises(HTTPException) as ctx:
                    main.require_same_origin(_req("POST", "/api/plug/command", headers=hdrs))
                self.assertEqual(ctx.exception.status_code, 403)

    def test_untrusted_peer_forwarded_proto_ignored(self):
        # External peer claiming x-forwarded-proto: https must NOT promote scheme to https
        r = _req(
            "POST",
            "/api/plug/command",
            client=("203.0.113.9", 40000),
            headers={"x-forwarded-proto": "https", "origin": "https://127.0.0.1:8765"},
        )
        with self.assertRaises(HTTPException) as ctx:
            main.require_same_origin(r)
        self.assertEqual(ctx.exception.status_code, 403)

    def test_loopback_proxy_forwarded_proto_trusted(self):
        r = _req(
            "POST",
            "/api/plug/command",
            client=("127.0.0.1", 40000),
            headers={"x-forwarded-proto": "https", "origin": "https://127.0.0.1:8765"},
        )
        main.require_same_origin(r)

    def test_public_url_trusted_origin(self):
        with patch.dict(os.environ, {"GREE_PUBLIC_URL": "https://home.example.com"}):
            r = _req("POST", "/api/plug/command", headers={"origin": "https://home.example.com"})
            main.require_same_origin(r)

    def test_api_token_client_without_origin_or_custom_origin_allowed(self):
        r1 = _req("POST", "/api/plug/command")
        main.require_same_origin(r1)
        with patch.dict(os.environ, {"GREE_API_TOKEN": "unit-test-token-value"}):
            r2 = _req("POST", "/api/plug/command", headers={"x-api-token": "unit-test-token-value", "origin": "https://automation.local"})
            main.require_same_origin(r2)

    async def test_aligenie_setup_no_store_and_reveal_requires_api_token(self):
        orig_tok = ali_r._personal_webhook_token
        ali_r._personal_webhook_token = lambda: "secret_token_123456"
        try:
            # 1. Default GET returns masked + no-store
            resp1 = Response()
            data1 = await ali_r.aligenie_personal_setup(_req("GET", "/api/aligenie/personal/setup"), resp1, reveal=False)
            self.assertEqual(resp1.headers.get("Cache-Control"), "no-store")
            self.assertNotIn("secret_token_123456", data1["header_value"])

            # 2. Cookie-only ?reveal=true rejected with 403
            with self.assertRaises(HTTPException) as ctx:
                await ali_r.aligenie_personal_setup(_req("GET", "/api/aligenie/personal/setup"), Response(), reveal=True)
            self.assertEqual(ctx.exception.status_code, 403)

            # 3. API Token ?reveal=true succeeds with no-store
            with patch.dict(os.environ, {"GREE_API_TOKEN": "unit-test-token-value"}):
                resp3 = Response()
                data3 = await ali_r.aligenie_personal_setup(
                    _req("GET", "/api/aligenie/personal/setup", headers={"x-api-token": "unit-test-token-value"}),
                    resp3,
                    reveal=True,
                )
                self.assertEqual(resp3.headers.get("Cache-Control"), "no-store")
                self.assertEqual(data3["header_value"], "secret_token_123456")

            # 4. OAuth setup also enforces no-store & blocks cookie-only ?reveal=true
            resp4 = Response()
            d4 = await ali_r.aligenie_setup(_req("GET", "/api/aligenie/setup"), resp4, reveal=False)
            self.assertEqual(resp4.headers.get("Cache-Control"), "no-store")
            self.assertNotIn("client_secret", d4)
            with self.assertRaises(HTTPException) as ctx2:
                await ali_r.aligenie_setup(_req("GET", "/api/aligenie/setup"), Response(), reveal=True)
            self.assertEqual(ctx2.exception.status_code, 403)
        finally:
            ali_r._personal_webhook_token = orig_tok

    async def test_aligenie_personal_webhook_rejects_bad_token(self):
        orig_tok = ali_r._personal_webhook_token
        ali_r._personal_webhook_token = lambda: "valid_webhook_secret"
        try:
            with self.assertRaises(HTTPException) as ctx:
                await ali_r.aligenie_personal_webhook(_req("POST", "/aligenie/personal/webhook"), x_home_skill_token="wrong")
            self.assertEqual(ctx.exception.status_code, 401)
        finally:
            ali_r._personal_webhook_token = orig_tok


if __name__ == "__main__":
    unittest.main()
