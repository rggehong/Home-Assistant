"""Hardware-safe whole-home scene automation engine."""
from __future__ import annotations

import asyncio
import json
import os
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

SCENE_DEFINITIONS: list[dict[str, Any]] = [
    {
        "id": "away",
        "name": "离家全关",
        "icon": "出门",
        "description": "关闭全部在线格力空调、客厅电视、欧普照明，并将奥普浴霸切至待机。",
        "note": "智能插座默认保持原状，避免误断常用电器。",
        "confirm": "确认执行「离家全关」？将关闭空调、客厅电视、欧普照明并让浴霸待机。",
    },
    {
        "id": "sleep",
        "name": "睡眠模式",
        "icon": "安睡",
        "description": "关闭客厅空调、客厅电视与欧普照明，浴霸切至待机；保留卧室空调当前状态。",
        "note": "不改动主卧/次卧空调设定，避免打扰休息。",
        "confirm": "确认执行「睡眠模式」？将关闭客厅空调、客厅电视、欧普照明并让浴霸待机。",
    },
    {
        "id": "home_cool",
        "name": "回家制冷",
        "icon": "清凉",
        "description": "开启客厅空调（制冷 26℃，自动风）并打开欧普照明。",
        "note": "仅操作客厅空调与欧普照明，写入后按设备回读确认。",
        "confirm": "确认执行「回家制冷」？将开启客厅空调至 26℃ 制冷并打开欧普照明。",
    },
    {
        "id": "home_heat",
        "name": "回家制热",
        "icon": "温暖",
        "description": "开启客厅空调（制热 22℃，自动风）并打开欧普照明。",
        "note": "仅操作客厅空调与欧普照明，写入后按设备回读确认。",
        "confirm": "确认执行「回家制热」？将开启客厅空调至 22℃ 制热并打开欧普照明。",
    },
]

SCENE_MAP: dict[str, dict[str, Any]] = {item["id"]: item for item in SCENE_DEFINITIONS}


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _data_dir() -> Path:
    return Path(os.getenv("GREE_DATA_DIR", str(Path(__file__).resolve().parents[1] / "data")))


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
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


class SceneManager:
    """Executes predefined multi-device scenes with per-step isolation and readback."""

    def __init__(self) -> None:
        self._lock = asyncio.Lock()

    def _state_path(self) -> Path:
        return _data_dir() / "scenes_state.json"

    def _load_state(self) -> dict[str, Any]:
        path = self._state_path()
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {}
        except (FileNotFoundError, json.JSONDecodeError, OSError):
            return {}

    def _save_state(self, state: dict[str, Any]) -> None:
        try:
            _atomic_write_json(self._state_path(), state)
        except OSError:
            pass

    def list_scenes(self) -> list[dict[str, Any]]:
        state = self._load_state()
        items = []
        for scene in SCENE_DEFINITIONS:
            record = state.get(scene["id"], {})
            items.append({
                **scene,
                "last_run_at": record.get("last_run_at"),
                "last_summary": record.get("last_summary"),
                "last_results": record.get("last_results", []),
            })
        return items

    async def run_scene(self, scene_id: str, main_module: Any) -> dict[str, Any]:
        if scene_id not in SCENE_MAP:
            raise KeyError(scene_id)
        async with self._lock:
            results: list[dict[str, str]] = []
            if scene_id == "away":
                results = await self._run_away(main_module)
            elif scene_id == "sleep":
                results = await self._run_sleep(main_module)
            elif scene_id == "home_cool":
                results = await self._run_home(main_module, mode="cool", temp=26.0)
            elif scene_id == "home_heat":
                results = await self._run_home(main_module, mode="heat", temp=22.0)

            ok_count = sum(1 for r in results if r["status"] == "ok")
            skipped_count = sum(1 for r in results if r["status"] == "skipped")
            failed_count = sum(1 for r in results if r["status"] == "failed")
            summary = f"成功 {ok_count} · 跳过 {skipped_count} · 失败 {failed_count}"
            ran_at = _now_iso()

            state = self._load_state()
            state[scene_id] = {
                "last_run_at": ran_at,
                "last_summary": summary,
                "last_results": results,
            }
            self._save_state(state)

            return {
                "id": scene_id,
                "name": SCENE_MAP[scene_id]["name"],
                "ran_at": ran_at,
                "summary": summary,
                "ok_count": ok_count,
                "skipped_count": skipped_count,
                "failed_count": failed_count,
                "results": results,
            }

    async def _turn_off_ac(self, main_module: Any, device: dict[str, Any]) -> dict[str, str]:
        label = f"{device.get('room', '空调')}空调"
        if not device.get("online", True):
            return {"target": label, "action": "关机", "status": "skipped", "detail": "设备离线"}
        if device.get("power") is False:
            return {"target": label, "action": "关机", "status": "skipped", "detail": "已处于关机状态"}
        try:
            await main_module.registry.command(device["id"], main_module.Command(power=False))
            return {"target": label, "action": "关机", "status": "ok", "detail": "已确认关机"}
        except Exception as exc:
            return {"target": label, "action": "关机", "status": "failed", "detail": str(getattr(exc, "detail", exc))}

    async def _turn_on_living_ac(self, main_module: Any, mode: str, temp: float) -> dict[str, str]:
        label = "客厅空调"
        mode_cn = "制冷" if mode == "cool" else "制热"
        action = f"{mode_cn} {temp:g}℃"
        devices = main_module.registry.cached()
        living = next((d for d in devices if d.get("room") == "客厅"), None)
        if not living:
            return {"target": label, "action": action, "status": "skipped", "detail": "未发现客厅空调"}
        if not living.get("online", True):
            return {"target": label, "action": action, "status": "skipped", "detail": "设备离线"}
        try:
            await main_module.registry.command(
                living["id"],
                main_module.Command(power=True, mode=mode, target_temperature=temp, fan_speed="auto"),
            )
            return {"target": label, "action": action, "status": "ok", "detail": f"已确认开启（{action}）"}
        except Exception as exc:
            return {"target": label, "action": action, "status": "failed", "detail": str(getattr(exc, "detail", exc))}

    async def _turn_off_tv(self, main_module: Any) -> dict[str, str]:
        label = "客厅电视"
        if not main_module.sony_tv.configured:
            return {"target": label, "action": "关机", "status": "skipped", "detail": "未配置"}
        try:
            status = await main_module.sony_tv.status()
            if not status.get("online"):
                return {"target": label, "action": "关机", "status": "skipped", "detail": "设备离线"}
            if status.get("power") is False:
                return {"target": label, "action": "关机", "status": "skipped", "detail": "已处于待机状态"}
            await main_module.sony_tv.set_power_verified(False)
            return {"target": label, "action": "关机", "status": "ok", "detail": "已确认待机"}
        except Exception as exc:
            return {"target": label, "action": "关机", "status": "failed", "detail": str(getattr(exc, "detail", exc))}

    async def _standby_aupu(self, main_module: Any) -> dict[str, str]:
        label = "奥普浴霸"
        try:
            status = await main_module.aupu.status()
            if not status.get("configured") or not status.get("online"):
                return {"target": label, "action": "待机", "status": "skipped", "detail": "未连接"}
            if status.get("mode") == 0:
                return {"target": label, "action": "待机", "status": "skipped", "detail": "已处于待机状态"}
            await main_module._change_aupu(main_module.AupuCommand(mode=0))
            return {"target": label, "action": "待机", "status": "ok", "detail": "已切至待机"}
        except Exception as exc:
            return {"target": label, "action": "待机", "status": "failed", "detail": str(getattr(exc, "detail", exc))}

    async def _set_opple(self, main_module: Any, power: bool) -> dict[str, str]:
        label = "欧普照明"
        action = "开灯" if power else "关灯"
        try:
            status = await main_module.opple_light.status()
            if not status.get("online"):
                return {"target": label, "action": action, "status": "skipped", "detail": "设备离线"}
            if bool(status.get("power")) == power:
                return {"target": label, "action": action, "status": "skipped", "detail": f"已处于{'开启' if power else '关闭'}状态"}
            await main_module.opple_light.command(main_module.OppleCommand(power=power))
            return {"target": label, "action": action, "status": "ok", "detail": f"已确认{action}"}
        except Exception as exc:
            return {"target": label, "action": action, "status": "failed", "detail": str(getattr(exc, "detail", exc))}

    async def _run_away(self, main_module: Any) -> list[dict[str, str]]:
        devices = main_module.registry.cached()
        tasks = [self._turn_off_ac(main_module, d) for d in devices]
        tasks.extend([
            self._turn_off_tv(main_module),
            self._standby_aupu(main_module),
            self._set_opple(main_module, False),
        ])
        return list(await asyncio.gather(*tasks))

    async def _run_sleep(self, main_module: Any) -> list[dict[str, str]]:
        devices = main_module.registry.cached()
        living = [d for d in devices if d.get("room") == "客厅"]
        tasks = [self._turn_off_ac(main_module, d) for d in living]
        tasks.extend([
            self._turn_off_tv(main_module),
            self._standby_aupu(main_module),
            self._set_opple(main_module, False),
        ])
        return list(await asyncio.gather(*tasks))

    async def _run_home(self, main_module: Any, *, mode: str, temp: float) -> list[dict[str, str]]:
        return list(await asyncio.gather(
            self._turn_on_living_ac(main_module, mode, temp),
            self._set_opple(main_module, True),
        ))
