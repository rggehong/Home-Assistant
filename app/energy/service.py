"""Home Energy Center service: State Grid read-only sync, P5 alerts, P6 device metering integration."""
from __future__ import annotations

import asyncio
import calendar
import csv
import io
import json
import os
import secrets
import sqlite3
import statistics
import time
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

import aiohttp
from cryptography.fernet import Fernet, InvalidToken

from app.core.config import settings
from app.core.logging import get_logger
from app.energy.sgcc import (
    LoginSession,
    StateGridApiError,
    StateGridAppApi,
    StateGridAuthenticationError,
    StateGridDeviceVerificationRequired,
    StateGridInteractiveChallengeRequired,
    StateGridNetworkError,
    build_device_profile,
    create_device_state,
)
from app.energy.store import CST, EnergyStore, mask_account_id, now_cst_iso

logger = get_logger("energy")


class EnergyError(RuntimeError):
    def __init__(self, message: str, *, code: str = "ENERGY_ERROR", status_code: int = 502) -> None:
        super().__init__(message)
        self.code = code
        self.status_code = status_code


_PROVINCE_PREFIX_MAP = {
    "11": "北京", "12": "天津", "13": "河北", "14": "山西", "15": "内蒙古",
    "21": "辽宁", "22": "吉林", "23": "黑龙江",
    "31": "上海", "32": "江苏", "33": "浙江", "34": "安徽", "35": "福建", "36": "江西", "37": "山东",
    "41": "河南", "42": "湖北", "43": "湖南", "44": "广东", "45": "广西", "46": "海南",
    "50": "重庆", "51": "四川", "52": "贵州", "53": "云南", "54": "西藏",
    "61": "陕西", "62": "甘肃", "63": "青海", "64": "宁夏", "65": "新疆",
}


def _resolve_account_region(account: Any) -> tuple[str, str]:
    raw = getattr(account, "raw", None)
    raw = raw if isinstance(raw, dict) else {}
    pro_no = str(getattr(account, "pro_no", "") or raw.get("proNo") or raw.get("provinceId") or "")
    province = (
        str(getattr(account, "province", "") or getattr(account, "province_name", "") or raw.get("proName") or raw.get("provinceName") or "").strip()
        or _PROVINCE_PREFIX_MAP.get(pro_no[:2], "")
    )
    org_name = str(
        getattr(account, "org_name", "")
        or raw.get("orgName")
        or raw.get("powerOrgName")
        or getattr(account, "org_no", "")
        or ""
    ).strip()
    return province, org_name


def _mask_phone(phone: str | None) -> str:
    s = str(phone or "").strip()
    if len(s) >= 7:
        return s[:3] + "****" + s[-4:]
    return "****"


class _AuthVault:
    """Local 0600 Fernet-encrypted store for State Grid session & optional password (never in Git)."""

    def __init__(self, data_dir: Path) -> None:
        self.auth_path = data_dir / "energy_auth.json"
        self.key_path = data_dir / ".energy.key"

    def _fernet(self) -> Fernet:
        self.key_path.parent.mkdir(parents=True, exist_ok=True)
        if not self.key_path.exists():
            key = Fernet.generate_key()
            self.key_path.write_bytes(key)
            os.chmod(self.key_path, 0o600)
        return Fernet(self.key_path.read_bytes().strip())

    def load(self) -> dict[str, Any] | None:
        if not self.auth_path.exists():
            return None
        try:
            raw = self.auth_path.read_bytes()
            plain = self._fernet().decrypt(raw)
            return json.loads(plain.decode("utf-8"))
        except (OSError, InvalidToken, ValueError) as exc:
            logger.warning("energy auth vault unreadable: %s", type(exc).__name__)
            return None

    def save(self, data: dict[str, Any]) -> None:
        self.auth_path.parent.mkdir(parents=True, exist_ok=True)
        token = self._fernet().encrypt(json.dumps(data, ensure_ascii=False).encode("utf-8"))
        tmp = self.auth_path.with_suffix(".tmp")
        tmp.write_bytes(token)
        os.chmod(tmp, 0o600)
        tmp.replace(self.auth_path)

    def clear(self) -> None:
        if self.auth_path.exists():
            self.auth_path.unlink(missing_ok=True)


class EnergyService:
    MIN_MANUAL_SYNC_INTERVAL_SEC = 1800.0  # 30 minutes
    SCHEDULE_HOURS_CST = (9, 21)  # 09:30 and 21:30 CST

    def __init__(self, store: EnergyStore | None = None, data_dir: Path | None = None) -> None:
        self.data_dir = data_dir or settings.data_dir
        self.store = store or EnergyStore(self.data_dir / "energy.db")
        self._vault = _AuthVault(self.data_dir)
        self._pending_auth: dict[str, dict[str, Any]] = {}
        self._sync_lock = asyncio.Lock()
        self._sync_inflight: asyncio.Task[dict[str, Any]] | None = None
        self._last_sync_mono: float = 0.0
        self._last_scheduled_slot: str = ""

    def auth_status(self) -> dict[str, Any]:
        saved = self._vault.load()
        accounts = self.store.list_accounts()
        runs = self.store.list_sync_runs(limit=1)
        last_run = runs[0] if runs else None
        return {
            "authorized": bool(saved and saved.get("username") and (saved.get("session") or saved.get("password"))),
            "masked_phone": _mask_phone(saved.get("username")) if saved else "",
            "has_password_refresh": bool(saved and saved.get("password")),
            "account_count": len(accounts),
            "last_sync_at": last_run["finished_at"] if last_run else None,
            "last_sync_status": last_run["status"] if last_run else None,
            "last_sync_error": last_run["error_message"] if last_run and last_run["status"] != "ok" else "",
        }

    def logout(self) -> dict[str, Any]:
        self._vault.clear()
        self._pending_auth.clear()
        return {"ok": True, "authorized": False}

    def _cleanup_pending_auth(self) -> None:
        now = time.monotonic()
        expired = [k for k, v in self._pending_auth.items() if now - v.get("created_at", 0) > 300]
        for k in expired:
            self._pending_auth.pop(k, None)

    async def auth_start(self, *, phone: str, mode: str = "sms", password: str = "") -> dict[str, Any]:
        """Step 1 of controlled read-only authorization: SMS or password (+ optional device SMS)."""
        self._cleanup_pending_auth()
        phone = str(phone or "").strip()
        if len(phone) < 11 or not phone.isdigit():
            raise EnergyError("请输入有效的 11 位手机号码", code="INVALID_PHONE", status_code=400)
        mode = "password" if str(mode).lower() == "password" else "sms"
        if mode == "password" and not password:
            raise EnergyError("密码登录方式下密码不能为空", code="MISSING_PASSWORD", status_code=400)

        saved = self._vault.load() or {}
        dev_state = saved.get("device_state") or create_device_state()
        profile, dev_state = build_device_profile(dev_state)

        async with aiohttp.ClientSession() as http:
            api = StateGridAppApi(http, username=phone, password=password, profile=profile)
            try:
                if mode == "sms":
                    code_key = await api.async_send_login_sms()
                    auth_id = secrets.token_hex(10)
                    self._pending_auth[auth_id] = {
                        "phone": phone,
                        "password": "",
                        "verify_kind": "login_sms",
                        "code_key": code_key,
                        "device_state": dev_state,
                        "profile": profile,
                        "created_at": time.monotonic(),
                    }
                    return {
                        "ok": True,
                        "status": "sms_required",
                        "auth_id": auth_id,
                        "message": "短信验证码已发送，请在 5 分钟内输入 6 位验证码",
                    }

                try:
                    session = await api.async_login()
                    self._persist_session(phone=phone, password=password, dev_state=dev_state, session=session)
                    sync_res = await self.sync_now(trigger_source="auth_login", force=True)
                    return {
                        "ok": True,
                        "status": "authorized",
                        "message": "登录并首次同步成功",
                        "sync": sync_res,
                    }
                except StateGridDeviceVerificationRequired:
                    code_key = await api.async_send_device_verification_sms()
                    auth_id = secrets.token_hex(10)
                    self._pending_auth[auth_id] = {
                        "phone": phone,
                        "password": password,
                        "verify_kind": "device_sms",
                        "code_key": code_key,
                        "device_state": dev_state,
                        "profile": profile,
                        "created_at": time.monotonic(),
                    }
                    return {
                        "ok": True,
                        "status": "sms_required",
                        "auth_id": auth_id,
                        "message": "服务端要求新设备短信验证，验证码已发送，请输入 6 位验证码",
                    }
            except StateGridInteractiveChallengeRequired as exc:
                raise EnergyError(f"网上国网要求交互式安全校验，已安全中止（不绕过）：{exc}", code="CHALLENGE_REQUIRED", status_code=428) from exc
            except (StateGridAuthenticationError, StateGridApiError, StateGridNetworkError) as exc:
                raise EnergyError(f"网上国网认证失败：{exc}", code="AUTH_FAILED", status_code=400) from exc

    async def auth_verify(self, *, auth_id: str, sms_code: str) -> dict[str, Any]:
        """Step 2: verify 6-digit SMS code, persist encrypted session, and trigger initial sync."""
        self._cleanup_pending_auth()
        pending = self._pending_auth.get(str(auth_id or "").strip())
        if not pending:
            raise EnergyError("验证码会话已过期，请重新发送验证码", code="AUTH_EXPIRED", status_code=400)
        sms_code = str(sms_code or "").strip()
        if not sms_code or len(sms_code) < 4:
            raise EnergyError("请输入有效的短信验证码", code="INVALID_SMS_CODE", status_code=400)

        async with aiohttp.ClientSession() as http:
            api = StateGridAppApi(
                http,
                username=pending["phone"],
                password=pending["password"],
                profile=pending["profile"],
            )
            try:
                if pending.get("verify_kind") == "device_sms":
                    session = await api.async_login(
                        verification_code=sms_code,
                        code_key=pending["code_key"],
                    )
                else:
                    session = await api.async_sms_login(sms_code, pending["code_key"])
            except (StateGridAuthenticationError, StateGridApiError, StateGridNetworkError) as exc:
                raise EnergyError(f"短信验证失败：{exc}", code="SMS_VERIFY_FAILED", status_code=400) from exc

        self._pending_auth.pop(auth_id, None)
        self._persist_session(
            phone=pending["phone"],
            password=pending["password"],
            dev_state=pending["device_state"],
            session=session,
        )
        try:
            sync_res = await self.sync_now(trigger_source="auth_verify", force=True)
            return {
                "ok": True,
                "status": "authorized",
                "message": "授权成功并已完成首次数据同步",
                "sync": sync_res,
            }
        except EnergyError as exc:
            logger.warning("Initial sync after auth_verify returned error: %s", exc)
            return {
                "ok": True,
                "status": "authorized",
                "message": f"授权已保存，但首次同步暂未完成：{exc}",
                "sync": None,
                "sync_error": str(exc),
            }

    def _persist_session(self, *, phone: str, password: str, dev_state: dict[str, Any], session: LoginSession) -> None:
        self._vault.save({
            "username": phone,
            "password": password,
            "device_state": dev_state,
            "session": session.as_dict() if hasattr(session, "as_dict") else session.to_dict(),
            "saved_at": now_cst_iso(),
        })

    async def sync_now(self, *, trigger_source: str = "manual", force: bool = False) -> dict[str, Any]:
        """Single-flight read-only sync with 30-min manual cooldown and Jan-1 cross-year bill fallback."""
        if not force and trigger_source == "manual" and self._last_sync_mono > 0:
            elapsed = time.monotonic() - self._last_sync_mono
            if elapsed < self.MIN_MANUAL_SYNC_INTERVAL_SEC:
                remain_min = max(1, int((self.MIN_MANUAL_SYNC_INTERVAL_SEC - elapsed) / 60))
                raise EnergyError(
                    f"距离上次同步不足 30 分钟，请在约 {remain_min} 分钟后再试（防风控保护）",
                    code="SYNC_COOLDOWN",
                    status_code=429,
                )

        if self._sync_inflight is not None and not self._sync_inflight.done():
            return await asyncio.shield(self._sync_inflight)

        task = asyncio.create_task(self._run_sync(trigger_source=trigger_source))
        self._sync_inflight = task
        try:
            return await asyncio.shield(task)
        finally:
            if self._sync_inflight is task:
                self._sync_inflight = None

    async def _run_sync(self, *, trigger_source: str) -> dict[str, Any]:
        async with self._sync_lock:
            started_mono = time.monotonic()
            started_at = now_cst_iso()
            saved = self._vault.load()
            if not saved or not saved.get("username"):
                raise EnergyError("尚未授权网上国网账号", code="NOT_AUTHORIZED", status_code=400)

            dev_state = saved.get("device_state") or create_device_state()
            profile, dev_state = build_device_profile(dev_state)
            login_session = LoginSession.from_dict(saved["session"]) if saved.get("session") else None

            try:
                async with aiohttp.ClientSession() as http:
                    api = StateGridAppApi(
                        http,
                        username=saved["username"],
                        password=saved.get("password") or "",
                        profile=profile,
                        login_session=login_session,
                    )
                    await api.async_ensure_login()
                    if api.login_session is not None:
                        self._persist_session(
                            phone=saved["username"],
                            password=saved.get("password") or "",
                            dev_state=dev_state,
                            session=api.login_session,
                        )

                    today = datetime.now(CST).date()
                    synced_accounts = []
                    for acc in api.accounts:
                        acc_res = await self._sync_single_account(api, acc, today)
                        synced_accounts.append(acc_res)

                self._last_sync_mono = time.monotonic()
                dur_ms = (time.monotonic() - started_mono) * 1000.0
                self.store.record_sync_run(
                    trigger_source=trigger_source,
                    status="ok",
                    duration_ms=dur_ms,
                    started_at=started_at,
                )
                return {
                    "ok": True,
                    "synced_at": now_cst_iso(),
                    "duration_ms": round(dur_ms, 1),
                    "accounts": synced_accounts,
                }
            except StateGridDeviceVerificationRequired as exc:
                dur_ms = (time.monotonic() - started_mono) * 1000.0
                self.store.record_sync_run(
                    trigger_source=trigger_source, status="auth_required",
                    error_code="DEVICE_VERIFY_REQUIRED", error_message=str(exc),
                    duration_ms=dur_ms, started_at=started_at,
                )
                raise EnergyError("登录状态需要重新短信验证，请点击「重新授权」", code="AUTH_REQUIRED", status_code=428) from exc
            except Exception as exc:
                dur_ms = (time.monotonic() - started_mono) * 1000.0
                self.store.record_sync_run(
                    trigger_source=trigger_source, status="failed",
                    error_code=type(exc).__name__, error_message=str(exc),
                    duration_ms=dur_ms, started_at=started_at,
                )
                logger.warning("State Grid sync failed (%s): %s", trigger_source, exc)
                raise EnergyError(f"同步失败（已保留上次成功数据）：{exc}", code="SYNC_FAILED", status_code=502) from exc

    async def _sync_single_account(self, api: StateGridAppApi, account: Any, today: date) -> dict[str, Any]:
        from app.energy.sgcc.api import _month_period

        acc_id = account.account_id
        province, org_name = _resolve_account_region(account)

        # 1. Daily usage for recent 2 calendar months (60+ days)
        daily_rows: list[dict[str, Any]] = []
        for offset in (0, 1):
            start_d, end_d = _month_period(today, offset)
            try:
                readings, _ = await api.async_query_daily_usage(account, start_d, end_d)
                for r in readings:
                    if r.usage is None:
                        continue
                    daily_rows.append({
                        "usage_date": r.day.isoformat(),
                        "total_kwh": r.usage,
                        "peak_kwh": r.peak,
                        "flat_kwh": r.flat,
                        "valley_kwh": r.valley,
                        "sharp_kwh": getattr(r, "tip", None),
                    })
            except StateGridAuthenticationError:
                raise
            except (StateGridApiError, StateGridNetworkError) as exc:
                logger.debug("daily usage offset=%s skipped for %s: %s", offset, mask_account_id(acc_id), exc)

        daily_saved = self.store.upsert_daily_readings(acc_id, daily_rows)
        latest_date = max((r["usage_date"] for r in daily_rows), default=None)

        # 2. Monthly & yearly bills: independently query today.year and today.year - 1 (fixes Jan-1 cross-year bug!)
        all_bills_obj = []
        cur_year_usage: float | None = None
        cur_year_charge: float | None = None
        for yr in (today.year, today.year - 1):
            try:
                yb = await api.async_query_monthly_bills(account, yr)
                if yr == today.year:
                    cur_year_usage = getattr(yb, "usage", None)
                    cur_year_charge = getattr(yb, "charge", None)
                if yb and yb.bills:
                    all_bills_obj.extend(yb.bills)
            except StateGridAuthenticationError:
                raise
            except (StateGridApiError, StateGridNetworkError) as exc:
                logger.debug("monthly bills year=%s unavailable for %s: %s", yr, mask_account_id(acc_id), exc)

        bill_rows: list[dict[str, Any]] = []
        latest_meter = None
        if all_bills_obj:
            all_bills_obj.sort(key=lambda b: b.month)
            try:
                latest_meter = await api.async_query_month_end_meter(account, all_bills_obj[-1])
            except (StateGridApiError, StateGridNetworkError) as exc:
                logger.debug("meter reading unavailable for %s: %s", mask_account_id(acc_id), exc)
            for idx, b in enumerate(all_bills_obj):
                is_last = idx == len(all_bills_obj) - 1
                bill_rows.append({
                    "bill_month": b.month.strftime("%Y-%m"),
                    "total_kwh": getattr(b, "usage", None),
                    "total_cost": getattr(b, "charge", None),
                    "ladder_level": str(getattr(b, "ladder_level", "") or ""),
                    "meter_reading": latest_meter.reading if (is_last and latest_meter) else None,
                    "transformer_ratio": latest_meter.transformer_ratio if (is_last and latest_meter) else None,
                })
        bills_saved = self.store.upsert_monthly_bills(acc_id, bill_rows)

        # 3. Account balance / amount due
        bal_val = None
        due_val = None
        billing_type = ""
        try:
            bal = await api.async_query_account_balance(account)
            if bal is not None:
                bal_val = getattr(bal, "balance", None)
                due_val = getattr(bal, "amount_due", None)
                billing_type = "prepaid" if bal_val is not None else ("postpaid" if due_val is not None else "")
        except StateGridAuthenticationError:
            raise
        except (StateGridApiError, StateGridNetworkError) as exc:
            logger.debug("balance unavailable for %s: %s", mask_account_id(acc_id), exc)

        self.store.upsert_account(
            account_id=acc_id,
            province=province,
            org_name=org_name,
            billing_type=billing_type,
        )
        self.store.upsert_balance_snapshot(
            account_id=acc_id,
            balance=bal_val,
            amount_due=due_val,
            billing_type=billing_type,
            latest_data_date=latest_date,
            current_year_usage=cur_year_usage,
            current_year_charge=cur_year_charge,
        )
        return {
            "account_id": acc_id,
            "masked_id": mask_account_id(acc_id),
            "daily_saved": daily_saved,
            "bills_saved": bills_saved,
            "latest_data_date": latest_date,
        }

    async def run_loop(self) -> None:
        """Twice-daily scheduled sync (09:30 and 21:30 CST), completely decoupled from device control."""
        await asyncio.sleep(45)
        while True:
            try:
                now = datetime.now(CST)
                slot = f"{now.date().isoformat()}-{now.hour:02d}"
                if now.hour in self.SCHEDULE_HOURS_CST and now.minute >= 30 and self._last_scheduled_slot != slot:
                    self._last_scheduled_slot = slot
                    if self.auth_status()["authorized"]:
                        await self.sync_now(trigger_source="schedule", force=True)
            except Exception as exc:
                logger.debug("scheduled energy sync cycle note: %s", exc)
            await asyncio.sleep(300)

    @staticmethod
    def _compute_ladder(year_kwh: float, cfg: dict[str, Any]) -> dict[str, Any]:
        t1 = float(cfg.get("tier1_max") or 3120.0)
        t2 = float(cfg.get("tier2_max") or 4800.0)
        if year_kwh <= t1:
            tier = 1
            remain = round(max(0.0, t1 - year_kwh), 1)
            next_limit = t1
            pct = round(min(100.0, (year_kwh / t1) * 100.0), 1) if t1 > 0 else 0.0
        elif year_kwh <= t2:
            tier = 2
            remain = round(max(0.0, t2 - year_kwh), 1)
            next_limit = t2
            pct = round(min(100.0, ((year_kwh - t1) / max(1.0, t2 - t1)) * 100.0), 1)
        else:
            tier = 3
            remain = 0.0
            next_limit = t2
            pct = 100.0
        return {
            "current_tier": tier,
            "tier_label": f"第{tier}档",
            "year_kwh": round(year_kwh, 2),
            "tier1_max": t1,
            "tier2_max": t2,
            "remaining_to_next_kwh": remain,
            "next_limit_kwh": next_limit,
            "progress_pct": pct,
        }

    def _plug_daily_deltas(self, days: int = 30) -> dict[str, float]:
        """P6: Read real metered daily kWh deltas for Mijia smart plug from admin.db (read-only)."""
        admin_db_path = self.data_dir / "admin.db"
        if not admin_db_path.exists():
            return {}
        cutoff = int((datetime.now(CST) - timedelta(days=days + 2)).timestamp())
        by_day: dict[str, list[float]] = {}
        try:
            conn = sqlite3.connect(f"file:{admin_db_path}?mode=ro", uri=True, timeout=2.0)
            try:
                rows = conn.execute(
                    """
                    SELECT observed_at, value FROM samples
                    WHERE device_id='plug' AND capability='energy_kwh' AND observed_at >= ?
                    ORDER BY observed_at ASC
                    """,
                    (cutoff,),
                ).fetchall()
            finally:
                conn.close()
        except Exception as exc:
            logger.debug("plug energy read skipped: %s", type(exc).__name__)
            return {}

        for obs_at, val in rows:
            try:
                fval = float(val)
                day_str = datetime.fromtimestamp(float(obs_at), CST).date().isoformat()
                by_day.setdefault(day_str, []).append(fval)
            except (TypeError, ValueError):
                continue

        deltas: dict[str, float] = {}
        prev_last: float | None = None
        for d in sorted(by_day.keys()):
            vals = by_day[d]
            first_v, last_v = vals[0], vals[-1]
            base = prev_last if (prev_last is not None and prev_last <= last_v) else first_v
            delta = round(max(0.0, last_v - base), 3)
            deltas[d] = delta
            prev_last = last_v
        return deltas

    def _resolve_plug_account(self, accounts: list[dict[str, Any]]) -> tuple[dict[str, Any] | None, str]:
        """Resolve which State Grid account owns the local LAN Mijia smart plug (prevents cross-household mixing)."""
        if not accounts:
            return None, "empty"
        saved_id = self.store.get_plug_account_id()
        if saved_id is not None:
            if saved_id == "":
                return None, "explicit_unbound"
            matched = next((a for a in accounts if a["account_id"] == saved_id), None)
            if matched:
                return matched, "explicit"
        if len(accounts) == 1:
            return accounts[0], "single_account"
        sh_matches = [
            a for a in accounts
            if (
                str(a.get("province") or "").strip() == "上海"
                or "上海" in str(a.get("province") or "")
                or str(a.get("org_name") or "").strip().startswith("31")
                or "上海" in str(a.get("nickname") or "")
            )
        ]
        if len(sh_matches) == 1:
            return sh_matches[0], "local_region"
        return None, "ambiguous"

    def build_summary(self, account_id: str | None = None) -> dict[str, Any]:
        """Primary read-only payload for H5 Home Card, H5 Detail & PC Energy Overview."""
        auth_st = self.auth_status()
        accounts = self.store.list_accounts()
        if not accounts:
            return {
                "ok": True,
                "authorized": auth_st["authorized"],
                "auth": auth_st,
                "accounts": [],
                "selected_account": None,
                "plug_account_id": None,
                "device_breakdown": [],
                "device_breakdown_meta": {
                    "bound": False,
                    "bound_account_id": None,
                    "bound_account_nickname": "",
                    "binding_mode": "empty",
                    "device_name": "米家智能插座",
                    "reason": "暂无已授权电表户号",
                },
                "alerts": [],
                "alert_config": self.store.get_alert_config(),
            }

        selected = next((a for a in accounts if a["account_id"] == account_id), accounts[0])
        aid = selected["account_id"]
        daily_30 = self.store.query_daily(aid, days=35)
        bal = self.store.get_balance_snapshot(aid) or {}
        today = datetime.now(CST).date()

        latest_row = daily_30[-1] if daily_30 else None
        prev_row = daily_30[-2] if len(daily_30) >= 2 else None
        latest_kwh = latest_row["total_kwh"] if latest_row else None
        prev_kwh = prev_row["total_kwh"] if prev_row else None
        delta_vs_prev = round(latest_kwh - prev_kwh, 2) if (latest_kwh is not None and prev_kwh is not None) else None
        delta_pct = round((delta_vs_prev / prev_kwh) * 100.0, 1) if (delta_vs_prev is not None and prev_kwh and prev_kwh > 0) else None

        cur_ym = today.strftime("%Y-%m")
        latest_ym = (latest_row["usage_date"][:7] if latest_row else cur_ym)
        cur_month_rows = [r for r in daily_30 if r["usage_date"].startswith(cur_ym)]
        active_ym = cur_ym if cur_month_rows else latest_ym
        active_rows = [r for r in daily_30 if r["usage_date"].startswith(active_ym)]
        month_kwh = round(sum(r["total_kwh"] for r in active_rows if r["total_kwh"] is not None), 2) if active_rows else None
        month_peak = round(sum(r["peak_kwh"] for r in active_rows if r["peak_kwh"] is not None), 2)
        month_flat = round(sum(r["flat_kwh"] for r in active_rows if r["flat_kwh"] is not None), 2)
        month_valley = round(sum(r["valley_kwh"] for r in active_rows if r["valley_kwh"] is not None), 2)
        tou_sum = month_peak + month_flat + month_valley
        valley_share = round((month_valley / tou_sum) * 100.0, 1) if tou_sum > 0 else None

        formal_bills = self.store.query_monthly_bills(aid)
        daily_monthly = self.store.query_monthly_from_daily(aid)
        formal_with_cost = [b for b in formal_bills if b.get("total_cost") is not None]
        last_month_bill = formal_with_cost[-1] if formal_with_cost else (formal_bills[-1] if formal_bills else None)

        # Build real monthly_series (formal bills merged with any newer unbilled daily-monthly totals)
        monthly_map: dict[str, dict[str, Any]] = {}
        for dm in daily_monthly:
            ym = dm.get("bill_month")
            if ym:
                monthly_map[ym] = {
                    "bill_month": ym,
                    "total_kwh": dm.get("total_kwh"),
                    "total_cost": None,
                    "source": "daily_sum",
                }
        for fb in formal_bills:
            ym = fb.get("bill_month")
            if ym:
                monthly_map[ym] = {
                    "bill_month": ym,
                    "total_kwh": fb.get("total_kwh"),
                    "total_cost": fb.get("total_cost"),
                    "meter_reading": fb.get("meter_reading"),
                    "source": "formal_bill",
                }
        monthly_series = [monthly_map[k] for k in sorted(monthly_map.keys())]

        # Build real yearly_stats strictly from persisted monthly records (never fabricate empty years)
        yearly_bucket: dict[str, dict[str, Any]] = {}
        for row in monthly_series:
            yr = str(row["bill_month"])[:4]
            b = yearly_bucket.setdefault(yr, {"year": yr, "total_kwh": 0.0, "billed_cost": 0.0, "has_cost": False, "months": 0, "formal_months": 0})
            if row.get("total_kwh") is not None:
                b["total_kwh"] = round(b["total_kwh"] + float(row["total_kwh"]), 2)
                b["months"] += 1
            if row.get("total_cost") is not None:
                b["billed_cost"] = round(b["billed_cost"] + float(row["total_cost"]), 2)
                b["has_cost"] = True
                b["formal_months"] += 1
        yearly_stats = [
            {
                "year": v["year"],
                "total_kwh": v["total_kwh"],
                "total_cost": v["billed_cost"] if v["has_cost"] else None,
                "months": v["months"],
                "formal_months": v["formal_months"],
            }
            for _, v in sorted(yearly_bucket.items())
            if v["months"] > 0
        ]

        year_kwh = bal.get("current_year_usage")
        if year_kwh is None:
            active_year = active_ym[:4]
            yr_series = [
                row for row in monthly_series
                if str(row.get("bill_month") or "").startswith(active_year)
                and row.get("total_kwh") is not None
            ]
            year_kwh = round(sum(float(row["total_kwh"]) for row in yr_series), 2) if yr_series else 0.0

        ladder_cfg = selected.get("ladder_config") or {}
        ladder = self._compute_ladder(float(year_kwh or 0.0), ladder_cfg)

        est_month_kwh = None
        est_month_cost = None
        if active_rows and month_kwh is not None:
            y_num, m_num = map(int, active_ym.split("-"))
            days_in_m = calendar.monthrange(y_num, m_num)[1]
            avg_daily = month_kwh / len(active_rows)
            est_month_kwh = round(avg_daily * days_in_m, 1)
            unit_p = float(ladder_cfg.get(f"tier{ladder['current_tier']}_price") or 0.617)
            est_month_cost = round(est_month_kwh * unit_p, 2)

        bound_acc, bind_mode = self._resolve_plug_account(accounts)
        bound_id = bound_acc["account_id"] if bound_acc else None
        bound_nick = (bound_acc["nickname"] or bound_acc["masked_id"]) if bound_acc else ""
        plug_bound = bool(bound_id and aid == bound_id)

        p6_rows: list[dict[str, Any]] = []
        if plug_bound:
            plug_deltas = self._plug_daily_deltas(days=30)
            if plug_deltas:
                for r in daily_30[-14:]:
                    d = r["usage_date"]
                    g_kwh = r["total_kwh"]
                    m_kwh = plug_deltas.get(d)
                    p6_rows.append({
                        "usage_date": d,
                        "grid_kwh": g_kwh,
                        "metered_plug_kwh": m_kwh,
                        "unmetered_estimated_kwh": (
                            round(max(0.0, g_kwh - m_kwh), 2)
                            if (g_kwh is not None and m_kwh is not None)
                            else None
                        ),
                    })
            device_breakdown_meta = {
                "bound": True,
                "bound_account_id": aid,
                "bound_account_nickname": bound_nick,
                "binding_mode": bind_mode,
                "device_name": "米家智能插座",
                "has_samples": bool(plug_deltas),
            }
        else:
            device_breakdown_meta = {
                "bound": False,
                "bound_account_id": bound_id,
                "bound_account_nickname": bound_nick,
                "binding_mode": bind_mode,
                "device_name": "米家智能插座",
                "reason": "本地米家智能插座未绑定至当前户号，不混算其他户号用电",
            }

        alerts = self.evaluate_alerts(account_id=aid)
        return {
            "ok": True,
            "authorized": auth_st["authorized"],
            "auth": auth_st,
            "plug_account_id": bound_id,
            "accounts": [
                {
                    "account_id": a["account_id"],
                    "masked_id": a["masked_id"],
                    "nickname": a["nickname"] or a["masked_id"],
                    "province": a["province"],
                    "org_name": a["org_name"],
                    "billing_type": a["billing_type"],
                    "is_local_plug_bound": bool(bound_id and a["account_id"] == bound_id),
                }
                for a in accounts
            ],
            "selected_account": {
                "account_id": aid,
                "masked_id": selected["masked_id"],
                "nickname": selected["nickname"] or selected["masked_id"],
                "province": selected["province"],
                "org_name": selected["org_name"],
                "billing_type": selected["billing_type"] or bal.get("billing_type") or "",
                "ladder_config": ladder_cfg,
                "is_local_plug_bound": plug_bound,
            },
            "metrics": {
                "latest_data_date": latest_row["usage_date"] if latest_row else bal.get("latest_data_date"),
                "synced_at": bal.get("synced_at") or auth_st.get("last_sync_at"),
                "latest_day_kwh": latest_kwh,
                "prev_day_kwh": prev_kwh,
                "delta_vs_prev_kwh": delta_vs_prev,
                "delta_vs_prev_pct": delta_pct,
                "active_month": active_ym,
                "active_month_is_current": active_ym == cur_ym,
                "active_month_kwh": month_kwh,
                "active_month_days": len(active_rows),
                "balance": bal.get("balance"),
                "amount_due": bal.get("amount_due"),
                "year_kwh": year_kwh,
                "year_charge": bal.get("current_year_charge"),
                "tou": {
                    "has_data": tou_sum > 0,
                    "peak_kwh": month_peak,
                    "flat_kwh": month_flat,
                    "valley_kwh": month_valley,
                    "valley_share_pct": valley_share,
                },
                "ladder": ladder,
                "estimate": {
                    "is_estimate": True,
                    "month": active_ym,
                    "projected_kwh": est_month_kwh,
                    "projected_cost": est_month_cost,
                    "note": "基于当前月已发布日均用电与阶梯电价估算，非国网正式结算账单",
                },
                "last_bill": last_month_bill,
            },
            "recent_7d": daily_30[-7:],
            "recent_30d": daily_30[-30:],
            "formal_bills": formal_bills,
            "monthly_series": monthly_series[-12:],
            "yearly_stats": yearly_stats,
            "daily_monthly": daily_monthly,
            "device_breakdown": p6_rows,
            "device_breakdown_meta": device_breakdown_meta,
            "alerts": alerts,
            "alert_config": self.store.get_alert_config(),
        }

    def evaluate_alerts(self, *, account_id: str | None = None) -> list[dict[str, Any]]:
        """P5: Read-only alert generation (low balance, arrears, daily anomaly). Never controls devices."""
        cfg = self.store.get_alert_config()
        accounts = self.store.list_accounts()
        if account_id:
            accounts = [a for a in accounts if a["account_id"] == account_id]
        alerts: list[dict[str, Any]] = []

        for acc in accounts:
            aid = acc["account_id"]
            label = acc["nickname"] or acc["masked_id"]
            bal = self.store.get_balance_snapshot(aid) or {}
            b_val = bal.get("balance")
            due_val = bal.get("amount_due")

            if b_val is not None and b_val < float(cfg["low_balance_yuan"]):
                alerts.append({
                    "id": f"energy_low_balance:{aid}",
                    "severity": "error" if b_val <= 10 else "warning",
                    "device": f"家庭用电({label})",
                    "title": f"{label} 电费余额偏低（¥{b_val:.2f}）",
                    "detail": f"低于提醒阈值 ¥{cfg['low_balance_yuan']:g}，建议及时在「网上国网」App 充值。",
                })
            if due_val is not None and due_val > 0 and b_val is None:
                alerts.append({
                    "id": f"energy_arrears:{aid}",
                    "severity": "warning",
                    "device": f"家庭用电({label})",
                    "title": f"{label} 当前待缴电费 ¥{due_val:.2f}",
                    "detail": "请按结算周期在「网上国网」App 核对并缴费。",
                })

            daily = self.store.query_daily(aid, days=20)
            valid = [r["total_kwh"] for r in daily if r.get("total_kwh") is not None]
            if len(valid) >= 5:
                latest_val = valid[-1]
                baseline = statistics.median(valid[:-1][-14:])
                if (
                    baseline > 0
                    and latest_val >= float(cfg["daily_anomaly_min_kwh"])
                    and latest_val >= baseline * float(cfg["daily_anomaly_ratio"])
                ):
                    alerts.append({
                        "id": f"energy_daily_anomaly:{aid}",
                        "severity": "warning",
                        "device": f"家庭用电({label})",
                        "title": f"{label} 单日用电偏高（{latest_val:.1f} 度）",
                        "detail": f"数据日 {daily[-1]['usage_date']} 用电量达近期中位数（{baseline:.1f} 度）的 {latest_val / baseline:.1f} 倍。",
                    })

        return alerts

    def import_bills_csv(self, account_id: str, csv_text: str) -> dict[str, Any]:
        """Scheme C fallback: import official monthly bills or daily usage from CSV."""
        reader = csv.DictReader(io.StringIO(csv_text.strip()))
        bills: list[dict[str, Any]] = []
        daily: list[dict[str, Any]] = []
        for row in reader:
            if row.get("usage_date") and row.get("total_kwh"):
                daily.append({
                    "usage_date": row["usage_date"].strip(),
                    "total_kwh": float(row["total_kwh"]),
                    "peak_kwh": float(row["peak_kwh"]) if row.get("peak_kwh") else None,
                    "flat_kwh": float(row["flat_kwh"]) if row.get("flat_kwh") else None,
                    "valley_kwh": float(row["valley_kwh"]) if row.get("valley_kwh") else None,
                })
            elif row.get("bill_month"):
                bills.append({
                    "bill_month": row["bill_month"].strip(),
                    "total_kwh": float(row["total_kwh"]) if row.get("total_kwh") else None,
                    "total_cost": float(row["total_cost"]) if row.get("total_cost") else None,
                    "meter_reading": float(row["meter_reading"]) if row.get("meter_reading") else None,
                })
        d_cnt = self.store.upsert_daily_readings(account_id, daily, source="csv_import") if daily else 0
        b_cnt = self.store.upsert_monthly_bills(account_id, bills, source="csv_import") if bills else 0
        return {"ok": True, "daily_imported": d_cnt, "bills_imported": b_cnt}


energy_service = EnergyService()
