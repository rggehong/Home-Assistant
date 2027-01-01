"""Verify all domain routers register the complete expected route table."""
import subprocess
import sys
import unittest
from pathlib import Path

from fastapi.routing import APIRoute

import tests._env  # noqa: F401
from app import main
from app.core import auth

EXPECTED_ROUTES = [
    ('DELETE', '/api/admin/resources/devices/{device_id}'),
    ('DELETE', '/api/admin/resources/rooms/{room_id}'),
    ('DELETE', '/api/admin/sessions/{session_id}'),
    ('DELETE', '/api/automations/{automation_id}'),
    ('DELETE', '/api/ezviz/captures/{capture_id}'),
    ('DELETE', '/api/ezviz/playback/sessions/{session_id}'),
    ('DELETE', '/api/ezviz/{camera_id}/presets/{index}'),
    ('DELETE', '/api/lock/media/{media_id}'),
    ('DELETE', '/api/oven/schedules/{rule_id}'),
    ('DELETE', '/api/purifier/schedules/{rule_id}'),
    ('DELETE', '/api/schedules/{schedule_id}'),
    ('DELETE', '/api/timers/checkpoints/{checkpoint_id}'),
    ('DELETE', '/api/timers/followups/{followup_id}'),
    ('DELETE', '/api/timers/{timer_id}'),
    ('DELETE', '/api/water-heater/schedules/{rule_id}'),
    ('GET', '/'),
    ('GET', '/admin'),
    ('GET', '/admin/{page:path}'),
    ('GET', '/aligenie/oauth/authorize'),
    ('GET', '/aligenie/{verification_file}'),
    ('GET', '/api/admin/analytics/catalog'),
    ('GET', '/api/admin/analytics/config'),
    ('GET', '/api/admin/analytics/energy'),
    ('GET', '/api/admin/analytics/history'),
    ('GET', '/api/admin/analytics/history.csv'),
    ('GET', '/api/admin/analytics/latest'),
    ('GET', '/api/admin/analytics/performance'),
    ('GET', '/api/admin/audit'),
    ('GET', '/api/admin/audit.csv'),
    ('GET', '/api/admin/audit/{event_id}'),
    ('GET', '/api/admin/me'),
    ('GET', '/api/admin/resources'),
    ('GET', '/api/admin/resources/devices/{device_id}/impact'),
    ('GET', '/api/admin/users'),
    ('GET', '/api/ais-light'),
    ('GET', '/api/alerts'),
    ('GET', '/api/alerts/config'),
    ('GET', '/api/aligenie/personal/setup'),
    ('GET', '/api/aligenie/setup'),
    ('GET', '/api/aupu'),
    ('GET', '/api/aupu/qr/{session_id}'),
    ('GET', '/api/auth/status'),
    ('GET', '/api/automations'),
    ('GET', '/api/automations/activity'),
    ('GET', '/api/automations/capabilities'),
    ('GET', '/api/automations/logs/list'),
    ('GET', '/api/automations/merges'),
    ('GET', '/api/automations/runs'),
    ('GET', '/api/automations/status/summary'),
    ('GET', '/api/automations/tasks/list'),
    ('GET', '/api/automations/{automation_id}'),
    ('GET', '/api/capabilities'),
    ('GET', '/api/devices'),
    ('GET', '/api/devices/{device_id}'),
    ('GET', '/api/dreame'),
    ('GET', '/api/energy/bills'),
    ('GET', '/api/energy/daily'),
    ('GET', '/api/energy/export.csv'),
    ('GET', '/api/energy/summary'),
    ('GET', '/api/energy/sync/logs'),
    ('GET', '/api/ezviz'),
    ('GET', '/api/ezviz/captures'),
    ('GET', '/api/ezviz/captures/{capture_id}/image'),
    ('GET', '/api/ezviz/events'),
    ('GET', '/api/ezviz/playback/sessions/{session_id}/{filename}'),
    ('GET', '/api/ezviz/sessions'),
    ('GET', '/api/ezviz/stats'),
    ('GET', '/api/ezviz/templates'),
    ('GET', '/api/ezviz/{camera_id}/live.mjpeg'),
    ('GET', '/api/ezviz/{camera_id}/live.mp3'),
    ('GET', '/api/ezviz/{camera_id}/live.mp4'),
    ('GET', '/api/ezviz/{camera_id}/presets'),
    ('GET', '/api/ezviz/{camera_id}/recordings'),
    ('GET', '/api/ezviz/{camera_id}/snapshot'),
    ('GET', '/api/ezviz/{camera_id}/stream-info'),
    ('GET', '/api/hood'),
    ('GET', '/api/hotata'),
    ('GET', '/api/lock/calls/active'),
    ('GET', '/api/lock/devices'),
    ('GET', '/api/lock/devices/{device_id}'),
    ('GET', '/api/lock/devices/{device_id}/events'),
    ('GET', '/api/lock/devices/{device_id}/users'),
    ('GET', '/api/lock/health/ws'),
    ('GET', '/api/lock/media'),
    ('GET', '/api/lock/media/settings'),
    ('GET', '/api/lock/media/{media_id}'),
    ('GET', '/api/lock/status'),
    ('GET', '/api/opple'),
    ('GET', '/api/oven'),
    ('GET', '/api/oven/schedules'),
    ('GET', '/api/overview'),
    ('GET', '/api/plug'),
    ('GET', '/api/purifier'),
    ('GET', '/api/purifier/schedules'),
    ('GET', '/api/realtime/events'),
    ('GET', '/api/realtime/snapshot'),
    ('GET', '/api/scenes'),
    ('GET', '/api/schedules'),
    ('GET', '/api/system/connectivity'),
    ('GET', '/api/system/diagnostics'),
    ('GET', '/api/timers'),
    ('GET', '/api/timers/catalog'),
    ('GET', '/api/timers/checkpoints'),
    ('GET', '/api/timers/followups'),
    ('GET', '/api/timers/runs'),
    ('GET', '/api/timers/summary'),
    ('GET', '/api/tmall'),
    ('GET', '/api/tv'),
    ('GET', '/api/tv/foreground'),
    ('GET', '/api/tv/screenshot'),
    ('GET', '/api/water-heater'),
    ('GET', '/api/water-heater/schedules'),
    ('GET', '/api/xiaomi-scale'),
    ('GET', '/api/xiaomi-scale/export'),
    ('GET', '/api/xiaomi-scale/history'),
    ('GET', '/api/xiaomi-scale/preferences'),
    ('GET', '/api/xiaomi-scale/summary'),
    ('GET', '/desktop'),
    ('GET', '/docs'),
    ('GET', '/docs/oauth2-redirect'),
    ('GET', '/favicon.ico'),
    ('GET', '/h5'),
    ('GET', '/health'),
    ('GET', '/openapi.json'),
    ('GET', '/redoc'),
    ('PATCH', '/api/admin/resources/brands/{brand_id}'),
    ('PATCH', '/api/admin/resources/categories/{category_id}'),
    ('PATCH', '/api/admin/resources/devices/{device_id}'),
    ('PATCH', '/api/admin/resources/rooms/{room_id}'),
    ('PATCH', '/api/admin/users/{user_id}'),
    ('PATCH', '/api/ezviz/{camera_id}/presets/{index}'),
    ('POST', '/aligenie/gateway'),
    ('POST', '/aligenie/oauth/authorize'),
    ('POST', '/aligenie/oauth/token'),
    ('POST', '/aligenie/personal/webhook'),
    ('POST', '/api/admin/export'),
    ('POST', '/api/admin/resources/categories'),
    ('POST', '/api/admin/resources/devices'),
    ('POST', '/api/admin/resources/rooms'),
    ('POST', '/api/admin/resources/rooms/move'),
    ('POST', '/api/admin/users'),
    ('POST', '/api/admin/users/{user_id}/password'),
    ('POST', '/api/ais-light/bind'),
    ('POST', '/api/ais-light/command'),
    ('POST', '/api/alerts/ack'),
    ('POST', '/api/alerts/read'),
    ('POST', '/api/alerts/read-all'),
    ('POST', '/api/alerts/test'),
    ('POST', '/api/aupu/command'),
    ('POST', '/api/aupu/qr/start'),
    ('POST', '/api/aupu/timed-mode'),
    ('POST', '/api/auth/login'),
    ('POST', '/api/auth/logout'),
    ('POST', '/api/automations'),
    ('POST', '/api/automations/merge/apply'),
    ('POST', '/api/automations/merge/preview'),
    ('POST', '/api/automations/merge/{merge_id}/revert'),
    ('POST', '/api/automations/reorder'),
    ('POST', '/api/automations/tasks/{task_id}/cancel'),
    ('POST', '/api/automations/tasks/{task_id}/extend'),
    ('POST', '/api/automations/validate'),
    ('POST', '/api/automations/{automation_id}/duplicate'),
    ('POST', '/api/automations/{automation_id}/run'),
    ('POST', '/api/automations/{automation_id}/simulate'),
    ('POST', '/api/devices/{device_id}/command'),
    ('POST', '/api/discover'),
    ('POST', '/api/dreame/command'),
    ('POST', '/api/dreame/login'),
    ('POST', '/api/dreame/setting'),
    ('POST', '/api/energy/auth/logout'),
    ('POST', '/api/energy/auth/start'),
    ('POST', '/api/energy/auth/verify'),
    ('POST', '/api/energy/import'),
    ('POST', '/api/energy/sync'),
    ('POST', '/api/ezviz/events/ack'),
    ('POST', '/api/ezviz/{camera_id}/capture'),
    ('POST', '/api/ezviz/{camera_id}/defence'),
    ('POST', '/api/ezviz/{camera_id}/indicator-light'),
    ('POST', '/api/ezviz/{camera_id}/mirror'),
    ('POST', '/api/ezviz/{camera_id}/playback'),
    ('POST', '/api/ezviz/{camera_id}/playback/session'),
    ('POST', '/api/ezviz/{camera_id}/presets'),
    ('POST', '/api/ezviz/{camera_id}/presets/{index}/move'),
    ('POST', '/api/ezviz/{camera_id}/privacy'),
    ('POST', '/api/ezviz/{camera_id}/ptz/start'),
    ('POST', '/api/ezviz/{camera_id}/ptz/stop'),
    ('POST', '/api/hood/command'),
    ('POST', '/api/hotata/command'),
    ('POST', '/api/hotata/login'),
    ('POST', '/api/lock/auth/login'),
    ('POST', '/api/lock/auth/logout'),
    ('POST', '/api/lock/calls/{call_id}/dismiss'),
    ('POST', '/api/lock/sync'),
    ('POST', '/api/opple/command'),
    ('POST', '/api/oven/command'),
    ('POST', '/api/oven/schedules'),
    ('POST', '/api/plug/command'),
    ('POST', '/api/purifier/captcha'),
    ('POST', '/api/purifier/command'),
    ('POST', '/api/purifier/login'),
    ('POST', '/api/purifier/schedules'),
    ('POST', '/api/scenes/{scene_id}/run'),
    ('POST', '/api/schedules'),
    ('POST', '/api/timers'),
    ('POST', '/api/timers/runs/{run_id}/retry'),
    ('POST', '/api/timers/{timer_id}/duplicate'),
    ('POST', '/api/timers/{timer_id}/run'),
    ('POST', '/api/timers/{timer_id}/toggle'),
    ('POST', '/api/tv/apps/{app_id}'),
    ('POST', '/api/tv/cleanup'),
    ('POST', '/api/tv/command'),
    ('POST', '/api/water-heater/auth/begin'),
    ('POST', '/api/water-heater/auth/logout'),
    ('POST', '/api/water-heater/auth/send-code'),
    ('POST', '/api/water-heater/auth/verify'),
    ('POST', '/api/water-heater/command'),
    ('POST', '/api/water-heater/schedules'),
    ('POST', '/api/water-heater/select'),
    ('PUT', '/api/admin/analytics/config'),
    ('PUT', '/api/admin/roles/{role_id}'),
    ('PUT', '/api/alerts/config'),
    ('PUT', '/api/automations/{automation_id}'),
    ('PUT', '/api/energy/accounts/{account_id}'),
    ('PUT', '/api/energy/alerts/config'),
    ('PUT', '/api/hotata/settings'),
    ('PUT', '/api/lock/devices/{device_id}/users/{auth_method}/{user_slot_id}'),
    ('PUT', '/api/lock/media/settings'),
    ('PUT', '/api/oven/schedules/{rule_id}'),
    ('PUT', '/api/purifier/schedules/{rule_id}'),
    ('PUT', '/api/timers/{timer_id}'),
    ('PUT', '/api/water-heater/schedules/{rule_id}'),
    ('PUT', '/api/xiaomi-scale/preferences'),
]


class RouterRegistrationTests(unittest.TestCase):
    def test_all_expected_routes_registered(self):
        actual = sorted(
            (method, route.path)
            for route in main.app.routes
            if hasattr(route, "methods") and route.methods
            for method in route.methods
            if method not in ("HEAD", "OPTIONS")
        )
        self.assertEqual(actual, EXPECTED_ROUTES)

    def test_automation_update_exposes_optional_version_guard(self):
        schema = main.app.openapi()["components"]["schemas"]["AutomationRuleUpdate"]
        self.assertIn("expected_version", schema["properties"])
        self.assertNotIn("expected_version", schema.get("required", ()))

    def test_routers_import_without_bootstrapping_application(self):
        # In-process imports would be hidden by the already initialized app.
        check = """
import importlib, pkgutil, sys
import tests._env
import app.routers
for info in pkgutil.iter_modules(app.routers.__path__, 'app.routers.'):
    importlib.import_module(info.name)
    if 'app.main' in sys.modules:
        raise RuntimeError(f'{info.name} loaded the application entrypoint')
"""
        subprocess.run(
            [sys.executable, "-B", "-c", check],
            cwd=Path(__file__).resolve().parents[1], check=True, timeout=20,
        )

    def test_api_authentication_dependency_contract(self):
        setup = {"/api/aligenie/setup", "/api/aligenie/personal/setup"}
        for route in main.app.routes:
            if not isinstance(route, APIRoute) or not route.path.startswith("/api/"):
                continue
            with self.subTest(path=route.path, methods=route.methods):
                guards = [dep.call for dep in route.dependant.dependencies]
                expected = []
                if route.path not in {"/api/auth/login", "/api/auth/status"}:
                    if route.path != "/api/auth/logout":
                        expected.append(auth.require_token)
                    if route.path in setup or "GET" not in route.methods:
                        expected.append(auth.require_same_origin)
                self.assertEqual(guards, expected)
