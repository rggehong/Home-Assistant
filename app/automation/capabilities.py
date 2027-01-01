"""Lightweight unified Device Capability Registry (A6-3).

Single source of truth for device properties, enum options, numeric bounds,
safety levels, confirmation flags, and trigger/condition/action/schedule support.
Reused by ``device_hub``, automation APIs, and future UI/scheduler consumers
without duplicating hardcoded capability tables.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from app.core.logging import get_logger

logger = get_logger("automation.capabilities")

REGISTRY_VERSION = "1.0"

VERTICAL_SWING_LABELS: dict[str, str] = {
    "full": "自动扫风",
    "upper": "上方定格",
    "upper_middle": "偏上定格",
    "middle": "中间定格",
    "lower_middle": "偏下定格",
    "lower": "下方定格",
}

HORIZONTAL_SWING_LABELS: dict[str, str] = {
    "full": "自动扫风",
    "left": "左侧定格",
    "left_center": "偏左定格",
    "center": "中间定格",
    "right_center": "偏右定格",
    "right": "右侧定格",
}

AUPU_MODE_OPTIONS: tuple[dict[str, Any], ...] = (
    {"value": 0, "label": "待机"},
    {"value": 1, "label": "弱暖风"},
    {"value": 2, "label": "强暖风"},
    {"value": 3, "label": "吹风"},
    {"value": 4, "label": "换气"},
    {"value": 5, "label": "干燥"},
    {"value": 6, "label": "杀菌除臭"},
)

WATER_HEATER_MODE_OPTIONS: tuple[dict[str, Any], ...] = (
    {"value": 0, "label": "标准模式"},
    {"value": 1, "label": "厨房模式"},
    {"value": 2, "label": "夏季淋浴"},
    {"value": 3, "label": "冬季泡澡"},
)

PURIFIER_REFILL_OPTIONS: tuple[dict[str, Any], ...] = (
    {"value": "smart", "label": "智能补水"},
    {"value": "empty_tank", "label": "排空后补水"},
)

AC_MODE_OPTIONS: tuple[dict[str, Any], ...] = (
    {"value": "auto", "label": "自动"},
    {"value": "cool", "label": "制冷"},
    {"value": "dry", "label": "除湿"},
    {"value": "fan", "label": "送风"},
    {"value": "heat", "label": "制热"},
)

AC_FAN_SPEED_OPTIONS: tuple[dict[str, Any], ...] = (
    {"value": "auto", "label": "自动风"},
    {"value": "low", "label": "低风"},
    {"value": "medium_low", "label": "中低风"},
    {"value": "medium", "label": "中风"},
    {"value": "medium_high", "label": "中高风"},
    {"value": "high", "label": "高风"},
)

AC_EXTRA_FLAGS: tuple[tuple[str, str], ...] = (
    ("sleep", "睡眠模式"),
    ("light", "屏显灯光"),
    ("quiet", "静音模式"),
    ("lower_outlet", "下出风"),
    ("anti_direct", "防直吹"),
    ("turbo", "强劲模式"),
    ("xfan", "干燥防霉"),
    ("health", "健康净化"),
)

ASS_HEAT_MODE_OPTIONS: tuple[dict[str, str], ...] = (
    {"value": "off", "label": "辅热关"},
    {"value": "on", "label": "辅热开"},
    {"value": "auto", "label": "自动辅热"},
)


def validate_ac_mode_constraints(
    mode: str | None,
    prop: str | None,
    value: Any,
) -> tuple[bool, str]:
    """Shared KFR-72LW mode-constraint validator reused by automation hub."""
    m = (mode or "").strip().lower()
    p = (prop or "").strip().lower()
    if m == "auto":
        if p == "target_temperature":
            return False, "自动模式下不可调节设定温度"
        if p == "sleep" and bool(value):
            return False, "自动模式下不能开启睡眠模式"
        if p in ("quiet", "turbo") and bool(value):
            return False, "静音和强劲仅可在制冷或制热模式下开启"
        if p in ("auxiliary_heat_mode", "auxiliary_heat"):
            return False, "电辅热仅可在制热模式下设置"
    elif m == "dry":
        if p == "fan_speed" and str(value or "").strip().lower() != "low":
            return False, "除湿模式下强制低风速，不可调整为其他风速"
        if p == "sleep" and bool(value):
            return False, "除湿模式下不能开启睡眠模式"
        if p in ("quiet", "turbo") and bool(value):
            return False, "静音和强劲仅可在制冷或制热模式下开启"
        if p in ("auxiliary_heat_mode", "auxiliary_heat"):
            return False, "电辅热仅可在制热模式下设置"
    elif m == "fan":
        if p == "sleep" and bool(value):
            return False, "送风模式下不能开启睡眠模式"
        if p in ("quiet", "turbo") and bool(value):
            return False, "静音和强劲仅可在制冷或制热模式下开启"
        if p in ("auxiliary_heat_mode", "auxiliary_heat"):
            return False, "电辅热仅可在制热模式下设置"
    elif m == "cool":
        if p in ("auxiliary_heat_mode", "auxiliary_heat"):
            return False, "电辅热仅可在制热模式下设置"
    return True, "" 

TV_REMOTE_OPTIONS: tuple[dict[str, str], ...] = (
    {"value": "up", "label": "上"},
    {"value": "down", "label": "下"},
    {"value": "left", "label": "左"},
    {"value": "right", "label": "右"},
    {"value": "confirm", "label": "确认"},
    {"value": "back", "label": "返回"},
    {"value": "home", "label": "主页"},
    {"value": "volume_up", "label": "音量+"},
    {"value": "volume_down", "label": "音量-"},
    {"value": "mute", "label": "静音"},
    {"value": "menu", "label": "菜单"},
)

TV_APP_OPTIONS: tuple[dict[str, str], ...] = (
    {"value": "bilibili", "label": "bilibili"},
    {"value": "iqiyi", "label": "爱奇艺"},
    {"value": "iptv", "label": "IPTV 直播"},
    {"value": "netease", "label": "网易云"},
)

HOTATA_MOTOR_OPTIONS: tuple[dict[str, Any], ...] = (
    {"value": 0, "label": "已停止"},
    {"value": 1, "label": "上升中"},
    {"value": 2, "label": "下降中"},
)

HOTATA_ACTIONS: tuple[dict[str, str], ...] = (
    {"value": "up", "label": "上升"},
    {"value": "down", "label": "下降"},
    {"value": "stop", "label": "停止"},
    {"value": "best_position", "label": "最佳收衣点"},
)

DREAME_ACTIONS: list[dict[str, str]] = [
    {"value": "start", "label": "开始清扫"},
    {"value": "pause", "label": "暂停清扫"},
    {"value": "charge", "label": "回充"},
    {"value": "stop", "label": "停止"},
    {"value": "auto_empty", "label": "自动集尘"},
    {"value": "wash_mop", "label": "清洗拖布"},
    {"value": "stop_washing", "label": "停止洗布"},
    {"value": "dry_mop", "label": "烘干拖布"},
    {"value": "stop_drying", "label": "停止烘干"},
    {"value": "locate", "label": "定位发声"},
]

OVEN_ACTIONS: list[dict[str, str]] = [
    {"value": "power_on", "label": "开机"},
    {"value": "power_off", "label": "关机"},
    {"value": "light_on", "label": "打开炉灯"},
    {"value": "light_off", "label": "关闭炉灯"},
    {"value": "pause", "label": "暂停烹饪"},
    {"value": "resume", "label": "继续烹饪"},
    {"value": "stop", "label": "停止烹饪"},
]


@dataclass(frozen=True, slots=True)
class CapabilitySpec:
    """Normalized metadata for a single device property / control capability."""

    device_type: str
    capability: str
    display_name: str
    property: str
    data_type: str  # bool | number | enum | string
    action: str | None = None
    event: str | None = None
    allowed_values: tuple[dict[str, Any], ...] = ()
    min_value: float | None = None
    max_value: float | None = None
    step: float | None = None
    unit: str = ""
    readable: bool = True
    writable: bool = False
    trigger_supported: bool = True
    condition_supported: bool = True
    action_supported: bool = False
    schedule_supported: bool = False
    availability: str = "available"  # available | read_only | unsupported | unverified
    constraints: tuple[str, ...] = ()
    confirmation_required: bool = False
    safety_level: str = "normal"  # normal | caution | high
    verification_status: str = "verified"  # verified | code_only | unverified
    unattended_safe: bool = True
    supports_delay_off: bool = False

    def to_registry_dict(self, device_id: str) -> dict[str, Any]:
        """Serialize full A6-3 capability descriptor."""
        return {
            "device_type": self.device_type,
            "device_id": device_id,
            "capability": self.capability,
            "display_name": self.display_name,
            "property": self.property,
            "action": self.action,
            "event": self.event,
            "data_type": self.data_type,
            "allowed_values": [dict(o) for o in self.allowed_values],
            "min": self.min_value,
            "max": self.max_value,
            "step": self.step,
            "unit": self.unit,
            "readable": self.readable,
            "writable": self.writable,
            "trigger_supported": self.trigger_supported,
            "condition_supported": self.condition_supported,
            "action_supported": self.action_supported,
            "schedule_supported": self.schedule_supported,
            "availability": self.availability,
            "constraints": list(self.constraints),
            "confirmation_required": self.confirmation_required,
            "safety_level": self.safety_level,
            "verification_status": self.verification_status,
            "unattended_safe": self.unattended_safe,
            "supports_delay_off": self.supports_delay_off,
        }

    def to_legacy_property_dict(self) -> dict[str, Any]:
        """Serialize backwards-compatible property descriptor for automations UI."""
        out: dict[str, Any] = {
            "key": self.property,
            "label": self.display_name,
            "type": self.data_type,
            "writable": self.writable,
        }
        if self.allowed_values:
            out["options"] = [dict(o) for o in self.allowed_values]
        if self.min_value is not None:
            out["min"] = self.min_value
        if self.max_value is not None:
            out["max"] = self.max_value
        if self.step is not None:
            out["step"] = self.step
        if self.unit:
            out["unit"] = self.unit
        out["trigger_supported"] = self.trigger_supported
        out["condition_supported"] = self.condition_supported
        out["action_supported"] = self.action_supported
        out["schedule_supported"] = self.schedule_supported
        out["availability"] = self.availability
        out["safety_level"] = self.safety_level
        out["confirmation_required"] = self.confirmation_required
        out["verification_status"] = self.verification_status
        out["unattended_safe"] = self.unattended_safe
        out["supports_delay_off"] = self.supports_delay_off
        if self.constraints:
            out["constraints"] = list(self.constraints)
        return out


@dataclass(frozen=True, slots=True)
class DeviceSpec:
    """Normalized descriptor for one device instance and its capabilities."""

    device_id: str
    device_type: str
    name: str
    room: str
    protocol: str
    actions: tuple[str, ...]
    capabilities: tuple[CapabilitySpec, ...]
    schedule_supported: bool = False
    verification_status: str = "verified"
    switch_property: str = "power"

    def to_legacy_device_dict(self) -> dict[str, Any]:
        """Return dict compatible with ``/api/automations/capabilities``."""
        return {
            "device_id": self.device_id,
            "device_type": self.device_type,
            "name": self.name,
            "room": self.room,
            "protocol": self.protocol,
            "switch_property": self.switch_property,
            "schedule_supported": self.schedule_supported,
            "verification_status": self.verification_status,
            "properties": [cap.to_legacy_property_dict() for cap in self.capabilities],
            "actions": list(self.actions),
        }

    def get_capability(self, prop: str) -> CapabilitySpec | None:
        for cap in self.capabilities:
            if cap.property == prop or cap.capability == prop:
                return cap
        return None


def _opt_tuple(options: list[dict[str, Any]] | tuple[dict[str, Any], ...]) -> tuple[dict[str, Any], ...]:
    return tuple(dict(item) for item in options)


STATIC_DEVICE_SPECS: tuple[DeviceSpec, ...] = (
    DeviceSpec(
        device_id="aupu",
        device_type="bath_heater",
        switch_property="mode",  # standby is mode=0, not an independent switch
        name="奥普浴霸",
        room="厨卫",
        protocol="miIO LAN",
        actions=("device_set_mode", "device_set_value", "device_off"),
        schedule_supported=True,
        capabilities=(
            CapabilitySpec(
                device_type="bath_heater",
                capability="mode",
                display_name="运行模式",
                property="mode",
                data_type="enum",
                action="device_set_mode",
                allowed_values=AUPU_MODE_OPTIONS,
                writable=True,
                action_supported=True,
                schedule_supported=True,
                safety_level="caution",
                constraints=("power_off_schedule_supported",),
            ),
            CapabilitySpec(
                device_type="bath_heater",
                capability="light",
                display_name="主照明",
                property="light",
                data_type="bool",
                action="device_set_value",
                writable=True,
                action_supported=True,
            ),
            CapabilitySpec(
                device_type="bath_heater",
                capability="external_light",
                display_name="外部灯光",
                property="external_light",
                data_type="bool",
                action="device_set_value",
                writable=True,
                action_supported=True,
            ),
        ),
    ),
    DeviceSpec(
        device_id="water-heater",
        device_type="water_heater",
        name="燃气热水器",
        room="厨卫",
        protocol="华为智慧生活 MQTT",
        actions=("device_set_value", "device_set_mode", "device_on", "device_off"),
        schedule_supported=True,
        capabilities=(
            CapabilitySpec(
                device_type="water_heater",
                capability="preheat",
                display_name="一键零冷水",
                property="preheat",
                data_type="bool",
                action="device_set_value",
                writable=True,
                action_supported=True,
                schedule_supported=True,
                constraints=("supports_auto_off_timer",),
            ),
            CapabilitySpec(
                device_type="water_heater",
                capability="power",
                display_name="电源开关",
                property="power",
                data_type="bool",
                action="device_on",
                writable=True,
                action_supported=True,
            ),
            CapabilitySpec(
                device_type="water_heater",
                capability="boost",
                display_name="增压模式",
                property="boost",
                data_type="bool",
                action="device_set_value",
                writable=True,
                action_supported=True,
            ),
            CapabilitySpec(
                device_type="water_heater",
                capability="target_temperature",
                display_name="设定水温(℃)",
                property="target_temperature",
                data_type="number",
                action="device_set_value",
                min_value=35,
                max_value=60,
                step=1,
                unit="℃",
                writable=True,
                action_supported=True,
                safety_level="caution",
            ),
            CapabilitySpec(
                device_type="water_heater",
                capability="current_temperature",
                display_name="进水温度(℃)",
                property="current_temperature",
                data_type="number",
                unit="℃",
                writable=False,
                availability="read_only",
            ),
            CapabilitySpec(
                device_type="water_heater",
                capability="burning",
                display_name="燃烧状态",
                property="burning",
                data_type="bool",
                event="burning_changed",
                writable=False,
                availability="read_only",
            ),
            CapabilitySpec(
                device_type="water_heater",
                capability="mode",
                display_name="用水模式",
                property="mode",
                data_type="enum",
                action="device_set_mode",
                allowed_values=WATER_HEATER_MODE_OPTIONS,
                writable=True,
                action_supported=True,
            ),
        ),
    ),
    DeviceSpec(
        device_id="purifier",
        device_type="purifier",
        name="史密斯净水机",
        switch_property="heating",
        room="厨卫",
        protocol="AI-LiNK",
        actions=("device_set_value", "device_on", "device_off"),
        schedule_supported=True,
        capabilities=(
            CapabilitySpec(
                device_type="purifier",
                capability="heating",
                display_name="加热开关",
                property="heating",
                data_type="bool",
                action="device_set_value",
                writable=True,
                action_supported=True,
                schedule_supported=True,
            ),
            CapabilitySpec(
                device_type="purifier",
                capability="keep_warm",
                display_name="保温温度(℃)",
                property="keep_warm",
                data_type="number",
                action="device_set_value",
                min_value=45,
                max_value=98,
                step=1,
                unit="℃",
                writable=True,
                action_supported=True,
                safety_level="caution",
            ),
            CapabilitySpec(
                device_type="purifier",
                capability="refill",
                display_name="补水模式",
                property="refill",
                data_type="enum",
                action="device_set_value",
                allowed_values=PURIFIER_REFILL_OPTIONS,
                writable=True,
                action_supported=True,
            ),
            CapabilitySpec(
                device_type="purifier",
                capability="tds",
                display_name="净水 TDS",
                property="tds",
                data_type="number",
                unit="ppm",
                writable=False,
                availability="read_only",
            ),
        ),
    ),
    DeviceSpec(
        device_id="opple",
        device_type="light",
        name="欧普照明",
        room="客厅",
        protocol="LAN",
        actions=("device_on", "device_off", "device_set_value"),
        capabilities=(
            CapabilitySpec(
                device_type="light",
                capability="power",
                display_name="开关",
                property="power",
                data_type="bool",
                action="device_on",
                writable=True,
                action_supported=True,
            ),
            CapabilitySpec(
                device_type="light",
                capability="brightness",
                display_name="亮度(%)",
                property="brightness",
                data_type="number",
                action="device_set_value",
                min_value=4,
                max_value=100,
                step=1,
                unit="%",
                writable=True,
                action_supported=True,
            ),
            CapabilitySpec(
                device_type="light",
                capability="color_temperature",
                display_name="色温(K)",
                property="color_temperature",
                data_type="number",
                action="device_set_value",
                min_value=2700,
                max_value=6500,
                step=100,
                unit="K",
                writable=True,
                action_supported=True,
            ),
        ),
    ),
    DeviceSpec(
        device_id="plug",
        device_type="plug",
        name="米家智能插座",
        room="客厅",
        protocol="miIO LAN",
        actions=("device_on", "device_off"),
        schedule_supported=True,
        capabilities=(
            CapabilitySpec(
                device_type="plug",
                capability="power",
                display_name="通电开关",
                property="power",
                data_type="bool",
                action="device_on",
                writable=True,
                action_supported=True,
                schedule_supported=True,
            ),
            CapabilitySpec(
                device_type="plug",
                capability="power_w",
                display_name="实时功率(W)",
                property="power_w",
                data_type="number",
                unit="W",
                writable=False,
                availability="read_only",
            ),
        ),
    ),
    DeviceSpec(
        device_id="tv",
        device_type="tv",
        name="索尼电视",
        room="客厅",
        protocol="BRAVIA LAN",
        actions=("device_on", "device_off", "device_set_value", "device_set_mode"),
        schedule_supported=True,
        capabilities=(
            CapabilitySpec(
                device_type="tv",
                capability="power",
                display_name="电源状态",
                property="power",
                data_type="bool",
                action="device_on",
                writable=True,
                action_supported=True,
                schedule_supported=True,
            ),
            CapabilitySpec(
                device_type="tv",
                capability="volume",
                display_name="音量(%)",
                property="volume",
                data_type="number",
                action="device_set_value",
                min_value=0,
                max_value=100,
                step=1,
                unit="%",
                writable=True,
                action_supported=True,
            ),
            CapabilitySpec(
                device_type="tv",
                capability="mute",
                display_name="静音",
                property="mute",
                data_type="bool",
                action="device_set_value",
                writable=True,
                action_supported=True,
            ),
            CapabilitySpec(
                device_type="tv",
                capability="remote",
                display_name="遥控按键",
                property="remote",
                data_type="enum",
                action="device_set_mode",
                allowed_values=TV_REMOTE_OPTIONS,
                readable=False,
                writable=True,
                trigger_supported=False,
                condition_supported=False,
                action_supported=True,
            ),
            CapabilitySpec(
                device_type="tv",
                capability="launch_app",
                display_name="启动应用",
                property="launch_app",
                data_type="enum",
                action="device_set_mode",
                allowed_values=TV_APP_OPTIONS,
                readable=False,
                writable=True,
                trigger_supported=False,
                condition_supported=False,
                action_supported=True,
                schedule_supported=True,
            ),
            CapabilitySpec(
                device_type="tv",
                capability="input_uri",
                display_name="切换信号源",
                property="input_uri",
                data_type="string",
                action="device_set_value",
                readable=True,
                writable=True,
                trigger_supported=False,
                condition_supported=False,
                action_supported=True,
                schedule_supported=True,
            ),
        ),
    ),
    DeviceSpec(
        device_id="hood",
        device_type="hood",
        name="史密斯油烟机",
        room="厨卫",
        protocol="AI-LiNK",
        actions=("device_on", "device_off", "device_set_value"),
        capabilities=(
            CapabilitySpec(
                device_type="hood",
                capability="power",
                display_name="电源开关",
                property="power",
                data_type="bool",
                action="device_on",
                writable=True,
                action_supported=True,
            ),
            CapabilitySpec(
                device_type="hood",
                capability="light",
                display_name="灶台照明",
                property="light",
                data_type="bool",
                action="device_set_value",
                writable=True,
                action_supported=True,
            ),
            CapabilitySpec(
                device_type="hood",
                capability="wind_speed",
                display_name="风速档位(0-4)",
                property="wind_speed",
                data_type="number",
                action="device_set_value",
                min_value=0,
                max_value=4,
                step=1,
                writable=True,
                action_supported=True,
            ),
            CapabilitySpec(
                device_type="hood",
                capability="delay_minutes",
                display_name="延时关机(分钟)",
                property="delay_minutes",
                data_type="number",
                action="device_set_value",
                min_value=0,
                max_value=3,
                step=1,
                unit="min",
                writable=True,
                action_supported=True,
            ),
            CapabilitySpec(
                device_type="hood",
                capability="linkage",
                display_name="烟灶联动",
                property="linkage",
                data_type="bool",
                action="device_set_value",
                writable=True,
                action_supported=True,
            ),
            CapabilitySpec(
                device_type="hood",
                capability="cleaning_lock",
                display_name="清洁锁屏",
                property="cleaning_lock",
                data_type="bool",
                action="device_set_value",
                writable=True,
                action_supported=True,
                safety_level="caution",
            ),
        ),
    ),
    DeviceSpec(
        device_id="oven",
        device_type="oven",
        name="史密斯蒸烤箱",
        room="厨卫",
        protocol="AI-LiNK",
        actions=("device_set_mode", "device_off"),
        schedule_supported=True,
        capabilities=(
            CapabilitySpec(
                device_type="oven",
                capability="power",
                display_name="电源状态",
                property="power",
                data_type="bool",
                writable=False,
                availability="read_only",
            ),
            CapabilitySpec(
                device_type="oven",
                capability="door_open",
                display_name="炉门状态",
                property="door_open",
                data_type="bool",
                event="door_state_changed",
                writable=False,
                availability="read_only",
                safety_level="high",
            ),
            CapabilitySpec(
                device_type="oven",
                capability="device_status",
                display_name="工作状态",
                property="device_status",
                data_type="string",
                writable=False,
                availability="read_only",
            ),
            CapabilitySpec(
                device_type="oven",
                capability="action",
                display_name="控制指令",
                property="action",
                data_type="enum",
                action="device_set_mode",
                allowed_values=_opt_tuple(OVEN_ACTIONS),
                writable=True,
                trigger_supported=False,
                condition_supported=False,
                action_supported=True,
                schedule_supported=True,
                constraints=("cooking_requires_door_closed",),
                confirmation_required=True,
                safety_level="high",
            ),
        ),
    ),
    DeviceSpec(
        device_id="dreame",
        device_type="vacuum",
        name="追觅扫地机",
        room="阳台",
        protocol="Dreamehome",
        actions=("device_set_mode",),
        capabilities=(
            CapabilitySpec(
                device_type="vacuum",
                capability="state",
                display_name="工作状态",
                property="state",
                data_type="string",
                writable=False,
                availability="read_only",
            ),
            CapabilitySpec(
                device_type="vacuum",
                capability="battery",
                display_name="电量(%)",
                property="battery",
                data_type="number",
                unit="%",
                min_value=0,
                max_value=100,
                writable=False,
                availability="read_only",
            ),
            CapabilitySpec(
                device_type="vacuum",
                capability="action",
                display_name="执行动作",
                property="action",
                data_type="enum",
                action="device_set_mode",
                allowed_values=_opt_tuple(DREAME_ACTIONS),
                writable=True,
                trigger_supported=False,
                condition_supported=False,
                action_supported=True,
            ),
        ),
    ),
    DeviceSpec(
        device_id="hotata",
        device_type="drying_rack",
        name="好太太晾衣机",
        room="阳台",
        protocol="好太太 Cloud (按需)",
        actions=("device_set_value", "device_set_mode"),
        capabilities=(
            CapabilitySpec(
                device_type="drying_rack",
                capability="light",
                display_name="晾衣机照明",
                property="light",
                data_type="bool",
                action="device_set_value",
                writable=True,
                action_supported=True,
                constraints=("on_demand_no_background_polling",),
            ),
            CapabilitySpec(
                device_type="drying_rack",
                capability="disinfection",
                display_name="紫外线除菌",
                property="disinfection",
                data_type="bool",
                action="device_set_value",
                writable=True,
                action_supported=True,
                safety_level="caution",
                constraints=("on_demand_no_background_polling",),
            ),
            CapabilitySpec(
                device_type="drying_rack",
                capability="motor_mode",
                display_name="电机状态",
                property="motor_mode",
                data_type="enum",
                allowed_values=HOTATA_MOTOR_OPTIONS,
                writable=False,
                availability="read_only",
            ),
            CapabilitySpec(
                device_type="drying_rack",
                capability="action",
                display_name="升降控制",
                property="action",
                data_type="enum",
                action="device_set_mode",
                allowed_values=HOTATA_ACTIONS,
                writable=True,
                trigger_supported=False,
                condition_supported=False,
                action_supported=True,
                schedule_supported=False,
                safety_level="high",
                unattended_safe=False,
                constraints=("on_demand_no_background_polling", "manual_supervision_only"),
            ),
        ),
    ),
    DeviceSpec(
        device_id="ezviz",
        device_type="camera",
        name="萤石摄像头",
        room="全屋",
        protocol="RTSP/ONVIF LAN",
        actions=(),
        capabilities=(
            CapabilitySpec(
                device_type="camera",
                capability="online_count",
                display_name="在线摄像头数",
                property="online_count",
                data_type="number",
                writable=False,
                availability="read_only",
            ),
            CapabilitySpec(
                device_type="camera",
                capability="total_count",
                display_name="摄像头总数",
                property="total_count",
                data_type="number",
                writable=False,
                availability="read_only",
            ),
            CapabilitySpec(
                device_type="camera",
                capability="all_online",
                display_name="全部在线",
                property="all_online",
                data_type="bool",
                event="camera_online_changed",
                writable=False,
                availability="read_only",
            ),
        ),
    ),
    DeviceSpec(
        device_id="xiaomi-scale",
        device_type="scale",
        name="小米体脂秤",
        room="主卧",
        protocol="BLE (历史汇总)",
        actions=(),
        capabilities=(
            CapabilitySpec(
                device_type="scale",
                capability="latest_kg",
                display_name="最新体重(kg)",
                property="latest_kg",
                data_type="number",
                unit="kg",
                writable=False,
                availability="read_only",
            ),
            CapabilitySpec(
                device_type="scale",
                capability="count",
                display_name="近期记录数",
                property="count",
                data_type="number",
                writable=False,
                availability="read_only",
            ),
        ),
    ),
    DeviceSpec(
        device_id="ais-light",
        device_type="light",
        name="蓝牙灯具(AIS)",
        room="未分配",
        protocol="BLE GATT",
        actions=(),
        verification_status="unverified",
        capabilities=(
            CapabilitySpec(
                device_type="light",
                capability="power",
                display_name="开关(待实机验证)",
                property="power",
                data_type="bool",
                writable=False,
                trigger_supported=False,
                condition_supported=False,
                action_supported=False,
                availability="unverified",
                verification_status="unverified",
                constraints=("pending_hardware_binding",),
            ),
        ),
    ),
)


def build_ac_device_spec(dev: dict[str, Any]) -> DeviceSpec:
    """Build a DeviceSpec dynamically matching one discovered Gree AC's capabilities."""
    did = f"ac:{dev['id']}"
    dcaps = dev.get("capabilities") or {}
    caps: list[CapabilitySpec] = [
        CapabilitySpec(
            device_type="ac",
            capability="power",
            display_name="电源开关",
            property="power",
            data_type="bool",
            action="device_on",
            writable=True,
            action_supported=True,
            schedule_supported=True,
        ),
        CapabilitySpec(
            device_type="ac",
            capability="mode",
            display_name="运行模式",
            property="mode",
            data_type="enum",
            action="device_set_mode",
            allowed_values=AC_MODE_OPTIONS,
            writable=True,
            action_supported=True,
            schedule_supported=True,
        ),
        CapabilitySpec(
            device_type="ac",
            capability="target_temperature",
            display_name="目标温度(℃)",
            property="target_temperature",
            data_type="number",
            action="device_set_value",
            min_value=16,
            max_value=30,
            step=0.5,
            unit="℃",
            writable=True,
            action_supported=True,
            schedule_supported=True,
        ),
        CapabilitySpec(
            device_type="ac",
            capability="current_temperature",
            display_name="当前室温(℃)",
            property="current_temperature",
            data_type="number",
            unit="℃",
            writable=False,
            availability="read_only",
        ),
        CapabilitySpec(
            device_type="ac",
            capability="fan_speed",
            display_name="风速",
            property="fan_speed",
            data_type="enum",
            action="device_set_value",
            allowed_values=AC_FAN_SPEED_OPTIONS,
            writable=True,
            action_supported=True,
        ),
    ]
    v_opts = dcaps.get("vertical_swing") or []
    if v_opts:
        caps.append(
            CapabilitySpec(
                device_type="ac",
                capability="vertical_swing",
                display_name="上下风向",
                property="vertical_swing",
                data_type="enum",
                action="device_set_value",
                allowed_values=tuple({"value": v, "label": VERTICAL_SWING_LABELS.get(v, v)} for v in v_opts),
                writable=True,
                action_supported=True,
            )
        )
    h_opts = dcaps.get("horizontal_swing") or []
    if h_opts:
        caps.append(
            CapabilitySpec(
                device_type="ac",
                capability="horizontal_swing",
                display_name="左右风向",
                property="horizontal_swing",
                data_type="enum",
                action="device_set_value",
                allowed_values=tuple({"value": v, "label": HORIZONTAL_SWING_LABELS.get(v, v)} for v in h_opts),
                writable=True,
                action_supported=True,
            )
        )
    for flag, label in AC_EXTRA_FLAGS:
        if dcaps.get(flag):
            constraints: tuple[str, ...] = ()
            if dcaps.get("mode_constraints"):
                if flag == "sleep":
                    constraints = ("cool_heat_only",)
                elif flag in ("quiet", "turbo"):
                    constraints = ("cool_heat_only", "quiet_turbo_exclusive")
            caps.append(
                CapabilitySpec(
                    device_type="ac",
                    capability=flag,
                    display_name=label,
                    property=flag,
                    data_type="bool",
                    action="device_set_value",
                    writable=True,
                    action_supported=True,
                    constraints=constraints,
                )
            )
    if dcaps.get("auxiliary_heat_tri_state"):
        caps.append(
            CapabilitySpec(
                device_type="ac",
                capability="auxiliary_heat_mode",
                display_name="电辅热",
                property="auxiliary_heat_mode",
                data_type="enum",
                action="device_set_mode",
                allowed_values=ASS_HEAT_MODE_OPTIONS,
                writable=True,
                action_supported=True,
                constraints=("heat_mode_only",),
            )
        )
    if dcaps.get("defrost_status"):
        caps.append(
            CapabilitySpec(
                device_type="ac",
                capability="defrost",
                display_name="化霜状态",
                property="defrost",
                data_type="bool",
                writable=False,
                availability="read_only",
            )
        )
    if dcaps.get("auto_clean_status"):
        caps.append(
            CapabilitySpec(
                device_type="ac",
                capability="auto_clean",
                display_name="自动清洁状态",
                property="auto_clean",
                data_type="bool",
                writable=False,
                availability="read_only",
            )
        )
    if dcaps.get("mode_constraints"):
        caps.append(
            CapabilitySpec(
                device_type="ac",
                capability="steady_heat",
                display_name="8℃保温状态",
                property="steady_heat",
                data_type="bool",
                writable=False,
                availability="read_only",
                verification_status="code_only",
            )
        )
    return DeviceSpec(
        device_id=did,
        device_type="ac",
        name=f"{dev.get('room') or dev['id']}空调",
        room=dev.get("room") or "空调",
        protocol="Gree UDP",
        actions=("device_on", "device_off", "device_set_mode", "device_set_value"),
        capabilities=tuple(caps),
        schedule_supported=True,
    )


def build_ezviz_camera_spec(cam: Any, cloud_info: dict[str, Any]) -> DeviceSpec:
    """Build per-camera capability spec from verified LAN + Ezviz Open Platform capabilities."""
    cid = f"ezviz:{cam.camera_id}"
    caps_map = cloud_info.get("capabilities") if isinstance(cloud_info.get("capabilities"), dict) else {}
    caps: list[CapabilitySpec] = [
        CapabilitySpec(
            device_type="camera",
            capability="online",
            display_name="在线状态",
            property="online",
            data_type="bool",
            writable=False,
            availability="read_only",
        ),
        CapabilitySpec(
            device_type="camera",
            capability="last_event_type",
            display_name="最近告警事件",
            property="last_event_type",
            data_type="enum",
            allowed_values=(
                {"value": "motion_detected", "label": "移动侦测告警"},
                {"value": "human_detected", "label": "人形检测告警"},
                {"value": "camera_offline", "label": "设备离线"},
                {"value": "camera_online", "label": "设备恢复在线"},
                {"value": "privacy_changed", "label": "镜头遮蔽变化"},
                {"value": "defence_changed", "label": "布撤防变化"},
            ),
            writable=False,
            availability="read_only",
        ),
        CapabilitySpec(
            device_type="camera",
            capability="capture",
            display_name="本地抓拍留存",
            property="capture",
            data_type="bool",
            action="device_set_value",
            writable=True,
            action_supported=True,
            schedule_supported=True,
        ),
    ]
    actions = ["device_set_value"]
    if caps_map.get("privacy_mask"):
        caps.append(
            CapabilitySpec(
                device_type="camera",
                capability="privacy_mask",
                display_name="镜头遮蔽(隐私)",
                property="privacy_mask",
                data_type="bool",
                action="device_set_value",
                writable=True,
                action_supported=True,
                schedule_supported=True,
            )
        )
    if caps_map.get("defence"):
        caps.append(
            CapabilitySpec(
                device_type="camera",
                capability="defence",
                display_name="布防开关",
                property="defence",
                data_type="bool",
                action="device_set_value",
                writable=True,
                action_supported=True,
                schedule_supported=True,
            )
        )
    if caps_map.get("indicator_light"):
        caps.append(
            CapabilitySpec(
                device_type="camera",
                capability="indicator_light",
                display_name="指示灯",
                property="indicator_light",
                data_type="bool",
                action="device_set_value",
                writable=True,
                action_supported=True,
                schedule_supported=True,
            )
        )
    if caps_map.get("ptz_presets"):
        caps.append(
            CapabilitySpec(
                device_type="camera",
                capability="preset_index",
                display_name="云台预置点",
                property="preset_index",
                data_type="number",
                action="device_set_value",
                min_value=1,
                max_value=12,
                step=1,
                writable=True,
                action_supported=True,
                schedule_supported=True,
            )
        )
    room = "客厅" if "客厅" in cam.name else ("卧室" if ("卧" in cam.name) else "安防")
    return DeviceSpec(
        device_id=cid,
        device_type="camera",
        name=cam.name,
        room=room,
        protocol="RTSP/ONVIF + Ezviz Open API",
        actions=tuple(actions),
        capabilities=tuple(caps),
        schedule_supported=True,
    )


LOCK_BASE_EVENT_OPTIONS: tuple[dict[str, str], ...] = (
    {"value": "unlocked_outside", "label": "门外开锁"},
    {"value": "unlocked_inside", "label": "门内开锁"},
    {"value": "doorbell_ring", "label": "有人按门铃"},
    {"value": "human_wandering", "label": "门口异常徘徊"},
    {"value": "alarm", "label": "门锁异常告警"},
    {"value": "low_battery", "label": "门锁电量偏低"},
    {"value": "offline", "label": "门锁离线"},
)

LOCK_DOOR_SENSOR_EVENT_OPTION: dict[str, str] = {
    "value": "door_open_too_long",
    "label": "入户门未关超时",
}

LOCK_SLEEP_STATE_OPTIONS: tuple[dict[str, str], ...] = (
    {"value": "online", "label": "在线唤醒"},
    {"value": "sleeping", "label": "休眠省电"},
    {"value": "offline", "label": "离线"},
    {"value": "unknown", "label": "未知"},
)

LOCK_DIRECTION_OPTIONS: tuple[dict[str, str], ...] = (
    {"value": "outside", "label": "门外"},
    {"value": "inside", "label": "门内"},
    {"value": "remote", "label": "远程"},
    {"value": "unknown", "label": "未知"},
)


def is_lock_device_id(device_id: str | None) -> bool:
    """Return True when device_id targets the smart lock (always control-forbidden in automation/timers)."""
    s = str(device_id or "").strip().lower()
    return s == "lock" or s.startswith("lock:")


def lock_supports_door_sensor(smart_lock_service: Any = None, device: dict[str, Any] | None = None) -> bool:
    """Return True ONLY when real hardware door-contact sensor support is explicitly confirmed."""
    def _caps_confirm(caps: Any) -> bool:
        if not isinstance(caps, dict):
            return False
        for key in ("supports_door_sensor", "support_door_sensor", "door_sensor"):
            val = caps.get(key)
            if val is True or (isinstance(val, int) and val == 1):
                return True
        return False

    if isinstance(device, dict):
        if device.get("supports_door_sensor") is True:
            return True
        return _caps_confirm(device.get("capabilities"))

    if smart_lock_service is None:
        return False
    if getattr(smart_lock_service, "supports_door_sensor", False) is True:
        return True
    list_fn = getattr(smart_lock_service, "list_devices", None)
    if callable(list_fn):
        try:
            devices = list_fn() or []
            for dev in devices:
                if isinstance(dev, dict) and (
                    dev.get("supports_door_sensor") is True or _caps_confirm(dev.get("capabilities"))
                ):
                    return True
        except Exception as exc:
            logger.debug("lock door sensor probe skipped: %s", type(exc).__name__)
    return False


def build_lock_device_spec(
    smart_lock_service: Any = None,
    *,
    device: dict[str, Any] | None = None,
) -> DeviceSpec:
    """Build strictly trigger/condition-only DeviceSpec for the Smart Lock (ZERO actions / ZERO schedules)."""
    supports_door_sensor = lock_supports_door_sensor(smart_lock_service, device)
    event_options = (
        LOCK_BASE_EVENT_OPTIONS + (LOCK_DOOR_SENSOR_EVENT_OPTION,)
        if supports_door_sensor
        else LOCK_BASE_EVENT_OPTIONS
    )

    caps: list[CapabilitySpec] = [
        CapabilitySpec(
            device_type="lock",
            capability="unlocked_outside",
            display_name="门外开锁",
            property="unlocked_outside",
            data_type="string",
            event="unlocked_outside",
            readable=False,
            writable=False,
            trigger_supported=True,
            condition_supported=False,
            action_supported=False,
            schedule_supported=False,
            availability="read_only",
            unattended_safe=False,
            constraints=("trigger_only_no_control",),
        ),
        CapabilitySpec(
            device_type="lock",
            capability="unlocked_inside",
            display_name="门内开锁",
            property="unlocked_inside",
            data_type="string",
            event="unlocked_inside",
            readable=False,
            writable=False,
            trigger_supported=True,
            condition_supported=False,
            action_supported=False,
            schedule_supported=False,
            availability="read_only",
            unattended_safe=False,
            constraints=("trigger_only_no_control",),
        ),
        CapabilitySpec(
            device_type="lock",
            capability="doorbell_ring",
            display_name="有人按门铃",
            property="doorbell_ring",
            data_type="string",
            event="doorbell_ring",
            readable=False,
            writable=False,
            trigger_supported=True,
            condition_supported=False,
            action_supported=False,
            schedule_supported=False,
            availability="read_only",
            unattended_safe=False,
            constraints=("trigger_only_no_control",),
        ),
        CapabilitySpec(
            device_type="lock",
            capability="human_wandering",
            display_name="门口异常徘徊",
            property="human_wandering",
            data_type="string",
            event="human_wandering",
            readable=False,
            writable=False,
            trigger_supported=True,
            condition_supported=False,
            action_supported=False,
            schedule_supported=False,
            availability="read_only",
            safety_level="caution",
            unattended_safe=False,
            constraints=("trigger_only_no_control",),
        ),
        CapabilitySpec(
            device_type="lock",
            capability="alarm",
            display_name="门锁异常告警",
            property="alarm",
            data_type="string",
            event="alarm",
            readable=False,
            writable=False,
            trigger_supported=True,
            condition_supported=False,
            action_supported=False,
            schedule_supported=False,
            availability="read_only",
            safety_level="high",
            unattended_safe=False,
            constraints=("trigger_only_no_control",),
        ),
        CapabilitySpec(
            device_type="lock",
            capability="low_battery",
            display_name="门锁电量偏低",
            property="low_battery",
            data_type="string",
            event="low_battery",
            readable=False,
            writable=False,
            trigger_supported=True,
            condition_supported=False,
            action_supported=False,
            schedule_supported=False,
            availability="read_only",
            safety_level="caution",
            unattended_safe=False,
            constraints=("trigger_only_no_control",),
        ),
        CapabilitySpec(
            device_type="lock",
            capability="offline",
            display_name="门锁离线",
            property="offline",
            data_type="string",
            event="offline",
            readable=False,
            writable=False,
            trigger_supported=True,
            condition_supported=False,
            action_supported=False,
            schedule_supported=False,
            availability="read_only",
            safety_level="caution",
            unattended_safe=False,
            constraints=("trigger_only_no_control",),
        ),
    ]
    if supports_door_sensor:
        caps.append(
            CapabilitySpec(
                device_type="lock",
                capability="door_open_too_long",
                display_name="入户门未关超时",
                property="door_open_too_long",
                data_type="string",
                event="door_open_too_long",
                readable=False,
                writable=False,
                trigger_supported=True,
                condition_supported=False,
                action_supported=False,
                schedule_supported=False,
                availability="read_only",
                safety_level="caution",
                unattended_safe=False,
                constraints=("trigger_only_no_control", "requires_door_sensor"),
            )
        )

    # Read-only condition properties (NEVER writable / NEVER action / NEVER schedulable)
    caps.extend(
        [
            CapabilitySpec(
                device_type="lock",
                capability="online",
                display_name="在线状态",
                property="online",
                data_type="bool",
                readable=True,
                writable=False,
                trigger_supported=False,
                condition_supported=True,
                action_supported=False,
                schedule_supported=False,
                availability="read_only",
                unattended_safe=False,
            ),
            CapabilitySpec(
                device_type="lock",
                capability="sleep_state",
                display_name="通信/休眠状态",
                property="sleep_state",
                data_type="enum",
                allowed_values=LOCK_SLEEP_STATE_OPTIONS,
                readable=True,
                writable=False,
                trigger_supported=False,
                condition_supported=True,
                action_supported=False,
                schedule_supported=False,
                availability="read_only",
                unattended_safe=False,
            ),
            CapabilitySpec(
                device_type="lock",
                capability="battery_pct",
                display_name="门锁电量(%)",
                property="battery_pct",
                data_type="number",
                min_value=0,
                max_value=100,
                step=1,
                unit="%",
                readable=True,
                writable=False,
                trigger_supported=False,
                condition_supported=True,
                action_supported=False,
                schedule_supported=False,
                availability="read_only",
                unattended_safe=False,
            ),
            CapabilitySpec(
                device_type="lock",
                capability="last_event_type",
                display_name="最近事件类型",
                property="last_event_type",
                data_type="enum",
                allowed_values=event_options,
                readable=True,
                writable=False,
                trigger_supported=False,
                condition_supported=True,
                action_supported=False,
                schedule_supported=False,
                availability="read_only",
                unattended_safe=False,
            ),
            CapabilitySpec(
                device_type="lock",
                capability="last_actor_name",
                display_name="最近开锁成员",
                property="last_actor_name",
                data_type="string",
                readable=True,
                writable=False,
                trigger_supported=False,
                condition_supported=True,
                action_supported=False,
                schedule_supported=False,
                availability="read_only",
                unattended_safe=False,
            ),
            CapabilitySpec(
                device_type="lock",
                capability="last_direction",
                display_name="最近开锁方向",
                property="last_direction",
                data_type="enum",
                allowed_values=LOCK_DIRECTION_OPTIONS,
                readable=True,
                writable=False,
                trigger_supported=False,
                condition_supported=True,
                action_supported=False,
                schedule_supported=False,
                availability="read_only",
                unattended_safe=False,
            ),
        ]
    )

    did = str((device or {}).get("device_id") or "lock")
    name = str((device or {}).get("name") or "智能门锁")
    room = str((device or {}).get("group_name") or "玄关")
    return DeviceSpec(
        device_id=did,
        device_type="lock",
        name=name,
        room=room,
        protocol="KiwiOT Cloud WS (只读触发)",
        actions=(),
        capabilities=tuple(caps),
        schedule_supported=False,
    )


def build_capability_registry(main_module: Any) -> list[DeviceSpec]:
    """Return all registered device specs including dynamically discovered ACs and Ezviz cameras."""
    specs = list(STATIC_DEVICE_SPECS)
    try:
        for dev in main_module.registry.cached():
            specs.append(build_ac_device_spec(dev))
    except Exception as fallback_error:
        logger.debug("AC capabilities: %s", type(fallback_error).__name__)
    try:
        ez = getattr(main_module, "ezviz", None)
        if ez is not None:
            for cam in ez.cameras:
                cinfo = ez.cloud.camera_cloud_info(cam.camera_id, has_onvif_events=(cam.protocol == "onvif"))
                specs.append(build_ezviz_camera_spec(cam, cinfo))
    except Exception as fallback_error:
        logger.debug("camera capabilities: %s", type(fallback_error).__name__)
    try:
        smart_lock = getattr(main_module, "smart_lock", None)
        if smart_lock is not None:
            specs.append(build_lock_device_spec(smart_lock))
            list_fn = getattr(smart_lock, "list_devices", None)
            if callable(list_fn):
                for dev in list_fn() or []:
                    if isinstance(dev, dict) and dev.get("device_id") and dev["device_id"] != "lock":
                        specs.append(build_lock_device_spec(smart_lock, device=dev))
    except Exception as fallback_error:
        logger.debug("smart lock capabilities: %s", type(fallback_error).__name__)
    return specs


def get_device_spec(device_id: str, main_module: Any) -> DeviceSpec | None:
    for spec in STATIC_DEVICE_SPECS:
        if spec.device_id == device_id:
            return spec
    for spec in build_capability_registry(main_module):
        if spec.device_id == device_id:
            return spec
    return None


def get_capability_spec(device_id: str, prop: str, main_module: Any) -> CapabilitySpec | None:
    spec = get_device_spec(device_id, main_module)
    if spec is None:
        return None
    return spec.get_capability(prop)


def list_flat_capabilities(main_module: Any) -> list[dict[str, Any]]:
    """Return the flat A6-3 capability descriptor list across all devices."""
    rows: list[dict[str, Any]] = []
    for spec in build_capability_registry(main_module):
        for cap in spec.capabilities:
            rows.append(cap.to_registry_dict(spec.device_id))
    return rows


def allowed_option_values(device_id: str, prop: str, main_module: Any = None) -> set[Any]:
    """Return allowed enum option values for ``(device_id, prop)``."""
    spec = get_device_spec(device_id, main_module) if main_module is not None else next(
        (s for s in STATIC_DEVICE_SPECS if s.device_id == device_id), None
    )
    if spec is None:
        return set()
    cap = spec.get_capability(prop)
    if cap is None:
        return set()
    return {item["value"] for item in cap.allowed_values}


def validate_action_against_registry(
    device_id: str,
    action_type: str,
    prop: str | None,
    value: Any,
    main_module: Any,
    *,
    spec: DeviceSpec | None = None,
) -> tuple[bool, str]:
    """Validate an action against registry metadata when the device/property is registered.

    Conservatively returns ``(True, "")`` if a dynamic device isn't currently loaded
    in memory so existing test mocks continue to operate smoothly.
    """
    if is_lock_device_id(device_id):
        return False, "安全红线：智能门锁为只读触发设备，严禁通过自动化或定时执行控制或开锁动作"
    spec = spec or get_device_spec(device_id, main_module)
    if spec is None:
        return True, ""
    if action_type in ("device_on", "device_off"):
        return True, ""
    if not prop:
        return True, ""
    cap = spec.get_capability(prop)
    if cap is None:
        return True, ""
    if not cap.writable or not cap.action_supported:
        return False, f"设备 {spec.name} 的属性 {cap.display_name} ({prop}) 为只读或不支持控制"
    if cap.data_type == "enum" and cap.allowed_values:
        allowed = {o["value"] for o in cap.allowed_values}
        if value not in allowed:
            # Permit numeric strings / normalized lowercase enums matching device_hub coercion
            norm_str = str(value).strip().lower()
            if norm_str not in {str(a).strip().lower() for a in allowed}:
                return False, f"设备 {spec.name} 属性 {cap.display_name} 不支持取值 {value!r}"
    if cap.data_type == "number" and value is not None:
        try:
            num = float(value)
        except (TypeError, ValueError):
            return False, f"设备 {spec.name} 属性 {cap.display_name} 需要数值，收到 {value!r}"
        if cap.min_value is not None and num < cap.min_value:
            return False, f"设备 {spec.name} 属性 {cap.display_name} 不能低于 {cap.min_value}{cap.unit}"
        if cap.max_value is not None and num > cap.max_value:
            return False, f"设备 {spec.name} 属性 {cap.display_name} 不能高于 {cap.max_value}{cap.unit}"
    return True, ""


# Safe timer-allowed actions per device (strictly excludes unverified or unsafe unattended ops)
TIMER_SAFE_OVEN_ACTIONS = frozenset({"power_off", "stop", "light_on", "light_off"})
TIMER_DELAY_OFF_PROPS = frozenset({"power", "heating", "preheat", "light", "external_light", "disinfection", "mode"})


def is_timer_action_allowed(
    device_id: str,
    action_type: str,
    prop: str | None,
    value: Any,
    main_module: Any,
    *,
    spec: DeviceSpec | None = None,
) -> tuple[bool, str]:
    """Validate whether a device action is safe and supported for scheduled Timer execution."""
    if is_lock_device_id(device_id):
        return False, "安全红线：智能门锁不支持定时控制或远程开锁"
    if device_id in ("ezviz", "xiaomi-scale", "ais-light"):
        return False, f"设备 {device_id} 不支持定时控制（只读或未实机验证）"
    if device_id == "hotata" and (prop == "action" or action_type == "device_set_mode"):
        return False, "好太太晾衣机机械升降出于安全策略不支持无人值守定时"
    if device_id == "oven":
        if action_type == "device_off":
            return True, ""
        act = str(value or "").strip().lower()
        if act not in TIMER_SAFE_OVEN_ACTIONS:
            return False, "蒸烤箱定时中心仅允许安全停止/关机/炉灯控制，高温烹饪请使用蒸烤箱专属定时"
        return True, ""
    if device_id == "tv" and prop == "input_uri":
        uri = str(value or "").strip()
        if not uri.startswith("extInput:"):
            return False, "电视信号源 URI 必须以 extInput: 开头"
        return True, ""
    spec = spec or get_device_spec(device_id, main_module)
    valid, reason = validate_action_against_registry(device_id, action_type, prop, value, main_module, spec=spec)
    if not valid:
        return False, reason
    if spec is None:
        return False, f"未识别的设备 {device_id}"
    if prop:
        cap = spec.get_capability(prop)
        if cap is not None and not cap.unattended_safe:
            return False, f"设备 {spec.name} 的 {cap.display_name} 不允许无人值守定时执行"
    return True, ""


def build_timer_catalog(main_module: Any) -> dict[str, Any]:
    """Build dynamic room-grouped device & scene action catalog for Timer Center V2.0."""
    specs = build_capability_registry(main_module)
    tv_inputs: list[dict[str, Any]] = []
    try:
        cached_tv = getattr(main_module.sony_tv, "_cached_status", None) or {}
        if isinstance(cached_tv, dict) and isinstance(cached_tv.get("inputs"), list):
            tv_inputs = [
                {"value": inp["uri"], "label": f"{inp.get('title') or inp['uri']}{'' if inp.get('connected') else ' (未连接)'}"}
                for inp in cached_tv["inputs"]
                if isinstance(inp, dict) and inp.get("uri")
            ]
    except Exception as fallback_error:
        logger.debug("TV input catalog: %s", type(fallback_error).__name__)

    devices_out: list[dict[str, Any]] = []
    for spec in specs:
        if is_lock_device_id(spec.device_id) or spec.device_id in ("ezviz", "xiaomi-scale", "ais-light"):
            continue
        timer_props: list[dict[str, Any]] = []
        for cap in spec.capabilities:
            if not cap.writable or not cap.action_supported or not cap.unattended_safe:
                continue
            if spec.device_id == "tv" and cap.property == "remote":
                continue
            item = cap.to_legacy_property_dict()
            if spec.device_id == "oven" and cap.property == "action":
                item["options"] = [o for o in item.get("options", []) if o["value"] in TIMER_SAFE_OVEN_ACTIONS]
            if spec.device_id == "tv" and cap.property == "input_uri" and tv_inputs:
                item["type"] = "enum"
                item["options"] = tv_inputs
            item["supports_delay_off"] = cap.property in TIMER_DELAY_OFF_PROPS
            timer_props.append(item)
        if not timer_props:
            continue
        devices_out.append({
            "device_id": spec.device_id,
            "device_type": spec.device_type,
            "name": spec.name,
            "room": spec.room,
            "protocol": spec.protocol,
            "actions": list(spec.actions),
            "properties": timer_props,
        })

    scenes_out = []
    try:
        scenes_out = main_module.scene_manager.list_scenes()
    except Exception as fallback_error:
        logger.debug("scene catalog: %s", type(fallback_error).__name__)

    condition_devices: list[dict[str, Any]] = []
    for spec in specs:
        cond_props: list[dict[str, Any]] = []
        for cap in spec.capabilities:
            if not cap.readable:
                continue
            cond_props.append(cap.to_legacy_property_dict())
        if cond_props:
            condition_devices.append({
                "device_id": spec.device_id,
                "device_type": spec.device_type,
                "name": spec.name,
                "room": spec.room,
                "properties": cond_props,
            })

    # Real-device workflow templates (only referencing verified devices present in catalog)
    avail_ids = {d["device_id"] for d in devices_out}
    first_ac = next((d["device_id"] for d in devices_out if d["device_type"] == "ac"), None)
    templates: list[dict[str, Any]] = []
    if "tv" in avail_ids:
        templates.append({
            "id": "morning_tv_iptv",
            "name": "早间开机看 IPTV",
            "description": "开启索尼电视 → 等待开机确认 → 启动 IPTV 直播",
            "schedule_kind": "workdays",
            "time_of_day": "07:00",
            "workflow_nodes": [
                {"type": "device_action", "device_id": "tv", "action_type": "device_on"},
                {"type": "wait_state", "device_id": "tv", "property": "power", "operator": "EQ", "value": True, "timeout_seconds": 30, "on_timeout": "abort"},
                {"type": "device_action", "device_id": "tv", "action_type": "device_set_value", "property": "launch_app", "value": "iptv"},
            ],
        })
    if "water-heater" in avail_ids:
        templates.append({
            "id": "night_zero_cold_5m",
            "name": "晚间零冷水 5 分钟自动关",
            "description": "开启一键零冷水 → 服务端持久化等待 5 分钟 → 自动关闭零冷水",
            "schedule_kind": "daily",
            "time_of_day": "21:30",
            "workflow_nodes": [
                {"type": "device_action", "device_id": "water-heater", "action_type": "device_set_value", "property": "preheat", "value": True},
                {"type": "delay", "amount": 5, "unit": "minutes"},
                {"type": "device_action", "device_id": "water-heater", "action_type": "device_set_value", "property": "preheat", "value": False},
            ],
        })
    if first_ac:
        templates.append({
            "id": "night_ac_temp_guard",
            "name": "夜间室温条件温控",
            "description": "22:00 判断室温 < 18℃ 且空调关闭时，自动开启制热 22℃，否则跳过",
            "schedule_kind": "daily",
            "time_of_day": "22:00",
            "workflow_nodes": [
                {
                    "type": "branch",
                    "condition": {
                        "operator": "AND",
                        "unknown_policy": "fail",
                        "items": [
                            {"device_id": first_ac, "property": "current_temperature", "operator": "LT", "value": 18},
                            {"device_id": first_ac, "property": "power", "operator": "EQ", "value": False},
                        ],
                    },
                    "then_nodes": [
                        {"type": "device_action", "device_id": first_ac, "action_type": "device_on"},
                        {"type": "device_action", "device_id": first_ac, "action_type": "device_set_mode", "property": "mode", "value": "heat"},
                        {"type": "device_action", "device_id": first_ac, "action_type": "device_set_value", "property": "target_temperature", "value": 22},
                    ],
                    "else_nodes": [],
                }
            ],
        })
    parallel_off_devs = [d for d in ("tv", "opple", "plug") if d in avail_ids]
    if len(parallel_off_devs) >= 2:
        templates.append({
            "id": "sleep_parallel_off",
            "name": "睡前并行关灯关电视",
            "description": "并行关闭电视、欧普照明与米家插座，并发送飞书完成通知",
            "schedule_kind": "daily",
            "time_of_day": "23:30",
            "workflow_nodes": [
                {
                    "type": "parallel",
                    "actions": [
                        {"type": "device_action", "device_id": dev_id, "action_type": "device_off"}
                        for dev_id in parallel_off_devs
                    ],
                },
                {"type": "notify", "event": "always", "title": "睡前联动已执行", "message": "已完成电视、照明与插座的并行关闭"},
            ],
        })

    return {
        "version": REGISTRY_VERSION,
        "devices": devices_out,
        "condition_devices": condition_devices,
        "scenes": scenes_out,
        "templates": templates,
    }
