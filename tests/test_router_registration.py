"""Verify all domain routers register the complete expected route table."""
import unittest

import tests._env  # noqa: F401
from app import main

EXPECTED_ROUTES = [
    ('DELETE', '/api/schedules/{schedule_id}'),
    ('GET', '/'),
    ('GET', '/aligenie/oauth/authorize'),
    ('GET', '/aligenie/{verification_file}'),
    ('GET', '/api/ais-light'),
    ('GET', '/api/alerts'),
    ('GET', '/api/alerts/config'),
    ('GET', '/api/aligenie/personal/setup'),
    ('GET', '/api/aligenie/setup'),
    ('GET', '/api/aupu'),
    ('GET', '/api/aupu/qr/{session_id}'),
    ('GET', '/api/auth/status'),
    ('GET', '/api/devices'),
    ('GET', '/api/devices/{device_id}'),
    ('GET', '/api/dreame'),
    ('GET', '/api/ezviz'),
    ('GET', '/api/ezviz/{camera_id}/live.mjpeg'),
    ('GET', '/api/ezviz/{camera_id}/snapshot'),
    ('GET', '/api/hotata'),
    ('GET', '/api/opple'),
    ('GET', '/api/overview'),
    ('GET', '/api/plug'),
    ('GET', '/api/purifier'),
    ('GET', '/api/scenes'),
    ('GET', '/api/schedules'),
    ('GET', '/api/tmall'),
    ('GET', '/api/tv'),
    ('GET', '/api/tv/foreground'),
    ('GET', '/api/tv/screenshot'),
    ('GET', '/api/water-heater'),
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
    ('POST', '/aligenie/gateway'),
    ('POST', '/aligenie/oauth/authorize'),
    ('POST', '/aligenie/oauth/token'),
    ('POST', '/aligenie/personal/webhook'),
    ('POST', '/api/ais-light/bind'),
    ('POST', '/api/ais-light/command'),
    ('POST', '/api/alerts/test'),
    ('POST', '/api/aupu/command'),
    ('POST', '/api/aupu/qr/start'),
    ('POST', '/api/aupu/timed-mode'),
    ('POST', '/api/auth/login'),
    ('POST', '/api/auth/logout'),
    ('POST', '/api/devices/{device_id}/command'),
    ('POST', '/api/discover'),
    ('POST', '/api/dreame/command'),
    ('POST', '/api/dreame/login'),
    ('POST', '/api/dreame/setting'),
    ('POST', '/api/hotata/command'),
    ('POST', '/api/hotata/login'),
    ('POST', '/api/opple/command'),
    ('POST', '/api/plug/command'),
    ('POST', '/api/purifier/captcha'),
    ('POST', '/api/purifier/command'),
    ('POST', '/api/purifier/login'),
    ('POST', '/api/scenes/{scene_id}/run'),
    ('POST', '/api/schedules'),
    ('POST', '/api/tv/apps/{app_id}'),
    ('POST', '/api/tv/cleanup'),
    ('POST', '/api/tv/command'),
    ('POST', '/api/water-heater/auth/begin'),
    ('POST', '/api/water-heater/auth/logout'),
    ('POST', '/api/water-heater/auth/send-code'),
    ('POST', '/api/water-heater/auth/verify'),
    ('POST', '/api/water-heater/command'),
    ('POST', '/api/water-heater/select'),
    ('PUT', '/api/alerts/config'),
    ('PUT', '/api/hotata/settings'),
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
