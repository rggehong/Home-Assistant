from __future__ import annotations

import asyncio
import hashlib
import json
import os
import tempfile
import time
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path
from typing import Any, Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictInt, model_validator

from app import purifier_data as readings, realtime
from app.control_context import provenance
from app.purifier_safety import PurifierSafety, fingerprint

from app.core.logging import get_logger

logger = get_logger("purifier")


PURIFIER_IP = os.getenv("AOS_PURIFIER_IP", "192.168.0.138")
PURIFIER_MODEL = readings.MODEL
PURIFIER_NAME = "A.O.史密斯净水机"
AILINK_BASE_URL = os.getenv(
    "AILINK_BASE_URL",
    "https://ailink-api.hotwater.com.cn/AiLinkService",
).rstrip("/")
AILINK_BODY_SECRET = "AILink_2021#"
AILINK_SIGN_SECRET = "ng957stzh4zy3dts"


class PurifierError(RuntimeError):
    pass


class AuthorizationExpired(PurifierError):
    pass


class PurifierControlError(PurifierError):
    """An operation blocked before a command can be sent."""


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise PurifierError("AI-LiNK 地址异常，已中止请求")


class PurifierCaptchaRequest(BaseModel):
    mobile: str = Field(pattern=r"^1\d{10}$")


class PurifierSmsRequest(PurifierCaptchaRequest):
    ticket: str = Field(min_length=8, max_length=4096)
    randstr: str = Field(min_length=2, max_length=256)


class PurifierLoginRequest(PurifierCaptchaRequest):
    captcha: str = Field(pattern=r"^[0-9]{4,8}$")


class PurifierCommand(BaseModel):
    model_config = ConfigDict(extra="forbid")
    heating: StrictBool | None = None
    keep_warm: StrictInt | None = None
    refill: Literal["empty_tank", "smart"] | None = None

    @model_validator(mode="after")
    def valid_setting(self):
        if len(self.model_fields_set) != 1:
            raise ValueError("每次只能调整一项净水机设置")
        field, value = self.target()
        if value is None or (field == "keep_warm" and value not in readings.WARM_CODES):
            raise ValueError("设置值不受支持")
        return self

    def target(self) -> tuple[str, Any]:
        field = next(iter(self.model_fields_set))
        return field, getattr(self, field)


def _md5(value: str) -> str:
    return hashlib.md5(value.encode("utf-8")).hexdigest()


def _string_value(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    return str(value)


class PurifierController:
    CACHE_SECONDS = 60
    FAILURE_SECONDS = 30
    STALE_SECONDS = 300

    def __init__(self) -> None:
        data_dir = Path(
            (os.getenv("SMARTHOME_DATA_DIR") or os.getenv(
                "GREE_DATA_DIR",
                str(Path(__file__).resolve().parent.parent / "data"),
            ))
        )
        self.path = data_dir / "purifier.json"
        self.lock = asyncio.Lock()
        self._cache: dict[str, Any] = {}
        self._cache_until = 0.0
        self._cache_owner: tuple = ()
        self._last_good: dict[str, Any] = {}
        self._last_good_at = 0.0
        self._sms_after = 0.0
        self._command_busy = False
        self._control_wait_until = 0.0

    @property
    def safety(self):
        return PurifierSafety(self.path.parent)

    def _load_config(self) -> dict[str, Any]:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (FileNotFoundError, json.JSONDecodeError, TypeError):
            return {}
        return data if isinstance(data, dict) else {}

    def _save_config(self, config: dict[str, Any]) -> None:
        self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        # A token must be private even during the write, not only after chmod.
        fd, name = tempfile.mkstemp(dir=self.path.parent, prefix=".purifier-")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as out:
                json.dump(config, out, ensure_ascii=False)
                out.flush()
                os.fsync(out.fileno())
            os.replace(name, self.path)
        finally:
            Path(name).unlink(missing_ok=True)

    @staticmethod
    def _response_message(data: dict[str, Any]) -> str:
        return str(
            data.get("msg")
            or data.get("message")
            or data.get("Message")
            or data.get("error")
            or ""
        )

    @staticmethod
    def _is_success(data: dict[str, Any]) -> bool:
        status = data.get("status", data.get("code", data.get("Status")))
        if data.get("success") is False or data.get("error"):
            return False
        if status is None:
            return data.get("success") is True
        if isinstance(status, bool):
            return status
        return status in (0, 1, 200, "0", "1", "200", "success", "SUCCESS")

    @staticmethod
    def _result(data: dict[str, Any]) -> dict[str, Any]:
        for key in ("result", "data", "Result", "Data"):
            value = data.get(key)
            if isinstance(value, dict):
                merged = dict(data)
                merged.update(value)
                return merged
        return data

    @staticmethod
    def _normalise_key(value: str) -> str:
        return "".join(character for character in value.lower() if character.isalnum())

    @classmethod
    def _find_value(cls, data: Any, *aliases: str) -> str:
        wanted = {cls._normalise_key(alias) for alias in aliases}
        stack: list[Any] = [data]
        while stack:
            item = stack.pop()
            if isinstance(item, dict):
                for key, value in item.items():
                    if cls._normalise_key(str(key)) in wanted and value not in (None, ""):
                        if isinstance(value, (str, int, float)):
                            return str(value)
                    if isinstance(value, (dict, list)):
                        stack.append(value)
                    elif isinstance(value, str) and value[:1] in ("{", "["):
                        try:
                            stack.append(json.loads(value))
                        except json.JSONDecodeError as fallback_error:
                            logger.debug("nested reading decode: %s", type(fallback_error).__name__)
            elif isinstance(item, list):
                stack.extend(item)
        return ""

    def _request_sync(
        self,
        path: str,
        params: dict[str, Any],
        config: dict[str, Any] | None = None,
    ) -> tuple[dict[str, Any], str]:
        config = config or {}
        timestamp = str(int(time.time() * 1000))
        nonce = uuid4().hex

        # The Android client calculates anti-replay MD5 from the original map,
        # then serialises a case-insensitively sorted TreeMap with an encode field.
        md5data = _md5("".join(_string_value(value) for value in params.values()))
        sign = _md5(md5data + timestamp + nonce + AILINK_SIGN_SECRET)
        ordered = {
            key: params[key]
            for key in sorted(params, key=lambda item: (item.lower(), item))
        }
        encoded_values = "".join(_string_value(value) for value in ordered.values())
        ordered["encode"] = _md5(encoded_values + AILINK_BODY_SECRET)

        body = json.dumps(
            ordered,
            ensure_ascii=False,
            separators=(",", ":"),
        ).encode("utf-8")
        headers = {
            "Content-Type": "application/json;charset=UTF-8",
            "Accept": "application/json",
            "User-Agent": "AI-LiNK/2.1.8 Android",
            "traceId": uuid4().hex,
            "Authorization": str(config.get("token") or ""),
            "userId": str(config.get("user_id") or ""),
            "familyId": str(config.get("family_id") or ""),
            "familyUk": str(config.get("uk") or ""),
            "version": "V1.0.1",
            "source": "Android",
            "timestamp": timestamp,
            "nonce": nonce,
            "md5data": md5data,
            "sign": sign,
        }
        request = urllib.request.Request(
            AILINK_BASE_URL + path,
            data=body,
            headers=headers,
            method="POST",
        )
        try:
            with urllib.request.build_opener(NoRedirect).open(request, timeout=10) as response:
                raw = response.read(2 * 1024 * 1024).decode("utf-8", errors="replace")
                token = response.headers.get("Authorization", "")
        except urllib.error.HTTPError as exc:
            if exc.code in (401, 403):
                raise AuthorizationExpired("AI-LiNK 授权无效，请重新连接") from exc
            raise PurifierError(f"AI-LiNK 请求失败（{exc.code}）") from exc
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            raise PurifierError("暂时无法连接 AI-LiNK 云服务，请稍后再试") from exc
        try:
            result = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise PurifierError("AI-LiNK 返回了无法识别的数据") from exc
        if not isinstance(result, dict):
            raise PurifierError("AI-LiNK 返回格式不正确")
        return result, token

    async def _request(
        self,
        path: str,
        params: dict[str, Any],
        config: dict[str, Any] | None = None,
    ) -> tuple[dict[str, Any], str]:
        return await asyncio.to_thread(self._request_sync, path, params, config)

    async def send_captcha(self, payload: PurifierSmsRequest) -> dict[str, Any]:
        if time.monotonic() < self._sms_after:
            raise PurifierError("验证码已请求，请稍后再试")
        self._sms_after = time.monotonic() + 60
        data, _ = await self._request(
            "/user/getTXCaptcha",
            {
                "mobile": payload.mobile,
                "type": "1",
                "ticket": payload.ticket,
                "randstr": payload.randstr,
            },
        )
        if not self._is_success(data):
            raise PurifierError("验证码发送失败，请核对手机号并重新完成安全验证")
        return {"sent": True, "message": "验证码已发送"}

    async def login(self, payload: PurifierLoginRequest) -> dict[str, Any]:
        params = {
            "mobile": payload.mobile,
            "latitude": "",
            "longitude": "",
            "address": "",
            "province": "",
            "city": "",
            "district": "",
            "street": "",
            "streetNum": "",
            "adCode": "",
            "country": "",
            "captcha": payload.captcha,
        }
        async with self.lock:
            data, token = await self._request("/user/login", params)
            if not self._is_success(data):
                raise PurifierError("AI-LiNK 登录失败，请检查手机号与验证码")
            token = token or self._find_value(
                data,
                "Authorization",
                "token",
                "accessToken",
                "access_token",
            )
            config = self._login_config(data, token, payload.mobile)
            if not config["token"]:
                raise PurifierError("AI-LiNK 已登录，但未返回登录令牌")
            if not config["user_id"] or not config["family_id"]:
                # Do not replace a working binding with a partial login, or join
                # a family ID from one account to a key from another.
                raise PurifierError("缺少唯一家庭授权，请在 AI-LiNK 智慧家确认当前家庭后再试")
            try:
                self._save_config(config)
            except OSError as exc:
                raise PurifierError("无法保存 AI-LiNK 授权，请检查服务器数据目录") from exc
            self._reset_cache()
            return await self._status_locked(config)

    def _login_config(self, data: dict, token: str, mobile: str) -> dict:
        def direct(record: dict, *names: str) -> str:
            fields = {self._normalise_key(k): readings.text(v) for k, v in record.items()}
            return next((fields[x] for x in names if fields.get(x)), "")

        # Keep the previous login aliases. Only read the key/name from a
        # record associated with the same family ID.
        home = {}
        families = {}
        stack = [data]
        while stack:
            node = stack.pop()
            if isinstance(node, list):
                stack.extend(node)
                continue
            if isinstance(node, str) and node.lstrip().startswith("["):
                try:
                    stack.append(json.loads(node))
                except (ValueError, RecursionError) as fallback_error:
                    logger.debug("login metadata decode: %s", type(fallback_error).__name__)
                continue
            record = readings.obj(node)
            if not record:
                continue
            family_id = direct(record, "familyid")
            if family_id:
                family = families.setdefault(family_id, {"family_id": family_id})
                for key, value in (("uk", direct(record, "familyuk", "uk")),
                                   ("family_name", direct(record, "familyname"))):
                    if value:
                        family[key] = value
            stack.extend(v for v in record.values() if isinstance(v, (dict, list, str)))

        primary = readings.obj(data.get("info")) or self._result(data)
        user = direct(primary, "userid", "uid") or self._find_value(data, "userId", "uid")
        selected = direct(primary, "familyid", "currentfamilyid") or direct(data, "familyid")
        if selected in families:
            home = families[selected]
        elif not selected and len(families) == 1:
            home = next(iter(families.values()))
        elif not families and user:
            previous = self._load_config()
            if (user == previous.get("user_id") and mobile == previous.get("mobile")
                    and selected in ("", previous.get("family_id"))):
                home = previous
        return {
            "mobile": mobile, "token": token, "user_id": user,
            "family_id": home.get("family_id", ""), "uk": home.get("uk", ""),
            "family_name": home.get("family_name", ""), "bound_at": int(time.time()),
        }

    @staticmethod
    def _base(state: str, *, configured: bool = True) -> dict[str, Any]:
        messages = {
            "auth_expired": "AI-LiNK 授权已过期，请重新连接",
            "family_required": "AI-LiNK 家庭授权不完整",
            "not_found": "当前家庭未匹配到 DR1600HF2",
            "ambiguous": "当前家庭有多台 DR1600HF2，无法确定目标",
            "unavailable": "暂时无法确认净水机数据",
        }
        return {
            "id": "aosmith-water-purifier", "name": PURIFIER_NAME, "model": PURIFIER_MODEL,
            "cloud": "AI-LiNK", "configured": configured, "state": state,
            "online": None, "ip": None, "metrics": [], "stale": False,
            **({"error": messages[state]} if state in messages else {}),
        }

    async def _read_cloud(self, path: str, config: dict, params: dict) -> dict:
        data, token = await self._request(path, params, config)
        status = str(data.get("status", data.get("code", data.get("Status"))))
        message = self._response_message(data)
        if status in ("401", "403") or any(hint in message for hint in (
            "登录已过期", "重新登录", "登录失效", "授权已过期", "未登录",
        )):
            raise AuthorizationExpired("AI-LiNK 授权已过期")
        if not self._is_success(data) or not isinstance(data.get("info"), dict):
            raise PurifierError("AI-LiNK 未返回有效设备数据")
        if token and token != config.get("token"):
            config["token"] = token
            self._save_config(config)
        return data["info"]

    async def _selection(self, config: dict) -> tuple[str, dict]:
        ids = {"userId": config["user_id"], "familyId": config["family_id"]}
        info = await self._read_cloud(
            "/appDevice/getHomepageV2", config, {"homePageVersion": "3", **ids}
        )
        if not any(isinstance(info.get(key), list)
                   for key in ("devInfoItemInfoList", "roomInfoItemInfoList")):
            raise PurifierError("设备列表格式异常")
        return readings.select(info)

    async def _detail(self, config: dict, device_id: str) -> dict:
        detail = await self._read_cloud("/appDevice/getDeviceCurrInfo", config, {
            "userId": config["user_id"], "familyId": config["family_id"], "deviceId": device_id,
        })
        if (readings.text(detail.get("deviceId")) != device_id
                or not readings.identity_ok(detail, device_id)
                or readings.models(detail) != {PURIFIER_MODEL}):
            raise PurifierControlError("无法确认净水机身份，未操作设备")
        return detail

    async def _sync(self, config: dict) -> dict:
        state, entry = await self._selection(config)
        if state:
            return self._base(state)
        device_id = readings.text(entry.get("deviceId"))
        source = entry if readings.properties(entry) else await self._detail(config, device_id)
        result = self._snapshot(entry, source)
        self._last_read_device = fingerprint(device_id)
        if self.safety.regressed(self._last_read_device, result):
            return {**result, "stale": True, "online": None, "state": "unavailable",
                    "error": "云端回报早于已确认状态，请稍后刷新"}
        self.safety.observe(self._last_read_device, result)
        return result

    @classmethod
    def _snapshot(cls, entry: dict, source: dict) -> dict:
        now = datetime.now(readings.CHINA)
        timestamp = readings.reported_at(source)
        online = readings.online(source)
        if online is None and "devState" not in source:
            online = readings.online(entry)
        state = "unknown" if online is None else "connected" if online else "offline"
        base = cls._base(state)
        mapping = readings.obj(entry.get("appSpaceDeviceMappingEntity"))
        base.update(
            online=online,
            power={"0": False, "1": True}.get(readings.text(readings.properties(source).get("powerStatus"))),
            heater_running=None,  # No verified instantaneous heater-load field.
            room=readings.text(entry.get("roomName") or mapping.get("roomName"))[:48],
            device_name=readings.text(entry.get("deviceName") or entry.get("productName"))[:64]
                        or PURIFIER_NAME,
            ip=readings.verified_ip(source, PURIFIER_IP),
            metrics=readings.metrics(readings.properties(source),
                                     day_current=bool(timestamp and timestamp.date() == now.date())),
            updated_at=int(now.timestamp()),
            reported_at=timestamp.strftime("%Y-%m-%d %H:%M:%S") if timestamp else None,
            report_delayed=not timestamp or not -300 <= (now - timestamp).total_seconds() <= 3600,
        )
        heating = readings.heating(source)
        if heating is not None and (
            readings.text(readings.profile(source).get("productType")) == "21"
            or readings.text(source.get("deviceCategory")) == "21"
        ):
            reason = readings.heating_block(source, not heating)
            base["control"] = {"heating": heating, "can_write": not reason}
            if reason:
                base["control"]["reason"] = reason
            for field in ("keep_warm", "refill"):
                value = readings.setting(source, field)
                if value is not None:
                    blocked = readings.setting_block(source, field, value)
                    base["control"][field] = {"value": value, "can_write": not blocked}
                    if blocked:
                        base["control"][field]["reason"] = blocked
        return base

    def _control_status(self, data: dict) -> dict:
        # Never make controls available using a short outage's cached data.
        if data.get("stale"):
            return {k: v for k, v in data.items() if k != "control"}
        if data.get("control") and time.monotonic() < self._control_wait_until:
            reason = "命令结果待确认，请稍后刷新查看"
            control = {**data["control"], "can_write": False, "pending": True, "reason": reason}
            for field in ("keep_warm", "refill"):
                if field in control:
                    control[field] = {**control[field], "can_write": False, "reason": reason}
            return {**data, "control": control}
        return data

    async def set_heating(self, enabled: bool) -> dict:
        if type(enabled) is not bool:
            raise PurifierControlError("加热开关仅接受布尔值")
        return await self.set_control(PurifierCommand(heating=enabled))

    async def set_control(self, payload: PurifierCommand) -> dict:
        field, value = payload.target()
        if field == "heating":
            identifier, code = "SetHeaterOnOff", "1" if value else "0"
        elif field == "keep_warm":
            identifier, code = "KeepWarmModeSet", readings.WARM_CODES[value]
        else:
            identifier, code = "AddWaterModeSet", readings.REFILL_CODES[value]
        audit = self.safety
        cmd = audit.command(field, value, identifier, code)
        if self._command_busy or time.monotonic() < self._control_wait_until:
            audit.finish(cmd, {})
            raise PurifierControlError("有一条净水机命令待确认，请稍后查看状态")
        self._command_busy = True
        response = {}
        try:
            async with self.lock:
                read_started = time.time()
                response = await self._set_control_locked(cmd)
                if response.get("result") in ("confirmed", "unchanged"):
                    realtime.observe("purifier", response.get("status"), started=read_started)
                return {**response, "command_id": cmd["command_id"]}
        finally:
            self._command_busy = False
            audit.finish(cmd, response)

    def verify_heating(self, command_id, state):
        return self.safety.verify(command_id, state, getattr(self, "_last_read_device", None))

    async def _set_control_locked(self, cmd: dict) -> dict:
        field, value = cmd["field"], cmd["target"]
        identifier, code = cmd["method"], cmd["code"]
        try:
            config = self._load_config()
            if not all(config.get(k) for k in ("user_id", "family_id", "token")):
                raise PurifierControlError("请先在净水机页面完成 AI-LiNK 家庭授权")
            async with asyncio.timeout(8):
                state, entry = await self._selection(config)
                if state:
                    raise PurifierControlError("当前家庭中未确认唯一的 DR1600HF2 净水机")
                device_id = readings.text(entry.get("deviceId"))
                detail = await self._detail(config, device_id)
            if (readings.text(detail.get("productMajorClassCode")) != "21"
                    or readings.text(detail.get("roleType")) != "1"
                    or readings.text(readings.profile(detail).get("deviceId")) != device_id):
                raise PurifierControlError("净水机类别或家庭控制权限未确认")
            reason = readings.setting_block(detail, field, value)
            if reason:
                raise PurifierControlError(reason)
        except PurifierControlError:
            self._cache_until = 0
            raise
        except AuthorizationExpired as exc:
            self._cache_until = 0
            raise PurifierControlError("AI-LiNK 授权已过期，请重新授权") from exc
        except (PurifierError, OSError, ValueError) as exc:
            self._cache_until = 0
            raise PurifierControlError("未能确认净水机当前状态，未发送指令") from exc

        previous = self._snapshot(entry, detail)
        device = fingerprint(device_id)
        audit = self.safety
        cmd.update(device=device)
        deadline = provenance().get("deadline")
        if deadline and datetime.now(readings.CHINA) >= deadline:
            raise PurifierControlError("时段已结束，未开启加热")
        if audit.regressed(device, previous):
            self._cache_until = 0
            raise PurifierControlError("云端回报与较新记录冲突，未发送指令，请在设备端核实")
        audit.observe(device, previous)
        if provenance().get("guarded") and not audit.closing(cmd["schedule_id"], device):
            raise PurifierControlError("加热时段已变更或设备不匹配，未发送关闭")
        unchanged = readings.setting(detail, field) == value
        try:
            audit.record(cmd, before=previous, device=device, send=not unchanged)
        except OSError as exc:
            if field != "heating" or value is not False:
                cmd.update(result="blocked", vendor="not_sent")
                raise PurifierControlError("安全记录不可写，未发送指令") from exc
            logger.error("safety journal unavailable during shutoff command_id=%s", cmd["command_id"])
        if unchanged:
            return {"result": "unchanged", "status": self._remember(config, previous, self.CACHE_SECONDS)}

        # Only the explicit setting exposed by the manufacturer's DR page;
        # no passthrough of a path, identifier, or device ID from callers.
        before = readings.reported_at(detail)
        started = datetime.now(readings.CHINA)
        method = {
            "profile": {"deviceId": device_id, "productType": detail["productMajorClassCode"],
                        "deviceType": PURIFIER_MODEL},
            "service": {"identifier": identifier, "inputData": {"CommandValue": code}},
        }
        self._cache_until = 0
        self._control_wait_until = time.monotonic() + 30
        try:
            async with asyncio.timeout(8):
                response, token = await self._request("/device/invokeMethod", {
                    "userId": config["user_id"], "familyId": config["family_id"],
                    "appSource": 2, "commandSource": 1,
                    "invokeTime": started.strftime("%Y-%m-%d %H:%M:%S"),
                    "payLoad": json.dumps(method, ensure_ascii=False, separators=(",", ":")),
                }, config)
            if str(response.get("status")) != "200" or not self._is_success(response):
                cmd["vendor"] = "rejected"
                # Explicit vendor rejection means no in-flight change to wait on.
                self._control_wait_until = 0
                return {"result": "rejected", "status": self._control_status(previous)}
            cmd["vendor"] = "accepted"
            if token and token != config.get("token"):
                config["token"] = token
                self._save_config(config)
        except AuthorizationExpired:
            cmd["vendor"] = "rejected"
            self._control_wait_until = 0
            return {"result": "rejected", "status": self._base("auth_expired")}
        except (PurifierError, OSError, ValueError) as fallback_error:
            # Timeouts can still have changed the device. Only re-read;
            # never repeat an attempted vendor write.
            logger.debug("control response; verifying without resend: %s", type(fallback_error).__name__)

        observed = previous
        deadline = time.monotonic() + 9
        for delay in (0.7, 1.6, 2.5):
            await asyncio.sleep(delay)
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                break
            try:
                current = await asyncio.wait_for(self._detail(config, device_id), timeout=min(3, remaining))
            except AuthorizationExpired:
                observed = self._base("auth_expired")
                break
            except PurifierControlError:
                observed = self._base("unavailable")
                break
            except (PurifierError, OSError, ValueError):
                continue
            observed = self._snapshot(entry, current)
            reported = readings.reported_at(current)
            if (readings.online(current) is True and readings.setting(current, field) == value
                    and reported and before and reported > before
                    and -120 <= (reported - started).total_seconds()
                    <= (datetime.now(readings.CHINA) - started).total_seconds() + 60):
                self._control_wait_until = 0
                return {"result": "confirmed", "status": self._remember(config, observed, self.CACHE_SECONDS)}
        self._control_wait_until = max(self._control_wait_until, time.monotonic() + 15)
        return {"result": "unconfirmed", "status": self._control_status(
            self._remember(config, observed, self.FAILURE_SECONDS / 3))}

    def _reset_cache(self) -> None:
        self._cache = {}
        self._cache_until = 0.0
        self._last_good = {}
        self._last_good_at = 0.0
        self._cache_owner = ()

    @staticmethod
    def _owner(config: dict) -> tuple:
        return tuple(config.get(k) for k in ("token", "user_id", "family_id", "bound_at"))

    async def _status_locked(self, config: dict, refresh: bool = True, force: bool = False) -> dict:
        if self._owner(config) != self._cache_owner:
            self._reset_cache()
        if not config.get("token"):
            return self._base("unconfigured", configured=False)
        if not config.get("user_id") or not config.get("family_id"):
            return self._base("family_required")
        if not force and self._cache and time.monotonic() < self._cache_until:
            return self._control_status(self._cache)
        if not refresh:
            return self._base("unknown")
        ttl = self.CACHE_SECONDS
        started = time.time()
        try:
            result = await self._sync(config)
        except AuthorizationExpired:
            result = self._base("auth_expired")
            ttl = self.STALE_SECONDS
        except (PurifierError, OSError, ValueError):
            result = self._base("unavailable")
            ttl = self.FAILURE_SECONDS
            if self._last_good and time.monotonic() - self._last_good_at < self.STALE_SECONDS:
                result = {**self._last_good, "state": "unavailable", "online": None,
                          "error": result["error"], "ip": None, "stale": True}
        returned = self._control_status(self._remember(config, result, ttl))
        realtime.observe("purifier", returned, started=started)
        return returned

    def _remember(self, config: dict, result: dict, ttl: float) -> dict:
        if result.get("stale"):
            ttl = min(ttl, self.STALE_SECONDS - (time.monotonic() - self._last_good_at))
        elif result["state"] == "connected" and result["metrics"]:
            self._last_good = result
            self._last_good_at = time.monotonic()
        else:
            self._last_good = {}
        self._cache_owner = self._owner(config)
        self._cache_until = time.monotonic() + ttl
        self._cache = result
        return result

    async def status(self, refresh: bool = True, force: bool = False) -> dict[str, Any]:
        # Serialize cloud reads with login and token replacement. Waiting readers
        # reuse the first response rather than refreshing for every open page.
        async with self.lock:
            return await self._status_locked(self._load_config(), refresh, force=force)


purifier = PurifierController()
