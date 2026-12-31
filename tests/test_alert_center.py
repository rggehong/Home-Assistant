"""Unit & ASGI route tests for unified Alert Center persistent read/ack state."""
from __future__ import annotations

import os
import stat
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import tests._env  # noqa: F401
from tests._t05_asgi import RouteCase
from app import admin_db, realtime_metrics
from app.alert_state import AlertStateStore, classify_alert
from app.alerts import AlertMonitor
from app.core.container import container


def _energy_alert(amount: float = 267.10, severity: str = "warning") -> dict:
    return {
        "id": "energy_arrears:acct_sh_test",
        "severity": severity,
        "device": "家庭用电(上海 ****4701)",
        "title": f"上海 ****4701 当前待缴电费 ¥{amount:.2f}",
        "detail": "请按结算周期在「网上国网」App 核对并缴费。",
    }


def _ac_long_alert(hours: float = 8.1, severity: str = "warning") -> dict:
    return {
        "id": "ac_long_on:living",
        "severity": severity,
        "device": "客厅空调",
        "title": f"客厅空调已连续开机 {hours:.1f} 小时",
        "detail": "超过设定阈值 8 小时，请确认是否忘记关闭。",
    }


class AlertStateStoreTests(unittest.TestCase):
    def setUp(self):
        self.td = Path(self.enterContext(tempfile.TemporaryDirectory(prefix="alert_state_")))
        self.db_path = self.td / "alerts_state.db"
        self.store = AlertStateStore(self.db_path)

    def test_persistence_across_restart_and_permissions(self):
        alert = _energy_alert(267.10)
        self.store.sync_active_alerts([alert], now_iso="2027-01-01T01:00:00+00:00")
        mode = stat.S_IMODE(os.stat(self.db_path).st_mode)
        self.assertEqual(mode, 0o600)

        before = self.store.decorate_alerts([alert], "legacy")
        self.assertEqual(before["active_count"], 1)
        self.assertEqual(before["unread_count"], 1)
        self.assertFalse(before["alerts"][0]["read"])
        self.assertEqual(before["alerts"][0]["source"], "energy")
        self.assertEqual(before["alerts"][0]["target_view"], "energy")
        self.assertEqual(before["alerts"][0]["target_admin_path"], "/admin/energy")

        res = self.store.mark_read("legacy", [alert["id"]])
        self.assertTrue(res["ok"])
        self.assertEqual(res["unread_count"], 0)
        self.assertEqual(res["updated_ids"], [alert["id"]])

        # Simulate server restart + 15s background polling with identical alert
        restarted_store = AlertStateStore(self.db_path)
        restarted_store.sync_active_alerts([alert], now_iso="2027-01-01T01:00:15+00:00")
        after = restarted_store.decorate_alerts([alert], "legacy")
        self.assertEqual(after["active_count"], 1)
        self.assertEqual(after["unread_count"], 0)
        self.assertTrue(after["alerts"][0]["read"])
        self.assertIsNotNone(after["alerts"][0]["read_at"])

    def test_fingerprint_re_unreads_on_amount_change_escalation_or_new_episode(self):
        a1 = _energy_alert(267.10, "warning")
        self.store.sync_active_alerts([a1], now_iso="2027-01-01T01:00:00+00:00")
        self.store.mark_read("legacy", [a1["id"]])
        self.assertEqual(self.store.decorate_alerts([a1], "legacy")["unread_count"], 0)

        # New bill amount -> unread again
        a2 = _energy_alert(312.50, "warning")
        self.store.sync_active_alerts([a2], now_iso="2027-02-01T01:00:00+00:00")
        self.assertEqual(self.store.decorate_alerts([a2], "legacy")["unread_count"], 1)
        self.store.mark_read("legacy", [a2["id"]])
        self.assertEqual(self.store.decorate_alerts([a2], "legacy")["unread_count"], 0)

        # Severity escalation -> unread again
        a3 = _energy_alert(312.50, "error")
        self.store.sync_active_alerts([a3], now_iso="2027-02-02T01:00:00+00:00")
        self.assertEqual(self.store.decorate_alerts([a3], "legacy")["unread_count"], 1)
        self.store.mark_read("legacy", [a3["id"]])

        # Resolve then re-trigger -> new episode -> unread again
        self.store.sync_active_alerts([], now_iso="2027-02-03T01:00:00+00:00")
        resolved = self.store.decorate_alerts([], "legacy", include_resolved=True)
        self.assertEqual(len(resolved["resolved_alerts"]), 1)
        self.assertEqual(resolved["resolved_alerts"][0]["status"], "resolved")
        self.assertEqual(resolved["resolved_alerts"][0]["resolved_at"], "2027-02-03T01:00:00+00:00")

        self.store.sync_active_alerts([a3], now_iso="2027-02-04T01:00:00+00:00")
        self.assertEqual(self.store.decorate_alerts([a3], "legacy")["unread_count"], 1)

    def test_ticking_duration_alert_stays_read_while_continuously_active(self):
        ac_1 = _ac_long_alert(8.1)
        self.store.sync_active_alerts([ac_1], now_iso="2027-01-01T01:00:00+00:00")
        self.store.mark_read("legacy", [ac_1["id"]])
        self.assertEqual(self.store.decorate_alerts([ac_1], "legacy")["unread_count"], 0)

        # Duration ticks from 8.1h -> 9.6h in the same active episode -> MUST stay read
        ac_2 = _ac_long_alert(9.6)
        self.store.sync_active_alerts([ac_2], now_iso="2027-01-01T02:30:00+00:00")
        dec = self.store.decorate_alerts([ac_2], "legacy")
        self.assertEqual(dec["unread_count"], 0)
        self.assertTrue(dec["alerts"][0]["read"])

        # After recovery and a new episode -> MUST become unread again
        self.store.sync_active_alerts([], now_iso="2027-01-01T03:00:00+00:00")
        ac_3 = _ac_long_alert(8.1)
        self.store.sync_active_alerts([ac_3], now_iso="2027-01-02T01:00:00+00:00")
        self.assertEqual(self.store.decorate_alerts([ac_3], "legacy")["unread_count"], 1)

    def test_principal_isolation_and_ack_implies_read(self):
        a1 = _energy_alert(267.10)
        a2 = _ac_long_alert(8.2)
        self.store.sync_active_alerts([a1, a2], now_iso="2027-01-01T01:00:00+00:00")

        ack_res = self.store.acknowledge("user-a", a1["id"], acknowledged=True)
        self.assertTrue(ack_res["acknowledged"])
        self.assertTrue(ack_res["read"])
        self.assertEqual(ack_res["unread_count"], 1)
        self.assertEqual(ack_res["unacknowledged_count"], 1)

        # user-b is isolated and still has 2 unread
        dec_b = self.store.decorate_alerts([a1, a2], "user-b")
        self.assertEqual(dec_b["unread_count"], 2)
        self.assertEqual(dec_b["unacknowledged_count"], 2)

        # Un-ack preserves read state
        unack = self.store.acknowledge("user-a", a1["id"], acknowledged=False)
        self.assertFalse(unack["acknowledged"])
        self.assertTrue(unack["read"])
        self.assertEqual(unack["unread_count"], 1)
        self.assertEqual(unack["unacknowledged_count"], 2)

        # mark_all_read clears all unread for user-b only
        all_b = self.store.mark_all_read("user-b")
        self.assertEqual(all_b["unread_count"], 0)
        self.assertEqual(self.store.decorate_alerts([a1, a2], "user-a")["unread_count"], 1)

    def test_read_only_decoration_does_not_initialize_database(self):
        missing = self.td / "never_created.db"
        ro_store = AlertStateStore(missing)
        dec = ro_store.decorate_alerts([_energy_alert()], "legacy", read_only=True)
        self.assertFalse(missing.exists())
        self.assertEqual(dec["unread_count"], 1)
        self.assertEqual(dec["alerts"][0]["read"], False)

    def test_classify_alert_targets(self):
        self.assertEqual(classify_alert({"id": "energy_arrears:1"})["target_view"], "energy")
        self.assertEqual(classify_alert({"id": "ac_offline:living"})["target_view"], "control")
        self.assertEqual(classify_alert({"id": "ac_offline:living"})["target_admin_path"], "/admin/devices/ac:living")
        self.assertEqual(classify_alert({"id": "aupu_long_on"})["target_view"], "aupu")
        self.assertEqual(classify_alert({"id": "purifier_heating"})["category"], "safety")
        self.assertEqual(classify_alert({"id": "purifier_filter:ro"})["target_view"], "purifier")
        self.assertEqual(classify_alert({"id": "oven_descaling"})["target_view"], "oven")


class AlertCenterApiTests(RouteCase):
    def setUp(self):
        super().setUp()
        admin_db.migrate(admin_db.database())
        self.monitor = AlertMonitor()
        self.enterContext(patch.object(container, "alert_monitor", self.monitor))

    def _mock_overview(self, alerts: list[dict]):
        async def _fake_collect(main_mod, *, now_mono=None, include_snapshots=False, force=False):
            now = "2027-01-01T01:00:00+00:00"
            self.monitor._observed_alerts = {item["id"]: dict(item) for item in alerts}
            self.monitor._last_check_at = now
            self.monitor._sync_alert_state(alerts, now_iso=now)
            return {
                "checked_at": now,
                "summary": {
                    "ac_total": 3,
                    "ac_online": 3,
                    "active_count": 1,
                    "alert_count": len(alerts),
                },
                "active_devices": [],
                "devices": [],
                "purifier_filters": [],
                "alerts": [dict(a) for a in alerts],
            }

        return patch.object(self.monitor, "collect_overview", side_effect=_fake_collect)

    async def test_h5_and_pc_admin_share_persistent_read_ack_state(self):
        alert = _energy_alert(267.10)
        with self._mock_overview([alert]), patch("app.realtime.emit") as emitter:
            # Initial GET /api/overview & /api/alerts show 1 unread
            ov1 = await self.api("GET", "/api/overview")
            self.assertEqual(ov1["summary"]["alert_count"], 1)
            self.assertEqual(ov1["summary"]["unread_alert_count"], 1)
            self.assertFalse(ov1["alerts"][0]["read"])

            al1 = await self.api("GET", "/api/alerts?include_resolved=1")
            self.assertEqual(al1["unread_count"], 1)
            self.assertEqual(al1["active_count"], 1)

            # Mark read via POST /api/alerts/read
            headers, raw = await self.request(
                "POST",
                "/api/alerts/read",
                payload={"alert_id": alert["id"]},
                headers=self.session(),
            )
            self.assertIn("no-store", headers.get("cache-control", ""))
            self.assertEqual(ov1["alerts"][0]["id"], alert["id"])
            emitter.assert_any_call("alert.updated", alert["id"], severity="info")

            # Follow-up H5 poll (/api/overview) AND PC Admin snapshot (metrics_snapshot) BOTH see unread=0
            ov2 = await self.api("GET", "/api/overview")
            self.assertEqual(ov2["summary"]["alert_count"], 1)
            self.assertEqual(ov2["summary"]["unread_alert_count"], 0)
            self.assertTrue(ov2["alerts"][0]["read"])

            snap = await realtime_metrics.metrics_snapshot(
                system=False, overview=False, alerts=True, principal_id="legacy"
            )
            self.assertEqual(snap["alerts"]["count"], 1)
            self.assertEqual(snap["alerts"]["unread_count"], 0)
            self.assertTrue(snap["alerts"][0]["read"] if isinstance(snap["alerts"], list) else snap["alerts"]["alerts"][0]["read"])

            # Different principal in PC snapshot still sees unread=1
            snap_other = await realtime_metrics.metrics_snapshot(
                system=False, overview=False, alerts=True, principal_id="other-user"
            )
            self.assertEqual(snap_other["alerts"]["unread_count"], 1)

            # Acknowledge works and returns acknowledged=True
            ack = await self.api(
                "POST",
                "/api/alerts/ack",
                payload={"alert_id": alert["id"], "acknowledged": True},
                headers=self.session(),
            )
            self.assertTrue(ack["acknowledged"])
            self.assertEqual(ack["unacknowledged_count"], 0)

            # Mark all read succeeds
            read_all = await self.api("POST", "/api/alerts/read-all", headers=self.session())
            self.assertTrue(read_all["ok"])
            self.assertEqual(read_all["unread_count"], 0)

    async def test_validation_and_csrf_auth_guards(self):
        # Missing auth -> 401
        await self.request("POST", "/api/alerts/read", payload={"alert_id": "x"}, headers={}, status=401)
        await self.request("POST", "/api/alerts/read-all", headers={}, status=401)
        await self.request("POST", "/api/alerts/ack", payload={"alert_id": "x"}, headers={}, status=401)

        # Cross-site CSRF -> 403
        bad = self.session(site="cross-site")
        await self.request("POST", "/api/alerts/read", payload={"alert_id": "x"}, headers=bad, status=403)
        await self.request("POST", "/api/alerts/read-all", headers=bad, status=403)
        await self.request("POST", "/api/alerts/ack", payload={"alert_id": "x"}, headers=bad, status=403)

        # Empty alert_id -> 400
        await self.request("POST", "/api/alerts/read", payload={}, headers=self.session(), status=400)

        # Unknown alert_id on ack -> 404
        await self.request(
            "POST",
            "/api/alerts/ack",
            payload={"alert_id": "nonexistent_alert"},
            headers=self.session(),
            status=404,
        )


if __name__ == "__main__":
    unittest.main()
