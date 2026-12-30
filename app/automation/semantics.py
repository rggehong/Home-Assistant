"""Unified Life-Oriented Semantic Dictionary for Smart Home Automations, Timers & Diagnostics.

Single source of truth separating low-level protocol fields/enums from everyday Chinese expressions:
- 12 life-oriented scene categories (+ backwards-compatible legacy mapping)
- Event-vs-State operator expressions
- Per-device & per-capability everyday labels, action verbs, trigger phrases, and state descriptions
- Human-friendly error diagnosis & actionable suggestions (preserving raw technical details)
- Verified opt-in life-oriented scene templates (always created disabled by default)
"""
from __future__ import annotations

from typing import Any

SCENE_CATEGORIES: list[str] = [
    "回家",
    "离家",
    "起床",
    "睡眠",
    "洗澡",
    "观影",
    "饮水",
    "舒适环境",
    "节能",
    "家庭安防",
    "设备维护",
    "自定义场景",
]

LEGACY_CATEGORY_MAP: dict[str, str] = {
    "卫浴": "洗澡",
    "温控": "舒适环境",
    "照明": "回家",
    "影音": "观影",
    "安防": "家庭安防",
    "通用": "自定义场景",
}

DEVICE_FRIENDLY_NAMES: dict[str, str] = {
    "aupu": "奥普浴霸",
    "water-heater": "燃气热水器",
    "purifier": "史密斯净水机",
    "opple": "欧普客厅照明",
    "tv": "索尼电视",
    "plug": "米家智能插座",
    "hood": "史密斯油烟机",
    "oven": "史密斯蒸烤箱",
    "dreame": "追觅扫地机",
    "hotata": "好太太晾衣机",
    "ezviz": "萤石摄像头",
    "ezviz:cam-living": "客厅摄像头",
    "ezviz:cam-bedroom": "卧室摄像头",
    "xiaomi-scale": "小米电子秤",
}

OPERATOR_SEMANTICS: dict[str, dict[str, str]] = {
    "EQ": {"event_label": "变为", "state_label": "当前是"},
    "NE": {"event_label": "变为不是", "state_label": "当前不是"},
    "GT": {"event_label": "升高超过", "state_label": "当前高于"},
    "GTE": {"event_label": "达到或超过", "state_label": "当前不低于"},
    "LT": {"event_label": "降低低于", "state_label": "当前低于"},
    "LTE": {"event_label": "降至不超过", "state_label": "当前不高于"},
    "IN": {"event_label": "切换为以下任一", "state_label": "当前处于以下任一"},
    "NOT_IN": {"event_label": "退出以下状态", "state_label": "当前不处于以下状态"},
    "BETWEEN": {"event_label": "进入区间", "state_label": "当前位于区间"},
    "STATE_DURATION": {"event_label": "持续保持超过", "state_label": "已持续保持"},
}

# Keyed by "device_type.property" first, then fallback to "*.property"
PROPERTY_SEMANTICS: dict[str, dict[str, str]] = {
    "water_heater.preheat": {
        "label": "零冷水循环",
        "on_event": "开启零冷水循环",
        "off_event": "关闭零冷水循环",
        "on_state": "零冷水循环正在运行",
        "off_state": "零冷水循环已关闭",
        "on_action": "开启零冷水循环",
        "off_action": "关闭零冷水循环",
        "hint": "提前循环管路冷水，打开花洒即出热水",
    },
    "water_heater.target_temperature": {
        "label": "设定水温",
        "set_verb": "调至",
        "unit": "℃",
    },
    "water_heater.boost": {
        "label": "增压水泵",
        "on_event": "开启增压水泵",
        "off_event": "关闭增压水泵",
        "on_state": "增压水泵已开启",
        "off_state": "增压水泵已关闭",
        "on_action": "开启增压水泵",
        "off_action": "关闭增压水泵",
    },
    "purifier.heating": {
        "label": "热水加热",
        "on_event": "开启热水加热",
        "off_event": "关闭热水加热",
        "on_state": "正在加热保温",
        "off_state": "热水加热已关闭",
        "on_action": "开启热水加热",
        "off_action": "关闭热水加热",
    },
    "purifier.keep_warm": {
        "label": "保温温度",
        "set_verb": "调至",
        "unit": "℃",
    },
    "purifier.refill": {
        "label": "补水模式",
        "set_verb": "切换为",
    },
    "bath_heater.mode": {
        "label": "运行模式",
        "set_verb": "切换为",
        "hint": "如选择强暖风或弱暖风，可准确联动准备洗澡热水",
    },
    "bath_heater.light": {
        "label": "浴霸照明",
        "on_event": "打开浴霸照明",
        "off_event": "关闭浴霸照明",
        "on_state": "浴霸照明已打开",
        "off_state": "浴霸照明已关闭",
        "on_action": "打开浴霸照明",
        "off_action": "关闭浴霸照明",
    },
    "bath_heater.external_light": {
        "label": "卫生间外接灯",
        "on_event": "打开卫生间灯",
        "off_event": "关闭卫生间灯",
        "on_state": "卫生间灯已打开",
        "off_state": "卫生间灯已关闭",
        "on_action": "打开卫生间灯",
        "off_action": "关闭卫生间灯",
    },
    "ac.power": {
        "label": "空调开关",
        "on_event": "打开空调",
        "off_event": "关闭空调",
        "on_state": "空调正在运行",
        "off_state": "空调已关闭",
        "on_action": "打开空调",
        "off_action": "关闭空调",
    },
    "ac.mode": {
        "label": "运行模式",
        "set_verb": "切换为",
    },
    "ac.target_temperature": {
        "label": "设定温度",
        "set_verb": "调至",
        "unit": "℃",
    },
    "ac.current_temperature": {
        "label": "室内温度",
        "unit": "℃",
    },
    "ac.fan_speed": {
        "label": "风速档位",
        "set_verb": "调至",
    },
    "ac.auxiliary_heat_mode": {
        "label": "电辅热",
        "set_verb": "切换为",
    },
    "light.power": {
        "label": "照明开关",
        "on_event": "开灯",
        "off_event": "关灯",
        "on_state": "灯光已打开",
        "off_state": "灯光已关闭",
        "on_action": "打开照明",
        "off_action": "关闭照明",
    },
    "light.brightness": {
        "label": "灯光亮度",
        "set_verb": "调至",
        "unit": "%",
    },
    "light.color_temperature": {
        "label": "灯光色温",
        "set_verb": "调至",
        "unit": "K",
    },
    "tv.power": {
        "label": "电视开关",
        "on_event": "打开电视",
        "off_event": "关闭电视",
        "on_state": "电视已开机",
        "off_state": "电视已待机",
        "on_action": "打开电视",
        "off_action": "关闭电视",
    },
    "tv.volume": {
        "label": "电视音量",
        "set_verb": "调至",
    },
    "tv.mute": {
        "label": "电视静音",
        "on_event": "开启静音",
        "off_event": "取消静音",
        "on_state": "电视处于静音",
        "off_state": "电视未静音",
        "on_action": "设为静音",
        "off_action": "取消静音",
    },
    "plug.power": {
        "label": "插座通电",
        "on_event": "插座通电",
        "off_event": "插座断电",
        "on_state": "插座已通电",
        "off_state": "插座已断电",
        "on_action": "开启通电",
        "off_action": "关闭断电",
    },
    "plug.power_w": {
        "label": "实时功率",
        "unit": "W",
    },
    "camera.privacy_mask": {
        "label": "镜头隐私遮蔽",
        "on_event": "开启隐私遮蔽",
        "off_event": "关闭隐私遮蔽",
        "on_state": "处于隐私遮蔽中",
        "off_state": "未开启隐私遮蔽",
        "on_action": "开启镜头隐私遮蔽",
        "off_action": "关闭镜头隐私遮蔽",
        "hint": "开启后镜头物理转入遮蔽位，停止所有视频与抓拍",
    },
    "camera.defence": {
        "label": "安防布防",
        "on_event": "开启布防",
        "off_event": "撤防",
        "on_state": "正在布防看护",
        "off_state": "当前已撤防",
        "on_action": "开启安防布防",
        "off_action": "撤防",
    },
    "camera.indicator_light": {
        "label": "机身指示灯",
        "on_event": "开启指示灯",
        "off_event": "关闭指示灯",
        "on_state": "指示灯已开启",
        "off_state": "指示灯已关闭",
        "on_action": "开启机身指示灯",
        "off_action": "关闭机身指示灯",
    },
    "camera.capture": {
        "label": "本地高清抓拍",
        "on_action": "立即本地高清抓拍存档",
        "off_action": "跳过抓拍",
        "hint": "仅保存至本机画廊，不消耗萤石云流量；隐私遮蔽开启时自动跳过",
    },
    "camera.preset_index": {
        "label": "云台看护位置",
        "set_verb": "转向预置点 #",
    },
    "camera.last_event_type": {
        "label": "安防监测事件",
        "hint": "移动侦测仅表示画面变化，人形检测才表示识别到人员",
    },
    "*.power": {
        "label": "电源开关",
        "on_event": "开启",
        "off_event": "关闭",
        "on_state": "已开启",
        "off_state": "已关闭",
        "on_action": "开启",
        "off_action": "关闭",
    },
    "*.online": {
        "label": "在线状态",
        "on_event": "恢复在线",
        "off_event": "离线",
        "on_state": "当前在线",
        "off_state": "当前离线",
    },
}

ERROR_SEMANTICS: list[dict[str, Any]] = [
    {
        "code": "DEVICE_OFFLINE",
        "keywords": ("离线", "offline", "unreachable", "timeout"),
        "title": "设备当前离线",
        "reason": "设备当前离线或网络不可达，暂时无法执行本次操作。",
        "suggestion": "请检查设备供电与家庭 Wi-Fi 连接，恢复在线后可点击手动试运行。",
    },
    {
        "code": "AUTH_EXPIRED",
        "keywords": ("授权已过期", "登录已过期", "10002", "unauthorized", "401"),
        "title": "设备授权已过期",
        "reason": "云端账号登录或授权令牌已失效，无法向设备下发指令。",
        "suggestion": "请前往对应设备页面重新登录或更新授权。",
    },
    {
        "code": "PRIVACY_LOCKED",
        "keywords": ("镜头遮蔽", "privacy_locked", "隐私遮蔽"),
        "title": "隐私遮蔽保护中",
        "reason": "摄像头当前处于镜头物理遮蔽状态，已按隐私保护策略跳过抓拍或云台动作。",
        "suggestion": "如需执行抓拍或云台转动，请先关闭摄像头隐私遮蔽。",
    },
    {
        "code": "COMMAND_TIMEOUT",
        "keywords": ("回读未确认", "等待设备上报确认", "未确认", "回读不匹配"),
        "title": "设备暂未回报确认",
        "reason": "指令已发送，但设备在等待时间内尚未回报目标状态。",
        "suggestion": "请稍后刷新设备卡片确认实际状态，若频繁出现请检查设备信号强度。",
    },
    {
        "code": "CONDITION_NOT_MATCH",
        "keywords": ("条件判断不满足", "不满足", "不在生效时间"),
        "title": "未满足执行条件",
        "reason": "触发发生时，时间段或其他附加条件未同时满足，已按规则跳过。",
        "suggestion": "如需放宽生效范围，可在场景编辑页调整生效时段或附加条件。",
    },
    {
        "code": "MANUAL_OVERRIDE",
        "keywords": ("用户手动", "并非由本自动化开启", "跳过关闭"),
        "title": "保留您的手动操作",
        "reason": "该设备当前由您手动控制（非本场景开启），为避免打扰已自动跳过关闭。",
        "suggestion": "这是防误关保护行为；若希望始终强制关闭，可在高级设置中关闭归属权保护。",
    },
    {
        "code": "RATE_LIMITED",
        "keywords": ("过于频繁", "429", "rate_limited"),
        "title": "操作过于频繁",
        "reason": "短时间内向同一设备发送了过多控制请求，已触发保护限流。",
        "suggestion": "建议在高级设置中适当增大冷却时间（如 10~30 秒）。",
    },
]

LIFE_SCENE_TEMPLATES: list[dict[str, Any]] = [
    {
        "id": "life_bath_hot_water",
        "category": "洗澡",
        "name": "洗澡前自动准备热水",
        "summary": "晚间开启浴霸暖风时，自动开启热水器零冷水循环，5 分钟后自动关闭；提前关浴霸则提前停止。",
        "rule": {
            "name": "洗澡前自动准备热水",
            "category": "洗澡",
            "enabled": False,
            "triggers": [{"type": "device_state", "device_id": "aupu", "property": "mode", "operator": "IN", "value": [1, 2], "on_enter_only": True}],
            "conditions": {
                "operator": "AND",
                "children": [{"operator": "TIME_RANGE", "time_windows": [{"id": "tw_eve", "name": "晚间洗浴", "enabled": True, "start_time": "20:00", "end_time": "01:00", "weekdays": [1, 2, 3, 4, 5, 6, 7]}]}],
            },
            "actions": [
                {"type": "device_set_value", "device_id": "water-heater", "property": "preheat", "value": True, "skip_if_already_active": True, "claim_ownership": True},
                {"type": "delay", "device_id": "water-heater", "property": "preheat", "delay_seconds": 300, "then_actions": [
                    {"type": "device_set_value", "device_id": "water-heater", "property": "preheat", "value": False, "require_ownership": True},
                ]},
            ],
            "exit_conditions": {
                "enabled": True,
                "triggers": [{"type": "device_state", "device_id": "aupu", "property": "mode", "operator": "NOT_IN", "value": [1, 2], "on_enter_only": True}],
                "conditions": {"operator": "NOT_IN", "device_id": "aupu", "property": "mode", "value": [1, 2]},
                "verify_real_state": True,
                "cancel_delayed_tasks": True,
                "actions": [{"type": "device_set_value", "device_id": "water-heater", "property": "preheat", "value": False, "require_ownership": True}],
            },
        },
    },
    {
        "id": "life_morning_water",
        "category": "饮水",
        "name": "早晨饮水准备",
        "summary": "工作日每天 06:45 自动开启净水机热水加热，起床即可喝到温热水。",
        "rule": {
            "name": "早晨饮水准备",
            "category": "饮水",
            "enabled": False,
            "triggers": [{"type": "schedule", "at_time": "06:45", "weekdays": [1, 2, 3, 4, 5]}],
            "actions": [{"type": "device_set_value", "device_id": "purifier", "property": "heating", "value": True, "skip_if_already_active": True}],
        },
    },
    {
        "id": "life_bedtime_tv_off",
        "category": "睡眠",
        "name": "睡前关灯自动关闭电视",
        "summary": "夜间 22:30 至次日 02:00，关闭客厅照明时自动关闭索尼电视，防止忘记关机。",
        "rule": {
            "name": "睡前关灯自动关闭电视",
            "category": "睡眠",
            "enabled": False,
            "triggers": [{"type": "device_state", "device_id": "opple", "property": "power", "operator": "EQ", "value": False, "on_enter_only": True}],
            "conditions": {
                "operator": "AND",
                "children": [{"operator": "TIME_RANGE", "time_windows": [{"id": "tw_sleep", "name": "睡前时段", "enabled": True, "start_time": "22:30", "end_time": "02:00", "weekdays": [1, 2, 3, 4, 5, 6, 7]}]}],
            },
            "actions": [{"type": "device_off", "device_id": "tv"}],
        },
    },
    {
        "id": "life_home_privacy",
        "category": "回家",
        "name": "回家开灯自动隐私保护",
        "summary": "开灯时遮蔽客厅镜头并撤防；关灯后仅解除本规则确认开启、且未被手动接管的遮蔽。",
        "rule": {
            "name": "回家开灯自动隐私保护",
            "category": "回家",
            "enabled": False,
            "triggers": [{"type": "device_state", "device_id": "opple", "property": "power", "operator": "EQ", "value": True, "on_enter_only": True}],
            "actions": [
                {"type": "device_set_value", "device_id": "ezviz:cam-living", "property": "privacy_mask", "value": True, "skip_if_already_active": True, "claim_ownership": True},
                {"type": "device_set_value", "device_id": "ezviz:cam-living", "property": "defence", "value": False},
            ],
            "exit_conditions": {
                "enabled": True,
                "triggers": [{"type": "device_state", "device_id": "opple", "property": "power", "operator": "EQ", "value": False, "on_enter_only": True}],
                "conditions": {"operator": "EQ", "device_id": "opple", "property": "power", "value": False},
                "verify_real_state": True,
                "cancel_delayed_tasks": True,
                "actions": [{"type": "device_set_value", "device_id": "ezviz:cam-living", "property": "privacy_mask", "value": False, "require_ownership": True}],
            },
            "execution_policy": {"ownership_tracking": True, "respect_manual_override": True},
        },
    },
    {
        "id": "life_away_security",
        "category": "离家",
        "name": "离家家庭安防",
        "summary": "工作日 08:30 自动开启客厅摄像头安防布防、关闭客厅照明，不解除镜头隐私遮蔽。",
        "rule": {
            "name": "离家家庭安防",
            "category": "离家",
            "enabled": False,
            "triggers": [{"type": "schedule", "at_time": "08:30", "weekdays": [1, 2, 3, 4, 5]}],
            "actions": [
                {"type": "device_set_value", "device_id": "ezviz:cam-living", "property": "defence", "value": True},
                {"type": "device_off", "device_id": "opple"},
            ],
        },
    },
    {
        "id": "life_cam_offline_alert",
        "category": "设备维护",
        "name": "摄像头掉线提醒",
        "summary": "当客厅摄像头离线时，立即发送消息通知提醒检查供电或网络。",
        "rule": {
            "name": "摄像头掉线提醒",
            "category": "设备维护",
            "enabled": False,
            "triggers": [{"type": "device_offline", "device_id": "ezviz:cam-living"}],
            "actions": [{"type": "notify", "title": "客厅摄像头离线提醒", "message": "客厅摄像头已离线，请检查供电或家庭网络。"}],
        },
    },
    {
        "id": "life_night_bedroom_led",
        "category": "睡眠",
        "name": "夜间关闭卧室摄像头指示灯",
        "summary": "每晚 22:30 自动关闭卧室摄像头机身指示灯，减少夜间光线干扰。",
        "rule": {
            "name": "夜间关闭卧室摄像头指示灯",
            "category": "睡眠",
            "enabled": False,
            "triggers": [{"type": "schedule", "at_time": "22:30", "weekdays": [1, 2, 3, 4, 5, 6, 7]}],
            "actions": [{"type": "device_set_value", "device_id": "ezviz:cam-bedroom", "property": "indicator_light", "value": False}],
        },
    },
]


def humanize_device_name(device_id: str) -> str:
    if device_id in DEVICE_FRIENDLY_NAMES:
        return DEVICE_FRIENDLY_NAMES[device_id]
    if device_id.startswith("ac:"):
        return "格力空调"
    if device_id.startswith("ezviz:"):
        return f"摄像头({device_id.split(':', 1)[1]})"
    return device_id or "设备"


def humanize_property_name(device_id: str, prop: str | None) -> str:
    p = str(prop or "power")
    dtype = "ac" if device_id.startswith("ac:") else (
        "camera" if device_id.startswith("ezviz") else (
            "water_heater" if device_id == "water-heater" else (
                "bath_heater" if device_id == "aupu" else (
                    "light" if device_id == "opple" else device_id
                )
            )
        )
    )
    meta = PROPERTY_SEMANTICS.get(f"{dtype}.{p}") or PROPERTY_SEMANTICS.get(f"*.{p}")
    return meta["label"] if meta and meta.get("label") else p


def humanize_error(raw_message: str | None, code: str | None = None) -> dict[str, str]:
    """Translate raw technical error message into everyday Chinese explanation + suggestion."""
    text = str(raw_message or "").strip()
    low = f"{code or ''} {text}".lower()
    for item in ERROR_SEMANTICS:
        if (code and str(code).upper() == item["code"]) or any(kw in low for kw in item["keywords"]):
            return {
                "code": item["code"],
                "title": item["title"],
                "reason": item["reason"],
                "suggestion": item["suggestion"],
                "raw": text,
            }
    return {
        "code": str(code or "EXECUTION_ERROR"),
        "title": "场景执行未完成",
        "reason": text or "设备暂未完成本次操作，请查看诊断详情。",
        "suggestion": "请检查设备在线状态后重试，或展开技术诊断信息排查。",
        "raw": text,
    }


def get_semantic_catalog() -> dict[str, Any]:
    """Return full unified semantic catalog for frontend & API consumers."""
    return {
        "categories": SCENE_CATEGORIES,
        "legacy_category_map": LEGACY_CATEGORY_MAP,
        "operators": OPERATOR_SEMANTICS,
        "properties": PROPERTY_SEMANTICS,
        "errors": ERROR_SEMANTICS,
        "templates": LIFE_SCENE_TEMPLATES,
    }
