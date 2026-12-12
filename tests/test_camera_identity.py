import time
import unittest
from dataclasses import replace
from unittest.mock import AsyncMock, patch
from urllib.parse import urlsplit

from app import ezviz as module


class CameraIdentityTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.service = module.EzvizService()
        self.cam = module.CameraConfig("local", "test", "192.168.0.17", "mock", 80, "onvif")

    async def test_dhcp_resolves_only_confirmed_device_and_rechecks_before_stream(self):
        with patch.object(module, "identities", return_value={self.cam.ip: "test-mac"}), \
             patch.object(module, "bound_ip", return_value="192.168.0.211"), \
             patch.object(self.service, "_port_open", AsyncMock(return_value=True)), \
             patch.object(module, "neighbor_matches", side_effect=[True, False, False]):
            camera = await self.service._verified(self.cam)
            self.assertEqual(camera.ip, "192.168.0.211")
            with self.assertRaises(RuntimeError):
                await self.service._stream_uri(replace(camera, protocol="rtsp"))
            with self.assertRaises(RuntimeError):
                await self.service._verified(self.cam)

    async def test_wrong_media_host_and_non_http_urls_are_rejected(self):
        for url in ("http://192.168.0.88/media", "file://192.168.0.17/media",
                    "http://user@192.168.0.17/media", "http://192.168.0.17:99999/media"):
            xml = f"<root><Media><XAddr>{url}</XAddr></Media></root>".encode()
            with patch.object(self.service, "_soap_post", return_value=xml) as post:
                with self.assertRaises(RuntimeError):
                    await self.service._stream_uri(self.cam)
                post.assert_called_once()

    async def test_rtsp_cache_uses_current_host_only(self):
        self.service._stream_cache["local"] = (time.monotonic(), "rtsp://192.168.0.12/old")
        replies = [
            b"<root><Media><XAddr>http://192.168.0.17/media</XAddr></Media></root>",
            b'<root><Profiles token="profile"/></root>',
            b"<root><Uri>rtsp://old@192.168.0.17:554/live?channel=2</Uri></root>",
        ]
        with patch.object(self.service, "_soap_post", side_effect=replies) as post:
            uri = urlsplit(await self.service._stream_uri(self.cam))
            self.assertEqual((uri.hostname, uri.path, uri.query), (self.cam.ip, "/live", "channel=2"))
            self.assertNotIn("@", self.service._stream_cache["local"][1])
            await self.service._stream_uri(self.cam)
            self.assertEqual(post.call_count, 3)

    def test_direct_http_and_ffmpeg_do_not_use_proxies(self):
        with patch.dict(module.os.environ, {"HTTP_PROXY": "mock", "rtsp_proxy": "mock"}), \
             patch("urllib.request.build_opener") as opener:
            self.service._soap_post(self.cam, f"http://{self.cam.ip}/onvif", "query", "")
            proxy, redirect, *_ = opener.call_args.args
            self.assertEqual(proxy.proxies, {})
            with self.assertRaises(RuntimeError):
                redirect.redirect_request(None, None, 302, "", {}, "http://192.168.0.88/")
            self.assertNotIn("HTTP_PROXY", module._direct_env())
            self.assertNotIn("rtsp_proxy", module._direct_env())
