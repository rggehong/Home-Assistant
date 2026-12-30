"""AliGenie OAuth2, cloud gateway, and personal webhook routes."""
from __future__ import annotations

import asyncio
import html
import json
import logging
import os
import re
from pathlib import Path
from uuid import uuid4
from typing import Any
from urllib.parse import parse_qs, parse_qsl, urlencode, urlsplit, urlunsplit

from fastapi import APIRouter, Depends, Header, HTTPException, Request, Response
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse

from app.core import auth
from app.core.container import container
from app.automation.ownership import manual_command
from app.adapters.gree.ac import Command
from app.aupu import MODE_LABELS, AupuCommand
from app.core.config import PROJECT_ROOT
from app.dreame import DreameCommand
from app.opple import OppleCommand
from app.plug import PlugCommand
from app.sony import TVCommand
from app.aligenie import error_response, response_header
from app.aligenie_personal import PersonalCommand, parse_personal_command, personal_response

router = APIRouter()


@router.get("/api/aligenie/setup", dependencies=[Depends(auth.require_token), Depends(auth.require_same_origin)])
async def aligenie_setup(request: Request, response: Response, reveal: bool = False) -> dict[str, Any]:
    response.headers["Cache-Control"] = "no-store"
    response.headers["Pragma"] = "no-cache"
    if reveal and not auth._has_valid_api_token_header(request):
        raise HTTPException(status_code=403, detail="查看完整密钥需使用 API Token 高权限凭据")
    return container.aligenie_oauth.setup(include_secret=bool(reveal))


def _aligenie_authorize_page(
    client_id: str,
    redirect_uri: str,
    state: str,
    error: str = "",
) -> str:
    values = {
        "client_id": client_id,
        "redirect_uri": redirect_uri,
        "state": state,
    }
    hidden = "".join(
        f'<input type="hidden" name="{name}" value="{html.escape(value, quote=True)}">'
        for name, value in values.items()
    )
    error_html = (
        f'<p class="error">{html.escape(error)}</p>'
        if error
        else ""
    )
    return f"""<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>授权天猫精灵</title>
<style>
body{{margin:0;background:#edf5ef;color:#173226;font-family:system-ui,sans-serif}}
main{{max-width:420px;margin:12vh auto;padding:28px;border-radius:28px;background:white;
box-shadow:0 18px 60px #1b4c3020}}h1{{margin:0 0 8px}}p{{color:#66776e;line-height:1.6}}
input,button{{box-sizing:border-box;width:100%;min-height:48px;margin-top:12px;
border-radius:14px}}input{{padding:0 14px;border:1px solid #d6e3da}}
button{{border:0;background:#2b7651;color:white;font-weight:700}}.error{{color:#b83b32}}
</style></head><body><main><small>ALIGENIE · 智能家居</small>
<h1>授权天猫精灵</h1>
<p>允许天猫精灵语音控制本家庭系统中的空调、智能插座和欧普照明。</p>
{error_html}<form method="post">{hidden}
<input type="password" name="password" autocomplete="current-password"
placeholder="家庭访问密码" required>
<button type="submit">确认授权</button></form></main></body></html>"""


@router.get("/aligenie/oauth/authorize", response_class=HTMLResponse)
async def aligenie_authorize(
    client_id: str = "",
    redirect_uri: str = "",
    response_type: str = "",
    state: str = "",
) -> HTMLResponse:
    if (
        response_type != "code"
        or not container.aligenie_oauth.valid_client(client_id)
        or not container.aligenie_oauth.valid_redirect_uri(redirect_uri)
    ):
        return HTMLResponse("无效的天猫精灵授权请求", status_code=400)
    return HTMLResponse(_aligenie_authorize_page(client_id, redirect_uri, state))


@router.post("/aligenie/oauth/authorize")
async def aligenie_authorize_submit(request: Request) -> Response:
    form = parse_qs((await request.body()).decode("utf-8", "replace"))
    client_id = str(form.get("client_id", [""])[0])
    redirect_uri = str(form.get("redirect_uri", [""])[0])
    state = str(form.get("state", [""])[0])
    password = str(form.get("password", [""])[0])
    if (
        not container.aligenie_oauth.valid_client(client_id)
        or not container.aligenie_oauth.valid_redirect_uri(redirect_uri)
    ):
        return HTMLResponse("无效的天猫精灵授权请求", status_code=400)
    if not auth._same_secret(password, auth._login_password()):
        return HTMLResponse(
            _aligenie_authorize_page(
                client_id,
                redirect_uri,
                state,
                "家庭访问密码错误",
            ),
            status_code=401,
        )
    code = container.aligenie_oauth.issue_code(client_id, redirect_uri)
    split = urlsplit(redirect_uri)
    query = dict(parse_qsl(split.query, keep_blank_values=True))
    query.update({"code": code, "state": state})
    target = urlunsplit(
        (split.scheme, split.netloc, split.path, urlencode(query), split.fragment)
    )
    return RedirectResponse(target, status_code=303)


@router.post("/aligenie/oauth/token")
async def aligenie_token(request: Request) -> JSONResponse:
    body = await request.body()
    content_type = request.headers.get("content-type", "")
    if "application/json" in content_type:
        try:
            values = json.loads(body)
        except json.JSONDecodeError:
            values = {}
    else:
        values = {
            key: items[0]
            for key, items in parse_qs(body.decode("utf-8", "replace")).items()
        }
    result = container.aligenie_oauth.exchange(
        grant_type=str(values.get("grant_type") or ""),
        client_id=str(values.get("client_id") or ""),
        client_secret=str(values.get("client_secret") or ""),
        code=str(values.get("code") or ""),
        refresh_token=str(values.get("refresh_token") or ""),
        redirect_uri=str(values.get("redirect_uri") or ""),
    )
    return JSONResponse(result, headers={"Cache-Control": "no-store"})


def _aligenie_property(name: str, value: Any) -> dict[str, str]:
    if isinstance(value, bool):
        value = "on" if value else "off"
    return {"name": name, "value": str(value)}


async def _aligenie_devices() -> list[dict[str, Any]]:
    if not container.registry.devices:
        air_conditioners = await container.registry.discover()
    else:
        air_conditioners = await container.registry.refresh()
    result = [
        {
            "deviceId": f"gree:{device['id']}",
            "deviceName": f"{device['room']}空调",
            "deviceType": "aircondition",
            "zone": device["room"],
            "brand": "格力",
            "model": device.get("model_name") or device.get("model") or "",
            "properties": [
                _aligenie_property("powerstate", bool(device.get("power"))),
                _aligenie_property(
                    "temperature",
                    device.get("target_temperature") or 26,
                ),
            ],
            "actions": [
                "TurnOn",
                "TurnOff",
                "SetTemperature",
                "AdjustUpTemperature",
                "AdjustDownTemperature",
                "SetMode",
                "Query",
                "QueryPowerState",
                "QueryTemperature",
                "QueryMode",
            ],
            "extensions": {},
        }
        for device in air_conditioners
    ]
    plug_state, light_state = await asyncio.gather(container.plug.status(), container.opple_light.status())
    if plug_state.get("configured"):
        result.append(
            {
                "deviceId": "plug:mijia-plug-3",
                "deviceName": "智能插座",
                "deviceType": "outlet",
                "zone": "",
                "brand": "米家",
                "model": plug_state.get("model") or "",
                "properties": [
                    _aligenie_property("powerstate", bool(plug_state.get("on")))
                ],
                "actions": ["TurnOn", "TurnOff", "Query", "QueryPowerState"],
                "extensions": {},
            }
        )
    result.append(
        {
            "deviceId": "opple:light-139",
            "deviceName": "欧普照明",
            "deviceType": "light",
            "zone": "",
            "brand": "欧普",
            "model": light_state.get("model") or "",
            "properties": [
                _aligenie_property("powerstate", bool(light_state.get("power"))),
                _aligenie_property("brightness", light_state.get("brightness") or 1),
            ],
            "actions": [
                "TurnOn",
                "TurnOff",
                "SetBrightness",
                "AdjustUpBrightness",
                "AdjustDownBrightness",
                "Query",
                "QueryPowerState",
                "QueryBrightness",
            ],
            "extensions": {},
        }
    )
    return result


async def _aligenie_state(device_id: str) -> tuple[str, dict[str, Any]]:
    if device_id.startswith("gree:"):
        values = await container.registry.refresh(device_id.removeprefix("gree:"))
        return "gree", values[0]
    if device_id == "plug:mijia-plug-3":
        return "plug", await container.plug.status()
    if device_id == "opple:light-139":
        return "opple", await container.opple_light.status()
    raise KeyError(device_id)


def _aligenie_properties(kind: str, state: dict[str, Any]) -> list[dict[str, str]]:
    if kind == "gree":
        return [
            _aligenie_property("powerstate", bool(state.get("power"))),
            _aligenie_property("temperature", state.get("target_temperature") or 26),
            _aligenie_property("mode", str(state.get("mode") or "auto").lower()),
        ]
    if kind == "plug":
        return [_aligenie_property("powerstate", bool(state.get("on")))]
    return [
        _aligenie_property("powerstate", bool(state.get("power"))),
        _aligenie_property("brightness", state.get("brightness") or 1),
    ]


async def _aligenie_control(
    kind: str,
    device_id: str,
    name: str,
    value: Any,
    state: dict[str, Any],
) -> None:
    if name in {"TurnOn", "TurnOff"}:
        enabled = name == "TurnOn"
        if kind == "gree":
            await manual_command(container, "ac:" + device_id.removeprefix("gree:"), container.registry.command, Command(power=enabled), device_id.removeprefix("gree:"))
        elif kind == "plug":
            await manual_command(container, "plug", container.plug.command, PlugCommand(on=enabled))
        else:
            await manual_command(container, "opple", container.opple_light.command, OppleCommand(power=enabled))
        return
    if kind == "gree" and name in {
        "SetTemperature",
        "AdjustUpTemperature",
        "AdjustDownTemperature",
    }:
        if name == "SetTemperature":
            temperature = float(value)
        else:
            step = float(value or 1)
            if name == "AdjustDownTemperature":
                step = -step
            temperature = float(state.get("target_temperature") or 26) + step
        temperature = max(16, min(30, round(temperature * 2) / 2))
        await manual_command(container, "ac:" + device_id.removeprefix("gree:"), container.registry.command, Command(target_temperature=temperature), device_id.removeprefix("gree:"))
        return
    if kind == "gree" and name == "SetMode":
        modes = {
            "auto": "auto",
            "自动": "auto",
            "cool": "cool",
            "制冷": "cool",
            "heat": "heat",
            "制热": "heat",
            "dry": "dry",
            "除湿": "dry",
            "fan": "fan",
            "送风": "fan",
        }
        mode = modes.get(str(value).lower())
        if not mode:
            raise ValueError("unsupported mode")
        await manual_command(container, "ac:" + device_id.removeprefix("gree:"), container.registry.command, Command(mode=mode), device_id.removeprefix("gree:"))
        return
    if kind == "opple" and name in {
        "SetBrightness",
        "AdjustUpBrightness",
        "AdjustDownBrightness",
    }:
        if name == "SetBrightness":
            if value == "max":
                brightness = 100
            elif value == "min":
                brightness = 4
            else:
                brightness = int(value)
        else:
            step = int(value or 25)
            if name == "AdjustDownBrightness":
                step = -step
            brightness = int(state.get("brightness") or 50) + step
        await manual_command(container, "opple", container.opple_light.command,
            OppleCommand(brightness=max(4, min(100, brightness)))
        )
        return
    raise ValueError("unsupported action")


@router.post("/aligenie/gateway")
async def aligenie_gateway(request: Request) -> dict[str, Any]:
    try:
        message = await request.json()
    except Exception:
        message = {}
    header = message.get("header") if isinstance(message, dict) else {}
    payload = message.get("payload") if isinstance(message, dict) else {}
    header = header if isinstance(header, dict) else {}
    payload = payload if isinstance(payload, dict) else {}
    namespace = str(header.get("namespace") or "AliGenie.Iot.Device.Control")
    name = str(header.get("name") or "")
    message_id = str(header.get("messageId") or uuid4())
    device_id = str(payload.get("deviceId") or "")
    if not container.aligenie_oauth.valid_access_token(str(payload.get("accessToken") or "")):
        return error_response(
            namespace,
            message_id,
            device_id,
            "ACCESS_TOKEN_INVALIDATE",
            "access_token is invalidate",
        )
    if (
        namespace == "AliGenie.Iot.Device.Discovery"
        and name == "DiscoveryDevices"
    ):
        return {
            "header": response_header(
                namespace,
                "DiscoveryDevicesResponse",
                message_id,
            ),
            "payload": {"devices": await _aligenie_devices()},
        }
    try:
        kind, state = await _aligenie_state(device_id)
    except KeyError:
        return error_response(
            namespace,
            message_id,
            device_id,
            "DEVICE_IS_NOT_EXIST",
            "device is not exist",
        )
    if state.get("online") is False:
        return error_response(
            namespace,
            message_id,
            device_id,
            "IOT_DEVICE_OFFLINE",
            "device is offline",
        )
    try:
        if namespace == "AliGenie.Iot.Device.Control":
            await _aligenie_control(
                kind,
                device_id,
                name,
                payload.get("value"),
                state,
            )
            return {
                "header": response_header(namespace, f"{name}Response", message_id),
                "payload": {"deviceId": device_id},
            }
        if namespace == "AliGenie.Iot.Device.Query":
            properties = _aligenie_properties(kind, state)
            property_names = {
                "QueryPowerState": "powerstate",
                "QueryTemperature": "temperature",
                "QueryBrightness": "brightness",
                "QueryMode": "mode",
            }
            selected = property_names.get(name)
            if name != "Query" and selected is None:
                raise ValueError("unsupported query")
            if selected:
                properties = [item for item in properties if item["name"] == selected]
            if name != "Query" and not properties:
                raise ValueError("unsupported query")
            return {
                "properties": properties,
                "header": response_header(namespace, f"{name}Response", message_id),
                "payload": {"deviceId": device_id},
            }
    except (ValueError, TypeError):
        return error_response(
            namespace,
            message_id,
            device_id,
            "DEVICE_NOT_SUPPORT_FUNCTION",
            "device not support",
        )
    except Exception:
        return error_response(
            namespace,
            message_id,
            device_id,
            "SERVICE_ERROR",
            "service error",
        )
    return error_response(
        namespace,
        message_id,
        device_id,
        "INVALIDATE_CONTROL_ORDER",
        "invalidate control order",
    )


def _personal_webhook_token() -> str:
    return os.getenv("ALIGENIE_PERSONAL_TOKEN", "").strip()


def _personal_webhook_url() -> str:
    public_base_url = os.getenv(
        "GREE_PUBLIC_URL",
        "https://home.gezhixin.cn:4430",
    ).rstrip("/")
    return f"{public_base_url}/aligenie/personal/webhook"


async def _personal_air_conditioner(
    command: PersonalCommand,
) -> tuple[dict[str, Any], str]:
    devices = await container.registry.refresh()
    device = next(
        (item for item in devices if item.get("room") == command.room),
        None,
    )
    if not device:
        raise ValueError(f"没有找到{command.room}空调")
    if device.get("online") is False or device.get("error"):
        return device, f"{command.room}空调暂时离线，无法确认状态"
    if command.action == "status":
        power = "开着" if device.get("power") else "关闭"
        temperature = device.get("target_temperature") or 26
        return device, f"{command.room}空调目前{power}，设定温度{temperature}度"
    fields = {"power": "power", "temperature": "target_temperature",
              "mode": "mode", "turbo": "turbo", "sleep": "sleep"}
    if command.action not in fields:
        raise ValueError("不支持的空调操作")
    payload = Command(**{fields[command.action]: command.value})
    state = await manual_command(container, "ac:" + str(device["id"]), container.registry.command, payload, str(device["id"]))
    if command.action == "temperature":
        return state, f"已把{command.room}空调调到{command.value:g}度"
    replies = {
        "power": f"已{'打开' if command.value else '关闭'}{command.room}空调",
        "mode": f"已切换{command.room}空调运行模式",
        "turbo": f"已{'打开' if command.value else '关闭'}{command.room}空调强劲模式",
        "sleep": f"已{'打开' if command.value else '关闭'}{command.room}空调睡眠模式",
    }
    return state, replies[command.action]


async def _run_personal_command(command: PersonalCommand) -> str:
    if command.device == "unknown":
        if command.action == "clarify" and command.value:
            return str(command.value)
        return (
            "我可以控制客厅、主卧和次卧空调，也可以控制照明、插座、"
            "索尼电视、浴霸和追觅扫地机器人"
        )
    if command.device == "ac":
        _, reply = await _personal_air_conditioner(command)
        return reply
    if command.device == "plug":
        if command.action == "status":
            state = await container.plug.status()
            if state.get("on") is None or not state.get("online"):
                return "暂时无法确认智能插座状态"
            return f"智能插座目前{'打开' if state.get('on') else '关闭'}"
        await manual_command(container, "plug", container.plug.command, PlugCommand(on=bool(command.value)))
        return f"已{'打开' if command.value else '关闭'}智能插座"
    if command.device == "light":
        if command.room not in (None, "餐厅"):
            return "家庭管家目前只接入了餐厅欧普灯，没有操作其他房间的灯"
        if command.action == "status":
            state = await container.opple_light.status()
            if state.get("power") is None:
                return "暂时无法读取餐厅灯状态"
            return f"餐厅灯目前{'打开' if state.get('power') else '关闭'}"
        if command.action == "brightness":
            await manual_command(container, "opple", container.opple_light.command, OppleCommand(brightness=int(command.value)))
            return f"已把灯光亮度调到百分之{int(command.value)}"
        state = await manual_command(container, "opple", container.opple_light.command, OppleCommand(power=bool(command.value)))
        if state.get("power") != command.value:
            return "未确认餐厅灯已切换，请检查实际状态"
        return f"已{'打开' if command.value else '关闭'}餐厅灯"
    if command.device == "tv":
        if command.action == "status":
            state = await container.sony_tv.status()
            return f"客厅电视目前{'打开' if state.get('power') else '关闭'}"
        if command.action == "mute":
            await manual_command(container, "tv", container.sony_tv.command, TVCommand(mute=bool(command.value)))
            return "已静音" if command.value else "已恢复电视声音"
        await manual_command(container, "tv", container.sony_tv.command, TVCommand(power=bool(command.value)))
        return f"已{'打开' if command.value else '关闭'}客厅电视"
    if command.device == "aupu":
        if command.action == "status":
            state = await container.aupu.status()
            return f"浴霸当前模式是{state.get('mode_name') or '未知'}"
        await manual_command(container, "aupu", container.change_aupu, AupuCommand(mode=int(command.value)))
        return f"已将浴霸切换到{MODE_LABELS[int(command.value)]}"
    if command.device == "dreame":
        if command.action == "status":
            state = await container.dreame.status()
            return (
                f"追觅扫地机器人当前"
                f"{state.get('status_label') or state.get('state_label') or '在线'}"
            )
        await manual_command(container, "dreame", container.dreame.command, DreameCommand(action=command.action))
        replies = {
            "start": "追觅扫地机器人已开始全屋清扫",
            "pause": "已暂停追觅扫地机器人",
            "stop": "已停止追觅扫地机器人",
            "charge": "追觅扫地机器人正在返回充电座",
        }
        return replies[command.action]
    raise ValueError("暂不支持这个设备")


@router.get(
    "/api/aligenie/personal/setup",
    dependencies=[Depends(auth.require_token), Depends(auth.require_same_origin)],
)
async def aligenie_personal_setup(request: Request, response: Response, reveal: bool = False) -> dict[str, str | bool]:
    response.headers["Cache-Control"] = "no-store"
    response.headers["Pragma"] = "no-cache"
    if reveal and not auth._has_valid_api_token_header(request):
        raise HTTPException(status_code=403, detail="查看完整密钥需使用 API Token 高权限凭据")
    token = _personal_webhook_token()
    masked = f"{token[:4]}***{token[-4:]}" if len(token) > 8 else ("***" if token else "")
    return {
        "configured": bool(token),
        "webhook_url": _personal_webhook_url(),
        "header_name": "X-Home-Skill-Token",
        "header_value": token if reveal else masked,
        "skill_id": "119359",
        "application_id": "2026073128637",
    }


@router.post("/aligenie/personal/webhook")
async def aligenie_personal_webhook(
    request: Request,
    x_home_skill_token: str | None = Header(default=None),
) -> dict[str, Any]:
    expected = _personal_webhook_token()
    if not expected or not x_home_skill_token or not auth._same_secret(
        x_home_skill_token,
        expected,
    ):
        raise HTTPException(status_code=401, detail="invalid skill token")
    try:
        message = await request.json()
    except Exception:
        message = {}
    if str(message.get("skillId") or "") not in {"", "119359"}:
        raise HTTPException(status_code=403, detail="unexpected skill")
    utterance = message.get("utterance") or message.get("query")
    if not utterance:
        request_data = message.get("requestData")
        if isinstance(request_data, dict):
            utterance = request_data.get("utterance") or request_data.get("query")
    try:
        reply = await _run_personal_command(parse_personal_command(utterance))
        return personal_response(reply)
    except Exception:
        logging.exception("AliGenie personal skill command failed")
        return personal_response("设备暂时没有响应，请稍后再试", success=False)


@router.get("/aligenie/{verification_file}")
async def aligenie_verification_file(verification_file: str) -> FileResponse:
    if not re.fullmatch(r"[0-9a-fA-F]{16,64}\.txt", verification_file):
        raise HTTPException(status_code=404, detail="not found")
    path = Path(
        os.getenv(
            "GREE_DATA_DIR",
            str(PROJECT_ROOT / "data"),
        )
    ) / "aligenie" / verification_file
    if not path.is_file():
        raise HTTPException(status_code=404, detail="not found")
    return FileResponse(
        path,
        media_type="text/plain; charset=utf-8",
        headers={"Cache-Control": "no-store"},
    )
