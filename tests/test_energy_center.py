"""Unit tests for Home Energy Center (ENERGY-P2..P6): store, cross-year fallback, alerts, P6 metering, policy."""
from __future__ import annotations

import sqlite3
import tempfile
import unittest
from datetime import date, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from app.energy.service import EnergyService
from app.energy.store import CST, EnergyStore
from app.energy.sgcc import StateGridApiError


class EnergyCenterTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="energy_test_")
        self.data_dir = Path(self._tmp.name)
        self.store = EnergyStore(self.data_dir / "energy.db")
        self.svc = EnergyService(store=self.store, data_dir=self.data_dir)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_wal_mode_no_duplicate_daily_and_never_fabricates_zero(self):
        with sqlite3.connect(self.store.db_path) as c:
            jm = c.execute("PRAGMA journal_mode").fetchone()[0]
            self.assertEqual(jm.lower(), "wal")

        self.store.upsert_account(account_id="310000004701", province="上海市", org_name="浦东供电", billing_type="postpaid")
        saved = self.store.upsert_daily_readings("310000004701", [
            {"usage_date": "2026-12-29", "total_kwh": 12.5, "peak_kwh": 8.0, "valley_kwh": 4.5},
            {"usage_date": "2026-12-30", "total_kwh": 15.2, "peak_kwh": 9.2, "valley_kwh": 6.0},
            {"usage_date": "2026-12-31", "total_kwh": None},  # unpublished day MUST be skipped, never stored as 0
        ])
        self.assertEqual(saved, 2)
        # Re-sync with corrected value -> must update in place, no duplicates
        self.store.upsert_daily_readings("310000004701", [
            {"usage_date": "2026-12-30", "total_kwh": 16.0, "peak_kwh": 10.0, "valley_kwh": 6.0},
        ])
        rows = self.store.query_daily("310000004701", days=10)
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[-1]["total_kwh"], 16.0)

    async def test_jan1_cross_year_bill_fallback_fetches_previous_year_and_meter(self):
        class FakeApi:
            async def async_query_daily_usage(self, account, start_d, end_d):
                if start_d.year == 2026:
                    return [SimpleNamespace(day=date(2026, 12, 30), usage=14.0, peak=8.0, flat=None, valley=6.0, sharp=None)], 14.0
                return [], None

            async def async_query_monthly_bills(self, account, year):
                if year == 2027:
                    raise StateGridApiError("no_data", "2027年暂无账单")
                return SimpleNamespace(
                    usage=3200.0,
                    charge=1950.0,
                    bills=(SimpleNamespace(month=date(2026, 12, 1), usage=280.0, charge=172.5, ladder_level="1"),),
                )

            async def async_query_month_end_meter(self, account, bill):
                return SimpleNamespace(reading=12345.6, transformer_ratio=1.0)

            async def async_query_account_balance(self, account):
                return SimpleNamespace(balance=42.5, amount_due=0.0)

        acc = SimpleNamespace(account_id="3206000024aa", province="江苏省", org_name="南通供电")
        res = await self.svc._sync_single_account(FakeApi(), acc, date(2027, 1, 1))
        self.assertEqual(res["daily_saved"], 1)
        self.assertEqual(res["bills_saved"], 1)
        bills = self.store.query_monthly_bills("3206000024aa", year=2026)
        self.assertEqual(len(bills), 1)
        self.assertEqual(bills[0]["bill_month"], "2026-12")
        self.assertEqual(bills[0]["meter_reading"], 12345.6)

    def test_p5_alerts_and_p6_plug_subtraction_and_csv_import(self):
        self.store.upsert_account(account_id="acc_sh", province="上海市", org_name="浦东", billing_type="prepaid")
        self.store.upsert_balance_snapshot(account_id="acc_sh", balance=25.0, amount_due=0.0, billing_type="prepaid", latest_data_date="2026-12-30")
        self.store.upsert_daily_readings("acc_sh", [
            {"usage_date": "2026-12-25", "total_kwh": 10.0, "peak_kwh": 6.0, "valley_kwh": 4.0},
            {"usage_date": "2026-12-26", "total_kwh": 11.0, "peak_kwh": 6.5, "valley_kwh": 4.5},
            {"usage_date": "2026-12-27", "total_kwh": 10.5, "peak_kwh": 6.0, "valley_kwh": 4.5},
            {"usage_date": "2026-12-28", "total_kwh": 9.8, "peak_kwh": 5.8, "valley_kwh": 4.0},
            {"usage_date": "2026-12-29", "total_kwh": 10.2, "peak_kwh": 6.2, "valley_kwh": 4.0},
            {"usage_date": "2026-12-30", "total_kwh": 26.0, "peak_kwh": 16.0, "valley_kwh": 10.0},  # anomaly > 1.8x
        ])

        # Create mock admin.db with plug samples for 2026-12-30 (delta = 2.5 kWh)
        adb = self.data_dir / "admin.db"
        with sqlite3.connect(adb) as c:
            c.execute("CREATE TABLE samples (observed_at INTEGER, device_id TEXT, capability TEXT, value TEXT)")
            t1 = int(datetime(2026, 12, 30, 8, 0, tzinfo=CST).timestamp())
            t2 = int(datetime(2026, 12, 30, 22, 0, tzinfo=CST).timestamp())
            c.execute("INSERT INTO samples VALUES (?,?,?,?)", (t1, "plug", "energy_kwh", "100.0"))
            c.execute("INSERT INTO samples VALUES (?,?,?,?)", (t2, "plug", "energy_kwh", "102.5"))
            c.commit()

        summary = self.svc.build_summary("acc_sh")
        self.assertTrue(summary["metrics"]["estimate"]["is_estimate"])
        alert_ids = [a["id"] for a in summary["alerts"]]
        self.assertIn("energy_low_balance:acc_sh", alert_ids)
        self.assertIn("energy_daily_anomaly:acc_sh", alert_ids)

        # P6: 26.0 - 2.5 = 23.5 kWh unmetered
        row30 = next(r for r in summary["device_breakdown"] if r["usage_date"] == "2026-12-30")
        self.assertEqual(row30["metered_plug_kwh"], 2.5)
        self.assertEqual(row30["unmetered_estimated_kwh"], 23.5)

        # Scheme C CSV fallback import
        imp = self.svc.import_bills_csv("acc_sh", "bill_month,total_kwh,total_cost\n2026-11,310.5,191.2\n")
        self.assertEqual(imp["bills_imported"], 1)


    async def test_real_sgcc_models_persist_and_sync(self):
        from unittest.mock import AsyncMock, patch
        from app.energy.sgcc.models import (
            AccountBalance,
            DailyReading,
            LoginSession,
            MeterReading,
            MonthlyBill,
            PowerAccount,
            YearlyBilling,
        )

        real_session = LoginSession(
            token="tok_demo_123456",
            user_id="uid_999",
            expires_at=9999999999.0,
            user_info={"userId": "uid_999"},
        )
        self.svc._persist_session(
            phone="13800138000",
            password="",
            dev_state={"app_guid": "a" * 60},
            session=real_session,
        )
        loaded = self.svc._vault.load()
        self.assertIsNotNone(loaded)
        restored = LoginSession.from_dict(loaded["session"])
        self.assertEqual(restored.token, "tok_demo_123456")
        self.assertEqual(restored.user_id, "uid_999")

        real_acc = PowerAccount(
            account_id="31011500004701",
            cons_no="31011500004701",
            cons_no_src="31011500004701",
            pro_no="31102",
            org_no="3140101",
            elec_type="01",
            address="上海市浦东新区",
            raw={"proNo": "31102", "orgName": "国网上海浦东供电"},
        )

        class RealModelApi:
            async def async_query_daily_usage(self, account, start_d, end_d):
                if start_d.month == 12:
                    return (
                        [
                            DailyReading(
                                day=date(2026, 12, 30),
                                usage=14.2,
                                charge=8.5,
                                valley=5.1,
                                flat=2.0,
                                peak=6.8,
                                tip=0.3,
                            )
                        ],
                        14.2,
                    )
                return ([], None)

            async def async_query_monthly_bills(self, account, year):
                if year == 2026:
                    return YearlyBilling(
                        year=2026,
                        bills=(
                            MonthlyBill(
                                month=date(2026, 12, 1),
                                usage=380.0,
                                charge=225.4,
                                start_date=date(2026, 12, 1),
                                end_date=date(2026, 12, 31),
                            ),
                        ),
                        usage=3800.0,
                        charge=2300.0,
                    )
                return YearlyBilling(year=year, bills=(), usage=None, charge=None)

            async def async_query_month_end_meter(self, account, bill):
                return MeterReading(day=date(2026, 12, 31), reading=54321.5, transformer_ratio=1.0)

            async def async_query_account_balance(self, account):
                return AccountBalance(
                    cons_type="2",
                    sum_money=188.6,
                    account_balance=0.0,
                    prepay_balance=None,
                    history_owe=0.0,
                    penalty=0.0,
                    date="2026-12-31",
                )

        res = await self.svc._sync_single_account(RealModelApi(), real_acc, date(2027, 1, 1))
        self.assertEqual(res["daily_saved"], 1)
        self.assertEqual(res["bills_saved"], 1)
        accs = self.store.list_accounts()
        acc_map = {a["account_id"]: a for a in accs}
        self.assertEqual(acc_map["31011500004701"]["province"], "上海")
        self.assertEqual(acc_map["31011500004701"]["billing_type"], "postpaid")
        daily = self.store.query_daily("31011500004701", days=10)
        self.assertEqual(daily[-1]["sharp_kwh"], 0.3)

        # Verify auth_verify works end-to-end with real LoginSession (login_sms)
        self.svc._pending_auth["auth_test_1"] = {
            "phone": "13800138000",
            "password": "",
            "verify_kind": "login_sms",
            "code_key": "ck_1",
            "device_state": {"app_guid": "a" * 60},
            "profile": object(),
            "created_at": 10**12,
        }
        with patch("app.energy.service.StateGridAppApi.async_sms_login", new=AsyncMock(return_value=real_session)),              patch.object(self.svc, "sync_now", new=AsyncMock(return_value={"ok": True, "accounts": []})):
            out = await self.svc.auth_verify(auth_id="auth_test_1", sms_code="123456")
            self.assertTrue(out["ok"])
            self.assertEqual(out["status"], "authorized")

    def test_h5_energy_view_wiring(self):
        root = Path(__file__).resolve().parents[1]
        h5_js = (root / "app/static/h5.js").read_text(encoding="utf-8")
        h5_css = (root / "app/static/h5.css").read_text(encoding="utf-8")
        self.assertIn("let energyPanel;", h5_js)
        self.assertIn('body[data-view="energy"] #controlView { display: none; }', h5_css)
        energy_js = (root / "app/static/energy.js").read_text(encoding="utf-8")
        grid_js = (root / "app/static/admin/energy_grid.js").read_text(encoding="utf-8")
        self.assertNotIn("onclick=", energy_js)
        self.assertNotIn("onclick=", grid_js)


    def test_h5_energy_profile_entry_and_clean_home(self):
        root = Path(__file__).resolve().parents[1]
        home_js = (root / "app/static/home_dashboard.js").read_text(encoding="utf-8")
        h5_html = (root / "app/static/h5.html").read_text(encoding="utf-8")
        h5_js = (root / "app/static/h5.js").read_text(encoding="utf-8")
        energy_js = (root / "app/static/energy.js").read_text(encoding="utf-8")
        sa_js = (root / "app/static/scenes_alerts.js").read_text(encoding="utf-8")

        # 1. Home must not show energy card or call /api/energy/summary on load
        self.assertNotIn("hd-energy-card", home_js)
        self.assertNotIn("/api/energy/summary", home_js)

        # 2. Top-right profile dialog hosts 「家庭用电」 entry with unified SVG icon
        self.assertIn('id="openEnergyFromAuth"', h5_html)
        self.assertIn('#openEnergyFromAuth', h5_js)

        # 3. Energy page supports 7d/30d/monthly/yearly, multi-account conditional bar, and energy-only refresh
        self.assertIn("accounts.length > 1", energy_js)
        self.assertIn('"yearly"', energy_js)
        self.assertIn('"monthly"', energy_js)
        self.assertIn("syncNow", energy_js)
        self.assertIn('curView === "energy"', h5_js)

        # 4. Alerts in notification center navigate to energy page on click
        self.assertIn('data-sa-goto="energy"', sa_js)

    def test_yearly_stats_real_aggregation(self):
        self.store.upsert_account(account_id="acc_yr", province="上海", org_name="浦东", billing_type="postpaid")
        self.store.upsert_monthly_bills("acc_yr", [
            {"bill_month": "2026-10", "total_kwh": 200.0, "total_cost": 120.5},
            {"bill_month": "2026-11", "total_kwh": 250.0, "total_cost": 152.0},
        ])
        self.store.upsert_daily_readings("acc_yr", [
            {"usage_date": "2026-12-30", "total_kwh": 15.0, "peak_kwh": 9.0, "flat_kwh": 0.0, "valley_kwh": 6.0},
        ])
        summary = self.svc.build_summary("acc_yr")
        self.assertEqual(summary["metrics"]["last_bill"]["bill_month"], "2026-11")
        self.assertEqual(summary["metrics"]["last_bill"]["total_cost"], 152.0)
        self.assertEqual(len(summary["yearly_stats"]), 1)
        self.assertEqual(summary["yearly_stats"][0]["year"], "2026")
        self.assertEqual(summary["yearly_stats"][0]["total_kwh"], 465.0)
        self.assertEqual(summary["yearly_stats"][0]["total_cost"], 272.5)
        self.assertEqual(summary["metrics"]["year_kwh"], 465.0)
        self.assertEqual(summary["metrics"]["ladder"]["year_kwh"], 465.0)

    def test_multi_account_plug_isolation_and_explicit_binding(self):
        self.store.upsert_account(account_id="310000004701", province="上海", org_name="3140302", billing_type="postpaid")
        self.store.upsert_account(account_id="3200000024aa", province="江苏", org_name="324060619", billing_type="prepaid")
        self.store.upsert_daily_readings("310000004701", [
            {"usage_date": "2026-12-30", "total_kwh": 22.61, "flat_kwh": 16.96, "valley_kwh": 5.65},
        ])
        self.store.upsert_daily_readings("3200000024aa", [
            {"usage_date": "2026-12-30", "total_kwh": 2.66, "peak_kwh": 1.55, "valley_kwh": 1.11},
        ])
        adb = self.data_dir / "admin.db"
        with sqlite3.connect(adb) as c:
            c.execute("CREATE TABLE samples (observed_at INTEGER, device_id TEXT, capability TEXT, value TEXT)")
            t1 = int(datetime(2026, 12, 30, 8, 0, tzinfo=CST).timestamp())
            t2 = int(datetime(2026, 12, 30, 22, 0, tzinfo=CST).timestamp())
            c.execute("INSERT INTO samples VALUES (?,?,?,?)", (t1, "plug", "energy_kwh", "50.0"))
            c.execute("INSERT INTO samples VALUES (?,?,?,?)", (t2, "plug", "energy_kwh", "53.2"))
            c.commit()

        # Default auto-binding: Shanghai bound, Jiangsu strictly isolated
        sh = self.svc.build_summary("310000004701")
        js = self.svc.build_summary("3200000024aa")
        self.assertTrue(sh["device_breakdown_meta"]["bound"])
        self.assertEqual(len(sh["device_breakdown"]), 1)
        self.assertEqual(sh["device_breakdown"][0]["metered_plug_kwh"], 3.2)
        self.assertEqual(sh["device_breakdown"][0]["unmetered_estimated_kwh"], 19.41)

        self.assertFalse(js["device_breakdown_meta"]["bound"])
        self.assertEqual(js["device_breakdown"], [])
        self.assertIn("不混算", js["device_breakdown_meta"]["reason"])

        # Explicit unbind ("") isolates ALL accounts
        self.store.set_plug_account_id("")
        sh_unb = self.svc.build_summary("310000004701")
        self.assertFalse(sh_unb["device_breakdown_meta"]["bound"])
        self.assertEqual(sh_unb["device_breakdown"], [])

        # Explicit bind to Jiangsu moves plug exclusively to Jiangsu
        self.store.set_plug_account_id("3200000024aa")
        sh_after = self.svc.build_summary("310000004701")
        js_after = self.svc.build_summary("3200000024aa")
        self.assertFalse(sh_after["device_breakdown_meta"]["bound"])
        self.assertEqual(sh_after["device_breakdown"], [])
        self.assertTrue(js_after["device_breakdown_meta"]["bound"])
        self.assertEqual(js_after["device_breakdown"][0]["metered_plug_kwh"], 3.2)

    def test_h5_energy_redesign_css_and_js_invariants(self):
        root = Path(__file__).resolve().parents[1]
        energy_js = (root / "app/static/energy.js").read_text(encoding="utf-8")
        devices_css = (root / "app/static/h5_devices.css").read_text(encoding="utf-8")

        # 1. Zero undefined legacy tokens (--app-surface / --app-muted)
        self.assertNotIn("--app-surface", energy_js)
        self.assertNotIn("--app-muted", energy_js)
        self.assertNotIn("--app-surface", devices_css)
        self.assertNotIn("--app-muted", devices_css)

        # 2. #energyView is part of the unified scroll viewport rules
        self.assertIn('body[data-view="energy"] #energyView', devices_css)
        self.assertIn("#energyView {", devices_css)
        self.assertNotIn(".en-modal-backdrop", devices_css)
        self.assertNotIn(".sa-v2-alert-link", devices_css)

        # 3. 4-tab IA + Global Bottom Sheet + zero inline onclick
        for tab_label in ("用电趋势", "电费账单", "峰谷阶梯", "设备能耗"):
            self.assertIn(tab_label, energy_js)
        self.assertIn("openBottomSheet", energy_js)
        self.assertNotIn("onclick=", energy_js)

        # 4. Backend anomaly alerts use unified 度 unit
        svc_src = (root / "app/energy/service.py").read_text(encoding="utf-8")
        self.assertIn("单日用电偏高（{latest_val:.1f} 度）", svc_src)


if __name__ == "__main__":
    unittest.main()
