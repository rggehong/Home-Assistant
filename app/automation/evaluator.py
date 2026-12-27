"""Pure condition & time-window evaluator supporting all 13 operators + TIME_RANGE."""
from __future__ import annotations

from datetime import datetime
from typing import Any


def _hhmm_to_minutes(hhmm: str) -> int:
    h_str, m_str = hhmm.strip().split(":", 1)
    return int(h_str) * 60 + int(m_str)


def is_in_time_range(
    start_time: str,
    end_time: str,
    now_local: datetime,
    weekdays: list[int] | None = None,
) -> bool:
    """Check whether ``now_local`` falls inside [start_time, end_time), supporting cross-midnight."""
    start_m = _hhmm_to_minutes(start_time)
    end_m = _hhmm_to_minutes(end_time)
    cur_m = now_local.hour * 60 + now_local.minute
    iso_day = now_local.isoweekday()  # 1=Mon .. 7=Sun

    if start_m == end_m:
        return True
    if start_m < end_m:
        if weekdays and iso_day not in weekdays:
            return False
        return start_m <= cur_m < end_m
    # Cross-midnight (e.g. 21:00 -> 06:00)
    if cur_m >= start_m:
        if weekdays and iso_day not in weekdays:
            return False
        return True
    if cur_m < end_m:
        prev_day = 7 if iso_day == 1 else iso_day - 1
        if weekdays and prev_day not in weekdays:
            return False
        return True
    return False



def evaluate_time_windows(
    node: dict[str, Any],
    now_local: datetime,
) -> tuple[bool, str]:
    """Evaluate single or multi-window TIME_RANGE node with [start, end) + cross-midnight + OR logic."""
    raw_windows = node.get("time_windows")
    if isinstance(raw_windows, list) and len(raw_windows) > 0:
        enabled_windows = [w for w in raw_windows if isinstance(w, dict) and w.get("enabled", True)]
        if not enabled_windows:
            return False, "所有生效时段均已停用"
        cur_d = now_local.strftime("%Y-%m-%d")
        labels: list[str] = []
        for w in enabled_windows:
            st = str(w.get("start_time") or "00:00")
            et = str(w.get("end_time") or "23:59")
            wd = w.get("weekdays")
            ds = w.get("date_start")
            de = w.get("date_end")
            wname = str(w.get("name") or "").strip()
            tag = f"{wname}({st}-{et})" if wname else f"{st}-{et}"
            labels.append(tag)
            if ds and cur_d < ds:
                continue
            if de and cur_d > de:
                continue
            if is_in_time_range(st, et, now_local, wd):
                return True, f"命中时段[{tag}]"
        return False, f"未在生效时段内({ ' / '.join(labels[:3]) })"

    # Legacy single TIME_RANGE compatibility
    st = node.get("start_time") or "00:00"
    et = node.get("end_time") or "23:59"
    wd = node.get("weekdays")
    ds = node.get("date_start")
    de = node.get("date_end")
    cur_d = now_local.strftime("%Y-%m-%d")
    if ds and cur_d < ds:
        return False, f"日期({cur_d})<{ds}"
    if de and cur_d > de:
        return False, f"日期({cur_d})>{de}"
    ok = is_in_time_range(st, et, now_local, wd)
    return ok, f"时间[{st}-{et}]"


def _to_number(val: Any) -> float | None:
    if isinstance(val, bool) or val is None:
        return None
    if isinstance(val, (int, float)):
        return float(val)
    if isinstance(val, str):
        try:
            return float(val.strip())
        except ValueError:
            return None
    return None


def _compare_leaf(op: str, actual: Any, expected: Any) -> bool:
    if op == "EQ":
        return actual == expected
    if op == "NE":
        return actual != expected
    if op == "IN":
        if isinstance(expected, (list, tuple, set)):
            return actual in expected
        return actual == expected
    if op == "NOT_IN":
        if isinstance(expected, (list, tuple, set)):
            return actual not in expected
        return actual != expected
    if op in ("GT", "GTE", "LT", "LTE"):
        a = _to_number(actual)
        b = _to_number(expected)
        if a is None or b is None:
            return False
        if op == "GT":
            return a > b
        if op == "GTE":
            return a >= b
        if op == "LT":
            return a < b
        return a <= b
    if op == "BETWEEN":
        a = _to_number(actual)
        if a is None or not isinstance(expected, (list, tuple)) or len(expected) != 2:
            return False
        lo, hi = _to_number(expected[0]), _to_number(expected[1])
        if lo is None or hi is None:
            return False
        return lo <= a <= hi
    return False


def evaluate_condition(
    node: dict[str, Any] | None,
    *,
    states: dict[str, dict[str, Any]],
    now_local: datetime,
    state_since: dict[tuple[str, str], float] | None = None,
    now_mono: float = 0.0,
) -> tuple[bool, str]:
    """Evaluate a recursive ConditionNode dict and return (matched, human_trace)."""
    if not node:
        return True, "无附加条件"

    op = str(node.get("operator") or "AND").upper()

    if op == "AND":
        children = node.get("children") or []
        if not children:
            return True, "AND(空)"
        traces = []
        for child in children:
            ok, tr = evaluate_condition(
                child, states=states, now_local=now_local, state_since=state_since, now_mono=now_mono
            )
            traces.append(f"{tr}={'✓' if ok else '✗'}")
            if not ok:
                return False, " & ".join(traces)
        return True, " & ".join(traces)

    if op == "OR":
        children = node.get("children") or []
        if not children:
            return True, "OR(空)"
        traces = []
        for child in children:
            ok, tr = evaluate_condition(
                child, states=states, now_local=now_local, state_since=state_since, now_mono=now_mono
            )
            traces.append(f"{tr}={'✓' if ok else '✗'}")
            if ok:
                return True, " | ".join(traces)
        return False, " | ".join(traces)

    if op == "NOT":
        children = node.get("children") or []
        if not children:
            return True, "NOT(空)"
        ok, tr = evaluate_condition(
            children[0], states=states, now_local=now_local, state_since=state_since, now_mono=now_mono
        )
        return (not ok), f"NOT({tr})"

    if op == "TIME_RANGE":
        return evaluate_time_windows(node, now_local)

    dev_id = node.get("device_id") or ""
    prop = node.get("property") or ""
    expected = node.get("value")
    dev_state = states.get(dev_id) or {}
    if dev_state.get("online") is False:
        return False, f"{dev_id}离线(未知/离线)"
    actual = dev_state.get(prop)
    if actual is None:
        return False, f"{dev_id}.{prop}=未知/离线"

    if op == "STATE_DURATION":
        req_sec = int(node.get("duration_seconds") or 0)
        val_ok = _compare_leaf("IN" if isinstance(expected, list) else "EQ", actual, expected)
        if not val_ok:
            return False, f"{dev_id}.{prop}={actual}!=目标"
        since = (state_since or {}).get((dev_id, prop))
        elapsed = (now_mono - since) if since is not None else 0.0
        ok = elapsed >= req_sec
        return ok, f"{dev_id}.{prop}持续{int(elapsed)}s/{req_sec}s"

    ok = _compare_leaf(op, actual, expected)
    return ok, f"{dev_id}.{prop}({actual}){op}({expected})"


def trigger_matches(trigger: dict[str, Any], state: dict[str, Any]) -> bool:
    """Check whether a device state snapshot satisfies a single TriggerSpec."""
    ttype = trigger.get("type")
    if ttype == "device_online":
        return bool(state.get("online")) is True
    if ttype == "device_offline":
        return bool(state.get("online")) is False
    if ttype in ("device_state", "sensor_value"):
        prop = trigger.get("property") or ""
        op = str(trigger.get("operator") or "EQ").upper()
        return _compare_leaf(op, state.get(prop), trigger.get("value"))
    return False
