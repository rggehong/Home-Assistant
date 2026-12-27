"""Static integrity, contradiction, conflict & cycle detector for Automation Rules."""
from __future__ import annotations

from typing import Any


def _collect_leaves(node: dict[str, Any] | None, out: list[dict[str, Any]]) -> None:
    if not isinstance(node, dict):
        return
    op = str(node.get("operator") or "AND").upper()
    if op in ("AND", "OR", "NOT"):
        for ch in node.get("children") or []:
            _collect_leaves(ch, out)
        return
    out.append(node)


def _collect_action_targets(actions: list[dict[str, Any]] | None, out: list[tuple[str, str, Any, str]]) -> None:
    for act in actions or []:
        if not isinstance(act, dict):
            continue
        atype = str(act.get("type") or "")
        dev = str(act.get("device_id") or "")
        prop = str(act.get("property") or ("power" if atype in ("device_on", "device_off") else ""))
        val = True if atype == "device_on" else (False if atype == "device_off" else act.get("value"))
        if dev and atype in ("device_on", "device_off", "device_set_mode", "device_set_value"):
            out.append((dev, prop, val, atype))
        if atype in ("delay", "condition", "action_group", "parallel"):
            _collect_action_targets(act.get("then_actions"), out)
            _collect_action_targets(act.get("else_actions"), out)
            _collect_action_targets(act.get("actions"), out)


def _check_parallel_conflicts(actions: list[dict[str, Any]] | None, errors: list[dict[str, str]]) -> None:
    for idx, act in enumerate(actions or []):
        if not isinstance(act, dict):
            continue
        if act.get("type") == "parallel":
            sub = act.get("actions") or []
            seen: set[str] = set()
            for s in sub:
                did = str(s.get("device_id") or "")
                if did and did in seen:
                    errors.append({
                        "field": f"actions[{idx}]",
                        "message": f"并行执行组内不能对同一设备 ({did}) 同时下发多个冲突动作",
                    })
                if did:
                    seen.add(did)
        for key in ("then_actions", "else_actions", "actions"):
            if isinstance(act.get(key), list):
                _check_parallel_conflicts(act[key], errors)


def validate_rule_integrity(
    rule: dict[str, Any],
    *,
    existing_rules: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Check a single rule for missing fields, duplicate/contradictory conditions, parallel conflicts & cycles."""
    errors: list[dict[str, str]] = []
    warnings: list[dict[str, str]] = []

    name = str(rule.get("name") or "").strip()
    if not name:
        errors.append({"field": "name", "message": "规则名称不能为空"})

    triggers = rule.get("triggers") or []
    if not triggers:
        errors.append({"field": "triggers", "message": "至少需要配置一个触发条件"})
    else:
        for i, trig in enumerate(triggers):
            ttype = trig.get("type")
            if ttype in ("time", "schedule"):
                if not trig.get("at_time"):
                    errors.append({"field": f"triggers[{i}]", "message": "定时触发器必须指定执行时间 (HH:MM)"})
            else:
                if not trig.get("device_id"):
                    errors.append({"field": f"triggers[{i}]", "message": "设备触发器必须选择目标设备"})

    actions = rule.get("actions") or []
    if not actions:
        errors.append({"field": "actions", "message": "至少需要配置一个执行动作"})
    _check_parallel_conflicts(actions, errors)

    # Check duplicate & contradictory AND conditions
    cond = rule.get("conditions")
    if isinstance(cond, dict) and str(cond.get("operator") or "AND").upper() == "AND":
        leaves: list[dict[str, Any]] = []
        _collect_leaves(cond, leaves)
        seen_sigs: set[str] = set()
        eq_map: dict[tuple[str, str], Any] = {}
        lt_bound: dict[tuple[str, str], float] = {}
        gt_bound: dict[tuple[str, str], float] = {}

        for leaf in leaves:
            op = str(leaf.get("operator") or "").upper()
            if op == "TIME_RANGE":
                st, et = leaf.get("start_time"), leaf.get("end_time")
                if not st or not et:
                    errors.append({"field": "conditions", "message": "时间段条件缺少开始或结束时间"})
                elif st == et:
                    warnings.append({"field": "conditions", "message": f"时间段 {st}-{et} 起止相同，将视为全天生效"})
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
                lt_bound[key] = min(lt_bound.get(key, float("inf")), float(val))
            if op in ("GT", "GTE") and isinstance(val, (int, float)) and not isinstance(val, bool):
                gt_bound[key] = max(gt_bound.get(key, float("-inf")), float(val))

        for key in set(lt_bound) & set(gt_bound):
            if gt_bound[key] >= lt_bound[key]:
                errors.append({
                    "field": "conditions",
                    "message": f"互斥数值区间：{key[0]}.{key[1]} 要求 >{gt_bound[key]} 且 <{lt_bound[key]}，永远不可能成立",
                })

    # Cross-rule conflict & mutual cycle detection against other enabled rules
    if existing_rules:
        cur_id = rule.get("automation_id")
        cur_targets: list[tuple[str, str, Any, str]] = []
        _collect_action_targets(actions, cur_targets)
        cur_trig_devs = {str(t.get("device_id") or "") for t in triggers if t.get("device_id")}
        cur_act_devs = {d for d, _, _, _ in cur_targets}

        for other in existing_rules:
            if not other.get("enabled") or other.get("automation_id") == cur_id:
                continue
            o_targets: list[tuple[str, str, Any, str]] = []
            _collect_action_targets(other.get("actions"), o_targets)
            o_trig_devs = {str(t.get("device_id") or "") for t in (other.get("triggers") or []) if t.get("device_id")}
            o_act_devs = {d for d, _, _, _ in o_targets}

            # Potential mutual trigger cycle: A acts on B's trigger device AND B acts on A's trigger device
            if (cur_act_devs & o_trig_devs) and (o_act_devs & cur_trig_devs):
                warnings.append({
                    "field": "triggers",
                    "message": f"与规则「{other.get('name')}」可能存在互为触发循环风险，引擎已启用循环深度保护",
                })

            # Same device + same property conflicting target values
            for d1, p1, v1, _ in cur_targets:
                for d2, p2, v2, _ in o_targets:
                    if d1 == d2 and p1 == p2 and v1 != v2:
                        warnings.append({
                            "field": "actions",
                            "message": f"与规则「{other.get('name')}」同时控制 {d1}.{p1}（目标值不同，按优先级与手动优先策略协调）",
                        })
                        break

    return {
        "valid": len(errors) == 0,
        "errors": errors,
        "warnings": warnings,
    }


def detect_all_rule_conflicts(rules: list[dict[str, Any]]) -> dict[str, list[str]]:
    """Return map of automation_id -> list of conflict/cycle warning strings."""
    out: dict[str, list[str]] = {}
    for r in rules:
        if not r.get("enabled"):
            continue
        res = validate_rule_integrity(r, existing_rules=rules)
        msgs = [w["message"] for w in res["warnings"]] + [e["message"] for e in res["errors"]]
        if msgs:
            out[r["automation_id"]] = list(dict.fromkeys(msgs))
    return out
