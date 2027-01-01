"""Event-driven Custom Automation Execution Engine with persistent delayed tasks & manual override."""
from __future__ import annotations

import asyncio
import os
import time
from collections import OrderedDict
from zoneinfo import ZoneInfo
from datetime import datetime, timezone
from typing import Any

from app.automation.capabilities import is_lock_device_id
from app.automation.device_hub import (
    execute_device_action,
    is_lan_device,
    read_device_state,
    resource_key_for,
)
from app.automation.evaluator import evaluate_condition, trigger_matches
from app.automation.store import AutomationStore, summarize_latest_logs
from app.automation.ownership import ResourceFences, action_keys, guarded, owner_label
from app.domain.models import matches_readback
from app.automation.validator import validate_rule_integrity
from app.domain.scene_result import scene_result
from app.control_context import control_context
from app.realtime import emit
from app.core.logging import get_logger

logger = get_logger("automation.engine")

class AutomationEngine:
    """Independent event-driven automation runtime."""

    def __init__(self, store: AutomationStore | None = None) -> None:
        self.store = store or AutomationStore()
        self._main: Any = None
        self.fences = ResourceFences()
        self._edges = {}
        self._generations = {}
        self._device_states: dict[str, dict[str, Any]] = {}
        self._last_online_states: dict[str, dict[str, Any]] = {}
        self._state_since: dict[tuple[str, str], float] = {}
        self._rule_locks: dict[str, asyncio.Lock] = {}
        self._last_rule_fire: dict[str, float] = {}
        self._delay_handles: dict[str, asyncio.Task[None]] = {}
        self._last_minute_tick: str = ""
        self._running = False
        self._chain_depth: int = 0
        self._max_chain_depth: int = 3
        self._seen_event_ids: OrderedDict[str, float] = OrderedDict()
        self._domain_event_stats: dict[str, int] = {
            "received": 0,
            "dropped_backfill": 0,
            "dropped_stale": 0,
            "dropped_duplicate": 0,
            "triggered": 0,
        }

    def bind_main(self, main_module: Any) -> None:
        self._main = main_module

    def _rule_lock(self, automation_id: str) -> asyncio.Lock:
        lock = self._rule_locks.get(automation_id)
        if lock is None:
            lock = asyncio.Lock()
            self._rule_locks[automation_id] = lock
        return lock

    @staticmethod
    def _local_now(now: datetime | None = None) -> datetime:
        tz = ZoneInfo((os.getenv("SMARTHOME_TIMEZONE") or os.getenv("GREE_TIMEZONE", "Asia/Shanghai")))
        if now is not None:
            return now.astimezone(tz) if now.tzinfo else now.replace(tzinfo=tz)
        return datetime.now(tz)

    # --- Manual Override Priority ---

    def on_manual_control(self, device_id, properties, *, source="manual"):
        """Invalidate only targeted properties, even when the explicit value stays the same."""
        for prop in properties:
            rk = resource_key_for(device_id, prop, "device_set_value")
            self.fences.invalidate(rk)
            edge = (device_id, prop)
            self._edges[edge] = self._edges.get(edge, 0) + 1
            prev = self.store.mark_manual_override(rk, source=source)
            if prev and prev.get("owner_type") == "automation" and prev.get("automation_id"):
                aid = str(prev["automation_id"])
                rule = self.store.get_rule(aid)
                name = rule["name"] if rule else aid
                self.store.add_log(
                    automation_id=aid,
                    automation_name=name,
                    execution_id=prev.get("execution_id"),
                    device_id=device_id,
                    phase="manual_override",
                    status="ok",
                    summary=("用户手动操作优先" if source == "manual" else "其他任务已接管") + "，本规则不再恢复该属性",
                    detail={"resource_key": rk, "version": prev.get("execution_version"), "source": source,
                            "code": "manual_override" if source == "manual" else "other_owner",
                            "owner_before": "automation", "owner_after": "manual" if source == "manual" else "other"},
                )

    # --- State Event Ingestion & Deduplication ---

    async def on_device_state_event(
        self,
        device_id: str,
        new_state: dict[str, Any],
        *,
        source: str = "poll",
        now_local: datetime | None = None,
        now_mono: float | None = None,
    ) -> list[dict[str, Any]]:
        """Process one device state update; deduplicate identical reports and evaluate rules."""
        mono = time.monotonic() if now_mono is None else now_mono
        prev_state = self._device_states.get(device_id)
        clean_new = dict(new_state)

        # Track per-property duration timestamps & detect actual changes
        changed_fields: list[str] = []
        if prev_state is None:
            for k, v in clean_new.items():
                self._state_since[(device_id, k)] = mono
            self._device_states[device_id] = clean_new
            if clean_new.get("online") is not False:
                self._last_online_states[device_id] = dict(clean_new)
            # First baseline observation does not fire spurious transition events
            return []

        for k, v in clean_new.items():
            if prev_state.get(k) != v:
                changed_fields.append(k)
                self._state_since[(device_id, k)] = mono
        self._device_states[device_id] = clean_new

        # If a polled device transiently went offline (missing props) and recovered online
        # with the exact same pre-offline state, compare against last online state to avoid
        # spurious on_enter_only rising-edge retriggers.
        effective_prev = prev_state
        if prev_state.get("online") is False and clean_new.get("online") is True:
            last_online = self._last_online_states.get(device_id)
            if last_online:
                effective_prev = last_online
        if clean_new.get("online") is not False:
            self._last_online_states[device_id] = dict(clean_new)

        if not changed_fields:
            return []  # Strict dedup: repeated identical reports never re-trigger

        for field in changed_fields:
            key = (device_id, field)
            self._edges[key] = self._edges.get(key, 0) + 1
        local_dt = self._local_now(now_local)
        rules = self.store.list_rules(enabled_only=True)
        tasks = []
        for rule in rules:
            tasks.append(
                self._evaluate_rule_for_event(
                    rule=rule,
                    device_id=device_id,
                    prev_state=effective_prev,
                    new_state=clean_new,
                    changed_fields=changed_fields,
                    source=source,
                    now_local=local_dt,
                    now_mono=mono,
                )
            )
        results = await asyncio.gather(*tasks, return_exceptions=True)
        for rule, result in zip(rules, results):
            if isinstance(result, Exception):
                self.store.add_log(automation_id=rule["automation_id"], automation_name=rule["name"],
                                   device_id=device_id, phase="error", status="failed",
                                   summary="触发处理失败：" + type(result).__name__,
                                   detail={"version": rule.get("version"), "source": source})
        return [r for r in results if isinstance(r, dict)]

    async def _evaluate_rule_for_event(
        self,
        *,
        rule: dict[str, Any],
        device_id: str,
        prev_state: dict[str, Any],
        new_state: dict[str, Any],
        changed_fields: list[str],
        source: str,
        now_local: datetime,
        now_mono: float,
    ) -> dict[str, Any] | None:
        aid = rule["automation_id"]

        # 1. Check Exit Conditions FIRST if enabled and subscribed to this device
        exit_cfg = rule.get("exit_conditions")
        if exit_cfg and exit_cfg.get("enabled"):
            exit_triggers = exit_cfg.get("triggers") or []
            for trig in exit_triggers:
                if trig.get("device_id") != device_id:
                    continue
                was_matched = trigger_matches(trig, prev_state)
                now_matched = trigger_matches(trig, new_state)
                if trig.get("on_enter_only", True):
                    fired = (not was_matched) and now_matched
                else:
                    fired = now_matched
                if fired:
                    return await self._run_exit_condition(
                        rule=rule,
                        device_id=device_id,
                        trigger_state=new_state, exit_trigger=trig, source=source,
                        now_local=now_local,
                        now_mono=now_mono,
                    )

        # 2. Check Entry Triggers
        triggers = rule.get("triggers") or []
        matched_trigger = None
        for trig in triggers:
            if trig.get("device_id") != device_id:
                continue
            was_matched = trigger_matches(trig, prev_state)
            now_matched = trigger_matches(trig, new_state)
            if trig.get("on_enter_only", True):
                fired = (not was_matched) and now_matched
            else:
                fired = now_matched
            if fired:
                matched_trigger = trig
                break

        if not matched_trigger:
            return None

        return await self.trigger_rule(
            rule,
            trigger_device=device_id,
            trigger_state=new_state, source=source, trigger_prop=matched_trigger.get("property"),
            trigger_reason=f"{device_id}.{matched_trigger.get('property') or matched_trigger.get('type')} 满足触发条件 ({source})",
            now_local=now_local,
            now_mono=now_mono,
        )

    MAX_DOMAIN_EVENT_AGE_SECONDS: float = 120.0
    MAX_SEEN_EVENT_IDS: int = 512

    @staticmethod
    def _parse_event_utc(raw: Any) -> datetime | None:
        if isinstance(raw, datetime):
            return raw.astimezone(timezone.utc) if raw.tzinfo else raw.replace(tzinfo=timezone.utc)
        if not isinstance(raw, str) or not raw.strip():
            return None
        s = raw.strip()
        if s.endswith("Z"):
            s = s[:-1] + "+00:00"
        try:
            dt = datetime.fromisoformat(s)
        except ValueError:
            return None
        return dt.astimezone(timezone.utc) if dt.tzinfo else dt.replace(tzinfo=timezone.utc)

    @staticmethod
    def _resolve_discrete_event(event: Any) -> tuple[str, set[str]]:
        payload = event.payload if isinstance(getattr(event, "payload", None), dict) else {}
        etype = str(getattr(event, "event_type", "") or "").strip()
        ntype = str(payload.get("normalized_type") or "").strip()
        direction = str(payload.get("direction") or "").strip().lower()

        if etype in ("lock.unlocked", "unlocked_outside", "unlocked_inside") or ntype == "lock_unlocked":
            if etype == "unlocked_outside" or direction == "outside":
                return "unlocked_outside", {"unlocked_outside", "lock.unlocked"}
            if etype == "unlocked_inside" or direction == "inside":
                return "unlocked_inside", {"unlocked_inside", "lock.unlocked"}
            return "unlocked", {"unlocked", "lock.unlocked"}
        if etype in ("lock.doorbell_ring", "doorbell_ring") or ntype == "doorbell_ring":
            return "doorbell_ring", {"doorbell_ring", "lock.doorbell_ring"}
        if etype in ("lock.wandering", "human_wandering") or ntype == "human_wandering":
            return "human_wandering", {"human_wandering", "lock.wandering"}
        if etype in ("lock.door_open_too_long", "door_open_too_long") or ntype == "door_open_too_long":
            return "door_open_too_long", {"door_open_too_long", "lock.door_open_too_long"}
        if etype in ("lock.battery_low", "low_battery") or ntype == "alarm_low_battery":
            return "low_battery", {"low_battery", "lock.battery_low"}
        if etype in ("lock.alarm", "alarm") or ntype.startswith("alarm_") or ntype == "door_ajar":
            return "alarm", {"alarm", "lock.alarm"}
        if etype in ("lock.offline", "offline", "device_offline") or ntype == "device_offline":
            return "offline", {"offline", "lock.offline", "device_offline"}
        if etype in ("lock.locked", "locked") or ntype in ("lock_locked", "lock_deadbolted"):
            return "locked", {"locked", "lock.locked"}
        aliases = {x for x in (etype, ntype) if x}
        return etype or ntype or "unknown", aliases

    @staticmethod
    def _event_device_matches(trigger_device_id: str | None, event_device_id: str) -> bool:
        trig_did = str(trigger_device_id or "").strip()
        ev_did = str(event_device_id or "").strip()
        if not trig_did or not ev_did:
            return False
        if trig_did == ev_did:
            return True
        if trig_did == "lock" and is_lock_device_id(ev_did):
            return True
        return False

    @staticmethod
    def _event_filters_match(filters: dict[str, Any] | None, payload: dict[str, Any]) -> bool:
        if not isinstance(filters, dict) or not filters:
            return True
        for raw_key, expected in filters.items():
            if expected is None or expected == "" or expected == []:
                continue
            if expected == "__SELECT_MEMBER__" or (
                isinstance(expected, (list, tuple, set)) and "__SELECT_MEMBER__" in expected
            ):
                return False
            key = str(raw_key).strip()
            if key in ("actor_name", "member_name", "user_display_name"):
                actual = (
                    payload.get("actor_name")
                    or payload.get("user_display_name")
                    or payload.get("member_name")
                )
            elif key in ("member_id", "user_slot_id"):
                actual = payload.get("member_id") or payload.get("user_slot_id")
            elif key in ("auth_method", "method"):
                actual = payload.get("auth_method") or payload.get("method")
            elif key == "direction":
                actual = payload.get("direction")
            else:
                actual = payload.get(key)

            if actual is None:
                return False

            if isinstance(expected, (list, tuple, set)):
                exp_norm = {str(x).strip().lower() for x in expected if str(x).strip()}
                if str(actual).strip().lower() not in exp_norm:
                    return False
            else:
                if str(actual).strip().lower() != str(expected).strip().lower():
                    return False
        return True

    def _record_seen_event_id(self, event_id: str, now_mono: float) -> bool:
        """Return True if duplicate; otherwise record in bounded FIFO/LRU cache."""
        if not event_id:
            return False
        if event_id in self._seen_event_ids:
            self._seen_event_ids.move_to_end(event_id)
            return True
        self._seen_event_ids[event_id] = now_mono
        while len(self._seen_event_ids) > self.MAX_SEEN_EVENT_IDS:
            self._seen_event_ids.popitem(last=False)
        return False

    async def on_domain_event(
        self,
        event: Any,
        *,
        now_utc: datetime | None = None,
        now_local: datetime | None = None,
        now_mono: float | None = None,
    ) -> dict[str, Any]:
        """Handle discrete DomainEvents (e.g. smart lock) with backfill, staleness, and dedup guards."""
        self._domain_event_stats["received"] += 1
        payload = dict(getattr(event, "payload", None) or {})
        device_id = str(getattr(event, "device_id", "") or payload.get("device_id") or "").strip()
        source = str(getattr(event, "source", "") or "event_bus").strip()
        mono = time.monotonic() if now_mono is None else now_mono

        # Guard 1: Strict backfill block (history sync / replay NEVER fires automations)
        if payload.get("is_backfill") is True or source.lower() == "backfill":
            self._domain_event_stats["dropped_backfill"] += 1
            return {"status": "dropped", "reason": "backfill", "triggered": []}

        # Guard 2: Strict stale-event guard (> 120s old events NEVER fire lights/cameras)
        raw_ts = (
            payload.get("occurred_at")
            or payload.get("event_created_at")
            or getattr(event, "occurred_at", None)
            or getattr(event, "timestamp", None)
        )
        occurred_dt = self._parse_event_utc(raw_ts)
        ref_utc = now_utc or datetime.now(timezone.utc)
        if occurred_dt is None:
            self._domain_event_stats["dropped_stale"] += 1
            return {"status": "dropped", "reason": "stale_event", "triggered": []}
        age_sec = (ref_utc - occurred_dt).total_seconds()
        if age_sec > self.MAX_DOMAIN_EVENT_AGE_SECONDS:
            self._domain_event_stats["dropped_stale"] += 1
            return {
                "status": "dropped",
                "reason": "stale_event",
                "age_seconds": round(age_sec, 1),
                "triggered": [],
            }

        canonical_type, match_aliases = self._resolve_discrete_event(event)

        # Guard 3: Bounded event_id dedup
        event_id = str(
            payload.get("event_id")
            or getattr(event, "event_id", "")
            or payload.get("dedup_key")
            or payload.get("vendor_event_id")
            or ""
        ).strip()
        if event_id and self._record_seen_event_id(event_id, mono):
            self._domain_event_stats["dropped_duplicate"] += 1
            return {"status": "dropped", "reason": "duplicate", "event_id": event_id, "triggered": []}

        # Project non-sensitive latest state for condition evaluation
        conn_state = str(payload.get("connection_state") or payload.get("sleep_state") or "online").strip().lower()
        if canonical_type == "offline":
            conn_state = "offline"
        actor_name = str(
            payload.get("actor_name")
            or payload.get("user_display_name")
            or payload.get("member_name")
            or ""
        ).strip()
        projected: dict[str, Any] = {
            **self._device_states.get(device_id, {}),
            "online": conn_state != "offline",
            "sleep_state": conn_state,
            "connection_state": conn_state,
            "last_event_type": canonical_type,
            "last_actor_name": actor_name,
            "last_direction": str(payload.get("direction") or "unknown").strip().lower(),
            "last_auth_method": str(payload.get("auth_method") or payload.get("method") or "").strip(),
            "last_event_at": occurred_dt.isoformat(),
        }
        if payload.get("battery_pct") is not None:
            projected["battery_pct"] = payload["battery_pct"]
        if payload.get("lock_state") is not None:
            projected["lock_state"] = payload["lock_state"]
        if payload.get("door_state") is not None:
            projected["door_state"] = payload["door_state"]

        if device_id:
            self._device_states[device_id] = projected
            if is_lock_device_id(device_id) and device_id != "lock":
                self._device_states["lock"] = dict(projected)

        local_dt = self._local_now(now_local)
        event_ctx = {
            "event_id": event_id,
            "device_id": device_id,
            "device_name": str(payload.get("device_name") or "智能门锁"),
            "event_type": canonical_type,
            "direction": projected["last_direction"],
            "auth_method": projected["last_auth_method"],
            "actor_name": actor_name,
            "battery_pct": payload.get("battery_pct"),
            "occurred_at": occurred_dt.isoformat(),
            "occurred_time": local_dt.strftime("%H:%M:%S"),
        }

        rules = self.store.list_rules(enabled_only=True)
        matched_rules: list[dict[str, Any]] = []
        for rule in rules:
            for trig in rule.get("triggers") or []:
                if trig.get("type") != "device_event":
                    continue
                if not self._event_device_matches(trig.get("device_id"), device_id):
                    continue
                trig_ev = str(trig.get("event_type") or "").strip()
                if trig_ev not in match_aliases:
                    continue
                if not self._event_filters_match(trig.get("event_filters"), payload):
                    continue
                matched_rules.append(rule)
                break

        if not matched_rules:
            return {"status": "no_match", "event_type": canonical_type, "triggered": []}

        from app.automation.semantics import humanize_lock_event

        ev_label = humanize_lock_event(canonical_type)
        tasks = [
            self.trigger_rule(
                rule,
                trigger_device=device_id,
                trigger_state=projected,
                trigger_event=event_ctx,
                trigger_prop=None,
                trigger_reason=f"{event_ctx['device_name']} 触发「{ev_label}」({source})",
                source=source,
                now_local=local_dt,
                now_mono=mono,
            )
            for rule in matched_rules
        ]
        results = await asyncio.gather(*tasks, return_exceptions=True)
        triggered_out: list[dict[str, Any]] = []
        for rule, res in zip(matched_rules, results):
            if isinstance(res, Exception):
                self.store.add_log(
                    automation_id=rule["automation_id"],
                    automation_name=rule["name"],
                    device_id=device_id,
                    phase="error",
                    status="failed",
                    summary="事件触发处理失败：" + type(res).__name__,
                    detail={"version": rule.get("version"), "source": source},
                )
            elif isinstance(res, dict):
                triggered_out.append(res)
                if res.get("status") not in ("skipped",):
                    self._domain_event_stats["triggered"] += 1
        return {
            "status": "processed",
            "event_type": canonical_type,
            "triggered": triggered_out,
        }

    async def trigger_rule(
        self,
        rule: dict[str, Any],
        *,
        trigger_device: str | None = None,
        trigger_state: dict[str, Any] | None = None,
        trigger_event: dict[str, Any] | None = None,
        trigger_reason: str = "事件触发",
        source: str = "automation",
        trigger_prop: str | None = None,
        bypass_conditions: bool = False,
        now_local: datetime | None = None,
        now_mono: float | None = None,
    ) -> dict[str, Any]:
        aid = rule["automation_id"]
        name = rule["name"]
        policy = rule.get("execution_policy") or {}
        cooldown = int(policy.get("cooldown_seconds") or 0)
        if trigger_device in ("manual", "clock"):
            source = trigger_device
        edge_key = (trigger_device, trigger_prop)
        edge = (edge_key, self._edges.get(edge_key, 0)) if trigger_prop else None
        stamps = {k: self.fences.changes[k] for k in action_keys(rule["actions"])}
        if policy.get("overlap_policy") == "restart":
            self._generations[aid] = self._generations.get(aid, 0) + 1
        generation = self._generations.get(aid)
        mono = time.monotonic() if now_mono is None else now_mono
        local_dt = self._local_now(now_local)

        from app.admin_policy import executable, validate_invoker
        if trigger_device == "manual":
            validate_invoker("automation", rule)
        if not executable("automation", aid, rule):
            self.store.add_log(automation_id=aid, automation_name=name, phase="trigger", status="skipped",
                               summary="执行授权失效", detail={"source": source, "code": "permission_revoked"})
            return {"automation_id": aid, "status": "skipped", "reason": "permission_revoked"}
        lock = self._rule_lock(aid)
        # Coalesce a genuine second ON behind its OFF. Never replay a mixed rule
        # (e.g. containing heat) or skip a manual takeover to defeat the cooldown.
        protect_only = bool(edge and rule["actions"]) and all(
            a.get("type") == "device_set_value" and a.get("property") == "privacy_mask"
            and a.get("value") is True and a.get("claim_ownership") for a in rule["actions"])
        if not protect_only and lock.locked() and policy.get("overlap_policy", "ignore") == "ignore":
            self.store.add_log(
                automation_id=aid,
                automation_name=name,
                device_id=trigger_device,
                phase="trigger",
                status="skipped",
                summary="规则正在执行中，已跳过重复并发触发", detail={"source": source, "code": "overlap"},
            )
            return {"automation_id": aid, "status": "skipped", "reason": "already_running"}

        async with lock:
            last_t = self._last_rule_fire.get(aid)
            if not protect_only and not bypass_conditions and cooldown > 0 and last_t is not None and (mono - last_t) < cooldown:
                self.store.add_log(
                    automation_id=aid,
                    automation_name=name,
                    device_id=trigger_device,
                    phase="trigger",
                    status="skipped",
                    summary=f"处于冷却期 ({cooldown}s)，跳过重复触发", detail={"source": source, "code": "cooldown"},
                )
                return {"automation_id": aid, "status": "skipped", "reason": "cooldown"}

            # Evaluate additional conditions (time window + device states)
            if not bypass_conditions and rule.get("conditions"):
                await self._prefetch_condition_devices(rule["conditions"])
                cond_ok, trace = evaluate_condition(
                    rule["conditions"],
                    states=self._device_states,
                    now_local=local_dt,
                    state_since=self._state_since,
                    now_mono=mono,
                )
                self.store.add_log(
                    automation_id=aid,
                    automation_name=name,
                    device_id=trigger_device,
                    phase="condition",
                    status="ok" if cond_ok else "skipped",
                    summary=f"条件判断{'通过' if cond_ok else '不满足'}：{trace}",
                    detail={"matched": cond_ok, "trace": trace, "source": source, "code": "condition"},
                )
                if not cond_ok:
                    return {"automation_id": aid, "status": "skipped", "reason": trace}

            self._last_rule_fire[aid] = mono
            exec_version = int(rule.get("version") or 1)
            exec_id = self.store.create_execution(
                automation_id=aid,
                execution_version=exec_version,
                trigger_device=trigger_device,
                trigger_state=trigger_state,
                trigger_reason=trigger_reason,
            )
            self.store.add_log(
                automation_id=aid,
                automation_name=name,
                execution_id=exec_id,
                device_id=trigger_device,
                phase="trigger",
                status="ok",
                summary=f"规则已触发：{trigger_reason}",
                detail={"trigger_state": trigger_state, "version": exec_version, "source": source, "code": "triggered"},
            )

            ctx = {
                "rule": rule,
                "execution_id": exec_id,
                "execution_version": exec_version,
                "edge": edge, "generation": generation, "stamps": stamps, "trial": trigger_device == "manual",
                "source": source,
                "trigger_device": trigger_device,
                "trigger_event": trigger_event or {},
                "owned_resources": [],
                "had_failure": False,
                "had_delay": False,
                "now_local": local_dt,
                "now_mono": mono,
            }
            try:
                with control_context("automation", automation_id=aid, execution_id=exec_id):
                    await self._run_action_list(rule.get("actions") or [], ctx)
                final_status = ("failed" if ctx["had_failure"] else "waiting_delay" if ctx["had_delay"]
                                else "skipped" if ctx.get("skipped") and not ctx.get("device_receipt") else "completed")
                self.store.finish_execution(exec_id, final_status, owned_resources=ctx["owned_resources"])
                self.store.record_rule_run(aid, final_status if final_status in ("failed", "skipped") else "ok")
                self._report_result(ctx, final_status)
                return {
                    "automation_id": aid,
                    "execution_id": exec_id,
                    "status": final_status,
                    "owned_resources": ctx["owned_resources"],
                }
            except Exception as exc:
                self.store.finish_execution(exec_id, "failed", error_message=type(exc).__name__)
                self.store.record_rule_run(aid, "failed")
                self._report_result(ctx, "failed")
                self.store.add_log(
                    automation_id=aid,
                    automation_name=name,
                    execution_id=exec_id,
                    phase="error",
                    status="failed",
                    summary="规则执行异常：" + type(exc).__name__,
                )
                return {"automation_id": aid, "execution_id": exec_id, "status": "failed", "error": str(exc)}

    async def _prefetch_condition_devices(self, node: dict[str, Any] | None) -> None:
        if not node or not self._main:
            return
        dev_ids: set[str] = set()

        def walk(n: dict[str, Any]) -> None:
            if n.get("device_id"):
                dev_ids.add(str(n["device_id"]))
            for c in n.get("children") or []:
                walk(c)

        walk(node)
        for did in dev_ids:
            if did not in self._device_states:
                self._device_states[did] = await read_device_state(did, self._main)

    @staticmethod
    def _report_result(ctx: dict[str, Any], status: str) -> None:
        # Execution state and device confirmation are different. Do not alter
        # persisted outcomes, ownership, trigger policies or retry behaviour.
        aid = ctx["rule"]["automation_id"]
        if status in ("completed", "exited"):
            if ctx["had_delay"]:
                status = "waiting_delay"
            elif ctx.get("unconfirmed"):
                status = "unconfirmed"
            elif ctx.get("device_receipt") and status == "completed":
                status = "confirmed"
        emit("automation.finished", aid, automation_id=aid, status=status)

    def _current(self, ctx):
        rule = self.store.get_rule(ctx["rule"]["automation_id"])
        if not rule or rule["version"] != ctx["execution_version"]:
            return False
        if not rule["enabled"] and not ctx.get("trial"):
            return False
        edge = ctx.get("edge")
        if edge and self._edges.get(edge[0], 0) != edge[1]:
            return False
        generation = ctx.get("generation")
        return generation is None or self._generations.get(rule["automation_id"]) == generation

    def _log_action(self, ctx, did, key, code, message, start, *, status="skipped",
                    before=None, after=None, owner=None):
        rule = ctx["rule"]
        if status == "failed":
            ctx["had_failure"] = True
        if status == "skipped":
            ctx["skipped"] = True
        aid = rule["automation_id"]
        detail = dict(code=code, resource_key=key, version=ctx["execution_version"],
                      source=ctx.get("source", "automation"), duration_ms=int((time.monotonic()-start)*1000),
                      before=before, after=after, owner_before=owner_label(owner, aid),
                      owner_after=owner_label(self.store.get_ownership(key), aid))
        if owner and owner.get("owner_type") == "automation":
            detail["owner_rule_id"] = owner["automation_id"]
            detail["owner_execution_id"] = owner["execution_id"]
        self.store.add_log(automation_id=aid, automation_name=rule["name"], execution_id=ctx["execution_id"],
                           device_id=did, phase="readback" if status in ("ok", "failed", "unconfirmed") else "action",
                           status=status, summary=message, detail=detail)

    def _check_action_pre_guards(
        self,
        *,
        ctx,
        policy,
        key: str,
        expected,
        owner,
        label: str,
        version: int,
        eid: str,
        restore: bool,
        privacy: bool,
        valid,
        log,
    ) -> bool:
        if not valid():
            log("stale_task", "操作已被接管或任务已失效，未执行")
            return False
        if (
            ctx.get("delayed")
            and policy.get("respect_manual_override", True)
            and not restore
            and owner != ctx.get("scheduled_owners", {}).get(key)
            and (label != "automation" or owner["execution_id"] != eid)
        ):
            log("manual_override" if label == "manual" else "other_owner", "延时期间该属性已被接管，跳过旧操作")
            return False
        if privacy and type(expected) is not bool:
            log("invalid_state", "遮蔽目标不是明确开关，禁止执行", "failed")
            return False
        if privacy and not expected and (
            not restore or not policy.get("respect_manual_override", True) or not policy.get("ownership_tracking", True)
        ):
            log("missing_owner", "解除隐私遮蔽必须验证本场景的控制权")
            return False
        if restore:
            if label == "manual":
                log("manual_override", "用户已经手动接管，不再恢复")
                return False
            if label == "other":
                log("other_owner", "其他规则已接管，不再恢复")
                return False
            if label == "none" and key in (ctx.get("settled_delay_keys") or set()):
                return False
            if label != "automation" or owner["execution_version"] != version:
                log("missing_owner", "未获得本版本的控制权，不恢复设备")
                return False
            if ctx.get("delayed") and owner["execution_id"] != eid:
                log("stale_task", "较新的执行已接管，旧延时任务失效")
                return False
        return True

    async def _read_and_validate_pre_state(
        self,
        *,
        did: str,
        field: str,
        key: str,
        expected,
        ctx,
        owner,
        label: str,
        eid: str,
        claim: bool,
        restore: bool,
        privacy: bool,
        proof,
        valid,
        revoke,
        log,
    ) -> tuple[bool, Any, int | None]:
        live = await read_device_state(did, self._main, force=True)
        if not valid():
            log("stale_task", "状态读取期间发生接管或规则已改变")
            return False, None, None
        previous = live.get(field)
        if live.get("online") is not True or (privacy and live.get("cloud_online") is not True):
            if privacy:
                self.fences.proofs.pop(key, None)
            log("offline", "设备离线或无法确认在线状态，未执行", "failed", before_override=previous)
            return False, previous, None
        revision = live.get("privacy_revision") if privacy else None
        if (
            previous is None
            or live.get("_unverified")
            or live.get("stale")
            or (privacy and (type(previous) is not bool or type(revision) is not int))
        ):
            if privacy:
                self.fences.proofs.pop(key, None)
            log("unknown", "未取得有效的设备反馈，保持当前状态", "failed", before_override=previous)
            return False, previous, revision
        if restore and privacy and proof != (eid if ctx.get("delayed") else owner["execution_id"], revision):
            revoke()
            log("state_changed", "遮蔽状态或来源已变化，保留隐私保护", before_override=previous)
            return False, previous, revision
        if matches_readback(previous, expected):
            if label == "other" and privacy and expected:
                revoke()
                log("other_owner", "多条规则要求遮蔽，停止自动解除", before_override=previous)
                return False, previous, revision
            if restore:
                revoke()
            log("already_active", "目标状态已满足，不重复操作、不接管", after=previous, before_override=previous)
            return False, previous, revision
        if claim and label == "other" and owner["owner_type"] == "automation" and not (privacy and expected):
            log("other_owner", "其他规则持有控制权，不抢占", before_override=previous)
            return False, previous, revision
        if restore:
            evidence = self.store.lease_evidence(key, owner["execution_id"])
            if not evidence or not matches_readback(previous, evidence["after"]):
                revoke()
                log("state_changed", "设备已被更改或缺少原始确认记录，不执行恢复", before_override=previous)
                return False, previous, revision
        if privacy and restore and not await self._exit_still_true(ctx):
            log("stale_task", "退出条件已改变或未确认，保留遮蔽", before_override=previous)
            return False, previous, revision
        return True, previous, revision

    def _finalize_action_outcome(
        self,
        *,
        res: dict[str, Any],
        did: str,
        field: str,
        key: str,
        expected,
        ctx,
        rule: dict[str, Any],
        aid: str,
        eid: str,
        version: int,
        owner,
        label: str,
        claim: bool,
        restore: bool,
        privacy: bool,
        previous,
        revision: int | None,
        valid,
        revoke,
        log,
    ) -> None:
        if not valid():
            if self.store.get_ownership(key) == owner and privacy:
                revoke()
            return log("stale_task", "操作期间规则或控制权已变更，忽略旧回执")
        if not res.get("ok") and res.get("code") != "UNCONFIRMED":
            if res.get("code") == "STALE_ACTION":
                return log("stale_task", "下发前检测到更新，旧操作已取消")
            code = "offline" if res.get("offline") else ("restore_failed" if restore else "failed")
            reason = "设备离线" if res.get("offline") else ("确认超时" if res.get("code") == "COMMAND_TIMEOUT" else "设备未完成操作")
            return log(code, ("恢复失败：" if restore else "执行失败：") + reason, "failed")
        ctx["device_receipt"] = True
        state = res.get("state") or {}
        actual = state.get(field, state.get("on") if field == "power" else None)
        confirmed = res.get("confirmed") is True and res.get("ok") is True
        if claim or restore or privacy:
            confirmed = (
                confirmed
                and matches_readback(actual, expected)
                and not state.get("stale")
                and state.get("online") is not False
            )
        if privacy:
            confirmed = (
                confirmed
                and actual is expected
                and state.get("online") is True
                and state.get("cloud_online") is True
                and state.get("privacy_revision") == (revision + 1)
            )
        if not confirmed:
            ctx["unconfirmed"] = True
            if privacy:
                self.fences.proofs.pop(key, None)
            if not restore and owner and label != "manual":
                revoke()
            if claim or restore or privacy:
                ctx["had_failure"] = True
            return log(
                "restore_failed" if restore else "unconfirmed",
                "恢复未确认，保留原归属但不自动重试" if restore else "指令已受理，未确认实际状态，未取得控制权",
                "unconfirmed",
                actual,
            )
        if state:
            self._device_states[did] = {**self._device_states.get(did, {}), **state}
        if restore:
            revoke()
            log("released", "恢复成功，回读已确认，控制权已释放", "ok", actual)
        elif claim and rule["enabled"]:
            self.store.claim_ownership(
                key, automation_id=aid, execution_id=eid, execution_version=version, before=previous, after=actual
            )
            if privacy:
                self.fences.proofs[key] = (eid, state["privacy_revision"])
            ctx["owned_resources"].append(key)
            log("claimed", "设备状态变化已确认，本规则取得控制权", "ok", actual)
        else:
            revoke()
            log("confirmed", "设备动作执行成功（回读已确认）", "ok", actual)

    async def _device_action(self, act, ctx):
        """Serialize one physical attribute, and recheck the lease at the actual write boundary."""
        did = act.get("device_id") or ""
        typ, prop, value = act["type"], act.get("property"), act.get("value")
        key = resource_key_for(did, prop, typ)
        field = key.rsplit(":", 1)[1]
        expected = (typ == "device_on") if typ in ("device_on", "device_off") else value
        if typ == "device_off" and field == "mode":
            expected = 0
        rule = ctx["rule"]
        aid = rule["automation_id"]
        policy = rule.get("execution_policy") or {}
        version, eid = ctx["execution_version"], ctx["execution_id"]
        claim = bool(act.get("claim_ownership") and policy.get("ownership_tracking", True))
        restore = bool(act.get("require_ownership"))
        privacy = field == "privacy_mask"
        started = time.monotonic()
        stamp = ctx.get("stamps", {}).get(key, self.fences.changes[key])

        async with self.fences.lock(key):
            owner = self.store.get_ownership(key)
            label = owner_label(owner, aid)
            previous = None

            def log(code, msg, status="skipped", after=None, *, before_override=None):
                b = previous if before_override is None else before_override
                self._log_action(ctx, did, key, code, msg, started, status=status, before=b, after=after, owner=owner)

            def revoke():
                if owner and owner["owner_type"] == "automation":
                    self.store.release_ownership(key, automation_id=owner["automation_id"])
                self.fences.proofs.pop(key, None)

            def valid():
                return (
                    self._current(ctx)
                    and self.fences.changes[key] == stamp
                    and self.store.get_ownership(key) == owner
                )

            if not self._check_action_pre_guards(
                ctx=ctx, policy=policy, key=key, expected=expected, owner=owner, label=label,
                version=version, eid=eid, restore=restore, privacy=privacy, valid=valid, log=log,
            ):
                return

            proof = self.fences.proofs.get(key)
            revision = None
            if claim or restore or privacy or act.get("skip_if_already_active"):
                ok, previous, revision = await self._read_and_validate_pre_state(
                    did=did, field=field, key=key, expected=expected, ctx=ctx, owner=owner, label=label,
                    eid=eid, claim=claim, restore=restore, privacy=privacy, proof=proof,
                    valid=valid, revoke=revoke, log=log,
                )
                if not ok:
                    return

            def dispatch():
                if not valid():
                    return False
                if privacy and revision is not None:
                    cloud = getattr(getattr(self._main, "ezviz", None), "cloud", None)
                    if cloud is not None and cloud.privacy_revision(did.partition(":")[2]) != revision:
                        return False
                return True

            if not dispatch():
                return log("stale_task", "已失效的指令，未下发")

            timeout = float(policy.get("timeout_seconds") or 15)
            retries = 0 if (privacy or restore or claim) else int(policy.get("max_retries", 1))
            with guarded(dispatch):
                res = await execute_device_action(
                    device_id=did, action_type=typ, prop=prop, value=value,
                    params=act.get("params") or {}, main_module=self._main, source="automation",
                    timeout=timeout, max_retries=retries,
                )
            self._finalize_action_outcome(
                res=res, did=did, field=field, key=key, expected=expected, ctx=ctx, rule=rule,
                aid=aid, eid=eid, version=version, owner=owner, label=label, claim=claim,
                restore=restore, privacy=privacy, previous=previous, revision=revision,
                valid=valid, revoke=revoke, log=log,
            )

    async def _exit_still_true(self, ctx):
        exit_cfg = ctx["rule"].get("exit_conditions") or {}
        if not ctx.get("exit_trigger") or not exit_cfg.get("verify_real_state", True):
            return False
        trig = ctx["exit_trigger"]
        did = trig["device_id"]
        # NOT(offline/unknown) must never qualify as a verified condition.
        states = {}
        required = {}
        def visit(node):
            if node.get("device_id"):
                required.setdefault(node["device_id"], set()).add(node.get("property"))
            for child in node.get("children") or []:
                visit(child)
        visit(exit_cfg.get("conditions") or {})
        for target in sorted(set(required) | {did}, key=lambda key: key == did):
            state = await read_device_state(target, self._main, force=True)
            if (state.get("online") is not True or state.get("_unverified") or state.get("stale")
                    or any(state.get(p) is None for p in required.get(target, ()))):
                return False
            states[target] = state
        live = states[did]
        if ((trig.get("type") != "device_online" and live.get(trig.get("property")) is None)
                or not trigger_matches(trig, live)):
            return False
        return self._current(ctx) and evaluate_condition(
            exit_cfg.get("conditions"), states=states,
            now_local=self._local_now(), state_since=self._state_since, now_mono=time.monotonic())[0]

    async def _run_action_list(self, actions: list[dict[str, Any]], ctx: dict[str, Any]) -> None:
        rule = ctx["rule"]
        aid = rule["automation_id"]
        name = rule["name"]
        exec_id = ctx["execution_id"]
        exec_ver = ctx["execution_version"]
        from app.admin_policy import executable

        for act in actions:
            atype = act.get("type")
            ctx["step"] = ctx.get("step", 0) + 1
            emit("automation.step", aid, automation_id=aid, step=ctx["step"], action=atype,
                 status="waiting_state" if atype == "wait_until" else "running")
            # These side effects do not pass through DeviceExecutor. Re-evaluate
            # each one after a delay, without suppressing a later protective off.
            if atype in {"notify", "cancel_task", "delay"} and not executable("automation", aid, act):
                ctx["had_failure"] = True
                self.store.add_log(
                    automation_id=aid, automation_name=name, execution_id=exec_id,
                    phase="action", status="skipped", summary=f"{atype} 执行授权失效",
                )
                continue

            if atype in {"notify", "cancel_task", "delay", "execute_scene", "wait_until"} and not self._current(ctx):
                self._log_action(ctx, act.get("device_id"), "", "stale_task", "旧任务已失效，停止剩余步骤",
                                 time.monotonic())
                return

            if atype == "parallel":
                sub_acts = act.get("actions") or []
                seen_devs: set[str] = set()
                valid_subs: list[dict[str, Any]] = []
                for sa in sub_acts[:4]:
                    sd = str(sa.get("device_id") or "")
                    if sd and sd in seen_devs:
                        self.store.add_log(
                            automation_id=aid,
                            automation_name=name,
                            execution_id=exec_id,
                            device_id=sd,
                            phase="action",
                            status="skipped",
                            summary=f"并行组内跳过同设备冲突动作：{sd}",
                        )
                        continue
                    if sd:
                        seen_devs.add(sd)
                    valid_subs.append(sa)
                sem = asyncio.Semaphore(4)

                async def _run_par(one: dict[str, Any]) -> None:
                    async with sem:
                        await self._run_action_list([one], ctx)

                results = await asyncio.gather(*(_run_par(sa) for sa in valid_subs), return_exceptions=True)
                for result in results:
                    if isinstance(result, BaseException):
                        ctx["had_failure"] = True
                        self.store.add_log(automation_id=aid, automation_name=name, execution_id=exec_id,
                                           phase="error", status="failed",
                                           summary="并行动作失败：" + type(result).__name__)
                continue

            if atype == "notify":
                ev_filter = str(act.get("notify_event") or "always")
                cur_failed = bool(ctx.get("had_failure"))
                should_send = (
                    ev_filter == "always"
                    or (ev_filter == "on_success" and not cur_failed)
                    or (ev_filter == "on_failure" and cur_failed)
                    or (ev_filter == "on_partial" and cur_failed)
                )
                alert_mon = getattr(self._main, "alert_monitor", None) if self._main else None
                if should_send and alert_mon:
                    ev_ctx = ctx.get("trigger_event") if isinstance(ctx.get("trigger_event"), dict) else {}
                    title = str(act.get("title") or f"自动化通知 · {name}")
                    msg = str(act.get("message") or f"规则「{name}」已执行")
                    is_lock_notify = bool(
                        act.get("notify_category")
                        or act.get("target_view") == "lock"
                        or is_lock_device_id(ctx.get("trigger_device"))
                    )
                    try:
                        if is_lock_notify and hasattr(alert_mon, "dispatch_lock_notification"):
                            nres = await alert_mon.dispatch_lock_notification(
                                title=title,
                                message=msg,
                                category=str(act.get("notify_category") or ev_ctx.get("event_type") or "alarm"),
                                severity=str(act.get("notify_severity") or ("error" if cur_failed else "info")),
                                device_id=str(ev_ctx.get("device_id") or ctx.get("trigger_device") or "lock"),
                                event_id=str(ev_ctx.get("event_id") or "") or None,
                                channels=list(act.get("notify_channels") or ["message_center", "feishu"]),
                                include_preview_link=bool(act.get("include_preview_link", False)),
                                bypass_category_toggle=True,
                                now_local=ctx.get("now_local"),
                                now_mono=ctx.get("now_mono"),
                            )
                            ok_sent = bool(nres.get("sent") or nres.get("message_center_recorded"))
                            summary_txt = (
                                "站内消息与飞书通知已发送"
                                if nres.get("feishu_sent")
                                else (
                                    f"已写入站内消息（飞书未推送：{nres.get('suppressed_reason') or nres.get('detail') or '未配置'}）"
                                    if nres.get("message_center_recorded")
                                    else str(nres.get("suppressed_reason") or nres.get("detail") or "通知已跳过")
                                )
                            )
                            self.store.add_log(
                                automation_id=aid,
                                automation_name=name,
                                execution_id=exec_id,
                                phase="notify",
                                status="ok" if ok_sent else "skipped",
                                summary=summary_txt,
                            )
                        elif hasattr(alert_mon, "send_notice"):
                            lines = [f"**规则**：{name}", f"**说明**：{msg}"]
                            nres = await alert_mon.send_notice(title, lines, level="red" if cur_failed else "green")
                            self.store.add_log(
                                automation_id=aid,
                                automation_name=name,
                                execution_id=exec_id,
                                phase="notify",
                                status="ok" if nres.get("sent") else "skipped",
                                summary="飞书通知已发送" if nres.get("sent") else str(nres.get("detail") or "未配置飞书通知"),
                            )
                    except Exception as exc:
                        self.store.add_log(
                            automation_id=aid,
                            automation_name=name,
                            execution_id=exec_id,
                            phase="notify",
                            status="failed",
                            summary=f"通知发送失败：{type(exc).__name__}",
                        )
                continue

            if atype == "action_group":
                await self._run_action_list(act.get("actions") or [], ctx)
                continue

            if atype == "condition":
                cond = act.get("condition")
                # Always refresh live device state for devices referenced inside IF branch
                if cond and self._main:
                    dev_ids: set[str] = set()
                    def _collect(n: dict[str, Any]) -> None:
                        if n.get("device_id"):
                            dev_ids.add(str(n["device_id"]))
                        for ch in n.get("children") or []:
                            _collect(ch)
                    _collect(cond)
                    for did in dev_ids:
                        self._device_states[did] = await read_device_state(did, self._main, force=True)

                ok, trace = evaluate_condition(
                    cond,
                    states=self._device_states,
                    now_local=ctx["now_local"],
                    state_since=self._state_since,
                    now_mono=ctx["now_mono"],
                )
                self.store.add_log(
                    automation_id=aid,
                    automation_name=name,
                    execution_id=exec_id,
                    phase="condition",
                    status="ok" if ok else "skipped",
                    summary=f"分支判断 ({'THEN' if ok else 'ELSE'})：{trace}",
                )
                branch = act.get("then_actions") if ok else act.get("else_actions")
                if branch:
                    await self._run_action_list(branch, ctx)
                continue

            if atype == "delay":
                delay_sec = int(act.get("delay_seconds") or 60)
                dev_id = act.get("device_id") or ""
                prop = act.get("property")
                follow_actions = act.get("then_actions") or []
                rk = resource_key_for(dev_id, prop, "device_set_value") if dev_id else None
                if follow_actions and all(fa.get("require_ownership") for fa in follow_actions):
                    follow_keys = set(action_keys(follow_actions)) | ({rk} if rk else set())
                    if follow_keys and not any(owner_label(self.store.get_ownership(k), aid) == "automation" for k in follow_keys):
                        continue
                task = self.store.create_delayed_task(
                    automation_id=aid,
                    execution_id=exec_id,
                    device_id=dev_id or "multi",
                    resource_key=rk,
                    action={"actions": follow_actions, "scheduled_owners": {
                        k: self.store.get_ownership(k) for k in set(action_keys(follow_actions)) | ({rk} if rk else set())
                    }},
                    delay_seconds=delay_sec,
                    execution_version=exec_ver,
                )
                ctx["had_delay"] = True
                self._arm_delay_timer(task)
                self.store.add_log(
                    automation_id=aid,
                    automation_name=name,
                    execution_id=exec_id,
                    device_id=dev_id or None,
                    phase="delay_create",
                    status="pending",
                    summary=f"已创建 {delay_sec} 秒延时任务 ({task['task_id']})",
                    detail={"task_id": task["task_id"], "scheduled_at": task["scheduled_at"], "resource_key": rk},
                )
                continue

            if atype == "cancel_task":
                target_aid = act.get("target_automation_id") or aid
                reason = act.get("cancel_reason") or "由自动化动作取消"
                cancelled = self.cancel_tasks_for_automation(target_aid, reason=reason)
                self.store.add_log(
                    automation_id=aid,
                    automation_name=name,
                    execution_id=exec_id,
                    phase="delay_cancel",
                    status="cancelled",
                    summary=f"已取消 {len(cancelled)} 条待执行延时任务（原因：{reason}）",
                )
                continue

            if atype == "execute_scene":
                scene_id = act.get("scene_id")
                if not scene_id or not self._main:
                    ctx["had_failure"] = True
                    self.store.add_log(
                        automation_id=aid, automation_name=name, execution_id=exec_id,
                        phase="action", status="failed", summary="场景或执行环境缺失",
                    )
                else:
                    try:
                        res = await self._main.scene_manager.run_scene(scene_id, self._main)
                        outcome = scene_result(res)
                        if not outcome.ok:
                            ctx["had_failure"] = True
                        elif not outcome.confirmed or ("ok_count" in res and not all(
                            r.get("confirmed") is True for r in res["results"]
                        )):
                            ctx["unconfirmed"] = True
                        receipt = outcome.error or ("已确认" if outcome.confirmed else "已执行，未全部确认")
                        self.store.add_log(
                            automation_id=aid,
                            automation_name=name,
                            execution_id=exec_id,
                            phase="action",
                            status="ok" if outcome.ok else "failed",
                            summary=f"执行联动场景「{scene_id}」{receipt}",
                            detail=res if isinstance(res, dict) else None,
                        )
                    except Exception as exc:
                        ctx["had_failure"] = True
                        self.store.add_log(
                            automation_id=aid,
                            automation_name=name,
                            execution_id=exec_id,
                            phase="action",
                            status="failed",
                            summary=f"执行场景「{scene_id}」失败：{exc}",
                        )
                continue

            if atype == "wait_until":
                w_cond = act.get("wait_condition")
                w_timeout = min(int(act.get("timeout_seconds") or 30), 120)
                deadline = time.monotonic() + w_timeout
                matched = False
                while time.monotonic() < deadline:
                    ok, _ = evaluate_condition(
                        w_cond, states=self._device_states, now_local=self._local_now(),
                        state_since=self._state_since, now_mono=time.monotonic(),
                    )
                    if ok:
                        matched = True
                        break
                    await asyncio.sleep(1.0)
                self.store.add_log(
                    automation_id=aid,
                    automation_name=name,
                    execution_id=exec_id,
                    phase="condition",
                    status="ok" if matched else "skipped",
                    summary="等待状态条件达成" if matched else f"等待状态条件超时 ({w_timeout}s)",
                )
                if matched and act.get("then_actions"):
                    await self._run_action_list(act["then_actions"], ctx)
                elif not matched and act.get("else_actions"):
                    await self._run_action_list(act["else_actions"], ctx)
                continue

            # Device control actions: device_on / device_off / device_set_mode / device_set_value
            if atype in ("device_on", "device_off", "device_set_mode", "device_set_value"):
                await self._device_action(act, ctx)

    # --- Exit Condition Execution ---

    async def _run_exit_condition(
        self,
        *,
        rule: dict[str, Any],
        device_id: str,
        trigger_state: dict[str, Any],
        exit_trigger: dict[str, Any],
        source: str,
        now_local: datetime,
        now_mono: float,
    ) -> dict[str, Any]:
        aid = rule["automation_id"]
        name = rule["name"]
        exit_cfg = rule.get("exit_conditions") or {}

        key = (device_id, exit_trigger.get("property"))
        edge = (key, self._edges.get(key, 0))
        stamps = {k: self.fences.changes[k] for k in action_keys(exit_cfg.get("actions") or [])}

        async with self._rule_lock(aid):
            pending_tasks = self.store.list_delayed_tasks(automation_id=aid, status="pending", limit=20)
            exit_actions = exit_cfg.get("actions") or []
            _, settled_delay_keys = self.store.completed_delay_keys_for_latest_execution(aid)
            if not pending_tasks and exit_actions and settled_delay_keys:
                all_guarded = all(a.get("require_ownership") for a in exit_actions)
                exit_keys = list(action_keys(exit_actions))
                any_owned = any(owner_label(self.store.get_ownership(k), aid) == "automation" for k in exit_keys)
                if all_guarded and exit_keys and not any_owned and all(k in settled_delay_keys for k in exit_keys):
                    return {"automation_id": aid, "status": "already_completed", "reason": "delay_already_completed"}

            if exit_cfg.get("verify_real_state", True) and self._main:
                verified = await read_device_state(device_id, self._main, force=True)
                if (self._edges.get(key, 0) != edge[1] or verified.get("_unverified") or verified.get("stale")
                        or (key[1] and verified.get(key[1]) is None)
                        or not trigger_matches(exit_trigger, verified)
                        or (exit_trigger.get("type") == "device_state" and verified.get("online") is not True)):
                    self.store.add_log(automation_id=aid, automation_name=name, device_id=device_id,
                                       phase="exit", status="skipped", summary="触发状态已变化或无法确认，取消恢复",
                                       detail={"code": "stale_task", "source": source, "version": rule["version"]})
                    return {"automation_id": aid, "status": "skipped", "reason": "exit_verify_failed"}
                self._device_states[device_id] = verified
            if exit_cfg.get("conditions"):
                ok, trace = evaluate_condition(
                    exit_cfg["conditions"],
                    states=self._device_states,
                    now_local=now_local,
                    state_since=self._state_since,
                    now_mono=now_mono,
                )
                if not ok:
                    self.store.add_log(
                        automation_id=aid,
                        automation_name=name,
                        device_id=device_id,
                        phase="exit",
                        status="skipped",
                        summary=f"退出条件实测回读未确认，已取消退出：{trace}",
                    )
                    return {"automation_id": aid, "status": "skipped", "reason": "exit_verify_failed"}

            exec_ver = int(rule.get("version") or 1)
            current = self.store.get_rule(aid)
            if not current or not current["enabled"] or current["version"] != exec_ver:
                self.store.add_log(automation_id=aid, automation_name=name, device_id=device_id, phase="exit",
                                   status="skipped", summary="规则已变更，旧退出动作失效",
                                   detail={"code": "stale_task", "version": exec_ver, "source": source})
                return {"automation_id": aid, "status": "skipped", "reason": "stale_task"}
            exec_id = self.store.create_execution(
                automation_id=aid,
                execution_version=exec_ver,
                trigger_device=device_id,
                trigger_state=trigger_state,
                trigger_reason=f"退出条件满足 ({device_id})",
            )

            # Step 2: Cancel pending delayed tasks
            from app.admin_policy import executable
            if exit_cfg.get("cancel_delayed_tasks", True) and executable("automation", aid, exit_cfg):
                cancelled = self.cancel_tasks_for_automation(aid, reason="退出条件触发，提前取消延时任务")
                if cancelled:
                    self.store.add_log(
                        automation_id=aid,
                        automation_name=name,
                        execution_id=exec_id,
                        device_id=device_id,
                        phase="delay_cancel",
                        status="cancelled",
                        summary=f"退出条件触发，已取消 {len(cancelled)} 条未执行的延时任务",
                        detail={"task_ids": [t["task_id"] for t in cancelled]},
                    )

            # Step 3: Execute exit actions (respecting ownership & honest offline reporting)
            ctx = {
                "rule": rule,
                "execution_id": exec_id,
                "execution_version": exec_ver,
                "exit_trigger": exit_trigger, "stamps": stamps, "edge": edge, "source": "exit:" + source,
                "owned_resources": [],
                "settled_delay_keys": settled_delay_keys,
                "had_failure": False,
                "had_delay": False,
                "now_local": now_local,
                "now_mono": now_mono,
            }
            try:
                with control_context("automation_exit", automation_id=aid, execution_id=exec_id):
                    await self._run_action_list(exit_cfg.get("actions") or [], ctx)
            except Exception as exc:
                ctx["had_failure"] = True
                self.store.add_log(automation_id=aid, automation_name=name, execution_id=exec_id,
                                   phase="exit", status="failed", summary="恢复过程发生异常：" + type(exc).__name__,
                                   detail={"source": source, "version": exec_ver, "code": "restore_failed"})
            status = "failed" if ctx["had_failure"] else ("skipped" if ctx.get("skipped") else "exited")
            self.store.finish_execution(exec_id, status)
            self._report_result(ctx, status)
            self.store.add_log(
                automation_id=aid,
                automation_name=name,
                execution_id=exec_id,
                device_id=device_id,
                status="ok" if status == "exited" else status,
                summary={"exited":"退出条件执行完成", "failed":"恢复失败，检查设备状态",
                         "skipped":"退出动作有跳过项，请查看具体原因"}[status],
                detail={"source": source, "version": exec_ver, "code": status},
                phase="exit",
            )
            return {"automation_id": aid, "execution_id": exec_id, "status": status}

    # --- Persistent Delayed Task Management ---

    def _arm_delay_timer(self, task: dict[str, Any]) -> None:
        tid = task["task_id"]
        old = self._delay_handles.pop(tid, None)
        if old and not old.done():
            old.cancel()
        try:
            loop = asyncio.get_running_loop()
            self._delay_handles[tid] = loop.create_task(self._wait_and_fire_task(tid))
        except RuntimeError as fallback_error:
            logger.debug("delay timer scheduling: %s", type(fallback_error).__name__)

    async def _wait_and_fire_task(self, task_id: str) -> None:
        try:
            task = self.store.get_delayed_task(task_id)
            if not task or task["status"] != "pending":
                return
            sched_dt = datetime.fromisoformat(task["scheduled_at"])
            delay = max(0.0, (sched_dt - datetime.now(timezone.utc)).total_seconds())
            if delay > 0:
                await asyncio.sleep(delay)
            await self.execute_delayed_task(task_id)
        except asyncio.CancelledError:
            return
        finally:
            if self._delay_handles.get(task_id) is asyncio.current_task():
                self._delay_handles.pop(task_id, None)

    async def execute_delayed_task(self, task_id: str) -> dict[str, Any]:
        """Idempotently execute a due persistent delayed task with version & ownership checks."""
        task = self.store.get_delayed_task(task_id)
        if not task or task["status"] != "pending":
            return {"task_id": task_id, "status": "skipped", "reason": "not_pending"}
        async with self._rule_lock(task["automation_id"]):
            return await self._execute_delayed_task_locked(task_id)

    async def _execute_delayed_task_locked(self, task_id: str) -> dict[str, Any]:
        task = self.store.get_delayed_task(task_id)
        if not task or task["status"] != "pending":
            return {"task_id": task_id, "status": "skipped", "reason": "not_pending"}

        rule = self.store.get_rule(task["automation_id"])
        if not rule or not rule.get("enabled"):
            self.store.mark_task_status(task_id, "cancelled", cancel_reason="规则已禁用或删除")
            emit("automation.finished", task["automation_id"], automation_id=task["automation_id"], status="cancelled")
            return {"task_id": task_id, "status": "cancelled", "reason": "rule_disabled"}

        if int(rule.get("version") or 1) != int(task["execution_version"]):
            self.store.mark_task_status(task_id, "cancelled", cancel_reason="规则已更新，旧版本任务作废")
            emit("automation.finished", task["automation_id"], automation_id=task["automation_id"], status="cancelled")
            return {"task_id": task_id, "status": "cancelled", "reason": "version_mismatch"}

        # Atomic claim so duplicate timers cannot double-execute
        if not self.store.claim_pending_task_for_run(task_id):
            return {"task_id": task_id, "status": "skipped", "reason": "already_claimed"}

        aid = rule["automation_id"]
        name = rule["name"]
        rk = task.get("resource_key")
        policy = rule.get("execution_policy") or {}

        scheduled_owners = (task.get("action") or {}).get("scheduled_owners") or {}
        # A manual setting made before scheduling is not a mid-countdown override.
        # A guarded follow-up still has to belong to this exact execution.
        if rk and policy.get("respect_manual_override", True):
            owner = self.store.get_ownership(rk)
            if owner and owner.get("owner_type") == "manual" and owner != scheduled_owners.get(rk):
                self.store.mark_task_status(task_id, "cancelled", cancel_reason="已被用户手动覆盖")
                self.store.settle_delays(task["execution_id"])
                emit("automation.finished", aid, automation_id=aid, status="cancelled")
                self.store.add_log(
                    automation_id=aid,
                    automation_name=name,
                    execution_id=task["execution_id"],
                    device_id=task["device_id"],
                    phase="delay_fire",
                    status="cancelled",
                    summary=f"延时任务 {task_id} 到期，但 {rk} 已被用户手动操作覆盖，取消自动关闭",
                    detail={"code": "manual_override", "source": "delay", "resource_key": rk},
                )
                return {"task_id": task_id, "status": "cancelled", "reason": "manual_override"}

        follow_actions = (task.get("action") or {}).get("actions") or []
        emit("automation.started", aid, automation_id=aid, status="running", action="delay_fire")
        ctx = {
            "rule": rule,
            "execution_id": task["execution_id"],
            "execution_version": task["execution_version"],
            "delayed": True, "source": "delay", "scheduled_owners": scheduled_owners,
            "stamps": {k: self.fences.changes[k] for k in action_keys(follow_actions)},
            "owned_resources": [],
            "had_failure": False,
            "had_delay": False,
            "now_local": self._local_now(),
            "now_mono": time.monotonic(),
        }
        try:
            with control_context("delay", automation_id=aid, execution_id=task["execution_id"], task_id=task_id):
                await self._run_action_list(follow_actions, ctx)
            final_st = "failed" if ctx["had_failure"] else ("cancelled" if ctx.get("skipped") else "completed")
            self.store.mark_task_status(task_id, final_st)
            self.store.settle_delays(task["execution_id"])
            self._report_result(ctx, final_st)
            self.store.add_log(
                automation_id=aid,
                automation_name=name,
                execution_id=task["execution_id"],
                device_id=task["device_id"],
                phase="delay_fire",
                status="ok" if final_st == "completed" else final_st,
                summary={"completed":"延时动作执行完成", "failed":"延时执行失败", "cancelled":"延时动作未执行"}[final_st],
            )
            return {"task_id": task_id, "status": final_st}
        except Exception as exc:
            self.store.mark_task_status(task_id, "failed", cancel_reason=type(exc).__name__)
            self.store.settle_delays(task["execution_id"])
            self.store.add_log(automation_id=aid, automation_name=name, execution_id=task["execution_id"],
                               phase="delay_fire", status="failed", summary="延时执行异常：" + type(exc).__name__,
                               detail={"version": task["execution_version"], "source": "delay", "code": "failed"})
            self._report_result(ctx, "failed")
            return {"task_id": task_id, "status": "failed", "error": str(exc)}

    def cancel_delayed_task(self, task_id: str, reason: str = "手动取消") -> bool:
        if not self.store.cancel_delayed_task(task_id, reason):
            return False
        task = self.store.get_delayed_task(task_id)
        if task:
            self.store.settle_delays(task["execution_id"])
        handle = self._delay_handles.pop(task_id, None)
        if handle and not handle.done():
            handle.cancel()
        return True

    def cancel_tasks_for_automation(self, automation_id: str, reason: str = "任务取消") -> list[dict[str, Any]]:
        cancelled = self.store.cancel_tasks_for_automation(automation_id, reason)
        for eid in {t["execution_id"] for t in cancelled}:
            self.store.settle_delays(eid)
        # Store invalidation can have atomically cancelled pending tasks already.
        for tid in list(self._delay_handles):
            task = self.store.get_delayed_task(tid)
            if task and (task["automation_id"] != automation_id or task["status"] != "cancelled"):
                continue
            h = self._delay_handles.pop(tid, None)
            if h and not h.done():
                h.cancel()
        return cancelled

    def extend_delayed_task(self, task_id: str, extend_seconds: int) -> dict[str, Any] | None:
        updated = self.store.extend_delayed_task(task_id, extend_seconds)
        if updated:
            self._arm_delay_timer(updated)
        return updated

    def reset_delayed_task(self, task_id: str, delay_seconds: int) -> dict[str, Any] | None:
        updated = self.store.reset_delayed_task(task_id, delay_seconds)
        if updated:
            self._arm_delay_timer(updated)
        return updated

    def _retire_task(self, task, status, reason):
        aid = task["automation_id"]
        self.store.mark_task_status(task["task_id"], status, cancel_reason=reason)
        self.store.settle_delays(task["execution_id"])
        self.store.add_log(automation_id=aid, automation_name=(self.store.get_rule(aid) or {}).get("name", aid),
                           execution_id=task["execution_id"], device_id=task["device_id"],
                           phase="delay_fire", status=status, summary=reason,
                           detail={"version": task["execution_version"], "source": "restart",
                                   "code": "stale_task", "task_id": task["task_id"]})

    def recover_pending_tasks(self, *, now_utc: datetime | None = None) -> dict[str, int]:
        """Restore valid unexpired pending delayed tasks and finalize orphaned running executions after restart."""
        now = now_utc or datetime.now(timezone.utc)
        for row in self.store.retire_stale_owners():
            self.store.add_log(automation_id=row["automation_id"], automation_name=row["name"] or "历史规则",
                               execution_id=row["execution_id"], phase="ownership", status="cancelled",
                               summary="服务重启，历史控制依据已失效；未发送恢复指令",
                               detail={"code": "stale_task", "resource_key": row["resource_key"],
                                       "version": row["execution_version"], "source": "restart"})
        self.store.finalize_stale_running_executions("服务重启导致执行中断")
        for task in self.store.list_delayed_tasks(status="running", limit=-1):
            self._retire_task(task, "failed", "上次执行中断，结果未知，不重发指令")
        pending = self.store.list_delayed_tasks(status="pending", limit=-1)
        recovered = 0
        expired = 0
        cancelled = 0
        for task in pending:
            rule = self.store.get_rule(task["automation_id"])
            if not rule or not rule.get("enabled") or int(rule.get("version") or 1) != int(task["execution_version"]):
                self._retire_task(task, "cancelled", "重启恢复时规则已变更或禁用")
                cancelled += 1
                continue
            sched_dt = datetime.fromisoformat(task["scheduled_at"])
            age_past = (now - sched_dt).total_seconds()
            if age_past > 0:
                self._retire_task(task, "expired", "服务离线期间任务已过期")
                expired += 1
                continue
            self._arm_delay_timer(task)
            recovered += 1
        if hasattr(self.store, "prune_old_records"):
            try:
                self.store.prune_old_records()
            except Exception as exc:
                logger.debug("automation log prune skipped: %s", type(exc).__name__)
        logger.info("automation recovery: recovered=%d expired=%d cancelled=%d", recovered, expired, cancelled)
        return {"recovered": recovered, "expired": expired, "cancelled": cancelled}

    # --- Subscribed Device Monitor & Time Trigger Loop ---

    def _subscribed_devices(self) -> set[str]:
        devs: set[str] = set()
        for rule in self.store.list_rules(enabled_only=True):
            for trig in rule.get("triggers") or []:
                if trig.get("device_id"):
                    devs.add(str(trig["device_id"]))
            ec = rule.get("exit_conditions")
            if ec and ec.get("enabled"):
                for trig in ec.get("triggers") or []:
                    if trig.get("device_id"):
                        devs.add(str(trig["device_id"]))
        return devs

    async def tick_time_triggers(self, now_local: datetime | None = None) -> None:
        local_dt = self._local_now(now_local)
        minute_key = local_dt.strftime("%Y-%m-%d %H:%M")
        if minute_key == self._last_minute_tick:
            return
        self._last_minute_tick = minute_key
        hhmm = local_dt.strftime("%H:%M")
        iso_day = local_dt.isoweekday()

        for rule in self.store.list_rules(enabled_only=True):
            for trig in rule.get("triggers") or []:
                if trig.get("type") not in ("time", "schedule"):
                    continue
                if trig.get("at_time") != hhmm:
                    continue
                wd = trig.get("weekdays")
                if wd and iso_day not in wd:
                    continue
                await self.trigger_rule(
                    rule,
                    trigger_device="clock",
                    trigger_state={"time": hhmm, "weekday": iso_day},
                    trigger_reason=f"定时触发 ({hhmm})",
                    now_local=local_dt,
                )
                break

    async def run_loop(self, main_module: Any) -> None:
        """Main background loop: recovers delayed tasks, watches subscribed devices, ticks time triggers."""
        self.bind_main(main_module)
        self._running = True
        self.recover_pending_tasks()
        last_cloud_poll = 0.0
        try:
            while self._running:
                try:
                    await self.tick_time_triggers()
                    subscribed = self._subscribed_devices()
                    now_m = time.monotonic()
                    poll_cloud = (now_m - last_cloud_poll) >= 15.0
                    if poll_cloud:
                        last_cloud_poll = now_m
                    for did in subscribed:
                        if is_lock_device_id(did):
                            continue
                        if not is_lan_device(did) and not poll_cloud:
                            continue
                        st = await read_device_state(did, main_module, force=False, timeout=5.0)
                        await self.on_device_state_event(did, st, source="poll")
                except Exception as exc:
                    logger.debug("automation loop iteration warning: %s", exc)
                await asyncio.sleep(3.0)
        except asyncio.CancelledError:
            self._running = False
            for h in list(self._delay_handles.values()):
                if not h.done():
                    h.cancel()
            self._delay_handles.clear()
            raise


    # --- Strictly Read-Only Dry-Run Simulation (Never sends write commands) ---

    async def simulate_rule(
        self,
        rule: dict[str, Any],
        *,
        now_local: datetime | None = None,
    ) -> dict[str, Any]:
        """Evaluate triggers, conditions, and planned actions against real states WITHOUT writing to any device."""
        local_dt = self._local_now(now_local)
        mono = time.monotonic()

        # Collect all referenced device IDs from triggers, conditions, and actions
        dev_ids: set[str] = set()
        for t in rule.get("triggers") or []:
            if t.get("device_id"):
                dev_ids.add(str(t["device_id"]))

        def _walk_cond(node: dict[str, Any] | None) -> None:
            if not isinstance(node, dict):
                return
            if node.get("device_id"):
                dev_ids.add(str(node["device_id"]))
            for ch in node.get("children") or []:
                _walk_cond(ch)

        def _walk_acts(acts: list[dict[str, Any]] | None) -> None:
            for a in acts or []:
                if a.get("device_id"):
                    dev_ids.add(str(a["device_id"]))
                _walk_cond(a.get("condition"))
                _walk_acts(a.get("then_actions"))
                _walk_acts(a.get("else_actions"))
                _walk_acts(a.get("actions"))

        _walk_cond(rule.get("conditions"))
        _walk_acts(rule.get("actions"))

        snapshots: dict[str, dict[str, Any]] = {}
        for did in sorted(dev_ids):
            if self._main is not None:
                try:
                    st = await read_device_state(did, self._main, force=True)
                    snapshots[did] = st if isinstance(st, dict) else {"online": False}
                    continue
                except Exception as fallback_error:
                    logger.debug("simulation read; using cached state: %s", type(fallback_error).__name__)
            snapshots[did] = dict(self._device_states.get(did) or {"online": False})

        # Evaluate triggers against current real state
        trigger_evals: list[dict[str, Any]] = []
        any_trig = False
        for t in rule.get("triggers") or []:
            ttype = t.get("type")
            if ttype in ("time", "schedule"):
                at_t = t.get("at_time") or ""
                now_hm = local_dt.strftime("%H:%M")
                wd = t.get("weekdays")
                ok = (at_t == now_hm) and (not wd or local_dt.isoweekday() in wd)
                trigger_evals.append({"type": ttype, "matched": ok, "detail": f"计划时间 {at_t}，当前 {now_hm}"})
                if ok:
                    any_trig = True
            elif ttype == "device_event":
                did = str(t.get("device_id") or "")
                ev_type = str(t.get("event_type") or "")
                st = snapshots.get(did) or {"online": False}
                ok = str(st.get("last_event_type") or "") == ev_type
                trigger_evals.append({
                    "type": ttype,
                    "device_id": did,
                    "matched": ok,
                    "detail": f"{did} 离散事件 {ev_type}（最近事件={st.get('last_event_type') or '无'}）",
                })
                if ok:
                    any_trig = True
            else:
                did = str(t.get("device_id") or "")
                st = snapshots.get(did) or {"online": False}
                ok = bool(st.get("online")) and trigger_matches(t, st)
                trigger_evals.append({
                    "type": ttype,
                    "device_id": did,
                    "matched": ok,
                    "detail": f"{did}.{t.get('property')} 当前={st.get(t.get('property') or '')}，在线={'是' if st.get('online') else '否'}",
                })
                if ok:
                    any_trig = True

        # Evaluate additional conditions
        cond_ok, cond_trace = evaluate_condition(
            rule.get("conditions"),
            states=snapshots,
            now_local=local_dt,
            state_since=self._state_since,
            now_mono=mono,
        )

        # Build dry-run planned actions preview (never sends commands!)
        planned_steps: list[dict[str, Any]] = []

        def _plan_acts(acts: list[dict[str, Any]] | None) -> None:
            for a in acts or []:
                at = a.get("type")
                if at == "condition":
                    bok, btr = evaluate_condition(a.get("condition"), states=snapshots, now_local=local_dt, now_mono=mono)
                    planned_steps.append({"type": "condition", "summary": f"条件分支 {'成立(IF)' if bok else '不成立(ELSE)'}：{btr}"})
                    _plan_acts(a.get("then_actions") if bok else a.get("else_actions"))
                elif at == "delay":
                    planned_steps.append({"type": "delay", "summary": f"延时等待 {a.get('delay_seconds')} 秒后执行后续动作（服务端持久化）"})
                    _plan_acts(a.get("then_actions"))
                elif at == "parallel":
                    sub_names = [f"{s.get('device_id')}.{s.get('property') or s.get('type')}" for s in (a.get("actions") or [])]
                    planned_steps.append({"type": "parallel", "summary": f"并行执行：{', '.join(sub_names)}"})
                elif at == "notify":
                    planned_steps.append({"type": "notify", "summary": f"发送飞书通知：{a.get('title') or rule.get('name')}"})
                elif at == "execute_scene":
                    planned_steps.append({"type": "execute_scene", "summary": f"执行智能场景：{a.get('scene_id')}"})
                else:
                    did = a.get("device_id")
                    st = snapshots.get(str(did)) or {}
                    offline_note = "（当前离线，实际执行将按离线策略处理）" if st.get("online") is False else ""
                    planned_steps.append({
                        "type": at,
                        "device_id": did,
                        "summary": f"拟执行 {did}.{a.get('property') or at} -> {a.get('value')}{offline_note}",
                    })

        _plan_acts(rule.get("actions"))
        validation = validate_rule_integrity(rule, existing_rules=self.store.list_rules())

        return {
            "simulated": True,
            "dry_run": True,
            "automation_id": rule.get("automation_id"),
            "name": rule.get("name"),
            "evaluated_at": local_dt.isoformat(),
            "timezone": (os.getenv("SMARTHOME_TIMEZONE") or os.getenv("GREE_TIMEZONE", "Asia/Shanghai")),
            "triggers_matched": any_trig,
            "trigger_details": trigger_evals,
            "conditions_matched": cond_ok,
            "condition_trace": cond_trace,
            "would_execute": bool(any_trig and cond_ok),
            "planned_steps": planned_steps,
            "device_snapshots": snapshots,
            "validation": validation,
            "note": "模拟执行仅读取实时设备状态并推演结果，未向任何设备发送控制指令。",
        }

    def rule_diagnostics(self, rule: dict[str, Any]) -> dict[str, Any]:
        """Build user-friendly runtime diagnostics for a single automation rule (read-only)."""
        aid = rule["automation_id"]
        logs = self.store.query_logs(automation_id=aid, limit=30)
        pending = self.store.list_delayed_tasks(automation_id=aid, status="pending", limit=20)
        all_owners = {row["resource_key"]: row for row in self.store.list_ownership()}
        keys = sorted(set(
            list(action_keys(rule.get("actions") or []))
            + list(action_keys((rule.get("exit_conditions") or {}).get("actions") or []))
        ))

        owned_resources: list[dict[str, Any]] = []
        manual_takeover = False
        is_owned_by_rule = False
        other_owned = False
        for key in keys:
            rec = all_owners.get(key)
            label = owner_label(rec, aid)
            if label == "automation" and rec and rec.get("execution_version") == rule.get("version"):
                is_owned_by_rule = True
            elif label == "manual":
                manual_takeover = True
            elif label == "other":
                other_owned = True
            owned_resources.append({
                "resource_key": key,
                "owner_status": label,
                "owner_type": rec.get("owner_type") if rec else "none",
                "execution_version": rec.get("execution_version") if rec else None,
                "updated_at": rec.get("updated_at") if rec else None,
            })

        last_triggered_at = rule.get("last_triggered_at")
        last_result = rule.get("last_status") or "idle"
        log_summary = summarize_latest_logs(logs)
        last_exited_at = log_summary["last_exited_at"]
        last_result_text = log_summary["last_result_text"]
        skip_reason = log_summary["skip_reason"]
        restore_failure_reason = log_summary["restore_failure_reason"]

        # Summarize latest known trigger device state in plain Chinese
        _friendly_names = {
            "opple": "欧普照明",
            "aupu": "奥普浴霸",
            "water-heater": "海尔热水器",
            "purifier": "净水机",
            "tv": "海信电视",
            "ezviz:cam-living": "客厅摄像头",
            "ezviz:cam-bedroom": "卧室摄像头",
        }
        trig_devices = []
        for t in (rule.get("triggers") or []):
            did = t.get("device_id")
            if did and did not in trig_devices:
                trig_devices.append(did)
        latest_device_state: dict[str, Any] = {}
        state_parts: list[str] = []
        for did in trig_devices:
            st = self._device_states.get(did)
            if isinstance(st, dict) and st:
                label = str(st.get("name") or _friendly_names.get(did) or did)
                latest_device_state[did] = {
                    k: v for k, v in st.items() if k in ("online", "power", "mode", "mode_name", "privacy_mask")
                }
                if st.get("online") is False:
                    state_parts.append(f"{label}: 离线")
                elif "mode_name" in st and st.get("mode_name"):
                    state_parts.append(f"{label}: {st['mode_name']}")
                elif "power" in st and isinstance(st.get("power"), bool):
                    state_parts.append(f"{label}: {'已开启' if st['power'] else '已关闭'}")

        if is_owned_by_rule:
            ownership_status = "automation"
            ownership_text = "本场景联动控制中"
        elif manual_takeover:
            ownership_status = "manual"
            ownership_text = "您已手动接管（保持手动状态）"
        elif other_owned:
            ownership_status = "other"
            ownership_text = "当前由其他场景控制"
        else:
            ownership_status = "none"
            ownership_text = "当前未处于联动控制中"

        return {
            "last_triggered_at": last_triggered_at,
            "last_exited_at": last_exited_at,
            "is_active_linkage": bool(is_owned_by_rule or pending),
            "ownership_status": ownership_status,
            "ownership_text": ownership_text,
            "owned_resources": owned_resources,
            "latest_device_state": latest_device_state,
            "latest_device_state_text": "；".join(state_parts) if state_parts else "等待设备状态上报",
            "last_result": last_result,
            "last_result_text": last_result_text or "暂无执行记录",
            "skip_reason": skip_reason,
            "restore_failure_reason": restore_failure_reason,
            "manual_takeover": manual_takeover,
            "manual_takeover_text": "已手动接管，自动恢复已暂停" if manual_takeover else "未手动接管",
        }


automation_engine = AutomationEngine()
