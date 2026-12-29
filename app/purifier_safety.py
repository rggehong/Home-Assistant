"""Single-process DR safety journal. All read/modify/replace sections are synchronous."""
from __future__ import annotations

import hashlib
import json
import uuid
from datetime import datetime
from pathlib import Path

from app.control_context import native_command_id, provenance
from app.core.logging import get_logger
from app.purifier_data import CHINA
from app.purifier_storage import atomic_write_json

logger = get_logger("purifier.safety")


def stamp():
    return datetime.now(CHINA).isoformat(timespec="milliseconds")


def fingerprint(device_id):
    return hashlib.sha256(device_id.encode()).hexdigest()[:24]


def snapshot(raw):
    control = raw.get("control") or {}
    temp = next((m.get("value") for m in raw.get("metrics") or []
                 if m.get("key") == "hot_water_temperature"), None)
    return {"online": raw.get("online"), "power": raw.get("power"),
            "heating": control.get("heating"), "heater_running": None,
            "water_c": temp, "keep_warm": (control.get("keep_warm") or {}).get("value"),
            "refill": (control.get("refill") or {}).get("value"),
            "reported_at": raw.get("reported_at")}


class PurifierSafety:
    def __init__(self, root: Path):
        self.path = root / "purifier_safety.json"

    def load(self):
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            if (not isinstance(data, dict) or not isinstance(data.get("windows"), dict)
                    or not isinstance(data.get("commands"), list) or not isinstance(data.get("history"), list)):
                raise ValueError("invalid journal")
            if (not isinstance(data.get("last", {}), dict)
                    or any(not isinstance(row, dict) or not isinstance(row.get("command_id"), str)
                           for row in data["commands"])):
                raise ValueError("invalid audit rows")
            last = data.get("last")
            if last and (not isinstance(last.get("reported_at"), str) or type(last.get("heating")) is not bool):
                raise ValueError("invalid observation")
            for row in data["commands"]:
                if not datetime.fromisoformat(str(row.get("at"))).tzinfo:
                    raise ValueError("invalid command time")
            for w in data["windows"].values():
                if (not isinstance(w, dict) or not isinstance(w.get("device"), str)
                        or not isinstance(w.get("since"), str)
                        or w.get("state") not in ("pending", "owned", "released", "closing")
                        or not datetime.fromisoformat(str(w.get("until"))).tzinfo):
                    raise ValueError("invalid protection")
            return data
        except FileNotFoundError:
            return {"windows": {}, "commands": [], "history": []}
        except (OSError, ValueError, TypeError) as exc:
            logger.error("safety journal unreadable: %s", type(exc).__name__)
            raise OSError("净水机保护记录不可读") from exc

    def save(self, data):
        data["commands"] = data["commands"][-256:]
        data["history"] = data["history"][-512:]
        atomic_write_json(self.path, data)

    def flags(self, rule_id):
        try:
            window = self.load()["windows"].get(rule_id, {})
        except OSError:
            return {"heating_owned": False, "protection_pending": False, "protection_error": True}
        return {"heating_owned": window.get("state") == "owned",
                "protection_pending": window.get("state") == "pending",
                "protection_until": window.get("until")}

    @staticmethod
    def release(data):
        for w in data["windows"].values():
            w["state"] = "released"

    def regressed(self, device, raw):
        try:
            old = self.load().get("last", {})
        except OSError:
            # A broken journal must not block an explicit manual OFF.
            return False
        if old.get("device") != device or not old.get("reported_at") or not raw.get("reported_at"):
            return False
        earlier = raw["reported_at"] < old["reported_at"]
        conflict = (raw["reported_at"] == old["reported_at"]
                    and (raw.get("control") or {}).get("heating") is not old["heating"])
        return earlier or conflict

    def observe(self, device, raw):
        if raw.get("stale") or raw.get("online") is not True or raw.get("report_delayed"):
            return
        current = snapshot(raw)
        if type(current["heating"]) is not bool or not current["reported_at"]:
            return
        try:
            data = self.load()
            old = data.get("last", {})
            if old.get("device") != device:
                old = {}
            if old and old["reported_at"] >= current["reported_at"]:
                return
            row = {**current, "at": stamp(), "device": device}
            if (not any(old.get(k) != v for k, v in current.items() if k != "reported_at")
                    and not (data.get("alert") and current["heating"] is False)):
                return
            data["last"] = row
            data["history"].append(row)
            if current["heating"] is False:
                for w in data["windows"].values():
                    if w["device"] == device and current["reported_at"] > w["since"]:
                        w["state"] = "released"
                if device == data.get("alert_device"):
                    data.pop("alert", None)
            elif old.get("heating") is False:
                self.warn(data, device, "加热开关由关变开，未匹配到已确认的平台开启指令")
            self.save(data)
        except OSError:
            logger.error("cannot persist purifier reading")

    @staticmethod
    def warn(data, device, message):
        data.update(alert=message, alert_device=device, alert_at=stamp())
        logger.warning("purifier safety alert: %s", message)

    def alerts(self):
        try:
            data = self.load()
            message = data.get("alert")
            latest = next((c for c in reversed(data["commands"]) if c.get("field") == "heating"), {})
            if latest.get("result") == "in_flight" and (
                    datetime.now(CHINA) - datetime.fromisoformat(latest["at"])).total_seconds() >= 90:
                message = "上次加热指令未记录最终结果，请核实设备（不会自动补发）"
        except OSError:
            message = "保护记录不可读，需核实设备与定时任务"
        return [{"id": "purifier_heating", "device": "史密斯净水机", "severity": "error",
                 "title": "净水机加热开关需核实", "detail": message}] if message else []

    def command(self, field, target, identifier, code):
        context = provenance()
        refs = {k: str(context[k])[:64] for k in
                ("source", "actor", "surface", "schedule_id", "scene_id", "timer_id", "run_id",
                 "automation_id", "execution_id", "task_id", "trigger")
                if context.get(k)}
        command_id = uuid.uuid4().hex
        native_command_id(command_id)
        return {"command_id": command_id, "at": stamp(), "source": "internal",
                **refs, "field": field, "target": target, "method": identifier,
                "code": code, "vendor": "not_sent", "result": "blocked"}

    def record(self, cmd, *, before=None, device=None, send=False):
        """Before the only possible write, persist intent together with original deadline."""
        data = self.load()
        if before:
            cmd.update(before=snapshot(before), device=device)
        if send:
            cmd.update(vendor="unknown", result="in_flight")
            if cmd["field"] == "heating" and not cmd["target"]:
                # An explicit OFF consumes any existing protection before network I/O.
                # A timeout or crash is not permission for a second vendor write.
                for w in data["windows"].values():
                    if w["device"] == device and w["state"] in ("pending", "owned"):
                        w["state"] = "closing"
            if cmd["field"] == "heating" and cmd["target"] and cmd["source"] == "schedule":
                self.release(data)
                data["windows"][cmd["schedule_id"]] = self.window(cmd, "pending")
        self.upsert(data, cmd)
        self.save(data)

    @staticmethod
    def window(cmd, state):
        return {"command_id": cmd["command_id"], "device": cmd["device"], "state": state,
                "since": cmd["before"]["reported_at"], "until": provenance()["until"]}

    @staticmethod
    def upsert(data, cmd):
        data["commands"] = [c for c in data["commands"] if c["command_id"] != cmd["command_id"]]
        data["commands"].append(cmd)

    def finish(self, cmd, response):
        result = response.get("result", "interrupted" if cmd["vendor"] != "not_sent" else "blocked")
        cmd.update(result=result, finished_at=stamp())
        if response.get("status"):
            cmd["after"] = snapshot(response["status"])
        try:
            data = self.load()
            self.upsert(data, cmd)
            device = cmd.get("device")
            if cmd["field"] == "heating" and device:
                windows = data["windows"]
                target = cmd["target"]
                confirmed = result in ("confirmed", "unchanged")
                if target and cmd["source"] == "schedule":
                    if confirmed:
                        # No ownership of an already-on device unless extending our own window.
                        owned = result == "confirmed" or any(
                            w["device"] == device and w["state"] == "owned" for w in windows.values())
                        windows[cmd["schedule_id"]] = self.window(cmd, "owned" if owned else "released")
                    elif result == "rejected":
                        self.release(data)
                elif confirmed:
                    self.release(data)
                if confirmed:
                    if result == "confirmed" or not target:
                        data.pop("alert", None)
                    self.sample_confirmed(data, cmd)
                elif not target or result in ("interrupted", "unconfirmed"):
                    if not target and cmd["vendor"] != "not_sent":
                        self.release(data)
                    self.warn(data, device, f"加热{'开启' if target else '关闭'}未确认，请检查设备")
            self.save(data)
        except OSError:
            logger.error("cannot persist final result command_id=%s", cmd["command_id"])
        logger.info("command_id=%s source=%s field=%s target=%s vendor=%s result=%s",
                    cmd["command_id"], cmd["source"], cmd["field"], cmd["target"], cmd["vendor"], result)

    @staticmethod
    def sample_confirmed(data, cmd):
        row = {**cmd["after"], "device": cmd["device"], "at": stamp(), "command_id": cmd["command_id"]}
        data["history"].append(row)
        data["last"] = row

    def verify(self, command_id, state, device):
        """Upgrade only the same still-pending command after identity/freshness checks."""
        data = self.load()
        cmd = next((c for c in reversed(data["commands"]) if c["command_id"] == command_id), None)
        if not cmd or cmd.get("device") != device or cmd["result"] != "unconfirmed" or cmd["field"] != "heating":
            return False
        if (data["commands"][-1] != cmd or state.get("stale") or state.get("report_delayed") or state.get("online") is not True
                or not state.get("reported_at") or state["reported_at"] <= cmd["before"]["reported_at"]
                or (state.get("control") or {}).get("heating") is not cmd["target"]):
            return False
        # Keep the initial uncertain response as evidence of the delayed confirmation.
        cmd.update(initial_result=cmd["result"], initial_after=cmd.get("after"))
        self.finish(cmd, {"result": "confirmed", "status": state})
        return True

    def claim_close(self, rule_id, *, immediate=False):
        """An atomic, single-worker claim also covers removed/disabled rules."""
        data = self.load()
        windows = data["windows"]
        w = windows.get(rule_id)
        if not w or w["state"] not in ("owned", "pending"):
            return False
        if any(other is not w and other["state"] in ("owned", "pending")
               and other["device"] == w["device"] and
               (immediate or other["until"] > w["until"] or
                (other["until"] == w["until"] and key > rule_id))
               for key, other in windows.items()):
            if not immediate:
                w["state"] = "released"
                self.save(data)
            return False
        w["state"] = "closing"
        self.save(data)
        return True

    def closing(self, rule_id, device):
        w = self.load()["windows"].get(rule_id, {})
        return w.get("state") == "closing" and w.get("device") == device

    def missed(self, rule_id, message):
        data = self.load()
        w = data["windows"].get(rule_id)
        if w and w["state"] != "released":
            w["state"] = "released"
            self.warn(data, w["device"], message)
            self.save(data)
