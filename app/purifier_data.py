"""Parse the DR1600HF2 cloud data, not other appliances in the same family."""
from __future__ import annotations

import json
import math
from datetime import datetime, timedelta, timezone
from typing import Any

from app.lan_addresses import candidate_ips, compact_mac, neighbor_matches

MODEL = "DR1600HF2"
CHINA = timezone(timedelta(hours=8))
WARM_CODES = {80: "1", 90: "4", 98: "3"}
REFILL_CODES = {"empty_tank": "1", "smart": "3"}


def obj(value: Any) -> dict:
    if isinstance(value, str) and value.lstrip().startswith("{"):
        try:
            value = json.loads(value)
        except (ValueError, RecursionError):
            return {}
    return value if isinstance(value, dict) else {}


def rows(values: Any) -> list[dict]:
    return [v for v in values if isinstance(v, dict)] if isinstance(values, list) else []


def text(value: Any) -> str:
    return str(value).strip() if type(value) in (str, int) else ""


def report(entry: dict) -> dict:
    entity = obj(entry.get("appDeviceStatusInfoEntity"))
    return obj(entry.get("statusInfo")) or obj(entity.get("statusInfo"))


def profile(entry: dict) -> dict:
    return obj(report(entry).get("profile"))


def properties(entry: dict) -> dict:
    # Fault/warning events have the same outputData shape as a measurement.
    for event in rows(report(entry).get("events")):
        if event.get("identifier") == "post":
            return obj(event.get("outputData"))
    return {}


def identity_ok(entry: dict, device_id: str) -> bool:
    info = profile(entry)
    entity = obj(entry.get("appDeviceStatusInfoEntity"))
    for source in (entry, info, entity):
        if text(source.get("deviceId")) not in ("", device_id):
            return False
    categories = {text(entry.get("deviceCategory")), text(info.get("productType"))}
    return categories <= {"", "21"}


def models(entry: dict) -> set[str]:
    return {text(name).upper() for name in (
        entry.get("productModel"), profile(entry).get("deviceType")
    ) if text(name)}


def select(info: dict) -> tuple[str, dict]:
    """Deduplicate the home/room views by ID, never match by nickname."""
    entries = rows(info.get("devInfoItemInfoList"))
    for room in rows(info.get("roomInfoItemInfoList")):
        for device in rows(room.get("deviceList")):
            entries.append({"roomName": room.get("roomName"), **device})
    matches = {}
    conflicts = set()
    for entry in entries:
        key = text(entry.get("deviceId"))
        if not key:
            continue
        known = models(entry)
        if not identity_ok(entry, key) or known - {MODEL}:
            conflicts.add(key)
            continue
        if known != {MODEL}:
            continue
        current = matches.get(key)
        if not current or (not properties(current) and properties(entry)):
            matches[key] = entry
    if matches.keys() & conflicts:
        return "unavailable", {}
    if len(matches) > 1:
        return "ambiguous", {}
    if not matches:
        return "not_found", {}
    return "", next(iter(matches.values()))


def verified_ip(entry: dict, subnet_hint: str) -> str | None:
    mac = compact_mac(profile(entry).get("wifiMAC"))
    if not mac:
        return None
    try:
        found = [ip for ip in candidate_ips(mac, subnet_hint) if neighbor_matches(mac, ip)]
    except ValueError:
        return None
    return found[0] if len(found) == 1 else None


def reported_at(entry: dict) -> datetime | None:
    value = text(profile(entry).get("eventTime"))
    try:
        return datetime.strptime(value, "%Y-%m-%d %H:%M:%S").replace(tzinfo=CHINA)
    except ValueError:
        return None


def online(entry: dict) -> bool | None:
    value = entry.get("devState")
    if isinstance(value, bool):
        return value
    return {"0": False, "1": True}.get(text(value))


def heating(entry: dict) -> bool | None:
    # This is the heater-enable setting, not the instantaneous heating load.
    return {"0": False, "1": True}.get(text(properties(entry).get("heating")))


def heating_block(entry: dict, target: bool | None = None) -> str:
    values = properties(entry)
    if online(entry) is not True:
        return "净水机离线或在线状态未确认"
    if heating(entry) is None:
        return "设备未上报可验证的加热开关"
    if text(values.get("powerStatus")) != "1":
        return "请先在设备端开启净水机"
    if text(values.get("childLockStatus")) != "0":
        return "童锁已开启或状态无法确认，请在设备旁检查"
    timestamp = reported_at(entry)
    if timestamp is None or not -300 <= (datetime.now(CHINA) - timestamp).total_seconds() <= 86400:
        return "设备状态未及时上报，暂不能远程操作"
    if target is not False:
        if text(values.get("errorCode")) != "0" or any(
            text(values.get(f"alarm{i}")) not in ("", "0") for i in range(1, 5)
        ):
            return "设备有告警或故障状态未知，不能开启加热"
        # Any nonzero/unknown fault in the separate event must not be treated
        # as permission to enable heating.
        for event in rows(report(entry).get("events")):
            if event.get("identifier") == "faultReportEvent":
                output = event.get("outputData")
                faults = [output] if isinstance(output, dict) else rows(output)
                if any(text(item.get("errorCode")) not in ("", "0") for item in faults):
                    return "设备存在故障，请在设备端检查"
    return ""


def setting(entry: dict, field: str) -> bool | int | str | None:
    if field == "heating":
        return heating(entry)
    codes, report_key = (WARM_CODES, "warmModel") if field == "keep_warm" else (REFILL_CODES, "addWaterMode")
    actual = text(properties(entry).get(report_key))
    return next((value for value, code in codes.items() if code == actual), None)


def setting_block(entry: dict, field: str, target: bool | int | str) -> str:
    if field == "heating":
        return heating_block(entry, target)
    reason = heating_block(entry, True)
    if reason:
        return reason
    if heating(entry) is not True:
        return "加热开关关闭时不能调整保温或补水模式"
    if setting(entry, field) is None:
        return "净水机未上报受支持的设置档位"
    return ""


def metrics(values: dict, *, day_current: bool = True) -> list[dict]:
    readings = []

    def add(field: str, key: str, label: str, unit: str, maximum: int) -> None:
        raw = values.get(field)
        if type(raw) not in (str, float, int):
            return
        try:
            number = float(raw)
        except (ValueError, OverflowError):
            return
        if math.isfinite(number) and 0 <= number <= maximum:
            readings.append({
                "key": key, "label": label,
                "value": int(number) if number.is_integer() else number, "unit": unit,
            })

    # The manufacturer's panel suppresses readings on a TDS sensor fault
    # and treats zero input TDS as missing. Other genuine zeros are useful.
    if (text(values.get("supTds")) != "0" and text(values.get("passTDS")) not in ("0", "0.0")
            and text(values.get("errorCode")).upper() != "E3"):
        if text(values.get("alarm2")) != "1":
            add("nowTDS", "clean_tds", "净水 TDS", "", 9999)
        add("passTDS", "raw_tds", "原水 TDS", "", 9999)
    add("hotWaterTemp", "hot_water_temperature", "热水温度", "℃", 100)
    add("waterDayUse", "water_today", "今日用水量" if day_current else "上报日用水量", "L", 99999)
    # On this exact two-stage model, the second slot reports RO membrane
    # life. The third and fourth slots are unused zero placeholders.
    add("filterLifetime1", "composite_filter", "复合滤芯寿命", "%", 100)
    if text(values.get("filterGrade")) in ("", "2"):
        add("filterLifetime2", "ro_filter", "RO 膜寿命", "%", 100)
    return readings
