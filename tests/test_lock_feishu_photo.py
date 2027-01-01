"""Unit tests for LOCK-V2-P8: Opt-in Feishu Mode 2 (图文通知), 0o600 Fernet vault, and 10-category lock notifications."""
from __future__ import annotations

import io
import json
import logging
import os
import stat
import tempfile
import unittest
import urllib.error
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import MagicMock, patch
from zoneinfo import ZoneInfo

import tests._env  # noqa: F401

from app.alerts import (
    LOCK_NOTIFY_CATEGORY_DEFAULTS,
    AlertConfigUpdate,
    AlertMonitor,
    _post_feishu_sync,
)
from app.domain.events import DomainEvent
from app.feishu_media import (
    FEISHU_IMAGE_UPLOAD_URL,
    FEISHU_TOKEN_URL,
    FeishuImageUploader,
    clear_feishu_app_credentials,
    get_feishu_app_status,
    load_feishu_app_credentials,
    save_feishu_app_credentials,
)


class _FakeHttpResponse:
    def __init__(self, body_dict: dict) -> None:
        self._raw = json.dumps(body_dict, ensure_ascii=False).encode("utf-8")

    def read(self) -> bytes:
        return self._raw

    def __enter__(self) -> "_FakeHttpResponse":
        return self

    def __exit__(self, exc_type, exc, tb) -> bool:
        return False


class _FakeSmartLockMediaService:
    def __init__(self, jpeg_bytes: bytes | None = b"\xff\xd8\xff\xe0MOCK_ROTATED_JPEG\xff\xd9") -> None:
        self.jpeg_bytes = jpeg_bytes
        self.requested_ids: list[str] = []

    def get_media_file(self, media_id: str, *, thumb: bool = False) -> tuple[bytes, str] | None:
        self.requested_ids.append(media_id)
        if self.jpeg_bytes is None:
            return None
        return self.jpeg_bytes, "image/jpeg"


class FeishuMediaVaultAndUploaderTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp_dir = Path(self._tmp.name)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_0600_fernet_vault_encrypts_secret_and_masks_app_id(self) -> None:
        app_id = "cli_a1b2c3d49012"
        app_secret = "APP_SECRET_DO_NOT_LEAK_9988"

        self.assertEqual(get_feishu_app_status(self.tmp_dir), {"configured": False, "app_id_masked": ""})
        self.assertIsNone(load_feishu_app_credentials(self.tmp_dir))

        saved = save_feishu_app_credentials(self.tmp_dir, app_id, app_secret)
        self.assertTrue(saved["configured"])
        self.assertEqual(saved["app_id_masked"], "cli_****9012")

        vault_file = self.tmp_dir / "feishu_app_vault.json"
        key_file = self.tmp_dir / "feishu_app_vault.key"
        self.assertTrue(vault_file.is_file())
        self.assertTrue(key_file.is_file())
        self.assertEqual(stat.S_IMODE(os.stat(vault_file).st_mode), 0o600)
        self.assertEqual(stat.S_IMODE(os.stat(key_file).st_mode), 0o600)

        raw_vault = vault_file.read_text(encoding="utf-8")
        self.assertNotIn(app_secret, raw_vault)
        self.assertNotIn(app_id, raw_vault)
        self.assertIn("ciphertext", raw_vault)

        status = get_feishu_app_status(self.tmp_dir)
        self.assertEqual(status, {"configured": True, "app_id_masked": "cli_****9012"})
        self.assertEqual(load_feishu_app_credentials(self.tmp_dir), (app_id, app_secret))

        cleared = clear_feishu_app_credentials(self.tmp_dir)
        self.assertEqual(cleared, {"configured": False, "app_id_masked": ""})
        self.assertIsNone(load_feishu_app_credentials(self.tmp_dir))

    def test_uploader_caches_token_and_uploads_multipart_jpeg(self) -> None:
        uploader = FeishuImageUploader()
        calls: list[tuple[str, bytes, dict[str, str]]] = []

        def fake_urlopen(req, timeout=5.0):
            url = req.full_url
            data = req.data or b""
            headers = {k.lower(): v for k, v in req.header_items()}
            calls.append((url, data, headers))
            if url == FEISHU_TOKEN_URL:
                return _FakeHttpResponse({"code": 0, "tenant_access_token": "t-secret-token-123", "expire": 7200})
            if url == FEISHU_IMAGE_UPLOAD_URL:
                return _FakeHttpResponse({"code": 0, "data": {"image_key": "img_v3_0299_mock"}})
            raise AssertionError(f"Unexpected URL: {url}")

        jpeg = b"\xff\xd8\xff\xe0FAKE_JPEG_DATA\xff\xd9"
        with patch("app.feishu_media.urllib.request.urlopen", side_effect=fake_urlopen):
            k1 = uploader.upload_image_sync(jpeg, "cli_test_app_001", "SECRET_XYZ_777", timeout_s=5.0)
            k2 = uploader.upload_image_sync(jpeg, "cli_test_app_001", "SECRET_XYZ_777", timeout_s=5.0)

        self.assertEqual(k1, "img_v3_0299_mock")
        self.assertEqual(k2, "img_v3_0299_mock")
        # 1 token fetch + 2 image uploads (token cached on second upload)
        self.assertEqual(len(calls), 3)
        self.assertEqual(calls[0][0], FEISHU_TOKEN_URL)
        self.assertEqual(calls[1][0], FEISHU_IMAGE_UPLOAD_URL)
        self.assertEqual(calls[2][0], FEISHU_IMAGE_UPLOAD_URL)
        self.assertEqual(calls[1][2].get("authorization"), "Bearer t-secret-token-123")
        self.assertIn("multipart/form-data; boundary=", calls[1][2].get("content-type", ""))
        self.assertIn(b'name="image_type"\r\n\r\nmessage', calls[1][1])
        self.assertIn(b'filename="visitor.jpg"', calls[1][1])
        self.assertIn(jpeg, calls[1][1])

    def test_uploader_timeout_returns_none_without_leaking_secrets(self) -> None:
        uploader = FeishuImageUploader()
        secret = "SUPER_SECRET_APP_KEY_8888"
        with (
            patch("app.feishu_media.urllib.request.urlopen", side_effect=TimeoutError(f"timed out {secret}")),
            self.assertLogs("smarthome.feishu_media", level=logging.WARNING) as logs,
        ):
            res = uploader.upload_image_sync(b"\xff\xd8\xff\xd9", "cli_app_123456", secret, timeout_s=1.0)
        self.assertIsNone(res)
        self.assertNotIn(secret, "\n".join(logs.output))


class LockV2P8AlertsAndMode2Tests(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp_dir = Path(self._tmp.name)
        self.monitor = AlertMonitor()
        self.monitor.path = self.tmp_dir / "alerts_config.json"
        self.monitor._config_path = lambda: self.tmp_dir / "alerts_config.json"  # type: ignore[method-assign]

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_10_category_defaults_and_encrypted_config_persistence(self) -> None:
        expected_10 = {
            "doorbell_ring": True,
            "member_home": False,
            "unlocked_outside": False,
            "remote_unlock": True,
            "human_wandering": True,
            "auth_failed": True,
            "tamper_alarm": True,
            "low_battery": True,
            "door_open_too_long": True,
            "offline": True,
        }
        self.assertEqual(LOCK_NOTIFY_CATEGORY_DEFAULTS, expected_10)

        cfg0 = self.monitor.get_config()
        self.assertEqual(cfg0["lock_notify_categories"], expected_10)
        self.assertFalse(cfg0["upload_visitor_photo_to_feishu"])
        self.assertFalse(cfg0["feishu_app_configured"])
        self.assertEqual(cfg0["feishu_app_id_masked"], "")

        # Update opt-in photo toggle, app credentials, and categories
        cfg1 = self.monitor.update_config(
            AlertConfigUpdate(
                webhook_url="https://open.feishu.cn/open-apis/bot/v2/hook/test-v2-p8",
                upload_visitor_photo_to_feishu=True,
                feishu_app_id="cli_998877665544",
                feishu_app_secret="FEISHU_APP_SECRET_PRIVATE_001",
                lock_notify_categories={"member_home": True, "remote_unlock": False},
            )
        )
        self.assertTrue(cfg1["upload_visitor_photo_to_feishu"])
        self.assertTrue(cfg1["feishu_app_configured"])
        self.assertEqual(cfg1["feishu_app_id_masked"], "cli_****5544")
        self.assertTrue(cfg1["lock_notify_categories"]["member_home"])
        self.assertFalse(cfg1["lock_notify_categories"]["remote_unlock"])

        # Plaintext alerts_config.json MUST NOT contain app_id or app_secret
        raw_cfg = (self.tmp_dir / "alerts_config.json").read_text(encoding="utf-8")
        self.assertNotIn("FEISHU_APP_SECRET_PRIVATE_001", raw_cfg)
        self.assertNotIn("cli_998877665544", raw_cfg)

        # Partial credentials must fail validation cleanly
        with self.assertRaises(ValueError):
            self.monitor.update_config(AlertConfigUpdate(feishu_app_id="cli_only_id"))

        # Clear credentials works
        cfg2 = self.monitor.update_config(AlertConfigUpdate(clear_feishu_app_credentials=True))
        self.assertFalse(cfg2["feishu_app_configured"])
        self.assertEqual(cfg2["feishu_app_id_masked"], "")

    async def test_mode1_default_never_uploads_photo_and_records_internal_thumb(self) -> None:
        self.monitor.update_config(
            AlertConfigUpdate(
                enabled=True,
                webhook_url="https://open.feishu.cn/open-apis/bot/v2/hook/test-mode1",
                feishu_app_id="cli_112233445566",
                feishu_app_secret="SECRET_NEVER_UPLOAD_IN_MODE1",
                # upload_visitor_photo_to_feishu intentionally left at default False!
            )
        )
        fake_lock = _FakeSmartLockMediaService()
        sent_payloads: list[dict] = []

        def fake_urlopen(req, timeout=10):
            sent_payloads.append(json.loads(req.data.decode("utf-8")))
            return _FakeHttpResponse({"code": 0})

        with (
            patch("app.alerts.urllib.request.urlopen", side_effect=fake_urlopen),
            patch.object(self.monitor._feishu_uploader, "upload_image_sync") as mock_upload,
        ):
            res = await self.monitor.dispatch_lock_notification(
                title="门口有人按门铃",
                message="访客呼叫 unlock_nonce=BAD123 https://cdn.example.com/a.mjif",
                category="doorbell_ring",
                severity="info",
                device_id="lock:front001",
                event_id="ev_mode1_01",
                media_id="med_doorbell_001",
                smart_lock_service=fake_lock,
                now_local=datetime(2027, 1, 2, 14, 0, 0, tzinfo=ZoneInfo("Asia/Shanghai")),
                now_mono=100.0,
            )

        self.assertTrue(res["feishu_sent"])
        self.assertEqual(res["feishu_mode"], "text")
        self.assertIsNone(res["feishu_image_key"])
        self.assertEqual(res["media_id"], "med_doorbell_001")
        self.assertEqual(res["thumb_url"], "/api/lock/media/med_doorbell_001?thumb=1")
        mock_upload.assert_not_called()
        self.assertEqual(fake_lock.requested_ids, [])

        # Card is Mode 1 text-only (no img element, no secrets/CDN URLs/unlock links)
        self.assertEqual(len(sent_payloads), 1)
        elements = sent_payloads[0]["card"]["elements"]
        self.assertEqual([el["tag"] for el in elements], ["markdown"])
        card_json = json.dumps(sent_payloads[0], ensure_ascii=False)
        self.assertNotIn("unlock_nonce", card_json)
        self.assertNotIn("cdn.example.com", card_json)
        self.assertNotIn(".mjif", card_json)

        # Internal Message Center alert preserves media_id + thumb_url
        stored = self.monitor._observed_alerts["lock_doorbell:lock:front001"]
        self.assertEqual(stored["media_id"], "med_doorbell_001")
        self.assertEqual(stored["thumb_url"], "/api/lock/media/med_doorbell_001?thumb=1")

    async def test_mode2_opt_in_uploads_local_jpeg_and_falls_back_on_error(self) -> None:
        self.monitor.update_config(
            AlertConfigUpdate(
                enabled=True,
                webhook_url="https://open.feishu.cn/open-apis/bot/v2/hook/test-mode2",
                upload_visitor_photo_to_feishu=True,
                feishu_app_id="cli_aabbccddeeff",
                feishu_app_secret="SECRET_MODE2_TOKEN_KEY",
            )
        )
        fake_lock = _FakeSmartLockMediaService(jpeg_bytes=b"\xff\xd8\xff\xe0ROTATED_LOCAL_JPEG\xff\xd9")
        sent_cards: list[dict] = []

        def fake_urlopen(req, timeout=10):
            url = req.full_url
            if url == FEISHU_TOKEN_URL:
                return _FakeHttpResponse({"code": 0, "tenant_access_token": "t-mode2-token", "expire": 7200})
            if url == FEISHU_IMAGE_UPLOAD_URL:
                return _FakeHttpResponse({"code": 0, "data": {"image_key": "img_v3_visitor_rotated"}})
            sent_cards.append(json.loads(req.data.decode("utf-8")))
            return _FakeHttpResponse({"code": 0})

        now_utc = datetime.now(timezone.utc)
        day_dt = datetime(2027, 1, 2, 15, 0, 0, tzinfo=ZoneInfo("Asia/Shanghai"))

        with (
            patch("app.feishu_media.urllib.request.urlopen", side_effect=fake_urlopen),
            patch("app.alerts.urllib.request.urlopen", side_effect=fake_urlopen),
        ):
            res_ok = await self.monitor.on_lock_event(
                DomainEvent(
                    event_type="lock.doorbell_ring",
                    device_id="lock:front001",
                    payload={
                        "normalized_type": "doorbell_ring",
                        "media_id": "med_rot_901",
                        "snapshot_url": "https://upstream-cdn.kiwiot.example/raw.mjif?access_token=LEAK",
                        "is_backfill": False,
                        "event_id": "ev_mode2_ok",
                    },
                    source="smart_lock_ws",
                    occurred_at=now_utc.isoformat(),
                ),
                smart_lock_service=fake_lock,
                now_utc=now_utc,
                now_local=day_dt,
                now_mono=200.0,
            )

        self.assertTrue(res_ok["feishu_sent"])
        self.assertEqual(res_ok["feishu_mode"], "photo")
        self.assertEqual(res_ok["feishu_image_key"], "img_v3_visitor_rotated")
        self.assertEqual(fake_lock.requested_ids, ["med_rot_901"])
        self.assertEqual(len(sent_cards), 1)
        elements = sent_cards[0]["card"]["elements"]
        self.assertEqual([el["tag"] for el in elements], ["markdown", "img"])
        self.assertEqual(
            elements[1],
            {
                "tag": "img",
                "img_key": "img_v3_visitor_rotated",
                "alt": {"tag": "plain_text", "content": "访客抓拍"},
                "mode": "fit_horizontal",
            },
        )
        # Ensure ZERO upstream CDN URL / token / unlock link leaked into Mode 2 card
        card_str = json.dumps(sent_cards[0], ensure_ascii=False)
        self.assertNotIn("upstream-cdn", card_str)
        self.assertNotIn("access_token", card_str)
        self.assertNotIn("/unlock", card_str)
        self.assertNotIn(".mjif", card_str)

        # Graceful fallback to Mode 1 text card if image upload times out
        with (
            patch.object(self.monitor._feishu_uploader, "upload_image_sync", return_value=None),
            patch("app.alerts.urllib.request.urlopen", side_effect=fake_urlopen),
        ):
            res_fb = await self.monitor.on_lock_event(
                DomainEvent(
                    event_type="lock.doorbell_ring",
                    device_id="lock:front001",
                    payload={
                        "normalized_type": "doorbell_ring",
                        "media_id": "med_rot_902",
                        "is_backfill": False,
                        "event_id": "ev_mode2_fallback",
                    },
                    source="smart_lock_ws",
                    occurred_at=now_utc.isoformat(),
                ),
                smart_lock_service=fake_lock,
                now_utc=now_utc,
                now_local=day_dt,
                now_mono=250.0,
            )

        self.assertTrue(res_fb["feishu_sent"])
        self.assertEqual(res_fb["feishu_mode"], "text")
        self.assertIsNone(res_fb["feishu_image_key"])
        self.assertEqual(len(sent_cards), 2)
        self.assertEqual([el["tag"] for el in sent_cards[1]["card"]["elements"]], ["markdown"])

    async def test_10_category_event_classification_in_on_lock_event(self) -> None:
        self.monitor.update_config(
            AlertConfigUpdate(
                enabled=True,
                webhook_url="https://open.feishu.cn/open-apis/bot/v2/hook/test-cats",
                lock_notify_categories={"member_home": True},
            )
        )
        now_utc = datetime.now(timezone.utc)
        day_dt = datetime(2027, 1, 2, 16, 0, 0, tzinfo=ZoneInfo("Asia/Shanghai"))
        pushed: list[tuple[str, str]] = []

        def fake_post(url, title, lines, *, secret="", level="orange"):
            pushed.append((title, level))

        with patch("app.alerts._post_feishu_sync", side_effect=fake_post):
            # 1. member_home (enabled above)
            r1 = await self.monitor.on_lock_event(
                DomainEvent(
                    event_type="lock.unlocked",
                    device_id="lock:front001",
                    payload={"direction": "outside", "user_display_name": "爸爸", "is_backfill": False, "event_id": "ev_mh_1"},
                    source="smart_lock_ws",
                    occurred_at=now_utc.isoformat(),
                ),
                now_utc=now_utc,
                now_local=day_dt,
                now_mono=300.0,
            )
            self.assertTrue(r1["feishu_sent"])
            self.assertIn("家庭成员回家", pushed[-1][0])

            # 2. remote_unlock (default True)
            r2 = await self.monitor.on_lock_event(
                DomainEvent(
                    event_type="lock.unlocked",
                    device_id="lock:front001",
                    payload={"direction": "remote", "auth_method": "REMOTE", "is_backfill": False, "event_id": "ev_ru_1"},
                    source="smart_lock_ws",
                    occurred_at=now_utc.isoformat(),
                ),
                now_utc=now_utc,
                now_local=day_dt,
                now_mono=305.0,
            )
            self.assertTrue(r2["feishu_sent"])
            self.assertIn("远程开锁", pushed[-1][0])

            # 3. auth_failed (default True, red card)
            r3 = await self.monitor.on_lock_event(
                DomainEvent(
                    event_type="lock.alarm",
                    device_id="lock:front001",
                    payload={"normalized_type": "alarm_try_and_error_alarm", "is_backfill": False, "event_id": "ev_af_1"},
                    source="smart_lock_ws",
                    occurred_at=now_utc.isoformat(),
                ),
                now_utc=now_utc,
                now_local=day_dt,
                now_mono=310.0,
            )
            self.assertTrue(r3["feishu_sent"])
            self.assertEqual(pushed[-1][1], "red")
            self.assertIn("多次验证失败", pushed[-1][0])

            # 4. tamper_alarm (default True, red card)
            r4 = await self.monitor.on_lock_event(
                DomainEvent(
                    event_type="lock.alarm",
                    device_id="lock:front001",
                    payload={"normalized_type": "alarm_tamper_alarm", "is_backfill": False, "event_id": "ev_ta_1"},
                    source="smart_lock_ws",
                    occurred_at=now_utc.isoformat(),
                ),
                now_utc=now_utc,
                now_local=day_dt,
                now_mono=315.0,
            )
            self.assertTrue(r4["feishu_sent"])
            self.assertEqual(pushed[-1][1], "red")
            self.assertIn("防撬", pushed[-1][0])


if __name__ == "__main__":
    unittest.main()

