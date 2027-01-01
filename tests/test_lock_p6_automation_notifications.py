"""Comprehensive unit tests for LOCK-P6: EventBus automation triggers, 5-layer zero-unlock
enforcement, 7 disabled-by-default preset templates, and sanitized Message Center + Feishu alerts.
"""
from __future__ import annotations

import asyncio
import tempfile
import time
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
from zoneinfo import ZoneInfo

import tests._env  # noqa: F401

from app import admin_policy
from app.alerts import AlertConfigUpdate, AlertMonitor, sanitize_feishu_lock_text
from app.automation.capabilities import (
    build_capability_registry,
    build_lock_device_spec,
    build_timer_catalog,
    is_timer_action_allowed,
    validate_action_against_registry,
)
from app.automation.device_hub import execute_device_action
from app.automation.engine import AutomationEngine
from app.automation.models import AutomationRuleCreate
from app.automation.semantics import (
    DEVICE_FRIENDLY_NAMES,
    LIFE_SCENE_TEMPLATES,
    LOCK_EVENT_SEMANTICS,
    get_semantic_catalog,
    humanize_device_name,
    humanize_lock_event,
    humanize_property_name,
)
from app.automation.store import AutomationStore
from app.automation.validator import validate_rule_integrity
from app.domain.events import DomainEvent, EventBus
from app.domain.models import ActionCommand
from app.smart_lock.adapter import SmartLockAdapter


class _FakeSmartLockService:
    def __init__(self, *, supports_door_sensor: bool = False) -> None:
        self.supports_door_sensor = supports_door_sensor
        self.ws_client = SimpleNamespace(connected=True)

    def list_devices(self) -> list[dict]:
        return [
            {
                "device_id": "lock:front001",
                "name": "入户门智能门锁",
                "group_name": "玄关",
                "connection_state": "sleeping",
                "lock_state": "locked",
                "door_state": "unknown",
                "battery_pct": 85,
                "capabilities": {
                    "read_only": True,
                    "remote_unlock_enabled": False,
                    "supports_door_sensor": self.supports_door_sensor,
                },
            }
        ]


class LockP6ZeroUnlockAndCapabilitiesTests(unittest.IsolatedAsyncioTestCase):
    async def test_5_layer_zero_unlock_enforcement(self) -> None:
        svc = _FakeSmartLockService(supports_door_sensor=False)

        # Layer 1: capabilities.py — strictly trigger/condition only, zero actions, zero schedules
        spec = build_lock_device_spec(svc)
        self.assertEqual(spec.actions, ())
        self.assertFalse(spec.schedule_supported)
        cap_keys = {c.capability for c in spec.capabilities}
        for required_event in (
            "unlocked_outside",
            "unlocked_inside",
            "doorbell_ring",
            "human_wandering",
            "alarm",
            "low_battery",
            "offline",
        ):
            self.assertIn(required_event, cap_keys)
        self.assertNotIn("door_open_too_long", cap_keys)
        for required_prop in ("online", "sleep_state", "battery_pct", "last_event_type", "last_actor_name", "last_direction"):
            self.assertIn(required_prop, cap_keys)
        for cap in spec.capabilities:
            self.assertFalse(cap.writable)
            self.assertFalse(cap.action_supported)
            self.assertFalse(cap.schedule_supported)

        # With real hardware door sensor confirmed, door_open_too_long becomes available
        spec_ds = build_lock_device_spec(_FakeSmartLockService(supports_door_sensor=True))
        self.assertIn("door_open_too_long", {c.capability for c in spec_ds.capabilities})

        # Registry & timer catalog exclude lock from writable actions
        fake_main = SimpleNamespace(
            registry=SimpleNamespace(cached=lambda: []),
            ezviz=None,
            smart_lock=svc,
            scene_manager=SimpleNamespace(list_scenes=lambda: []),
            sony_tv=SimpleNamespace(_cached_status={}),
        )
        reg_ids = {s.device_id for s in build_capability_registry(fake_main)}
        self.assertIn("lock", reg_ids)
        self.assertIn("lock:front001", reg_ids)

        for did in ("lock", "lock:front001"):
            ok_reg, _ = validate_action_against_registry(did, "device_on", "power", True, fake_main)
            self.assertFalse(ok_reg)
            ok_timer, _ = is_timer_action_allowed(did, "device_on", "power", True, fake_main)
            self.assertFalse(ok_timer)

        timer_cat = build_timer_catalog(fake_main)
        timer_action_ids = {d["device_id"] for d in timer_cat["devices"]}
        self.assertNotIn("lock", timer_action_ids)
        self.assertNotIn("lock:front001", timer_action_ids)

        # Layer 2: validator.py — hard-reject any lock action, unlock action, or lock->camera privacy unmask
        for bad_action in (
            {"type": "device_on", "device_id": "lock"},
            {"type": "device_set_value", "device_id": "lock:front001", "property": "lock_state", "value": "unlocked"},
            {"type": "unlock", "device_id": "lock"},
        ):
            rep = validate_rule_integrity(
                {
                    "name": "非法自动开锁",
                    "enabled": True,
                    "triggers": [{"type": "schedule", "at_time": "08:00"}],
                    "actions": [bad_action],
                }
            )
            self.assertFalse(rep["valid"])
            self.assertTrue(any("安全红线" in e["message"] for e in rep["errors"]))

        # Lock trigger cannot disable ezviz camera privacy_mask
        rep_unmask = validate_rule_integrity(
            {
                "name": "非法门锁解除隐私",
                "enabled": True,
                "triggers": [{"type": "device_event", "device_id": "lock", "event_type": "unlocked_outside"}],
                "actions": [
                    {
                        "type": "device_set_value",
                        "device_id": "ezviz:cam-living",
                        "property": "privacy_mask",
                        "value": False,
                    }
                ],
            }
        )
        self.assertFalse(rep_unmask["valid"])
        self.assertTrue(any("解除摄像头隐私遮蔽" in e["message"] for e in rep_unmask["errors"]))

        # door_open_too_long blocked when enabled=True without door sensor, allowed when supported
        door_rule = {
            "name": "未关门提醒",
            "enabled": True,
            "triggers": [{"type": "device_event", "device_id": "lock", "event_type": "door_open_too_long"}],
            "actions": [{"type": "notify", "title": "门未关", "message": "请关门"}],
        }
        self.assertFalse(validate_rule_integrity(door_rule, supports_door_sensor=False)["valid"])
        self.assertTrue(validate_rule_integrity(door_rule, supports_door_sensor=True)["valid"])

        # __SELECT_MEMBER__ placeholder blocked when enabled=True, allowed when enabled=False
        member_rule = {
            "name": "回家隐私",
            "enabled": True,
            "triggers": [
                {
                    "type": "device_event",
                    "device_id": "lock",
                    "event_type": "unlocked_outside",
                    "event_filters": {"actor_name": "__SELECT_MEMBER__"},
                }
            ],
            "actions": [
                {
                    "type": "device_set_value",
                    "device_id": "ezviz:cam-living",
                    "property": "privacy_mask",
                    "value": True,
                    "claim_ownership": True,
                }
            ],
        }
        rep_member = validate_rule_integrity(member_rule)
        self.assertFalse(rep_member["valid"])
        self.assertTrue(any("选择具体家庭成员" in e["message"] for e in rep_member["errors"]))
        member_rule["enabled"] = False
        self.assertTrue(validate_rule_integrity(member_rule)["valid"])

        # Layer 3: device_hub.py raises PermissionError
        for did in ("lock", "lock:front001"):
            with self.assertRaises(PermissionError):
                await execute_device_action(
                    device_id=did,
                    action_type="device_on",
                    prop="power",
                    value=True,
                    params={},
                    main_module=fake_main,
                )

        # Layer 4: admin_policy.py
        self.assertFalse(admin_policy.permit_action("lock", "device_on", "power", True))
        self.assertFalse(admin_policy.permit_action("lock:front001", "device_off", "power", False))

        # Layer 5: SmartLockAdapter read-only
        adapter = SmartLockAdapter(svc)  # type: ignore[arg-type]
        res = await adapter.execute(ActionCommand(device_id="lock:front001", action_type="device_on"))
        self.assertFalse(res.ok)
        self.assertEqual(res.code, "READ_ONLY")

    def test_7_preset_templates_and_chinese_semantics(self) -> None:
        self.assertEqual(DEVICE_FRIENDLY_NAMES["lock"], "智能门锁")
        self.assertEqual(humanize_device_name("lock:front001"), "智能门锁")
        self.assertEqual(humanize_property_name("lock", "battery_pct"), "门锁电量")
        self.assertEqual(humanize_lock_event("unlocked_outside"), "门外开锁")
        self.assertEqual(humanize_lock_event("doorbell_ring"), "有人按门铃")
        self.assertEqual(humanize_lock_event("human_wandering"), "门口异常徘徊")
        self.assertIn("lock_events", get_semantic_catalog())
        self.assertEqual(len(LOCK_EVENT_SEMANTICS), 8)

        expected_ids = {
            "lock_night_home_light",
            "lock_home_privacy_camera",
            "lock_doorbell_notify",
            "lock_wandering_alert",
            "lock_low_battery_notify",
            "lock_door_open_too_long",
            "lock_leave_home_reminder",
        }
        by_id = {t["id"]: t for t in LIFE_SCENE_TEMPLATES}
        self.assertTrue(expected_ids.issubset(by_id.keys()))

        for tid in expected_ids:
            tpl = by_id[tid]
            rule = tpl["rule"]
            self.assertIs(rule["enabled"], False, f"{tid} must be disabled by default")
            rep = validate_rule_integrity(rule, supports_door_sensor=False)
            self.assertTrue(rep["valid"], f"{tid} failed validation: {rep['errors']}")

        self.assertEqual(by_id["lock_door_open_too_long"].get("requires_capability"), "supports_door_sensor")
        self.assertEqual(
            by_id["lock_home_privacy_camera"]["rule"]["triggers"][0]["event_filters"]["actor_name"],
            "__SELECT_MEMBER__",
        )
        # Leave home reminder must be notify-only (zero power-off or privacy unmask actions)
        leave_actions = by_id["lock_leave_home_reminder"]["rule"]["actions"]
        self.assertTrue(all(a["type"] == "notify" for a in leave_actions))


class LockP6EventBusEngineAndNotificationsTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp_dir = Path(self._tmp.name)
        self.store = AutomationStore(self.tmp_dir / "automations.db")
        self.engine = AutomationEngine(store=self.store)
        self.monitor = AlertMonitor()
        self.monitor.path = self.tmp_dir / "alerts_config.json"
        self.monitor._config_path = lambda: self.tmp_dir / "alerts_config.json"  # type: ignore[method-assign]
        self.engine.bind_main(SimpleNamespace(alert_monitor=self.monitor))

    def tearDown(self) -> None:
        self._tmp.cleanup()

    async def test_backfill_stale_and_dedup_guards_and_cross_midnight_light(self) -> None:
        tpl = next(t for t in LIFE_SCENE_TEMPLATES if t["id"] == "lock_night_home_light")
        rule_dict = {**tpl["rule"], "enabled": True}
        self.store.create_rule(AutomationRuleCreate.model_validate(rule_dict))
        self.engine._device_states["opple"] = {"online": True, "power": False}

        now_utc = datetime.now(timezone.utc)
        shanghai = ZoneInfo("Asia/Shanghai")
        night_dt = datetime(2027, 1, 2, 23, 30, 0, tzinfo=shanghai)
        early_dt = datetime(2027, 1, 3, 4, 30, 0, tzinfo=shanghai)
        noon_dt = datetime(2027, 1, 3, 12, 0, 0, tzinfo=shanghai)

        with patch("app.automation.engine.execute_device_action", new=AsyncMock(return_value={
            "ok": True, "confirmed": True, "offline": False, "state": {"online": True, "power": True},
            "code": "OK", "error": "", "attempts": 1, "duration_ms": 5,
        })) as mock_exec, patch("app.automation.engine.read_device_state", new=AsyncMock(return_value={
            "online": True, "power": False,
        })):
            # Guard 1: Backfill event is strictly dropped
            r_backfill = await self.engine.on_domain_event(
                DomainEvent(
                    event_type="lock.unlocked",
                    device_id="lock:front001",
                    payload={"direction": "outside", "is_backfill": True, "event_id": "ev_bf_1"},
                    source="smart_lock_ws",
                    occurred_at=now_utc.isoformat(),
                ),
                now_utc=now_utc,
                now_local=night_dt,
                now_mono=100.0,
            )
            self.assertEqual(r_backfill["reason"], "backfill")
            mock_exec.assert_not_awaited()

            # Guard 2: Stale event (> 120s old) is strictly dropped
            stale_ts = (now_utc - timedelta(seconds=180)).isoformat()
            r_stale = await self.engine.on_domain_event(
                DomainEvent(
                    event_type="lock.unlocked",
                    device_id="lock:front001",
                    payload={"direction": "outside", "is_backfill": False, "event_id": "ev_stale_1"},
                    source="smart_lock_ws",
                    occurred_at=stale_ts,
                ),
                now_utc=now_utc,
                now_local=night_dt,
                now_mono=101.0,
            )
            self.assertEqual(r_stale["reason"], "stale_event")
            mock_exec.assert_not_awaited()

            # Noon (outside 18:00-06:00) does NOT fire opple
            r_noon = await self.engine.on_domain_event(
                DomainEvent(
                    event_type="lock.unlocked",
                    device_id="lock:front001",
                    payload={"direction": "outside", "is_backfill": False, "event_id": "ev_noon_1"},
                    source="smart_lock_ws",
                    occurred_at=now_utc.isoformat(),
                ),
                now_utc=now_utc,
                now_local=noon_dt,
                now_mono=102.0,
            )
            self.assertEqual(r_noon["triggered"][0]["status"], "skipped")
            mock_exec.assert_not_awaited()

            # Night 23:30 fires opple ON
            r_night = await self.engine.on_domain_event(
                DomainEvent(
                    event_type="lock.unlocked",
                    device_id="lock:front001",
                    payload={"direction": "outside", "is_backfill": False, "event_id": "ev_night_1"},
                    source="smart_lock_ws",
                    occurred_at=now_utc.isoformat(),
                ),
                now_utc=now_utc,
                now_local=night_dt,
                now_mono=120.0,
            )
            self.assertEqual(r_night["status"], "processed")
            self.assertEqual(mock_exec.await_count, 1)

            # Guard 3: Duplicate event_id is dropped immediately
            r_dup = await self.engine.on_domain_event(
                DomainEvent(
                    event_type="lock.unlocked",
                    device_id="lock:front001",
                    payload={"direction": "outside", "is_backfill": False, "event_id": "ev_night_1"},
                    source="smart_lock_ws",
                    occurred_at=now_utc.isoformat(),
                ),
                now_utc=now_utc,
                now_local=night_dt,
                now_mono=150.0,
            )
            self.assertEqual(r_dup["reason"], "duplicate")
            self.assertEqual(mock_exec.await_count, 1)

            # Cross-midnight 04:30 with new event_id + past cooldown fires opple ON again
            self.engine._device_states["opple"] = {"online": True, "power": False}
            r_early = await self.engine.on_domain_event(
                DomainEvent(
                    event_type="lock.unlocked",
                    device_id="lock:front001",
                    payload={"direction": "outside", "is_backfill": False, "event_id": "ev_early_2"},
                    source="smart_lock_ws",
                    occurred_at=now_utc.isoformat(),
                ),
                now_utc=now_utc,
                now_local=early_dt,
                now_mono=200.0,
            )
            self.assertEqual(r_early["status"], "processed")
            self.assertEqual(mock_exec.await_count, 2)

    async def test_member_filter_privacy_camera_rule(self) -> None:
        tpl = next(t for t in LIFE_SCENE_TEMPLATES if t["id"] == "lock_home_privacy_camera")
        rule_dict = {
            **tpl["rule"],
            "enabled": True,
            "triggers": [
                {
                    "type": "device_event",
                    "device_id": "lock",
                    "event_type": "unlocked_outside",
                    "event_filters": {"actor_name": ["爸爸", "妈妈"]},
                }
            ],
        }
        self.store.create_rule(AutomationRuleCreate.model_validate(rule_dict))
        now_utc = datetime.now(timezone.utc)

        with patch("app.automation.engine.read_device_state", new=AsyncMock(return_value={
            "online": True, "cloud_online": True, "privacy_mask": False, "privacy_revision": 1,
        })), patch("app.automation.engine.execute_device_action", new=AsyncMock(return_value={
            "ok": True, "confirmed": True, "offline": False,
            "state": {"online": True, "cloud_online": True, "privacy_mask": True, "privacy_revision": 2},
            "code": "OK", "error": "", "attempts": 1, "duration_ms": 5,
        })) as mock_exec:
            # Stranger or doorbell MUST NOT trigger privacy mask
            r_stranger = await self.engine.on_domain_event(
                DomainEvent(
                    event_type="lock.unlocked",
                    device_id="lock:front001",
                    payload={"direction": "outside", "user_display_name": "访客", "is_backfill": False, "event_id": "ev_s1"},
                    source="smart_lock_ws",
                    occurred_at=now_utc.isoformat(),
                ),
                now_utc=now_utc,
                now_mono=300.0,
            )
            self.assertEqual(r_stranger["status"], "no_match")
            mock_exec.assert_not_awaited()

            # Trusted family member triggers privacy_mask=True
            r_family = await self.engine.on_domain_event(
                DomainEvent(
                    event_type="lock.unlocked",
                    device_id="lock:front001",
                    payload={"direction": "outside", "user_display_name": "爸爸", "is_backfill": False, "event_id": "ev_f1"},
                    source="smart_lock_ws",
                    occurred_at=now_utc.isoformat(),
                ),
                now_utc=now_utc,
                now_mono=310.0,
            )
            self.assertEqual(r_family["status"], "processed")
            self.assertEqual(mock_exec.await_count, 1)

    async def test_feishu_sanitization_quiet_hours_cooldown_and_bus_dedup(self) -> None:
        # Strict sanitization checks
        dirty = (
            "点击 [一键开锁](https://home.example.com/api/lock/lock:1/unlock?unlock_nonce=abc123) "
            "stepup_token=tok_xyz vendor_pin=123456 access_token=acc_999 "
            "https://oss-cn.aliyuncs.com/secret/pic.mjif?Signature=deadbeef snap_01.mjif"
        )
        cleaned = sanitize_feishu_lock_text(dirty)
        for forbidden in (
            "unlock_nonce",
            "stepup_token",
            "vendor_pin",
            "123456",
            "access_token",
            "acc_999",
            "aliyuncs.com",
            "/api/lock/",
            ".mjif",
            "https://",
        ):
            self.assertNotIn(forbidden, cleaned)

        # Configure webhook & verify hard default upload_visitor_photo_to_feishu=False
        pub = self.monitor.update_config(
            AlertConfigUpdate(
                enabled=True,
                webhook_url="https://open.feishu.cn/open-apis/bot/v2/hook/test-lock-p6",
                lock_quiet_hours_enabled=True,
                lock_quiet_start="23:00",
                lock_quiet_end="07:00",
                lock_quiet_bypass_critical=True,
            )
        )
        self.assertFalse(pub["upload_visitor_photo_to_feishu"])
        self.assertTrue(pub["lock_notify_categories"]["doorbell_ring"])
        self.assertFalse(pub["lock_notify_categories"]["unlocked_outside"])

        shanghai = ZoneInfo("Asia/Shanghai")
        quiet_dt = datetime(2027, 1, 2, 2, 30, 0, tzinfo=shanghai)
        day_dt = datetime(2027, 1, 2, 14, 0, 0, tzinfo=shanghai)
        now_utc = datetime.now(timezone.utc)

        sent_cards: list[tuple[str, list[str], str]] = []

        def fake_post(url: str, title: str, lines: list[str], *, secret: str = "", level: str = "orange") -> None:
            sent_cards.append((title, list(lines), level))

        with patch("app.alerts._post_feishu_sync", side_effect=fake_post):
            # Quiet hours: low_battery suppressed on Feishu, still recorded in Message Center
            res_low = await self.monitor.on_lock_event(
                DomainEvent(
                    event_type="lock.battery_low",
                    device_id="lock:front001",
                    payload={"battery_pct": 15, "is_backfill": False, "event_id": "ev_bat_1"},
                    source="smart_lock_ws",
                    occurred_at=now_utc.isoformat(),
                ),
                now_utc=now_utc,
                now_local=quiet_dt,
                now_mono=500.0,
            )
            self.assertTrue(res_low["message_center_recorded"])
            self.assertFalse(res_low["feishu_sent"])
            self.assertEqual(res_low["suppressed_reason"], "quiet_hours")
            self.assertEqual(len(sent_cards), 0)

            # Quiet hours: critical alarm bypasses quiet hours and pushes red card
            res_alarm = await self.monitor.on_lock_event(
                DomainEvent(
                    event_type="lock.alarm",
                    device_id="lock:front001",
                    payload={"normalized_type": "alarm_tamper_alarm", "is_backfill": False, "event_id": "ev_alm_1"},
                    source="smart_lock_ws",
                    occurred_at=now_utc.isoformat(),
                ),
                now_utc=now_utc,
                now_local=quiet_dt,
                now_mono=505.0,
            )
            self.assertTrue(res_alarm["feishu_sent"])
            self.assertEqual(len(sent_cards), 1)
            self.assertEqual(sent_cards[0][2], "red")

            # Cooldown suppresses rapid second alarm on Feishu within 60s
            res_alarm2 = await self.monitor.on_lock_event(
                DomainEvent(
                    event_type="lock.alarm",
                    device_id="lock:front001",
                    payload={"normalized_type": "alarm_tamper_alarm", "is_backfill": False, "event_id": "ev_alm_2"},
                    source="smart_lock_ws",
                    occurred_at=now_utc.isoformat(),
                ),
                now_utc=now_utc,
                now_local=quiet_dt,
                now_mono=520.0,
            )
            self.assertFalse(res_alarm2["feishu_sent"])
            self.assertEqual(res_alarm2["suppressed_reason"], "cooldown")

            # Backfill & stale events dropped in on_lock_event too
            res_bf = await self.monitor.on_lock_event(
                DomainEvent(
                    event_type="lock.doorbell_ring",
                    device_id="lock:front001",
                    payload={"is_backfill": True, "event_id": "ev_db_bf"},
                    source="smart_lock_ws",
                    occurred_at=now_utc.isoformat(),
                ),
                now_utc=now_utc,
                now_local=day_dt,
                now_mono=600.0,
            )
            self.assertEqual(res_bf["suppressed_reason"], "backfill")

            res_st = await self.monitor.on_lock_event(
                DomainEvent(
                    event_type="lock.doorbell_ring",
                    device_id="lock:front001",
                    payload={"is_backfill": False, "event_id": "ev_db_stale"},
                    source="smart_lock_ws",
                    occurred_at=(now_utc - timedelta(seconds=300)).isoformat(),
                ),
                now_utc=now_utc,
                now_local=day_dt,
                now_mono=601.0,
            )
            self.assertEqual(res_st["suppressed_reason"], "stale_event")

            # End-to-end EventBus: both engine (with doorbell rule enabled) and monitor subscribed
            # Sharing event_id ensures Feishu is sent ONCE (zero double-push!)
            tpl_db = next(t for t in LIFE_SCENE_TEMPLATES if t["id"] == "lock_doorbell_notify")
            self.store.create_rule(AutomationRuleCreate.model_validate({**tpl_db["rule"], "enabled": True}))

            bus = EventBus()
            bus.subscribe("lock.doorbell_ring", self.engine.on_domain_event)
            bus.subscribe("lock.doorbell_ring", self.monitor.on_lock_event)

            before_count = len(sent_cards)
            await bus.publish(
                DomainEvent(
                    event_type="lock.doorbell_ring",
                    device_id="lock:front001",
                    payload={"is_backfill": False, "event_id": "ev_bus_db_1"},
                    source="smart_lock_ws",
                    occurred_at=now_utc.isoformat(),
                )
            )
            self.assertEqual(len(sent_cards), before_count + 1)
            # Verify card has zero unlock links or external URLs
            card_body = "\n".join(sent_cards[-1][1])
            self.assertNotIn("http://", card_body)
            self.assertNotIn("https://", card_body)
            self.assertNotIn("/unlock", card_body)
            self.assertIn("门锁中心", card_body)


if __name__ == "__main__":
    unittest.main()

