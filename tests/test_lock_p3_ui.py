"""LOCK-P3 UI, Overview Snapshot Scope Filtering, and Static/Security Invariant Tests."""
from __future__ import annotations

import re
import secrets
import shutil
import subprocess
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import tests._env  # noqa: F401
from tests._t05_asgi import RouteCase
from app import admin_db, admin_identity
from app.core import auth
from app.core.container import container

STATIC_DIR = Path(__file__).resolve().parent.parent / "app" / "static"


class LockOverviewSnapshotScopeTests(RouteCase):
    """GET /api/overview?include_snapshots=1 enforces lock.view & device scope on snapshots['lock']."""

    def setUp(self) -> None:
        super().setUp()
        admin_db.migrate(admin_db.database())
        self.secret = secrets.token_hex(12) + "P3!"
        self.fake_lock_snapshot = {
            "ok": True,
            "read_only": True,
            "authorized": True,
            "masked_phone": "+86139****5678",
            "device_count": 1,
            "devices": [
                {
                    "device_id": "lock:100200001604",
                    "name": "德川",
                    "product_key": "100200001604",
                    "product_id": "65316",
                    "connection_state": "sleeping",
                    "lock_state": "unlocked",
                    "lock_state_source": "event_inferred",
                    "door_state": "unknown",
                    "battery_pct": None,
                    "low_battery": None,
                    "read_only": True,
                }
            ],
            "ws": {"connected": True, "running": True},
            "alerts": [],
        }

    def _mock_collect_overview(self):
        fake_lock = self.fake_lock_snapshot

        async def _fake_collect(main_mod, *, now_mono=None, include_snapshots=False, force=False):
            payload = {
                "checked_at": "2027-01-01T04:00:00+00:00",
                "summary": {"total_devices": 1, "online_count": 1, "active_count": 0, "alert_count": 0},
                "active_devices": [],
                "devices": [],
                "device_items": [],
                "purifier_filters": [],
                "alerts": [],
            }
            if include_snapshots:
                payload["snapshots"] = {
                    "opple": {"online": True, "power": False},
                    "plug": {"online": True, "on": False},
                    "aupu": None,
                    "tv": None,
                    "water_heater": None,
                    "hood": None,
                    "oven": None,
                    "purifier": None,
                    "dreame": None,
                    "ezviz": {"cameras": []},
                    "lock": dict(fake_lock),
                }
            return payload

        return patch.object(container.alert_monitor, "collect_overview", side_effect=_fake_collect)

    async def _create_user(self, role: str, *, username: str, devices: list[str]) -> dict[str, str]:
        payload: dict[str, object] = {
            "username": username,
            "name": f"测试-{username}",
            "role": role,
            "devices": devices,
            "scenes": [],
            "rooms": [],
            "password": self.secret,
        }
        if role == "guest":
            payload["expires_at"] = int(time.time()) + 3600
        await self.api("POST", "/api/admin/users", payload)
        _, cookie, _ = admin_identity.login(username, self.secret, 900)
        return {"Cookie": f"{auth.SESSION_COOKIE}={cookie}", "Sec-Fetch-Site": "same-origin"}

    async def test_overview_snapshots_lock_scope_for_super_member_and_guest(self) -> None:
        from app import admin_policy
        from app.routers.scenes_alerts import home_overview

        member_with_lock = await self._create_user("member", username="p3memberlock", devices=["lock", "plug"])
        member_without_lock = await self._create_user("member", username="p3membernolock", devices=["plug"])
        guest_hdr = await self._create_user("guest", username="p3guest", devices=["lock", "plug"])

        with self._mock_collect_overview():
            # 1) ASGI: Super (legacy / API token) gets 200 with snapshots["lock"] populated
            super_data = await self.api("GET", "/api/overview?include_snapshots=1")
            self.assertIsInstance(super_data["snapshots"]["lock"], dict)
            self.assertEqual(super_data["snapshots"]["lock"]["devices"][0]["name"], "德川")

            # 2) ASGI: Guest is denied /api/overview (403)
            await self.request("GET", "/api/overview?include_snapshots=1", headers=guest_hdr, status=403)

            # 3) Defense-in-depth home_overview() snapshot scope filtering across principals
            super_actor = admin_identity.load_principal("legacy")
            tok_super = admin_policy._request.set({"principal": super_actor, "allowed_devices": None})
            try:
                ov_super = await home_overview(include_snapshots=True)
                self.assertIsInstance(ov_super["snapshots"]["lock"], dict)
                self.assertEqual(ov_super["snapshots"]["lock"]["devices"][0]["name"], "德川")
            finally:
                admin_policy._request.reset(tok_super)

            # Member with lock.view AND "lock" in scope -> snapshots["lock"] kept
            member_actor = {
                "id": "u-mem-1",
                "role": "member",
                "permissions": sorted(admin_identity.DEFAULT["member"]),
                "all_devices": False,
                "devices": ["lock", "plug"],
                "rooms": [],
                "scenes": [],
            }
            tok_mem = admin_policy._request.set({"principal": member_actor, "allowed_devices": {"lock", "plug"}})
            try:
                ov_mem = await home_overview(include_snapshots=True)
                self.assertIsInstance(ov_mem["snapshots"]["lock"], dict)
                self.assertEqual(ov_mem["snapshots"]["lock"]["devices"][0]["product_key"], "100200001604")
            finally:
                admin_policy._request.reset(tok_mem)

            # Member WITHOUT "lock" in device scope -> snapshots["lock"] stripped to None
            tok_mem_no = admin_policy._request.set({"principal": member_actor, "allowed_devices": {"plug"}})
            try:
                ov_mem_no = await home_overview(include_snapshots=True)
                self.assertIsNone(ov_mem_no["snapshots"]["lock"])
            finally:
                admin_policy._request.reset(tok_mem_no)

            # Guest (no lock.view permission, even if "lock" were in scope) -> snapshots["lock"] stripped to None
            guest_actor = {
                "id": "u-guest-1",
                "role": "guest",
                "permissions": sorted(admin_identity.DEFAULT["guest"]),
                "all_devices": False,
                "devices": ["lock", "plug"],
                "rooms": [],
                "scenes": [],
            }
            tok_guest = admin_policy._request.set({"principal": guest_actor, "allowed_devices": {"lock", "plug"}})
            try:
                ov_guest = await home_overview(include_snapshots=True)
                self.assertIsNone(ov_guest["snapshots"]["lock"])
            finally:
                admin_policy._request.reset(tok_guest)

            # Confirm unused vars from helper create_user are valid sessions
            self.assertIn("Cookie", member_with_lock)
            self.assertIn("Cookie", member_without_lock)


class LockP3StaticAndSecurityInvariantsTests(unittest.TestCase):
    """Static asset, JS syntax, CSP/XSS, CSS token hygiene, HTML refs, and zero-quick-toggle invariants."""

    def test_lock_p3_assets_exist_and_pass_node_syntax_check(self) -> None:
        required = (
            STATIC_DIR / "lock_center.js",
            STATIC_DIR / "lock_center.css",
            STATIC_DIR / "admin" / "locks.js",
            STATIC_DIR / "admin" / "locks.css",
        )
        for path in required:
            self.assertTrue(path.is_file(), f"Missing LOCK-P3 asset: {path}")
            self.assertGreater(path.stat().st_size, 200, f"Asset unexpectedly small: {path}")

        node = shutil.which("node")
        if not node:
            self.skipTest("node is not installed in test environment")
        for js_path in (STATIC_DIR / "lock_center.js", STATIC_DIR / "admin" / "locks.js", STATIC_DIR / "home_dashboard.js"):
            proc = subprocess.run([node, "--check", str(js_path)], capture_output=True, text=True, timeout=15)
            self.assertEqual(proc.returncode, 0, f"JS syntax error in {js_path}: {proc.stderr}")

    def test_zero_inline_handlers_and_zero_iframe_in_lock_js(self) -> None:
        inline_re = re.compile(r"\bon(?:click|change|input|submit)\s*=", re.IGNORECASE)
        for rel in ("lock_center.js", "admin/locks.js"):
            text = (STATIC_DIR / rel).read_text(encoding="utf-8")
            self.assertEqual(
                inline_re.findall(text),
                [],
                f"Inline DOM handler forbidden in {rel}",
            )
        admin_locks_js = (STATIC_DIR / "admin" / "locks.js").read_text(encoding="utf-8")
        self.assertNotIn("<iframe", admin_locks_js.lower(), "PC Admin locks.js must be native (zero <iframe>)")

    def test_lock_center_css_zero_important_and_zero_undefined_legacy_tokens(self) -> None:
        for rel in ("lock_center.css", "admin/locks.css"):
            raw = (STATIC_DIR / rel).read_text(encoding="utf-8")
            css_no_comments = re.sub(r"/\*.*?\*/", "", raw, flags=re.S)
            self.assertNotIn("!important", css_no_comments, f"Forbidden !important in {rel}")
            self.assertNotIn("--app-surface", css_no_comments, f"Undefined legacy token --app-surface in {rel}")
            self.assertNotIn("--app-muted", css_no_comments, f"Undefined legacy token --app-muted in {rel}")

    def test_html_pages_reference_lock_p3_assets(self) -> None:
        h5_html = (STATIC_DIR / "h5.html").read_text(encoding="utf-8")
        self.assertIn("/static/lock_center.css", h5_html)
        self.assertIn("/static/lock_center.js", h5_html)
        self.assertIn('id="lockView"', h5_html)
        self.assertIn('id="lockPanelMount"', h5_html)

        admin_html = (STATIC_DIR / "admin" / "index.html").read_text(encoding="utf-8")
        self.assertIn("/static/admin/locks.css", admin_html)
        self.assertIn("/static/admin/locks.js", admin_html)

    def test_home_dashboard_lock_tile_disables_quick_toggle(self) -> None:
        hd_js = (STATIC_DIR / "home_dashboard.js").read_text(encoding="utf-8")
        m = re.search(r'tiles\.push\(\s*\{\s*key:\s*"lock"[\s\S]*?\}\s*\);', hd_js)
        self.assertIsNotNone(m, "Lock tile definition not found in home_dashboard.js")
        block = m.group(0)
        self.assertIn("canQuickToggle: false", block)
        self.assertIn('actionView: "lock"', block)


if __name__ == "__main__":
    unittest.main()
