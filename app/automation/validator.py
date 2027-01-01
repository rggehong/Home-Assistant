"""Static integrity, multi-time-window overlap, 5-tier conflict & smart merge analyzer."""
from __future__ import annotations

import copy
import json
import math
import uuid
from dataclasses import dataclass
from itertools import count
from typing import Any

from pydantic import ValidationError

from app.automation.capabilities import is_lock_device_id, lock_supports_door_sensor
from app.automation.device_hub import resource_key_for
from app.automation.models import AutomationRuleCreate
from app.automation.semantics import humanize_device_name, humanize_property_name

WEEK_MINUTES = 7 * 1440  # 10080


def _hhmm_to_min(hhmm: str) -> int:
    h, m = str(hhmm or "00:00").strip().split(":", 1)
    return int(h) * 60 + int(m)


def _collect_leaves(node: dict[str, Any] | None, out: list[dict[str, Any]], *, and_only: bool = False) -> None:
    if not isinstance(node, dict):
        return
    op = str(node.get("operator") or "AND").upper()
    if op in ("AND", "OR", "NOT"):
        if and_only and op != "AND":
            return
        for ch in node.get("children") or []:
            _collect_leaves(ch, out, and_only=and_only)
        return
    out.append(node)


def extract_rule_time_windows(rule: dict[str, Any]) -> list[dict[str, Any]] | None:
    """Extract normalized enabled+disabled time windows from a rule's conditions.

    Returns ``None`` if the rule has NO TIME_RANGE restriction (24h unrestricted).
    Returns ``[]`` if a TIME_RANGE exists but all windows are disabled.
    """
    leaves: list[dict[str, Any]] = []
    _collect_leaves(rule.get("conditions"), leaves)
    tr_nodes = [n for n in leaves if str(n.get("operator") or "").upper() == "TIME_RANGE"]
    if not tr_nodes:
        return None
    windows: list[dict[str, Any]] = []
    for tr in tr_nodes:
        raw_ws = tr.get("time_windows")
        if isinstance(raw_ws, list) and len(raw_ws) > 0:
            for w in raw_ws:
                if isinstance(w, dict):
                    windows.append({
                        "id": w.get("id") or uuid.uuid4().hex[:8],
                        "name": w.get("name") or "生效时段",
                        "enabled": bool(w.get("enabled", True)),
                        "start_time": str(w.get("start_time") or "00:00"),
                        "end_time": str(w.get("end_time") or "23:59"),
                        "weekdays": sorted({int(d) for d in (w.get("weekdays") or [1, 2, 3, 4, 5, 6, 7]) if 1 <= int(d) <= 7}),
                        "date_start": w.get("date_start"),
                        "date_end": w.get("date_end"),
                    })
        else:
            windows.append({
                "id": uuid.uuid4().hex[:8],
                "name": "默认时段",
                "enabled": True,
                "start_time": str(tr.get("start_time") or "00:00"),
                "end_time": str(tr.get("end_time") or "23:59"),
                "weekdays": sorted({int(d) for d in (tr.get("weekdays") or [1, 2, 3, 4, 5, 6, 7]) if 1 <= int(d) <= 7}),
                "date_start": tr.get("date_start"),
                "date_end": tr.get("date_end"),
            })
    return windows


def project_window_to_week_intervals(
    w: dict[str, Any],
    *,
    spillover_minutes: int = 0,
) -> list[tuple[int, int]]:
    """Project a time window onto half-open [start, end) intervals in [0, 10080) week-minutes."""
    if not w.get("enabled", True):
        return []
    st = _hhmm_to_min(w.get("start_time") or "00:00")
    et = _hhmm_to_min(w.get("end_time") or "00:00")
    days = w.get("weekdays") or [1, 2, 3, 4, 5, 6, 7]
    if not days:
        days = [1, 2, 3, 4, 5, 6, 7]

    intervals: list[tuple[int, int]] = []
    if st == et:
        # 24h all-day window on allowed days
        for d in days:
            base = (int(d) - 1) * 1440
            intervals.append((base, base + 1440))
    else:
        dur = (et - st) if et > st else (1440 - st + et)
        total_dur = min(1440, dur + max(0, int(spillover_minutes)))
        for d in days:
            base = (int(d) - 1) * 1440 + st
            end = base + total_dur
            if end <= WEEK_MINUTES:
                intervals.append((base, end))
            else:
                intervals.append((base, WEEK_MINUTES))
                intervals.append((0, end - WEEK_MINUTES))
    return intervals


def _intervals_overlap(a: list[tuple[int, int]], b: list[tuple[int, int]]) -> bool:
    for s1, e1 in a:
        for s2, e2 in b:
            if s1 < e2 and s2 < e1:
                return True
    return False


def _intervals_contain(outer: list[tuple[int, int]], inner: list[tuple[int, int]]) -> bool:
    if not inner:
        return False
    for s2, e2 in inner:
        if not any(s1 <= s2 and e2 <= e1 for s1, e1 in outer):
            return False
    return True


def _max_delay_minutes(rule: dict[str, Any]) -> int:
    max_sec = 0

    def _walk(acts: list[dict[str, Any]] | None) -> None:
        nonlocal max_sec
        for a in acts or []:
            if not isinstance(a, dict):
                continue
            if a.get("type") == "delay":
                max_sec = max(max_sec, int(a.get("delay_seconds") or 0))
            _walk(a.get("then_actions"))
            _walk(a.get("else_actions"))
            _walk(a.get("actions"))

    _walk(rule.get("actions"))
    return math.ceil(max_sec / 60) if max_sec > 0 else 0


def _rule_week_intervals(rule: dict[str, Any], *, include_spillover: bool = False) -> list[tuple[int, int]]:
    ws = extract_rule_time_windows(rule)
    if ws is None:
        return [(0, WEEK_MINUTES)]
    spill = _max_delay_minutes(rule) if include_spillover else 0
    out: list[tuple[int, int]] = []
    for w in ws:
        out.extend(project_window_to_week_intervals(w, spillover_minutes=spill))
    return out


def _collect_action_targets(actions: list[dict[str, Any]] | None, out: list[tuple[str, str, Any, str]]) -> None:
    for act in actions or []:
        if not isinstance(act, dict):
            continue
        atype = str(act.get("type") or "")
        dev = str(act.get("device_id") or "")
        prop = resource_key_for(dev, act.get("property"), atype)[len(dev) + 1:]
        val = True if atype == "device_on" else (False if atype == "device_off" else act.get("value"))
        if dev and atype in ("device_on", "device_off", "device_set_mode", "device_set_value"):
            out.append((dev, prop, val, atype))
        if atype in ("delay", "condition", "wait_until", "action_group", "parallel"):
            _collect_action_targets(act.get("then_actions"), out)
            _collect_action_targets(act.get("else_actions"), out)
            _collect_action_targets(act.get("actions"), out)


def _check_parallel_conflicts(actions: list[dict[str, Any]] | None, errors: list[dict[str, str]],
                              path: str = "actions") -> None:
    for idx, act in enumerate(actions or []):
        if not isinstance(act, dict):
            continue
        if act.get("type") == "parallel":
            sub = act.get("actions") or []
            if len(sub) > 4:
                errors.append({"field": f"{path}[{idx}]", "message": "并行组最多执行四个动作，请拆分后再保存。"})
            seen: set[str] = set()
            for s in sub:
                did = str(s.get("device_id") or "")
                if did and did in seen:
                    errors.append({
                        "field": f"{path}[{idx}]",
                        "message": f"并行执行组内不能对同一设备 ({did}) 同时下发多个冲突动作",
                    })
                if did:
                    seen.add(did)
        for key in ("then_actions", "else_actions", "actions"):
            if isinstance(act.get(key), list):
                _check_parallel_conflicts(act[key], errors, f"{path}[{idx}].{key}")


def _canonical_without_ids(obj: Any) -> Any:
    if isinstance(obj, list):
        return [_canonical_without_ids(x) for x in obj]
    if isinstance(obj, dict):
        # An ID in command params or in a target value is not an editor node ID.
        return {k: v if k in ("params", "value") else _canonical_without_ids(v)
                for k, v in sorted(obj.items()) if k != "id"}
    return obj


def _strip_time_conditions(cond: dict[str, Any] | None) -> Any:
    if not isinstance(cond, dict):
        return None
    op = str(cond.get("operator") or "AND").upper()
    if op == "TIME_RANGE":
        return None
    if op in ("AND", "OR", "NOT"):
        kids = []
        for ch in cond.get("children") or []:
            cleaned = _strip_time_conditions(ch)
            if cleaned is not None:
                kids.append(cleaned)
        if not kids:
            return None
        return {"operator": op, "children": kids}
    return _canonical_without_ids(cond)


def _logic_signature(rule: dict[str, Any]) -> dict[str, Any]:
    """Build canonical logic signature across all 10 merge-equivalence dimensions (excluding time windows)."""
    return {
        "triggers": _canonical_without_ids(rule.get("triggers") or []),
        "non_time_conditions": _strip_time_conditions(rule.get("conditions")),
        "actions": _canonical_without_ids(rule.get("actions") or []),
        "exit_conditions": _canonical_without_ids(rule.get("exit_conditions")),
        "execution_policy": _canonical_without_ids(rule.get("execution_policy") or {}),
        "priority": int(rule.get("priority", 50)),
        "enabled": rule.get("enabled", True),
    }


def rules_are_merge_equivalent(a: dict[str, Any], b: dict[str, Any]) -> tuple[bool, list[str]]:
    """Check whether two rules are logically identical except for their time windows."""
    sa, sb = _logic_signature(a), _logic_signature(b)
    diffs: list[str] = []
    labels = {
        "triggers": "触发设备或触发条件不同",
        "non_time_conditions": "非时间类附加条件不同",
        "actions": "执行动作、参数或延时不同",
        "exit_conditions": "退出恢复策略不同",
        "execution_policy": "冷却时间/重试/手动优先策略不同",
        "priority": "规则优先级不同",
        "enabled": "启用状态不同，合并可能意外启用已停用的时段",
    }
    for k, label in labels.items():
        if json.dumps(sa[k], sort_keys=True, ensure_ascii=False) != json.dumps(sb[k], sort_keys=True, ensure_ascii=False):
            diffs.append(label)
    return len(diffs) == 0, diffs


def analyze_intra_rule_windows(windows: list[dict[str, Any]]) -> list[str]:
    """Detect duplicate, contained, or overlapping enabled time windows inside one rule."""
    warnings: list[str] = []
    enabled = [w for w in windows if w.get("enabled", True)]
    if windows and not enabled:
        warnings.append("所有生效时间段均已停用，该规则当前不会触发")
        return warnings
    for i in range(len(enabled)):
        wi = enabled[i]
        iv_i = project_window_to_week_intervals(wi)
        for j in range(i + 1, len(enabled)):
            wj = enabled[j]
            iv_j = project_window_to_week_intervals(wj)
            ni = wi.get("name") or f"时段{i+1}"
            nj = wj.get("name") or f"时段{j+1}"
            if iv_i == iv_j:
                warnings.append(f"时间段「{ni}」与「{nj}」完全重复（同事件仅会触发一次）")
            elif _intervals_contain(iv_i, iv_j):
                warnings.append(f"时间段「{ni}」已包含「{nj}」（同事件仅会触发一次）")
            elif _intervals_contain(iv_j, iv_i):
                warnings.append(f"时间段「{nj}」已包含「{ni}」（同事件仅会触发一次）")
            elif _intervals_overlap(iv_i, iv_j):
                warnings.append(f"时间段「{ni}」与「{nj}」存在重叠（重叠期内同一设备事件仅触发一次）")
    return warnings


def analyze_rule_relationships(rules: list[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    """Classify cross-rule relationships into 5 tiers:
    non_interfering | merge_suggested | duplicate | potential_conflict | hard_conflict
    """
    out: dict[str, list[dict[str, Any]]] = {}
    enabled_rules = [r for r in rules if r.get("enabled")]

    for i, r1 in enumerate(enabled_rules):
        id1 = r1["automation_id"]
        t1: list[tuple[str, str, Any, str]] = []
        _collect_action_targets(r1.get("actions"), t1)
        trig1 = {str(t.get("device_id") or "") for t in (r1.get("triggers") or []) if t.get("device_id")}
        act_devs1 = {d for d, _, _, _ in t1}
        iv1_strict = _rule_week_intervals(r1, include_spillover=False)
        iv1_spill = _rule_week_intervals(r1, include_spillover=True)

        for j, r2 in enumerate(enabled_rules):
            if i == j:
                continue
            id2 = r2["automation_id"]
            name2 = r2.get("name") or id2
            t2: list[tuple[str, str, Any, str]] = []
            _collect_action_targets(r2.get("actions"), t2)
            trig2 = {str(t.get("device_id") or "") for t in (r2.get("triggers") or []) if t.get("device_id")}
            act_devs2 = {d for d, _, _, _ in t2}

            # Mutual trigger cycle check
            if (act_devs1 & trig2) and (act_devs2 & trig1):
                out.setdefault(id1, []).append({
                    "type": "hard_conflict",
                    "severity": "error",
                    "other_id": id2,
                    "other_name": name2,
                    "message": f"与「{name2}」存在互为触发循环风险（引擎已开启循环深度保护）",
                })
                continue

            # Shared target device+property
            shared_props: list[tuple[str, str, bool]] = []
            for d1, p1, v1, _ in t1:
                for d2, p2, v2, _ in t2:
                    if d1 == d2 and p1 == p2:
                        shared_props.append((d1, p1, v1 != v2))
            if not shared_props:
                continue

            iv2_strict = _rule_week_intervals(r2, include_spillover=False)
            iv2_spill = _rule_week_intervals(r2, include_spillover=True)
            strict_overlap = _intervals_overlap(iv1_strict, iv2_strict)
            spill_overlap = _intervals_overlap(iv1_spill, iv2_strict) or _intervals_overlap(iv1_strict, iv2_spill)

            equiv, _ = rules_are_merge_equivalent(r1, r2)
            dev_prop_label = f"{humanize_device_name(shared_props[0][0])}的{humanize_property_name(shared_props[0][0], shared_props[0][1])}"
            has_contradictory_val = any(diff for _, _, diff in shared_props)

            if equiv:
                if strict_overlap:
                    out.setdefault(id1, []).append({
                        "type": "duplicate",
                        "severity": "warning",
                        "other_id": id2,
                        "other_name": name2,
                        "mergeable": True,
                        "message": f"与「{name2}」做的事情完全相同且生效时间重叠，建议合并为一条场景以免重复执行",
                    })
                else:
                    out.setdefault(id1, []).append({
                        "type": "merge_suggested",
                        "severity": "info",
                        "other_id": id2,
                        "other_name": name2,
                        "mergeable": True,
                        "message": f"与「{name2}」逻辑一致但生效时间不同，建议合并为一条多时段场景方便管理",
                    })
            elif not strict_overlap and not spill_overlap:
                out.setdefault(id1, []).append({
                    "type": "non_interfering",
                    "severity": "info",
                    "other_id": id2,
                    "other_name": name2,
                    "message": f"与「{name2}」都会控制{dev_prop_label}，但生效时间互不重叠，目前不会同时触发",
                })
            elif strict_overlap and has_contradictory_val:
                out.setdefault(id1, []).append({
                    "type": "hard_conflict",
                    "severity": "error",
                    "other_id": id2,
                    "other_name": name2,
                    "message": f"与「{name2}」在同一时段内可能对{dev_prop_label}执行相反操作，请检查生效时间或优先级",
                })
            else:
                reason = "延时关闭动作可能跨时段影响对方" if (spill_overlap and not strict_overlap) else "生效时间存在重叠"
                out.setdefault(id1, []).append({
                    "type": "potential_conflict",
                    "severity": "warning",
                    "other_id": id2,
                    "other_name": name2,
                    "message": f"与「{name2}」都会控制{dev_prop_label}，且{reason}（将按优先级与手动优先协调）",
                })

    return out


@dataclass
class _ControlPoint:
    order: int
    field: str
    branches: dict[str, str]
    delayed_by: str | None
    parallel: dict[str, int]
    exiting: bool

    def may_precede(self, restore: _ControlPoint) -> bool:
        if self.exiting and not restore.exiting:
            return False
        # The two sides of a single IF or wait can never run together.
        if any(restore.branches.get(k, side) != side for k, side in self.branches.items()):
            return False
        if self.order < restore.order:
            return True
        # A delay registers work rather than blocking the next action. There
        # is also no guaranteed ordering between children of a parallel group.
        if restore.delayed_by and self.delayed_by != restore.delayed_by:
            return True
        return any(self.parallel.get(k, i) != i for k, i in restore.parallel.items())


VALID_LOCK_EVENT_TYPES: frozenset[str] = frozenset(
    {
        "unlocked_outside",
        "unlocked_inside",
        "doorbell_ring",
        "human_wandering",
        "alarm",
        "low_battery",
        "offline",
        "door_open_too_long",
        "locked",
        "lock.unlocked",
        "lock.locked",
        "lock.doorbell_ring",
        "lock.wandering",
        "lock.alarm",
        "lock.battery_low",
        "lock.door_open_too_long",
        "lock.offline",
    }
)


def _has_lock_trigger(rule: dict[str, Any]) -> bool:
    for trig in rule.get("triggers") or []:
        if isinstance(trig, dict) and is_lock_device_id(trig.get("device_id")):
            return True
    exit_cfg = rule.get("exit_conditions") or {}
    if isinstance(exit_cfg, dict):
        for trig in exit_cfg.get("triggers") or []:
            if isinstance(trig, dict) and is_lock_device_id(trig.get("device_id")):
                return True
    return False


def _scan_forbidden_lock_actions(
    actions: list[dict[str, Any]] | None,
    errors: list[dict[str, str]],
    path: str,
    *,
    has_lock_trigger: bool = False,
) -> None:
    for idx, act in enumerate(actions or []):
        if not isinstance(act, dict):
            continue
        field = f"{path}[{idx}]"
        did = str(act.get("device_id") or "").strip()
        atype = str(act.get("type") or "").strip().lower()
        prop = str(act.get("property") or "").strip().lower()
        val = act.get("value")

        if is_lock_device_id(did) or "unlock" in atype or (is_lock_device_id(did) and "unlock" in prop):
            errors.append(
                {
                    "field": field,
                    "message": "安全红线：自动化规则严禁对智能门锁执行任何控制或开锁动作",
                }
            )
        if (
            has_lock_trigger
            and did.lower().startswith("ezviz")
            and prop == "privacy_mask"
            and (val is False or str(val).strip().lower() in ("false", "off", "0"))
        ):
            errors.append(
                {
                    "field": field,
                    "message": "安全红线：禁止由门锁事件自动解除摄像头隐私遮蔽",
                }
            )
        for nested_key in ("then_actions", "else_actions", "actions", "followup_actions"):
            nested = act.get(nested_key)
            if isinstance(nested, list):
                _scan_forbidden_lock_actions(
                    nested,
                    errors,
                    f"{field}.{nested_key}",
                    has_lock_trigger=has_lock_trigger,
                )


def _contains_member_placeholder(filters: Any) -> bool:
    if isinstance(filters, str):
        return filters.strip() == "__SELECT_MEMBER__"
    if isinstance(filters, list):
        return any(_contains_member_placeholder(item) for item in filters)
    if isinstance(filters, dict):
        return any(_contains_member_placeholder(v) for v in filters.values())
    return False


def _resolve_door_sensor_support(supports_door_sensor: bool | None) -> bool:
    if supports_door_sensor is not None:
        return bool(supports_door_sensor)
    try:
        from app.core.container import container

        return lock_supports_door_sensor(getattr(container, "smart_lock", None))
    except Exception:
        return False


def _verifiable_exit(trigger: dict[str, Any]) -> bool:
    if not trigger.get("device_id"):
        return False
    if is_lock_device_id(trigger.get("device_id")):
        return False
    if trigger.get("type") == "device_event":
        return False
    if trigger.get("type") == "device_online":
        return True
    return (trigger.get("type") in ("device_state", "sensor_value")
            and bool((trigger.get("property") or "").strip()) and trigger.get("value") is not None)


def validate_ownership(rule: dict[str, Any]) -> dict[str, Any]:
    """Trace possible acquisitions, not actual ownership. Only the runtime can confirm a change."""
    errors: list[dict[str, str]] = []
    warnings: list[dict[str, str]] = []
    policy = rule.get("execution_policy") or {}
    exit_cfg = rule.get("exit_conditions") or {}
    exit_triggers = exit_cfg.get("triggers") or []
    tracking = policy.get("ownership_tracking", True)
    respect = policy.get("respect_manual_override", True)
    if not respect:
        warnings.append({"field": "execution_policy.respect_manual_override",
                         "message": "手动操作优先已关闭，请核对自动操作风险。"})

    claims: dict[tuple[str, str], list[_ControlPoint]] = {}
    restores: list[tuple[_ControlPoint, tuple[str, str]]] = []
    scenes: list[_ControlPoint] = []
    order = count()

    def walk(actions, path, branches, parallel, *, exiting=False, delayed_by=None, concurrent=False):
        for index, action in enumerate(actions or []):
            field = f"{path}[{index}]"
            kind = action.get("type")
            claim = action.get("claim_ownership")
            require = action.get("require_ownership")
            lanes = {**parallel, path: index} if concurrent else parallel
            point = _ControlPoint(next(order), field, branches, delayed_by, lanes, exiting)
            if kind not in ("device_set_value", "device_set_mode", "device_on", "device_off"):
                if claim or require:
                    errors.append({"field": field, "message": "控制权必须配置在具体设备动作上，不能配置在分组、延时或场景上。"})
                if kind == "execute_scene":
                    if (action.get("scene_id") or "").strip():
                        scenes.append(point)
                    else:
                        errors.append({"field": field, "message": "请选择要执行的联动场景。"})
                elif kind in ("action_group", "parallel"):
                    walk(action.get("actions"), field + ".actions", branches, lanes,
                         exiting=exiting, delayed_by=delayed_by, concurrent=kind == "parallel")
                elif kind == "delay":
                    walk(action.get("then_actions"), field + ".then_actions", branches, lanes,
                         exiting=exiting, delayed_by=field)
                elif kind in ("condition", "wait_until"):
                    for side in ("then_actions", "else_actions"):
                        walk(action.get(side), field + "." + side, {**branches, field: side}, lanes,
                             exiting=exiting, delayed_by=delayed_by)
                continue

            device = action.get("device_id") or ""
            prop = action.get("property")
            if not device.strip() or (kind == "device_set_value" and not (prop or "").strip()):
                errors.append({"field": field, "message": "设备动作缺少目标设备或属性。"})
                continue
            resource = resource_key_for(device, prop, kind)
            key = (device, resource[len(device) + 1:])
            privacy = prop == "privacy_mask"
            if privacy:
                value = action.get("value")
                if kind != "device_set_value" or not isinstance(value, bool):
                    errors.append({"field": field, "message": "镜头隐私遮蔽必须明确选择开启或关闭。"})
                elif not value:
                    if not require:
                        errors.append({"field": field, "message": "解除隐私遮蔽必须仅恢复本场景取得控制权的镜头。"})
                    # Only immediate exit actions retain the triggering event
                    # for the mandatory last-moment live state check.
                    if not exiting or delayed_by:
                        errors.append({"field": field, "message": "解除隐私遮蔽只能放在可实时复核的退出动作中，不能使用进入或延时动作。"})
                    elif not exit_triggers or not all(_verifiable_exit(t) for t in exit_triggers):
                        errors.append({"field": "exit_conditions.triggers", "message": "解除隐私遮蔽需要可在线复核的设备退出事件。"})
                    if exiting and not exit_cfg.get("verify_real_state", True):
                        errors.append({"field": field, "message": "解除隐私遮蔽前必须复核设备真实状态。"})
            if claim and require:
                errors.append({"field": field, "message": "同一动作不能同时获取控制权和要求已有控制权。"})
            if (claim or require) and not tracking:
                errors.append({"field": field, "message": "使用控制权保护时必须开启控制权跟踪。"})
            if require:
                if not respect:
                    errors.append({"field": field, "message": "受保护的恢复动作必须开启手动操作优先。"})
                restores.append((point, key))
            elif exiting or delayed_by:
                warnings.append({"field": field, "message": "结束动作不检查控制权，可能覆盖设备原有状态或手动操作。"})
            if claim and not require and (not privacy or (not exiting and action.get("value") is True)):
                claims.setdefault(key, []).append(point)

    walk(rule.get("actions"), "actions", {}, {})
    if exit_cfg.get("enabled"):
        walk(exit_cfg.get("actions"), "exit_conditions.actions", {}, {}, exiting=True)
    for restore, key in restores:
        device, prop = key
        label = humanize_device_name(device) + "的" + humanize_property_name(device, prop)
        source = next((p for p in claims.get(key, ()) if p.may_precede(restore)), None)
        opaque = any(s.may_precede(restore) for s in scenes)
        if not source and (prop == "privacy_mask" or not opaque):
            errors.append({"field": restore.field, "message": f"恢复{label}前，缺少同一设备、同一属性的控制权获取动作。"})
        elif opaque or restore.delayed_by or (source and (source.branches or source.delayed_by or source.parallel)):
            warnings.append({"field": restore.field, "message": f"分支、延时或联动场景可能影响{label}的控制权，执行时未确认归属将跳过恢复。"})
    return {"valid": not errors, "errors": errors, "warnings": warnings}


def validate_rule_integrity(
    rule: dict[str, Any],
    *,
    existing_rules: list[dict[str, Any]] | None = None,
    supports_door_sensor: bool | None = None,
) -> dict[str, Any]:
    """Check a single rule for missing fields, intra-rule window overlaps, contradictions & cross-rule relations."""
    # Pre-check security red lines on raw dict before Pydantic strips/rejects unknown action types like "unlock".
    pre_errors: list[dict[str, str]] = []
    if isinstance(rule, dict):
        raw_has_lock_trig = _has_lock_trigger(rule)
        _scan_forbidden_lock_actions(rule.get("actions"), pre_errors, "actions", has_lock_trigger=raw_has_lock_trig)
        _scan_forbidden_lock_actions(rule.get("exit_actions"), pre_errors, "exit_actions", has_lock_trigger=raw_has_lock_trig)
        _scan_forbidden_lock_actions(rule.get("followup_actions"), pre_errors, "followup_actions", has_lock_trigger=raw_has_lock_trig)
        raw_exit = rule.get("exit_conditions")
        if isinstance(raw_exit, dict):
            _scan_forbidden_lock_actions(
                raw_exit.get("actions"),
                pre_errors,
                "exit_conditions.actions",
                has_lock_trigger=raw_has_lock_trig,
            )
    if pre_errors:
        return {"valid": False, "warnings": [], "errors": pre_errors}

    # Validate raw previews as strictly as FastAPI's typed save endpoints. Never
    # reflect rejected input values (possibly device metadata) in diagnostics.
    try:
        rule = AutomationRuleCreate.model_validate(rule).model_dump()
    except ValidationError as exc:
        return {"valid": False, "warnings": [], "errors": [
            {"field": ".".join(map(str, error["loc"])), "message": "规则字段缺失、格式错误或不受支持，请检查配置。"}
            for error in exc.errors(include_input=False)
        ]}
    ownership = validate_ownership(rule)
    errors = ownership["errors"]
    warnings = ownership["warnings"]

    has_lock_trig = _has_lock_trigger(rule)
    _scan_forbidden_lock_actions(rule.get("actions"), errors, "actions", has_lock_trigger=has_lock_trig)
    raw_exit_post = rule.get("exit_conditions") or {}
    if isinstance(raw_exit_post, dict):
        _scan_forbidden_lock_actions(
            raw_exit_post.get("actions"),
            errors,
            "exit_conditions.actions",
            has_lock_trigger=has_lock_trig,
        )

    name = str(rule.get("name") or "").strip()
    if not name:
        errors.append({"field": "name", "message": "规则名称不能为空"})

    triggers = rule.get("triggers") or []
    if not triggers:
        errors.append({"field": "triggers", "message": "至少需要配置一个触发条件"})
    else:
        door_sensor_ok = _resolve_door_sensor_support(supports_door_sensor)
        for i, trig in enumerate(triggers):
            ttype = trig.get("type")
            if ttype in ("time", "schedule"):
                if not trig.get("at_time"):
                    errors.append({"field": f"triggers[{i}]", "message": "定时触发器必须指定执行时间 (HH:MM)"})
            elif not trig.get("device_id"):
                errors.append({"field": f"triggers[{i}]", "message": "设备触发器必须选择目标设备"})
            elif ttype == "device_event":
                ev_type = str(trig.get("event_type") or "").strip()
                if not ev_type:
                    errors.append({"field": f"triggers[{i}].event_type", "message": "事件触发器必须指定具体事件类型"})
                elif is_lock_device_id(trig.get("device_id")):
                    if ev_type not in VALID_LOCK_EVENT_TYPES:
                        errors.append({"field": f"triggers[{i}].event_type", "message": "不支持的门锁事件类型"})
                    elif ev_type in ("door_open_too_long", "lock.door_open_too_long") and not door_sensor_ok:
                        issue = {
                            "field": f"triggers[{i}].event_type",
                            "message": "当前门锁未确认具备真实门磁硬件能力（supports_door_sensor），暂不支持「入户门未关超时」触发条件",
                        }
                        if rule.get("enabled", True):
                            errors.append(issue)
                        else:
                            warnings.append(issue)
                    if rule.get("enabled", True) and _contains_member_placeholder(trig.get("event_filters")):
                        errors.append(
                            {
                                "field": f"triggers[{i}].event_filters",
                                "message": "启用前请先选择具体家庭成员",
                            }
                        )

    actions = rule.get("actions") or []
    if not actions:
        errors.append({"field": "actions", "message": "至少需要配置一个执行动作"})
    _check_parallel_conflicts(actions, errors)
    exit_cfg = rule.get("exit_conditions") or {}
    if exit_cfg.get("enabled"):
        _check_parallel_conflicts(exit_cfg.get("actions"), errors, "exit_conditions.actions")

    # Check intra-rule time windows
    ws = extract_rule_time_windows(rule)
    if ws is not None:
        for msg in analyze_intra_rule_windows(ws):
            warnings.append({"field": "conditions", "message": msg})

    # Check duplicate & contradictory AND conditions
    cond = rule.get("conditions")
    if isinstance(cond, dict) and str(cond.get("operator") or "AND").upper() == "AND":
        leaves: list[dict[str, Any]] = []
        _collect_leaves(cond, leaves, and_only=True)
        seen_sigs: set[str] = set()
        eq_map: dict[tuple[str, str], Any] = {}
        lt_bound: dict[tuple[str, str], tuple[float, bool]] = {}
        gt_bound: dict[tuple[str, str], tuple[float, bool]] = {}

        for leaf in leaves:
            op = str(leaf.get("operator") or "").upper()
            if op == "TIME_RANGE":
                if not leaf.get("time_windows") and (not leaf.get("start_time") or not leaf.get("end_time")):
                    errors.append({"field": "conditions", "message": "时间段条件缺少开始或结束时间"})
                continue

            did = str(leaf.get("device_id") or "")
            prop = str(leaf.get("property") or "")
            val = leaf.get("value")
            sig = f"{did}|{prop}|{op}|{val}"
            if sig in seen_sigs:
                warnings.append({"field": "conditions", "message": f"存在重复条件：{did}.{prop} {op} {val}"})
            seen_sigs.add(sig)

            key = (did, prop)
            if op == "EQ":
                if key in eq_map and eq_map[key] != val:
                    errors.append({"field": "conditions", "message": f"互斥条件：{did}.{prop} 不能同时等于 {eq_map[key]} 和 {val}"})
                eq_map[key] = val
            if op in ("LT", "LTE") and isinstance(val, (int, float)) and not isinstance(val, bool):
                lt_bound[key] = min(lt_bound.get(key, (float("inf"), True)), (float(val), op == "LTE"))
            if op in ("GT", "GTE") and isinstance(val, (int, float)) and not isinstance(val, bool):
                gt_bound[key] = max(gt_bound.get(key, (float("-inf"), False)), (float(val), op == "GT"))

        for key in set(lt_bound) & set(gt_bound):
            low, strict_low = gt_bound[key]
            high, inclusive_high = lt_bound[key]
            if low > high or (low == high and (strict_low or not inclusive_high)):
                errors.append({
                    "field": "conditions",
                    "message": f"互斥数值区间：{key[0]}.{key[1]} 的上下限无法同时满足",
                })

    if existing_rules:
        probe = dict(rule)
        probe["automation_id"] = probe.get("automation_id") or "__draft__"
        probe["enabled"] = True
        combined = [r for r in existing_rules if r.get("automation_id") != probe["automation_id"]] + [probe]
        rels = analyze_rule_relationships(combined).get(probe["automation_id"], [])
        for rel in rels:
            if rel["severity"] in ("warning", "error"):
                warnings.append({"field": "actions", "message": rel["message"]})

    return {
        "valid": len(errors) == 0,
        "errors": errors,
        "warnings": warnings,
    }


def detect_all_rule_conflicts(rules: list[dict[str, Any]]) -> dict[str, list[str]]:
    """Backwards-compatible flat list of warning/error strings (excludes calm non_interfering info)."""
    rels = analyze_rule_relationships(rules)
    out: dict[str, list[str]] = {}
    for aid, items in rels.items():
        msgs = [x["message"] for x in items if x["type"] != "non_interfering"]
        if msgs:
            out[aid] = list(dict.fromkeys(msgs))
    return out


def build_merge_preview(
    source_rules: list[dict[str, Any]],
    *,
    merged_name: str | None = None,
) -> dict[str, Any]:
    """Validate whether source_rules can be safely merged into one multi-time-window rule and build preview."""
    if len(source_rules) < 2:
        return {"eligible": False, "reasons": ["至少选择 2 条规则才能合并"], "source_rules": source_rules, "merged_rule": None}

    base = source_rules[0]
    reasons: list[str] = []
    if len({r["automation_id"] for r in source_rules}) != len(source_rules):
        reasons.append("不能重复选择同一条规则")
    for source in source_rules:
        report = validate_rule_integrity(source)
        reasons.extend(issue["message"] for issue in report["errors"])
        # Flattening a TIME_RANGE under OR/NOT or intersecting multiple ranges
        # would change when the rule fires. Only union standalone AND terms.
        cond = source.get("conditions") or {}
        leaves: list[dict[str, Any]] = []
        _collect_leaves(cond, leaves)
        ranges = [item for item in leaves if item.get("operator") == "TIME_RANGE"]
        if len(ranges) > 1 or (ranges and cond is not ranges[0] and (
                cond.get("operator") != "AND" or ranges[0] not in cond.get("children", []))):
            reasons.append("复杂时间条件不能安全地合并为多个任选时段")
    for other in source_rules[1:]:
        ok, diffs = rules_are_merge_equivalent(base, other)
        if not ok:
            reasons.extend(f"与「{other.get('name')}」差异：{d}" for d in diffs)

    if reasons:
        return {
            "eligible": False,
            "reasons": list(dict.fromkeys(reasons)),
            "source_rules": [{"automation_id": r["automation_id"], "name": r["name"]} for r in source_rules],
            "merged_rule": None,
        }

    # Collect & deduplicate time windows from all source rules
    merged_windows: list[dict[str, Any]] = []
    seen_w_sigs: set[str] = set()
    for r in source_rules:
        ws = extract_rule_time_windows(r)
        if ws is None:
            ws = [{"id": uuid.uuid4().hex[:8], "name": (r.get("name") or "全天")[:40], "enabled": True, "start_time": "00:00", "end_time": "00:00", "weekdays": [1, 2, 3, 4, 5, 6, 7]}]
        for idx, w in enumerate(ws):
            w_copy = dict(w)
            if w_copy.get("name") in ("默认时段", "生效时段", ""):
                w_copy["name"] = (r.get("name") or f"时段{idx+1}")[:24]
            sig = json.dumps([w_copy["enabled"], w_copy["start_time"], w_copy["end_time"], w_copy.get("weekdays"), w_copy.get("date_start"), w_copy.get("date_end")], sort_keys=True)
            if sig in seen_w_sigs:
                continue
            seen_w_sigs.add(sig)
            w_copy["id"] = uuid.uuid4().hex[:8]
            merged_windows.append(w_copy)

    merged = copy.deepcopy(base)
    merged["automation_id"] = None
    merged["name"] = (merged_name or "").strip() or f"{base.get('name', '联动规则')}（多时段合并）"[:80]
    merged["enabled"] = base.get("enabled", True)

    # Rebuild conditions: preserve all non-time conditions + attach multi-window TIME_RANGE
    non_time = _strip_time_conditions(base.get("conditions"))
    tr_node = {"operator": "TIME_RANGE", "time_windows": merged_windows}
    if non_time is None:
        merged["conditions"] = {"operator": "AND", "children": [tr_node]}
    elif non_time.get("operator") == "AND":
        merged["conditions"] = {"operator": "AND", "children": [tr_node] + list(non_time.get("children") or [])}
    else:
        merged["conditions"] = {"operator": "AND", "children": [tr_node, non_time]}

    validation = validate_rule_integrity(merged)
    return {
        "eligible": validation["valid"],
        "reasons": [issue["message"] for issue in validation["errors"]],
        "source_rules": [
            {
                "automation_id": r["automation_id"],
                "name": r["name"],
                "time_windows": extract_rule_time_windows(r) or [],
            }
            for r in source_rules
        ],
        "merged_windows": merged_windows,
        "window_warnings": list(dict.fromkeys(issue["message"] for issue in validation["warnings"])),
        "merged_rule": merged if validation["valid"] else None,
    }
