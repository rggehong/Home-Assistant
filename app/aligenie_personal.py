from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class PersonalCommand:
    device: str
    action: str
    room: str | None = None
    value: Any = None


ROOM_ALIASES = {
    "客厅": "客厅",
    "大厅": "客厅",
    "主卧": "主卧",
    "主卧室": "主卧",
    "次卧": "次卧",
    "次卧室": "次卧",
    "小房间": "次卧",
    "小卧室": "次卧",
}

ROOM_PATTERN = re.compile("|".join(sorted(ROOM_ALIASES, key=len, reverse=True)))
POWER_ON = {"开", "开下", "打开", "开启", "开机", "开起来", "开一开", "开上"}
POWER_OFF = {"关", "关下", "关闭", "关掉", "关机", "关了", "关上", "关一关", "停止", "停掉", "停"}
AC_MODES = {"自动": "auto", "制冷": "cool", "除湿": "dry", "送风": "fan", "制热": "heat"}
BATH_MODES = {
    "弱暖风": 1, "强暖风": 2, "吹风": 3, "换气": 4, "干燥": 5,
    "杀菌除臭": 6, "杀菌": 6, "除臭": 6,
}

CHINESE_TEMPERATURES = {
    "十六": 16,
    "十七": 17,
    "十八": 18,
    "十九": 19,
    "二十": 20,
    "二十一": 21,
    "二十二": 22,
    "二十三": 23,
    "二十四": 24,
    "二十五": 25,
    "二十六": 26,
    "二十七": 27,
    "二十八": 28,
    "二十九": 29,
    "三十": 30,
}


def normalize_utterance(value: Any) -> str:
    if not isinstance(value, str) or len(value) > 200:
        return ""
    text = unicodedata.normalize("NFKC", value).lower()
    # Keep decimal points and questions. “25.5” must never become “255”.
    text = re.sub(r"[\s,。!、:;]+", "", text).rstrip(".")
    text = re.sub(r"请|麻烦|帮我|帮忙|给我|把|将|的|一下|吧", "", text)
    return re.sub(r"^(?:天猫精灵)?(?:(?:打开|唤醒)?家庭管家)?让?", "", text)


def _clarify(message: str = "没有执行，请明确说出一个设备和一个操作") -> PersonalCommand:
    return PersonalCommand("unknown", "clarify", value=message)


def _power(action: str) -> bool | None:
    if action in POWER_OFF:
        return False
    if action in POWER_ON:
        return True
    return None


def _setting(text: str) -> str:
    return re.sub(
        r"^(?:温度|模式|亮度)?(?:(?:调高到|调低到|调整|调节|调|设置|设|切换|切|换(?!气)|改|转)(?:到|为|成|至)?)?",
        "", text,
    )


def _temperature(text: str) -> float | None:
    match = re.fullmatch(
        r"(\d{2}|[一二三四五六七八九十]+)(?:(?:[.点]([05五]))?(?:度|摄氏度|°c)?|(度半))",
        text,
    )
    if not match:
        return None
    number, fraction, half = match.groups()
    base = int(number) if number.isdecimal() else CHINESE_TEMPERATURES.get(number)
    if base is None:
        return None
    value = base + (0.5 if fraction in ("5", "五") or half else 0.0)
    return value if 16 <= value <= 30 else None


def parse_personal_command(utterance: Any) -> PersonalCommand:
    text = normalize_utterance(utterance)
    if not text:
        return PersonalCommand("unknown", "help")
    rooms = ROOM_PATTERN.findall(text)
    if len(rooms) > 1:
        return _clarify("请一次只指定一个房间")
    room = ROOM_ALIASES[rooms[0]] if rooms else None
    text = ROOM_PATTERN.sub("", text, count=1)
    query = re.search(r"多少|状态|怎么样|几度|是否|有没有|是不是|[吗呢么?]", text)

    # Strip just one known target. Every write must then match an entire
    # allowed action, not merely contain a verb or a device name.
    if "灯" in text or "照明" in text:
        if room or re.search(r"卧室|书房|厨房|卫生间|阳台|浴霸|空调", text):
            return _clarify("家庭管家只接入了餐厅的欧普灯，未操作其他灯")
        if query:
            return PersonalCommand("light", "status")
        action = re.sub(r"餐厅|饭厅", "", text, count=1)
        action = re.sub(r"(?:欧普)?(?:智能)?(?:照明灯?|灯光|灯具|灯)", "", action, count=1)
        power = _power(action)
        if power is not None:
            return PersonalCommand("light", "power", value=power)
        brightness = re.fullmatch(r"(?:百分之(\d{1,3})|(\d{1,3})%)", _setting(action))
        if brightness:
            level = int(brightness.group(1) or brightness.group(2))
            if 4 <= level <= 100:
                return PersonalCommand("light", "brightness", value=level)
        return _clarify()

    if "空调" in text:
        if not room:
            return _clarify("请指定客厅、主卧或次卧的空调")
        if query:
            return PersonalCommand("ac", "status", room=room)
        action = re.sub(r"(?:格力)?空调", "", text, count=1)
        power = _power(action)
        if power is not None:
            return PersonalCommand("ac", "power", room=room, value=power)
        setting = _setting(action)
        temperature = _temperature(setting)
        if temperature is not None:
            return PersonalCommand("ac", "temperature", room=room, value=temperature)
        feature = setting.removesuffix("模式")
        feature = re.sub(r"^(?:打开|开启|开)", "", feature)
        if feature in AC_MODES:
            return PersonalCommand("ac", "mode", room=room, value=AC_MODES[feature])
        for key, label in (("turbo", "强劲"), ("turbo", "强风"), ("sleep", "睡眠")):
            if label in setting:
                verb = setting.replace(label + "模式", label, 1).replace(label, "", 1)
                enabled = _power(verb) if verb else True
                if enabled is not None:
                    return PersonalCommand("ac", key, room=room, value=enabled)
        return _clarify()

    if "电视" in text:
        if room and room != "客厅":
            return _clarify("家庭管家只接入了客厅的索尼电视")
        if query:
            return PersonalCommand("tv", "status")
        action = re.sub(r"(?:索尼)?电视机?", "", text, count=1)
        if action in {"取消静音", "恢复声音", "关闭静音", "关掉静音", "关静音"}:
            return PersonalCommand("tv", "mute", value=False)
        if action in {"静音", "打开静音", "开启静音", "开静音"}:
            return PersonalCommand("tv", "mute", value=True)
        power = _power(action)
        return PersonalCommand("tv", "power", value=power) if power is not None else _clarify()

    if room:
        return _clarify()

    if "插座" in text:
        if query:
            return PersonalCommand("plug", "status")
        action = re.sub(r"(?:米家|小米)?(?:智能)?插座3?", "", text, count=1)
        power = _power(action)
        return PersonalCommand("plug", "power", value=power) if power is not None else _clarify()

    if re.search(r"浴霸|暖风|换气|吹风|干燥", text):
        if query:
            return PersonalCommand("aupu", "status")
        action = re.sub(r"(?:奥普)?浴霸", "", text, count=1)
        if action in POWER_OFF or action == "待机":
            return PersonalCommand("aupu", "mode", value=0)
        setting = _setting(action).removesuffix("模式")
        for label, mode in BATH_MODES.items():
            if label in setting:
                verb = setting.replace(label, "", 1)
                if not verb or verb in POWER_ON:
                    return PersonalCommand("aupu", "mode", value=mode)
                if verb in POWER_OFF:
                    return PersonalCommand("aupu", "mode", value=0)
        if re.fullmatch(r"(关|关闭|关掉|停止)暖风|暖风(关|关闭|关掉|停止)", setting):
            return PersonalCommand("aupu", "mode", value=0)
        return _clarify("浴霸尚未操作，请指定具体模式，例如弱暖风或换气")

    if re.search(r"扫地|追觅|机器人|回充|充电座", text):
        if query:
            return PersonalCommand("dreame", "status")
        action = re.sub(
            r"(?:追觅(?:x30)?)?(?:扫地机器人|扫地机|机器人)|追觅(?:x30)?",
            "", text, count=1,
        )
        if action in {"回充", "回去", "充电", "回去充电", "返回充电座", "回充电座"}:
            return PersonalCommand("dreame", "charge")
        if action in {"暂停", "暂停扫地", "暂停清扫"}:
            return PersonalCommand("dreame", "pause")
        if action in POWER_OFF or action in {"停止扫地", "停止清扫"}:
            return PersonalCommand("dreame", "stop")
        if action in POWER_ON or action in {"启动", "开始", "扫地", "开始扫地", "清扫", "开始清扫"}:
            return PersonalCommand("dreame", "start")
        return _clarify()

    return PersonalCommand("unknown", "help")


def personal_response(reply: str, *, success: bool = True) -> dict[str, Any]:
    return {
        "returnCode": "0",
        "returnErrorSolution": "",
        "returnMessage": "",
        "returnValue": {
            "reply": reply,
            "resultType": "RESULT",
            "executeCode": "SUCCESS" if success else "EXECUTE_ERROR",
            "msgInfo": "",
        },
    }
