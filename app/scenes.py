"""Hardware-safe whole-home scene automation engine."""
from __future__ import annotations

import asyncio
import json
import os
import tempfile
import time
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime, timezone
from itertools import count
from pathlib import Path
from typing import Any

from app.adapters.gree.ac import Command
from app.ailink_kitchen import RangeHoodCommand, SteamOvenCommand
from app.aupu import AupuCommand
from app.dreame import DreameCommand
from app.opple import OppleCommand
from app.water_heater import WaterHeaterCommand
from app.control_context import control_context
from app.realtime import emit
from app.core.logging import get_logger

logger = get_logger("scenes")

SCENE_DEFINITIONS: list[dict[str, Any]] = [
    {
        "id": "away",
        "name": "离家全关",
        "icon": "出门",
        "description": "关闭全部在线格力空调、客厅电视、欧普照明，浴霸切至待机，并关闭热水器零冷水、净水机加热、油烟机及蒸烤箱。",
        "note": "米家智能插座默认保持原状，避免误断常用电器。",
        "confirm": "确认执行「离家全关」？将关闭全屋空调、电视、照明、浴霸、油烟机、蒸烤箱，并关闭热水器零冷水与净水机加热。",
    },
    {
        "id": "sleep",
        "name": "安心睡眠",
        "icon": "安睡",
        "description": "关闭客厅空调、客厅电视、欧普照明、油烟机，浴霸待机，并关闭热水器零冷水与净水机加热；保留卧室空调。",
        "note": "不改动主卧/次卧空调设定，夜间更安静省电。",
        "confirm": "确认执行「安心睡眠」？将关闭客厅及厨房常用设备，保留卧室空调。",
    },
    {
        "id": "bath_prep",
        "name": "沐浴准备",
        "icon": "沐浴",
        "description": "开启燃气热水器一键零冷水预热，同时开启奥普浴霸强暖风与卫生间照明。",
        "note": "提前暖好卫生间并预热管道热水；洗完可一键切换「安心睡眠」收尾。",
        "confirm": "确认执行「沐浴准备」？将开启燃气热水器一键零冷水，并开启奥普浴霸强暖风与照明。",
    },
    {
        "id": "cooking",
        "name": "开始烹饪",
        "icon": "烹饪",
        "description": "开启史密斯油烟机中速风量并打开灶台照明，同时开启燃气热水器零冷水与净水机加热。",
        "note": "洗菜刷锅即开即热，烟机提前吸排油烟。",
        "confirm": "确认执行「开始烹饪」？将开启油烟机中速+照明、燃气热水器零冷水及净水机加热。",
    },
    {
        "id": "kitchen_clear",
        "name": "饭后净味",
        "icon": "净味",
        "description": "将史密斯油烟机切换至低速风量并设置 3 分钟延时关机、关闭灶台照明；待机状态的蒸烤箱自动熄灯。",
        "note": "吸净厨房余烟后自动关机；若蒸烤箱正在烹饪则安全跳过不打断。",
        "confirm": "确认执行「饭后净味」？将把油烟机设为低速并 3 分钟后自动关闭。",
    },
    {
        "id": "home_cool",
        "name": "回家清凉",
        "icon": "清凉",
        "description": "开启客厅空调（制冷 26℃，自动风）、打开欧普照明，并开启史密斯净水机加热。",
        "note": "已开启的设备自动跳过，单台离线不影响其余设备。",
        "confirm": "确认执行「回家清凉」？将开启客厅空调 26℃ 制冷、欧普照明及净水机加热。",
    },
    {
        "id": "home_heat",
        "name": "回家温暖",
        "icon": "温暖",
        "description": "开启客厅空调（制热 22℃，自动风）、打开欧普照明、开启净水机加热及燃气热水器一键零冷水。",
        "note": "回家即可享温暖室温、热水直饮与即开即热的生活热水。",
        "confirm": "确认执行「回家温暖」？将开启客厅空调 22℃ 制热、欧普照明、净水机加热与热水器零冷水。",
    },
    {
        "id": "cinema",
        "name": "客厅影院",
        "icon": "影院",
        "description": "唤醒客厅索尼电视，将欧普照明调至柔和观影暖光（亮度 20%、3000K）；若追觅扫地机在清扫则自动回充静音。",
        "note": "离线或未在清扫的设备会自动优雅跳过。",
        "confirm": "确认执行「客厅影院」？将开启客厅电视、调暗欧普照明为暖光，并让清扫中的扫地机回充。",
    },
]

SCENE_MAP: dict[str, dict[str, Any]] = {item["id"]: item for item in SCENE_DEFINITIONS}


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _data_dir() -> Path:
    return Path((os.getenv("SMARTHOME_DATA_DIR") or os.getenv("GREE_DATA_DIR", str(Path(__file__).resolve().parents[1] / "data"))))


def _atomic_write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", dir=str(path.parent))
    try:
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(payload, handle, ensure_ascii=False, indent=2)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_name, path)
    finally:
        if os.path.exists(tmp_name):
            try:
                os.unlink(tmp_name)
            except OSError as fallback_error:
                logger.debug("temporary file cleanup: %s", type(fallback_error).__name__)


_scene_progress = ContextVar("scene_progress", default=None)


@contextmanager
def _live_scene(scene_id, engine):
    # Child tasks in concurrent branches share a dispatch counter, not a
    # percentage: offline/skipped targets need not dispatch anything.
    token = _scene_progress.set((scene_id, count(1), engine))
    emit("scene.started", scene_id, scene_id=scene_id, status="accepted")
    try:
        yield
    except (Exception, asyncio.CancelledError):
        emit("scene.finished", scene_id, scene_id=scene_id, status="failed")
        raise
    finally:
        _scene_progress.reset(token)


async def _send(did, action, fn, *args, params=None, verified=False):
    """Audit only a real dispatch. Keep each concurrent branch's native ID isolated."""
    from app import admin_db, admin_audit, admin_policy
    from app.control_context import audit_context, provenance

    progress = _scene_progress.get()
    if progress:
        scene_id, counter, _ = progress
        emit("scene.step", scene_id, scene_id=scene_id, action=action, step=next(counter), status="running")
    from app.automation.ownership import external_write
    fields = params or (args[-1].model_dump(exclude_none=True) if args and hasattr(args[-1], "model_dump") else {})

    async def send():
        async with external_write(progress[2] if progress else None, did, fields or [action], source="scene"):
            return await fn(*args)

    if not admin_db.database().is_file():
        return await send()
    sid = provenance().get("scene_id")
    if sid:
        admin_policy.guard_scene(sid)
        if did not in admin_policy.admin_resources.scene_targets(sid):
            raise PermissionError("场景目标已变化")
    with audit_context(native_command_id=""):
        started = time.monotonic()
        result, raw = "unknown", {}
        try:
            reply = await send()
            raw = reply if isinstance(reply, dict) else {}
            stage = raw.get("result")
            if stage in ("rejected", "failed", "blocked") or raw.get("ok") is False:
                result = "failed"
            elif stage == "unchanged":
                result = "unchanged"
            elif raw.get("confirmed") is False or stage in ("unconfirmed", "interrupted"):
                result = "unknown"
            elif verified or stage == "confirmed" or raw.get("confirmed") is True:
                result = "confirmed"
            else:
                result = "accepted"
            return reply
        except (TimeoutError, asyncio.CancelledError):
            raise
        except Exception:
            result = "failed"
            raise
        finally:
            await asyncio.to_thread(admin_audit.record_command, device_id=did, action=action, source="scene",
                                    params=fields, result=result, after=raw,
                                    duration_ms=int((time.monotonic()-started)*1000))


class SceneManager:
    """Executes multi-device scenes with strict per-device failure isolation."""

    def __init__(self) -> None:
        self._lock = asyncio.Lock()

    @property
    def _state_path(self) -> Path:
        return _data_dir() / "scenes_state.json"

    def _load_state(self) -> dict[str, Any]:
        if not self._state_path.exists():
            return {}
        try:
            data = json.loads(self._state_path.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            return {}

    def _save_run(self, scene_id: str, run_record: dict[str, Any]) -> None:
        state = self._load_state()
        runs = state.get("last_runs")
        if not isinstance(runs, dict):
            runs = {}
        runs[scene_id] = run_record
        state["last_runs"] = runs
        _atomic_write_json(self._state_path, state)

    def list_scenes(self) -> list[dict[str, Any]]:
        state = self._load_state()
        runs = state.get("last_runs") if isinstance(state.get("last_runs"), dict) else {}
        output = []
        for item in SCENE_DEFINITIONS:
            entry = dict(item)
            entry["last_run"] = runs.get(item["id"])
            output.append(entry)
        return output

    async def run_scene(self, scene_id: str, main_module: Any) -> dict[str, Any]:
        if scene_id not in SCENE_MAP:
            raise KeyError(scene_id)
        async with self._lock:
            from app.admin_policy import guard_scene
            guard_scene(scene_id)
            scene = SCENE_MAP[scene_id]
            started_at = _now_iso()
            started = time.monotonic()
            with _live_scene(scene_id, getattr(main_module, "automation_engine", None)), control_context("scene", scene_id=scene_id):
                if scene_id == "away":
                    results = await self._run_away(main_module)
                elif scene_id == "sleep":
                    results = await self._run_sleep(main_module)
                elif scene_id == "home_cool":
                    results = await self._run_home(main_module, mode="cool", temp=26.0, warm_water=False)
                elif scene_id == "home_heat":
                    results = await self._run_home(main_module, mode="heat", temp=22.0, warm_water=True)
                elif scene_id == "bath_prep":
                    results = await self._run_bath_prep(main_module)
                elif scene_id == "cooking":
                    results = await self._run_cooking(main_module)
                elif scene_id == "kitchen_clear":
                    results = await self._run_kitchen_clear(main_module)
                else:
                    results = await self._run_cinema(main_module)

            ok_count = sum(1 for r in results if r["status"] == "ok")
            skipped_count = sum(1 for r in results if r["status"] == "skipped")
            failed_count = sum(1 for r in results if r["status"] == "failed")
            record = {
                "id": scene_id,
                "name": scene["name"],
                "executed_at": started_at,
                "finished_at": _now_iso(),
                "ok_count": ok_count,
                "skipped_count": skipped_count,
                "failed_count": failed_count,
                "results": results,
            }
            self._save_run(scene_id, record)
            if failed_count:
                reported = "partial_success" if ok_count else "failed"
            elif not ok_count:
                reported = "skipped"
            elif skipped_count or any(r.get("confirmed") is not True for r in results):
                reported = "unconfirmed"
            else:
                reported = "confirmed"
            emit("scene.finished", scene_id, scene_id=scene_id, status=reported,
                 duration_ms=int((time.monotonic() - started) * 1000))
            return record

    async def _turn_off_ac(self, main_module: Any, device: dict[str, Any]) -> dict[str, str]:
        label = f"{device.get('room') or device.get('id')}空调"
        if not device.get("online", True):
            return {"target": label, "action": "关机", "status": "skipped", "detail": "设备离线"}
        if not device.get("power"):
            return {"target": label, "action": "关机", "status": "skipped", "detail": "已处于关机状态"}
        try:
            await _send("ac:" + device["id"], "power", main_module.registry.command, device["id"], Command(power=False))
            return {"target": label, "action": "关机", "status": "ok", "detail": "已确认关机"}
        except Exception as exc:
            return {"target": label, "action": "关机", "status": "failed", "detail": str(getattr(exc, "detail", exc))}

    async def _turn_on_living_ac(self, main_module: Any, mode: str, temp: float) -> dict[str, str]:
        devices = main_module.registry.cached()
        living = next((d for d in devices if d.get("room") == "客厅"), None)
        if living is None:
            return {"target": "客厅空调", "action": f"{mode} {temp:g}℃", "status": "skipped", "detail": "未发现客厅空调"}
        if not living.get("online", True):
            return {"target": "客厅空调", "action": f"{mode} {temp:g}℃", "status": "skipped", "detail": "设备离线"}
        try:
            await _send("ac:" + living["id"], "mode", main_module.registry.command,
                living["id"],
                Command(power=True, mode=mode, target_temperature=temp, fan_speed="auto"),
            )
            mode_label = "制冷" if mode == "cool" else "制热"
            return {"target": "客厅空调", "action": f"{mode_label} {temp:g}℃", "status": "ok", "detail": "已回读确认"}
        except Exception as exc:
            return {"target": "客厅空调", "action": f"{mode} {temp:g}℃", "status": "failed", "detail": str(getattr(exc, "detail", exc))}

    async def _set_tv_power(self, main_module: Any, power: bool) -> dict[str, str]:
        label = "客厅电视"
        action = "开机" if power else "待机"
        if not getattr(main_module.sony_tv, "configured", False):
            return {"target": label, "action": action, "status": "skipped", "detail": "未配置"}
        try:
            status = await main_module.sony_tv.status()
            if not power and not status.get("online"):
                return {"target": label, "action": action, "status": "skipped", "detail": "电视已离线或待机"}
            if bool(status.get("power")) == power:
                return {"target": label, "action": action, "status": "skipped", "detail": f"已处于{'开机' if power else '待机'}状态"}
            await _send("tv", "power", main_module.sony_tv.set_power_verified, power, params={"power":power}, verified=True)
            return {"target": label, "action": action, "status": "ok", "detail": f"已确认{action}"}
        except Exception as exc:
            return {"target": label, "action": action, "status": "failed", "detail": str(getattr(exc, "detail", exc))}

    async def _set_aupu(
        self,
        main_module: Any,
        *,
        mode: int,
        light: bool | None = None,
        action_label: str,
    ) -> dict[str, str]:
        label = "奥普浴霸"
        try:
            status = await main_module.aupu.status()
            if not status.get("configured") or not status.get("online"):
                return {"target": label, "action": action_label, "status": "skipped", "detail": "设备未连接或离线"}
            same_mode = status.get("mode") == mode
            same_light = light is None or bool(status.get("light")) == light
            if same_mode and same_light:
                return {"target": label, "action": action_label, "status": "skipped", "detail": f"已处于{action_label}状态"}
            cmd_kwargs: dict[str, Any] = {"mode": mode}
            if light is not None:
                cmd_kwargs["light"] = light
            await _send("aupu", "mode", main_module.change_aupu, AupuCommand(**cmd_kwargs))
            return {"target": label, "action": action_label, "status": "ok", "detail": f"已确认{action_label}"}
        except Exception as exc:
            return {"target": label, "action": action_label, "status": "failed", "detail": str(getattr(exc, "detail", exc))}

    async def _set_opple(
        self,
        main_module: Any,
        *,
        power: bool,
        brightness: int | None = None,
        color_temperature: int | None = None,
        action_label: str | None = None,
    ) -> dict[str, str]:
        label = "欧普照明"
        action = action_label or ("开灯" if power else "关灯")
        try:
            status = await main_module.opple_light.status()
            if not status.get("online"):
                return {"target": label, "action": action, "status": "skipped", "detail": "设备离线"}
            if not power and not status.get("power"):
                return {"target": label, "action": action, "status": "skipped", "detail": "已处于关闭状态"}
            if power and brightness is None and color_temperature is None and status.get("power"):
                return {"target": label, "action": action, "status": "skipped", "detail": "已处于开启状态"}
            kwargs: dict[str, Any] = {"power": power}
            if brightness is not None:
                kwargs["brightness"] = brightness
            if color_temperature is not None:
                kwargs["color_temperature"] = color_temperature
            await _send("opple", "lighting", main_module.opple_light.command, OppleCommand(**kwargs))
            return {"target": label, "action": action, "status": "ok", "detail": f"已确认{action}"}
        except Exception as exc:
            return {"target": label, "action": action, "status": "failed", "detail": str(getattr(exc, "detail", exc))}

    async def _set_water_heater_preheat(self, main_module: Any, enabled: bool) -> dict[str, str]:
        label = "燃气热水器"
        action = "开启零冷水" if enabled else "关闭零冷水"
        wh = getattr(main_module, "water_heater", None)
        if wh is None:
            return {"target": label, "action": action, "status": "skipped", "detail": "未接入"}
        try:
            status = await wh.status()
            if not status.get("control_ready") or not status.get("online"):
                return {"target": label, "action": action, "status": "skipped", "detail": "设备离线或未授权"}
            if bool(status.get("preheat")) == enabled:
                return {"target": label, "action": action, "status": "skipped", "detail": f"零冷水已{'开启' if enabled else '关闭'}"}
            await _send("water-heater", "preheat", wh.command, WaterHeaterCommand(preheat=enabled))
            return {"target": label, "action": action, "status": "ok", "detail": f"已确认{action}"}
        except Exception as exc:
            return {"target": label, "action": action, "status": "failed", "detail": str(getattr(exc, "detail", exc))}

    async def _set_purifier_heating(self, main_module: Any, enabled: bool) -> dict[str, str]:
        label = "史密斯净水机"
        action = "开启加热" if enabled else "关闭加热"
        pf = getattr(main_module, "purifier", None)
        if pf is None:
            return {"target": label, "action": action, "status": "skipped", "detail": "未接入"}
        try:
            status = await pf.status()
            if not status.get("configured") or not status.get("online"):
                return {"target": label, "action": action, "status": "skipped", "detail": "设备离线或未授权"}
            ctrl = status.get("control") if isinstance(status.get("control"), dict) else {}
            if not ctrl or not ctrl.get("can_write"):
                return {"target": label, "action": action, "status": "skipped", "detail": ctrl.get("reason") or "当前暂不可远程控制"}
            if ctrl.get("heating") is enabled:
                return {"target": label, "action": action, "status": "skipped", "detail": f"加热已{'开启' if enabled else '关闭'}"}
            reply = await _send("purifier", "heating", pf.set_heating, enabled, params={"heating":enabled})
            res = reply.get("result") if isinstance(reply, dict) else "confirmed"
            if res in ("confirmed", "unchanged"):
                return {"target": label, "action": action, "status": "ok", "detail": f"已确认{action}"}
            return {"target": label, "action": action, "status": "failed", "detail": "等待设备上报确认"}
        except Exception as exc:
            return {"target": label, "action": action, "status": "failed", "detail": str(getattr(exc, "detail", exc))}

    async def _dock_dreame_if_cleaning(self, main_module: Any) -> dict[str, str]:
        label = "追觅扫地机"
        action = "回充静音"
        dreame = getattr(main_module, "dreame", None)
        if dreame is None:
            return {"target": label, "action": action, "status": "skipped", "detail": "未接入"}
        try:
            status = await dreame.status()
            if not status.get("configured") or not status.get("online"):
                return {"target": label, "action": action, "status": "skipped", "detail": "设备离线或未配置"}
            status_text = str(status.get("status_text") or status.get("state_text") or "")
            is_cleaning = any(word in status_text for word in ("清扫", "扫拖", "拖地", "工作"))
            if not is_cleaning:
                return {"target": label, "action": action, "status": "skipped", "detail": f"当前{status_text or '未在清扫'}"}
            await _send("dreame", "charge", dreame.command, DreameCommand(action="charge"))
            return {"target": label, "action": action, "status": "ok", "confirmed": False, "detail": "已发送回充指令"}
        except Exception as exc:
            return {"target": label, "action": action, "status": "failed", "detail": str(getattr(exc, "detail", exc))}

    async def _set_hood(self, main_module: Any, payload: RangeHoodCommand, action_label: str) -> dict[str, str]:
        label = "史密斯油烟机"
        hood = getattr(main_module, "range_hood", None)
        if hood is None:
            return {"target": label, "action": action_label, "status": "skipped", "detail": "未接入"}
        try:
            st = await hood.status()
            if not st.get("configured") or not st.get("online") or not st.get("can_write"):
                return {"target": label, "action": action_label, "status": "skipped", "detail": st.get("error") or "设备离线或未授权"}
            if payload.power is False and not st.get("power") and not st.get("light"):
                return {"target": label, "action": action_label, "status": "skipped", "detail": "已处于关闭状态"}
            if payload.wind_speed is not None and st.get("wind_speed") == payload.wind_speed:
                return {"target": label, "action": action_label, "status": "skipped", "detail": f"已处于{action_label}状态"}
            if payload.light is not None and bool(st.get("light")) == payload.light:
                return {"target": label, "action": action_label, "status": "skipped", "detail": f"照明已{'开启' if payload.light else '关闭'}"}
            await _send("hood", "ventilation", hood.command, payload)
            return {"target": label, "action": action_label, "status": "ok", "detail": f"已确认{action_label}"}
        except Exception as exc:
            return {"target": label, "action": action_label, "status": "failed", "detail": str(getattr(exc, "detail", exc))}

    async def _set_oven_safe_off(self, main_module: Any, *, allow_stop_working: bool) -> dict[str, str]:
        label = "史密斯蒸烤箱"
        action = "安全关机" if allow_stop_working else "待机熄灯"
        oven = getattr(main_module, "steam_oven", None)
        if oven is None:
            return {"target": label, "action": action, "status": "skipped", "detail": "未接入"}
        try:
            st = await oven.status()
            if not st.get("configured") or not st.get("online") or not st.get("can_write"):
                return {"target": label, "action": action, "status": "skipped", "detail": st.get("error") or "设备离线或未授权"}
            if not allow_stop_working and st.get("device_status") == 1:
                return {"target": label, "action": action, "status": "skipped", "detail": "正在烹饪中，已跳过不打断"}
            if not st.get("power") and not st.get("light") and st.get("device_status") == 0:
                return {"target": label, "action": action, "status": "skipped", "detail": "已处于关机待命状态"}
            cmd = SteamOvenCommand(action="power_off" if allow_stop_working else "light_off")
            await _send("oven", "safe_off", oven.command, cmd)
            return {"target": label, "action": action, "status": "ok", "detail": f"已确认{action}"}
        except Exception as exc:
            return {"target": label, "action": action, "status": "failed", "detail": str(getattr(exc, "detail", exc))}

    async def _run_away(self, main_module: Any) -> list[dict[str, str]]:
        devices = main_module.registry.cached()
        tasks = [self._turn_off_ac(main_module, d) for d in devices]
        tasks.extend([
            self._set_tv_power(main_module, False),
            self._set_aupu(main_module, mode=0, light=False, action_label="待机"),
            self._set_opple(main_module, power=False),
            self._set_water_heater_preheat(main_module, False),
            self._set_purifier_heating(main_module, False),
            self._set_hood(main_module, RangeHoodCommand(power=False), "关机"),
            self._set_oven_safe_off(main_module, allow_stop_working=True),
        ])
        return list(await asyncio.gather(*tasks))

    async def _run_sleep(self, main_module: Any) -> list[dict[str, str]]:
        devices = main_module.registry.cached()
        living = [d for d in devices if d.get("room") == "客厅"]
        tasks = [self._turn_off_ac(main_module, d) for d in living]
        tasks.extend([
            self._set_tv_power(main_module, False),
            self._set_aupu(main_module, mode=0, light=False, action_label="待机"),
            self._set_opple(main_module, power=False),
            self._set_water_heater_preheat(main_module, False),
            self._set_purifier_heating(main_module, False),
            self._set_hood(main_module, RangeHoodCommand(power=False), "关机"),
        ])
        return list(await asyncio.gather(*tasks))

    async def _run_home(self, main_module: Any, *, mode: str, temp: float, warm_water: bool) -> list[dict[str, str]]:
        tasks = [
            self._turn_on_living_ac(main_module, mode, temp),
            self._set_opple(main_module, power=True),
            self._set_purifier_heating(main_module, True),
        ]
        if warm_water:
            tasks.append(self._set_water_heater_preheat(main_module, True))
        return list(await asyncio.gather(*tasks))

    async def _run_bath_prep(self, main_module: Any) -> list[dict[str, str]]:
        return list(await asyncio.gather(
            self._set_water_heater_preheat(main_module, True),
            self._set_aupu(main_module, mode=2, light=True, action_label="强暖风+照明"),
        ))

    async def _run_cooking(self, main_module: Any) -> list[dict[str, str]]:
        async def start_hood() -> list[dict[str, str]]:
            r1 = await self._set_hood(main_module, RangeHoodCommand(wind_speed=2), "中速风量")
            r2 = await self._set_hood(main_module, RangeHoodCommand(light=True), "灶台照明")
            return [r1, r2]

        hood_res, wh_res, pf_res = await asyncio.gather(
            start_hood(),
            self._set_water_heater_preheat(main_module, True),
            self._set_purifier_heating(main_module, True),
        )
        return [*hood_res, wh_res, pf_res]

    async def _run_kitchen_clear(self, main_module: Any) -> list[dict[str, str]]:
        async def clear_hood() -> list[dict[str, str]]:
            r1 = await self._set_hood(main_module, RangeHoodCommand(wind_speed=1), "低速净味")
            r2 = await self._set_hood(main_module, RangeHoodCommand(delay_minutes=3), "3分钟延时关机")
            r3 = await self._set_hood(main_module, RangeHoodCommand(light=False), "关闭照明")
            return [r1, r2, r3]

        hood_res, oven_res = await asyncio.gather(
            clear_hood(),
            self._set_oven_safe_off(main_module, allow_stop_working=False),
        )
        return [*hood_res, oven_res]

    async def _run_cinema(self, main_module: Any) -> list[dict[str, str]]:
        return list(await asyncio.gather(
            self._set_tv_power(main_module, True),
            self._set_opple(main_module, power=True, brightness=20, color_temperature=3000, action_label="观影暖光"),
            self._dock_dreame_if_cleaning(main_module),
        ))


scene_manager = SceneManager()
