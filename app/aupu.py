from __future__ import annotations

import asyncio
import base64
import json
import logging
import os
import socket
import struct
import time
import hashlib
from pathlib import Path
from typing import Any
from uuid import uuid4

from Crypto.Cipher import AES
from pydantic import BaseModel, Field
import requests

from app import realtime
from app.miio_identity import AupuError, MIIO_PORT, handshake, reachable_ip, read_properties, select_device
from app.core.logging import get_logger

logger = get_logger("aupu")


AUPU_IP = os.getenv("AUPU_IP", "192.168.0.144")
AUPU_MAC = os.getenv("AUPU_MAC", "64:9e:31:3d:df:8b").lower()
AUPU_MODEL = "aupu.bhf_light.360ap"
AUPU_NAME = "奥普 Q360A-Pro"

MODE_LABELS = {
    0: "待机",
    1: "弱暖风",
    2: "强暖风",
    3: "吹风",
    4: "换气",
    5: "干燥",
    6: "杀菌除臭",
}
MODE_VALUES = {label: value for value, label in MODE_LABELS.items()}
PROPERTIES = {
    "light": {"did": "light:on", "siid": 2, "piid": 1},
    "mode": {"did": "ptc-bath-heater:mode", "siid": 4, "piid": 2},
    "external_light": {"did": "externlight:on", "siid": 6, "piid": 1},
}


class AupuCommand(BaseModel):
    mode: int | None = Field(default=None, ge=0, le=6)
    light: bool | None = None
    external_light: bool | None = None


class AupuQrStartRequest(BaseModel):
    locale: str = Field(default="cn", pattern=r"^(cn|de|us|ru|tw|sg|in|i2)$")


class AupuController:
    def __init__(self) -> None:
        data_dir = Path(
            (os.getenv("SMARTHOME_DATA_DIR") or os.getenv(
                "GREE_DATA_DIR",
                str(Path(__file__).resolve().parent.parent / "data"),
            ))
        )
        self.path = data_dir / "aupu.json"
        self.lock = asyncio.Lock()
        self._status_cache: tuple[float, dict[str, Any]] | None = None
        self.qr_sessions: dict[str, dict[str, Any]] = {}
        self.qr_tasks: set[asyncio.Task[Any]] = set()

    def _load_config(self) -> dict[str, Any]:
        token = os.getenv("AUPU_MIIO_TOKEN", "").strip()
        if token:
            return {"token": token, "ip": AUPU_IP, "model": AUPU_MODEL}
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (FileNotFoundError, json.JSONDecodeError, TypeError):
            return {}
        return data if isinstance(data, dict) else {}

    def _save_config(self, device: dict[str, Any]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "ip": AUPU_IP,
            "mac": AUPU_MAC,
            "model": AUPU_MODEL,
            "did": str(device.get("did") or ""),
            "token": str(device["token"]),
            "locale": str(device.get("locale") or "cn"),
            "bound_at": int(time.time()),
        }
        temporary = self.path.with_suffix(".tmp")
        temporary.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        try:
            os.chmod(temporary, 0o600)
        except OSError as fallback_error:
            logger.debug("temporary file permissions: %s", type(fallback_error).__name__)
        temporary.replace(self.path)
        try:
            os.chmod(self.path, 0o600)
        except OSError as fallback_error:
            logger.debug("saved file permissions: %s", type(fallback_error).__name__)

    def _select_cloud_device(
        self,
        devices: Any,
        locale: str,
    ) -> dict[str, Any]:
        selected = select_device(devices, locale, AUPU_MAC, AUPU_MODEL, self._load_config())
        if selected is None:
            raise AupuError("该米家账号中未找到 Q360A-Pro，请确认设备地区与账号")
        self._save_config(selected)
        return selected

    @staticmethod
    def _xiaomi_json(response_text: str) -> dict[str, Any]:
        try:
            return json.loads(response_text.replace("&&&START&&&", ""))
        except json.JSONDecodeError as exc:
            raise AupuError("小米登录服务返回了无法识别的数据") from exc

    def _qr_start_sync(self, locale: str) -> dict[str, Any]:
        session = requests.Session()
        agent = "APP/com.xiaomi.mihome APPV/10.5.201"
        session.headers.update({"User-Agent": agent})
        params = {
            "_qrsize": "480",
            "qs": "%3Fsid%3Dxiaomiio%26_json%3Dtrue",
            "callback": "https://sts.api.io.mi.com/sts",
            "_hasLogo": "false",
            "sid": "xiaomiio",
            "serviceParam": "",
            "_locale": "zh_CN",
            "_dc": str(int(time.time() * 1000)),
        }
        try:
            response = session.get(
                "https://account.xiaomi.com/longPolling/loginUrl",
                params=params,
                timeout=10,
            )
            response.raise_for_status()
            data = self._xiaomi_json(response.text)
            image_response = session.get(data["qr"], timeout=10)
            image_response.raise_for_status()
        except (requests.RequestException, KeyError) as exc:
            raise AupuError("暂时无法获取小米登录二维码，请稍后重试") from exc

        session_id = uuid4().hex
        timeout_seconds = min(300, max(60, int(data.get("timeout") or 120)))
        self.qr_sessions[session_id] = {
            "status": "pending",
            "created_at": time.monotonic(),
            "locale": locale,
            "session": session,
            "long_poll_url": data["lp"],
            "timeout": timeout_seconds,
        }
        media_type = image_response.headers.get("Content-Type", "image/png").split(";")[0]
        return {
            "session_id": session_id,
            "status": "pending",
            "expires_in": timeout_seconds,
            "qr_image": (
                f"data:{media_type};base64,"
                + base64.b64encode(image_response.content).decode("ascii")
            ),
        }

    def _qr_complete_sync(self, session_id: str) -> None:
        state = self.qr_sessions.get(session_id)
        if not state:
            return
        session: requests.Session = state["session"]
        try:
            response = session.get(
                state["long_poll_url"],
                timeout=state["timeout"] + 10,
            )
            response.raise_for_status()
            data = self._xiaomi_json(response.text)
            location = data.get("location")
            if not location:
                raise AupuError("二维码未被确认或已经过期")
            token_response = session.get(
                location,
                headers={"Content-Type": "application/x-www-form-urlencoded"},
                timeout=10,
            )
            token_response.raise_for_status()
            service_token = (
                token_response.cookies.get("serviceToken")
                or session.cookies.get("serviceToken")
            )
            if not service_token:
                raise AupuError("小米未返回有效的登录令牌")

            try:
                from micloud import MiCloud
            except ImportError as exc:
                raise AupuError("服务器缺少米家连接组件") from exc

            # micloud logs account IDs, cookies and complete device responses at
            # DEBUG level. Keep this short cloud exchange out of application logs.
            previous_disable = logging.root.manager.disable
            logging.disable(logging.CRITICAL)
            try:
                cloud = MiCloud()
                cloud.user_id = data["userId"]
                cloud.ssecurity = data["ssecurity"]
                cloud.service_token = service_token
                devices = cloud.get_devices(country=state["locale"])
            finally:
                logging.disable(previous_disable)

            if not devices:
                raise AupuError("米家账号中没有读取到设备，请检查所选地区")
            self._select_cloud_device(devices, state["locale"])
            from app.plug import plug

            if not plug.bind_from_cloud(devices, state["locale"]):
                raise AupuError("米家账号中未找到智能插座 3，请确认设备地区")
            state["bound_devices"] = ["aupu", "plug"]
            state["status"] = "connected"
        except requests.Timeout:
            state["status"] = "expired"
            state["error"] = "二维码已过期，请重新生成"
        except (requests.RequestException, KeyError, AupuError) as exc:
            state["status"] = "error"
            state["error"] = (
                str(exc) if isinstance(exc, AupuError)
                else "小米二维码登录失败，请重新生成"
            )
        finally:
            state.pop("session", None)
            state.pop("long_poll_url", None)

    async def start_qr(self, payload: AupuQrStartRequest) -> dict[str, Any]:
        async with self.lock:
            now = time.monotonic()
            self.qr_sessions = {
                key: value
                for key, value in self.qr_sessions.items()
                if now - value.get("created_at", now) < 600
            }
            result = await asyncio.to_thread(self._qr_start_sync, payload.locale)
            task = asyncio.create_task(
                asyncio.to_thread(self._qr_complete_sync, result["session_id"])
            )
            self.qr_tasks.add(task)
            task.add_done_callback(self.qr_tasks.discard)
            return result

    async def qr_status(self, session_id: str) -> dict[str, Any]:
        state = self.qr_sessions.get(session_id)
        if not state:
            raise AupuError("二维码会话不存在或已经过期")
        result = {
            "session_id": session_id,
            "status": state["status"],
        }
        if state.get("error"):
            result["error"] = state["error"]
        if state.get("bound_devices"):
            result["bound_devices"] = state["bound_devices"]
        if state["status"] == "connected":
            result["device"] = await self.status()
        return result

    @staticmethod
    def _crypt(token: bytes, data: bytes, encrypt: bool) -> bytes:
        key = hashlib.md5(token).digest()
        iv = hashlib.md5(key + token).digest()
        cipher = AES.new(key, AES.MODE_CBC, iv)
        return cipher.encrypt(data) if encrypt else cipher.decrypt(data)

    @classmethod
    def _miio_send(
        cls,
        ip: str,
        config: dict[str, Any],
        method: str,
        params: list[dict[str, Any]],
        *,
        mac: str = AUPU_MAC,
        model: str = AUPU_MODEL,
    ) -> Any:
        try:
            token = bytes.fromhex(str(config["token"]))
        except ValueError as exc:
            raise AupuError("米家本地控制令牌格式无效") from exc
        if len(token) != 16:
            raise AupuError("米家本地控制令牌格式无效")

        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            ip, hello = handshake(sock, mac, ip, model, config)
            sock.settimeout(3)
            try:
                device_id = hello[8:12]
                stamp = struct.unpack(">I", hello[12:16])[0]
                message_id = int(time.time() * 1000) % 999999
                clear = json.dumps(
                    {
                        "id": message_id,
                        "method": method,
                        "params": params,
                    },
                    separators=(",", ":"),
                    ensure_ascii=False,
                ).encode("utf-8")
                padding = 16 - len(clear) % 16
                encrypted = cls._crypt(
                    token,
                    clear + bytes([padding]) * padding,
                    True,
                )
                header = (
                    b"\x21\x31"
                    + struct.pack(">H", 32 + len(encrypted))
                    + b"\x00\x00\x00\x00"
                    + device_id
                    + struct.pack(">I", stamp + 1)
                )
                checksum = hashlib.md5(header + token + encrypted).digest()
                sock.sendto(header + checksum + encrypted, (ip, MIIO_PORT))
                response, source = sock.recvfrom(8192)
            except socket.timeout as exc:
                raise AupuError("米家设备暂时无法响应，请稍后重试") from exc
            except OSError as exc:
                raise AupuError("米家设备网络连接失败") from exc

        if (source != (ip, MIIO_PORT) or len(response) < 48 or len(response) % 16
                or response[:2] != hello[:2] or int.from_bytes(response[2:4], "big") != len(response)
                or response[8:12] != device_id):
            raise AupuError("米家设备响应地址或报文不匹配")
        expected = hashlib.md5(response[:16] + token + response[32:]).digest()
        if expected != response[16:32]:
            raise AupuError("米家设备响应校验失败")
        decrypted = cls._crypt(token, response[32:], False)
        padding = decrypted[-1]
        if not 1 <= padding <= 16 or decrypted[-padding:] != bytes([padding]) * padding:
            raise AupuError("米家响应数据格式不正确")
        try:
            payload = json.loads(decrypted[:-padding])
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise AupuError("米家设备返回了无法识别的数据") from exc
        if not isinstance(payload, dict) or payload.get("id") != message_id:
            raise AupuError("米家响应与本次请求不匹配")
        if payload.get("error"):
            raise AupuError("米家设备拒绝了本次请求")
        # Only the request-local copy is updated; never rewrite the user's config.
        config["_verified_ip"] = ip
        return payload.get("result")

    def _read(self, config: dict[str, Any]) -> dict[str, Any]:
        parameters = [dict(value) for value in PROPERTIES.values()]
        try:
            result = self._miio_send(
                AUPU_IP,
                config,
                "get_properties",
                parameters,
            )
        except Exception as exc:
            raise AupuError("浴霸暂时无法响应，请稍后重试") from exc
        if not isinstance(result, list):
            raise AupuError("浴霸返回了无法识别的状态")
        values = read_properties(PROPERTIES, result)
        if str(values.get("mode")) not in {str(mode) for mode in MODE_LABELS}:
            raise AupuError("浴霸未返回运行模式，无法确认是否待机")
        mode = int(values["mode"])
        return {
            "configured": True,
            "online": True,
            "ip": config["_verified_ip"],
            "name": AUPU_NAME,
            "model": "Q360A-Pro",
            "miot_model": AUPU_MODEL,
            "mode": mode,
            "mode_name": MODE_LABELS.get(mode, f"模式 {mode}"),
            "modes": [{"value": value, "label": label} for value, label in MODE_LABELS.items()],
            "light": bool(values.get("light", False)),
            "external_light": bool(values["external_light"]) if values.get("external_light") is not None else None,
        }

    async def status(self) -> dict[str, Any]:
        config = self._load_config()
        if not config.get("token"):
            ip = await asyncio.to_thread(reachable_ip, AUPU_MAC, AUPU_IP, AUPU_MODEL)
            return {
                "configured": False,
                "online": bool(ip),
                "ip": ip or AUPU_IP,
                "name": AUPU_NAME,
                "model": "Q360A-Pro",
                "miot_model": AUPU_MODEL,
                "mode": None,
                "mode_name": "等待连接米家",
                "modes": [
                    {"value": value, "label": label}
                    for value, label in MODE_LABELS.items()
                ],
                "light": None,
                "external_light": None,
            }
        try:
            async with self.lock:
                if self._status_cache and (time.monotonic() - self._status_cache[0]) < 3.0:
                    return dict(self._status_cache[1])
                try:
                    state = await asyncio.to_thread(self._read, config)
                except AupuError:
                    await asyncio.sleep(0.15)
                    state = await asyncio.to_thread(self._read, config)
                self._status_cache = (time.monotonic(), dict(state))
                return state
        except AupuError as exc:
            return {
                "configured": True,
                "online": False,
                "ip": AUPU_IP,
                "name": AUPU_NAME,
                "model": "Q360A-Pro",
                "miot_model": AUPU_MODEL,
                "mode": None,
                "mode_name": "离线",
                "modes": [
                    {"value": value, "label": label}
                    for value, label in MODE_LABELS.items()
                ],
                "light": None,
                "external_light": None,
                "error": str(exc),
            }

    def _set(self, config: dict[str, Any], payload: AupuCommand) -> None:
        updates = []
        for name in ("mode", "light", "external_light"):
            value = getattr(payload, name)
            if value is None:
                continue
            updates.append({**PROPERTIES[name], "value": value})
        if not updates:
            raise AupuError("没有可执行的浴霸操作")
        try:
            result = self._miio_send(
                AUPU_IP,
                config,
                "set_properties",
                updates,
            )
        except Exception as exc:
            raise AupuError("浴霸控制失败，请确认设备在线") from exc
        if not isinstance(result, list) or len(result) != len(updates) or any(
            not isinstance(item, dict) or item.get("code") != 0
            for item in result
        ):
            raise AupuError("浴霸拒绝了本次设置")

    async def command(self, payload: AupuCommand) -> dict[str, Any]:
        async with self.lock:
            self._status_cache = None
            config = self._load_config()
            if not config.get("token"):
                raise AupuError("请先连接米家账号以获取浴霸本地控制令牌")
            await asyncio.to_thread(self._set, config, payload)
            await asyncio.sleep(0.25)
            started = time.time()
            state = await asyncio.to_thread(self._read, config)
            if payload.mode is not None and state.get("mode") != payload.mode:
                # Allow a slow transition once. Never repeat the write blindly.
                await asyncio.sleep(0.6)
                started = time.time()
                state = await asyncio.to_thread(self._read, config)
                if state.get("mode") != payload.mode:
                    raise AupuError("浴霸未确认切换到目标模式，请检查实际状态")
            self._status_cache = (time.monotonic(), dict(state))
            realtime.observe("aupu", state, started=started)
            return state


aupu = AupuController()
