from __future__ import annotations

import asyncio
import json
import os
import re
import shutil
import subprocess
import time
from collections.abc import Awaitable, Callable
from http.client import HTTPConnection, HTTPException
from typing import Any

from pydantic import BaseModel, Field

from app import realtime
from app.lan_addresses import bound_ip, identities, neighbor_matches
from app.core.logging import get_logger

logger = get_logger("sony")

REMOTE_CODES = {
    "tv": "AAAAAQAAAAEAAAAkAw==",
    "input": "AAAAAQAAAAEAAAAlAw==",
    # On the K-75XR51Z, `Options` opens quick settings while `ActionMenu`
    # opens the physical remote's colors/numbers/subtitles/audio panel.
    "settings": "AAAAAgAAAJcAAAA2Aw==",
    "options": "AAAAAgAAAMQAAABLAw==",
    "up": "AAAAAQAAAAEAAAB0Aw==",
    "down": "AAAAAQAAAAEAAAB1Aw==",
    "left": "AAAAAQAAAAEAAAA0Aw==",
    "right": "AAAAAQAAAAEAAAAzAw==",
    "confirm": "AAAAAQAAAAEAAABlAw==",
    "back": "AAAAAgAAAJcAAAAjAw==",
    "home": "AAAAAQAAAAEAAABgAw==",
    "volume_up": "AAAAAQAAAAEAAAASAw==",
    "volume_down": "AAAAAQAAAAEAAAATAw==",
    "mute": "AAAAAQAAAAEAAAAUAw==",
    "menu": "AAAAAgAAAMQAAABPAw==",
}

FOREGROUND_APP_NAMES = {
    "com.familycast.tv": "AirPlay 投屏",
    "com.dangbei.TVHomeLauncher": "电视主页",
    "com.dangbeimarket": "当贝市场",
    "com.netflix.ninja": "Netflix",
    "com.tvbox.live7": "IPTV 直播",
    "com.google.android.youtube.tv": "YouTube",
    "com.google.android.tvlauncher": "Android TV 主页",
    "com.google.android.apps.tv.launcherx": "Google TV 主页",
    "com.sony.dtv.tvx": "电视",
    "com.sony.dtv.tvprogramguide": "电视节目指南",
    "com.sony.dtv.settings": "索尼电视设置",
    "com.android.settings": "系统设置",
    "com.ktcp.video": "云视听极光",
    "com.xiaodianshi.tv.yst": "云视听小电视",
    "com.gitvdemo.video": "爱奇艺",
    "com.youku.tv": "酷喵",
    "com.gitvvideo": "银河奇异果",
    "com.mgtv.tv": "芒果 TV",
    "com.netease.cloudmusic.tv": "网易云",
}

TV_APP_PACKAGES = {
    "bilibili": {
        "name": "bilibili",
        "package": "com.xiaodianshi.tv.yst",
    },
    "iqiyi": {
        "name": "爱奇艺",
        "package": "com.gitvdemo.video",
    },
    "iptv": {
        "name": "IPTV 直播",
        "package": "com.tvbox.live7",
    },
    "netease": {
        "name": "网易云",
        "package": "com.netease.cloudmusic.tv",
    },
}

PROTECTED_TV_PACKAGES = {
    "com.android.systemui",
    "com.dangbei.TVHomeLauncher",
    "com.google.android.apps.tv.launcherx",
    "com.google.android.tvlauncher",
    "com.sony.dtv.settings",
    "com.sony.dtv.tvx",
}


class SonyError(RuntimeError):
    pass


class TVCommand(BaseModel):
    power: bool | None = None
    volume: int | None = Field(default=None, ge=0, le=100)
    mute: bool | None = None
    input_uri: str | None = Field(default=None, max_length=180)
    remote: str | None = Field(default=None, max_length=40)


class SonyTV:
    def __init__(self) -> None:
        self.ip = os.getenv("SONY_TV_IP", "192.168.0.142")
        self.name = os.getenv("SONY_TV_NAME", "客厅电视")
        self.model = "K-75XR51Z"
        self._reads: dict[str, asyncio.Task] = {}
        self._last_power: bool | None = None
        self._last_status_at = 0.0
        self._adb_retry_at = 0.0
        self._adb_failures = 0
        self._adb_error = ""

    async def _shared(self, key: str, read: Callable[[], Awaitable[Any]]) -> Any:
        """One in-flight read per resource. A cancelled client doesn't stop a worker."""
        task = self._reads.get(key)
        if task is None or task.done():
            task = asyncio.create_task(read())
            self._reads[key] = task

            def finish(done: asyncio.Task) -> None:
                if self._reads.get(key) is done:
                    self._reads.pop(key)
                if not done.cancelled():
                    done.exception()  # All waiters may have disconnected.

            task.add_done_callback(finish)
        return await asyncio.shield(task)

    def _target_ip(self) -> str:
        try:
            return bound_ip(self.ip)
        except (OSError, ValueError) as exc:
            raise SonyError("无法确认索尼电视地址，请检查设备绑定") from exc

    def _post(self, path: str, payload: bytes, headers: dict[str, str]) -> bytes:
        # Direct connection only. Do not let a proxy or redirect forward the
        # PSK. Connecting first populates ARP before sending the credential.
        ip = self._target_ip()
        conn = HTTPConnection(ip, timeout=5)
        try:
            conn.connect()
            expected = identities().get(self.ip)
            if self._target_ip() != ip or (expected and not neighbor_matches(expected, ip)):
                raise SonyError("电视地址已变更，未发送控制请求")
            conn.request("POST", path, body=payload, headers=headers)
            response = conn.getresponse()
            if not 200 <= response.status < 300:
                raise SonyError(f"电视接口拒绝请求 ({response.status})")
            return response.read()
        except (OSError, HTTPException, ValueError) as exc:
            raise SonyError("无法连接索尼电视") from exc
        finally:
            conn.close()

    @property
    def configured(self) -> bool:
        return bool(os.getenv("SONY_TV_PSK"))

    def _call_sync(
        self,
        service: str,
        method: str,
        params: list[Any] | None = None,
        version: str = "1.0",
    ) -> Any:
        payload = json.dumps(
            {"method": method, "params": params or [], "id": 1, "version": version}
        ).encode()
        headers = {"Content-Type": "application/json; charset=UTF-8"}
        psk = os.getenv("SONY_TV_PSK")
        if psk:
            headers["X-Auth-PSK"] = psk
        try:
            body = json.loads(self._post(f"/sony/{service}", payload, headers))
        except ValueError as exc:
            raise SonyError("索尼电视未返回有效数据") from exc
        if not isinstance(body, dict):
            raise SonyError("索尼电视返回格式错误")
        if "error" in body:
            message = body["error"][1] if len(body["error"]) > 1 else "电视接口错误"
            raise SonyError(str(message))
        return body.get("result", [])

    async def call(
        self,
        service: str,
        method: str,
        params: list[Any] | None = None,
        version: str = "1.0",
    ) -> Any:
        return await asyncio.to_thread(
            self._call_sync, service, method, params, version
        )

    def _ircc_sync(self, command: str) -> None:
        code = REMOTE_CODES.get(command)
        if not code:
            raise SonyError("不支持的电视遥控命令")
        body = (
            '<?xml version="1.0"?>'
            '<s:Envelope xmlns:s="http://schemas.xmlsoap.org/soap/envelope/" '
            's:encodingStyle="http://schemas.xmlsoap.org/soap/encoding/">'
            "<s:Body><u:X_SendIRCC xmlns:u=\"urn:schemas-sony-com:service:IRCC:1\">"
            f"<IRCCCode>{code}</IRCCCode>"
            "</u:X_SendIRCC></s:Body></s:Envelope>"
        ).encode()
        self._post(
            "/sony/IRCC", body, {
                "Content-Type": 'text/xml; charset="utf-8"',
                "SOAPAction": '"urn:schemas-sony-com:service:IRCC:1#X_SendIRCC"',
                "X-Auth-PSK": os.getenv("SONY_TV_PSK", ""),
            },
        )

    async def send_remote(self, command: str) -> None:
        await asyncio.to_thread(self._ircc_sync, command)

    def _adb_run(
        self,
        *args: str,
        timeout: float = 8,
    ) -> subprocess.CompletedProcess[bytes]:
        if args[0] in {"connect", "-s"} and not self._valid_endpoint(args[1], self._target_ip()):
            raise SonyError("电视地址已变更，未执行无线调试命令")
        adb = shutil.which("adb")
        if not adb:
            raise SonyError("服务器尚未安装 ADB，无法读取电视状态")
        try:
            return subprocess.run(
                [adb, *args],
                check=False,
                capture_output=True,
                timeout=timeout,
            )
        except subprocess.TimeoutExpired as exc:
            raise SonyError("电视 ADB 请求超时") from exc
        except OSError as exc:
            raise SonyError("无法运行电视 ADB 服务") from exc

    @staticmethod
    def _valid_endpoint(endpoint: str, ip: str) -> bool:
        host, _, port = endpoint.partition(":")
        return host == ip and bool(re.fullmatch("[0-9]{1,5}", port)) and 0 < int(port) <= 65535

    def _connected(self, ip: str) -> str | None:
        # "adb devices" already starts the local daemon if necessary.
        listed = self._adb_run("devices", timeout=2)
        if listed.returncode != 0:
            raise SonyError("无法读取家庭服务器的 ADB 连接")
        for line in listed.stdout.decode(errors="replace").splitlines():
            fields = line.split()
            if len(fields) >= 2 and fields[1] == "device" and self._valid_endpoint(fields[0], ip):
                return fields[0]
        return None

    def _adb_endpoint_sync(self) -> str:
        ip = self._target_ip()
        endpoint = self._connected(ip)
        if endpoint:
            return endpoint
        mdns = self._adb_run("mdns", "services", timeout=2)
        advertised = []
        pairing = set()
        for line in mdns.stdout.decode(errors="replace").splitlines():
            fields = line.split()
            if len(fields) < 2 or not self._valid_endpoint(fields[-1], ip):
                continue
            service = fields[-2].rstrip(".")
            if service == "_adb-tls-pairing._tcp":
                pairing.add(fields[-1])
            elif service in {"_adb-tls-connect._tcp", "_adb._tcp"}:
                advertised.append(fields[-1])
        configured = os.getenv("SONY_TV_ADB_ENDPOINT", "").strip()
        for candidate in dict.fromkeys([*advertised[:1], configured]):
            if candidate in pairing or not self._valid_endpoint(candidate, ip):
                continue
            self._adb_run("connect", candidate, timeout=3)
            # "connected" output alone does not mean the session is authorized.
            endpoint = self._connected(ip)
            if endpoint:
                return endpoint
        raise SonyError("电视无线调试暂不可用，请确认电视已开启无线调试并已与家庭服务器配对")

    async def _adb_endpoint(self, *, starting: bool = False) -> str:
        async def resolve() -> str:
            if time.monotonic() < self._adb_retry_at:
                raise SonyError(self._adb_error)
            try:
                endpoint = await asyncio.to_thread(self._adb_endpoint_sync)
            except SonyError as exc:
                self._adb_failures = min(self._adb_failures + 1, 5)
                self._adb_retry_at = time.monotonic() + min(3 if starting else 30, 2 ** self._adb_failures)
                self._adb_error = str(exc)
                raise
            self._adb_failures = 0
            self._adb_retry_at = 0
            return endpoint
        return await self._shared("adb", resolve)

    def _screenshot_sync(self, endpoint: str) -> bytes:
        capture = self._adb_run(
            "-s", endpoint, "exec-out", "screencap", "-p", timeout=15
        )
        if capture.returncode != 0 or not capture.stdout.startswith(b"\x89PNG\r\n\x1a\n"):
            detail = capture.stderr.decode(errors="replace").strip()
            raise SonyError(detail or "电视没有返回有效画面")
        if len(capture.stdout) > 20 * 1024 * 1024:
            raise SonyError("电视截图文件过大")
        return capture.stdout

    async def screenshot(self) -> bytes:
        async def capture() -> bytes:
            return await asyncio.to_thread(self._screenshot_sync, await self._adb_endpoint())
        return await self._shared("screenshot", capture)

    def _foreground_app_sync(self, endpoint: str) -> dict[str, Any]:
        activities = self._adb_run(
            "-s",
            endpoint,
            "shell",
            "dumpsys",
            "activity",
            "activities",
            timeout=5,
        )
        if activities.returncode != 0:
            raise SonyError("无法读取电视前台应用")
        text = activities.stdout.decode(errors="replace")
        match = re.search(
            r"topResumedActivity=.*?\bu\d+\s+([A-Za-z0-9_.$-]+)/([^\s}]+)",
            text,
        )
        if not match:
            windows = self._adb_run(
                "-s", endpoint, "shell", "dumpsys", "window", timeout=4
            )
            text = windows.stdout.decode(errors="replace")
            match = re.search(
                r"mCurrentFocus=.*?\bu\d+\s+([A-Za-z0-9_.$-]+)/([^\s}]+)",
                text,
            )
        if not match:
            return {
                "available": False,
                "name": "无法识别",
                "package": None,
                "activity": None,
            }

        package, activity = match.groups()
        return {
            "available": True,
            "name": FOREGROUND_APP_NAMES.get(package, package),
            "package": package,
            "activity": activity,
        }

    async def foreground_app(self) -> dict[str, Any]:
        if self._last_power is False and time.monotonic() - self._last_status_at < 10:
            return {"available": False, "name": "待机", "package": None, "activity": None}

        async def read() -> dict[str, Any]:
            return await asyncio.to_thread(self._foreground_app_sync, await self._adb_endpoint())
        return await self._shared("foreground", read)

    async def _wait_for_adb_ready(self, timeout: float) -> str:
        deadline = asyncio.get_running_loop().time() + timeout
        last_error: Exception | None = None
        while asyncio.get_running_loop().time() < deadline:
            try:
                endpoint = await self._adb_endpoint(starting=True)
                probe = await asyncio.to_thread(
                    self._adb_run,
                    "-s",
                    endpoint,
                    "shell",
                    "getprop",
                    "sys.boot_completed",
                    timeout=6,
                )
                if probe.returncode == 0 and probe.stdout.strip() == b"1":
                    return endpoint
            except SonyError as exc:
                last_error = exc
            await asyncio.sleep(2)
        if last_error is not None:
            raise SonyError(f"电视已开机，但无线调试尚未就绪：{last_error}")
        raise SonyError("电视已开机，但无线调试尚未就绪，请稍后重试")

    def _launch_app_sync(
        self,
        app_id: str,
        endpoint: str | None = None,
    ) -> dict[str, str]:
        app = TV_APP_PACKAGES.get(app_id)
        if app is None:
            raise SonyError("不支持的电视应用快捷键")
        endpoint = endpoint or self._adb_endpoint_sync()
        launched = self._adb_run(
            "-s",
            endpoint,
            "shell",
            "monkey",
            "-p",
            app["package"],
            "-c",
            "android.intent.category.LEANBACK_LAUNCHER",
            "1",
            timeout=15,
        )
        output = (launched.stdout + launched.stderr).decode(errors="replace")
        if launched.returncode != 0 or "Events injected: 1" not in output:
            raise SonyError(f"无法启动{app['name']}，请确认电视已安装该应用")
        return {
            "id": app_id,
            "name": app["name"],
            "package": app["package"],
        }

    async def launch_app(self, app_id: str) -> dict[str, Any]:
        if app_id not in TV_APP_PACKAGES:
            raise SonyError("不支持的电视应用快捷键")
        state = await self.status()
        powered_on = not bool(state.get("power"))
        if powered_on:
            await self.set_power_verified(True, attempts=5)

        self._adb_retry_at = 0
        self._adb_failures = 0
        endpoint = await self._wait_for_adb_ready(60 if powered_on else 15)
        app = await asyncio.to_thread(self._launch_app_sync, app_id, endpoint)

        foreground: dict[str, Any] = {}
        for _ in range(6):
            await asyncio.sleep(1)
            foreground = await self.foreground_app()
            if foreground.get("package") == app["package"]:
                break
        return {**app, "foreground": foreground, "powered_on": powered_on}

    def _cleanup_apps_sync(self, endpoint: str) -> dict[str, Any]:
        foreground = self._foreground_app_sync(endpoint)
        package = foreground.get("package")
        stopped_package = None
        stopped_name = None

        home = self._adb_run(
            "-s", endpoint, "shell", "input", "keyevent", "KEYCODE_HOME", timeout=8
        )
        if home.returncode != 0:
            raise SonyError("无法返回电视主页")
        if (
            package
            and package not in PROTECTED_TV_PACKAGES
            and not package.startswith("android.")
        ):
            stopped = self._adb_run(
                "-s", endpoint, "shell", "am", "force-stop", package, timeout=10
            )
            if stopped.returncode != 0:
                raise SonyError("无法结束当前前台应用")
            stopped_package = package
            stopped_name = foreground.get("name") or package

        killed = self._adb_run(
            "-s", endpoint, "shell", "am", "kill-all", timeout=10
        )
        if killed.returncode != 0:
            raise SonyError("无法清理电视后台进程")
        return {
            "ok": True,
            "stopped_package": stopped_package,
            "stopped_name": stopped_name,
        }

    async def cleanup_apps(self) -> dict[str, Any]:
        result = await asyncio.to_thread(self._cleanup_apps_sync, await self._adb_endpoint())
        await asyncio.sleep(1)
        return {**result, "foreground": await self.foreground_app()}

    async def set_power_verified(
        self,
        power: bool,
        attempts: int = 3,
    ) -> dict[str, Any]:
        state = await self.status()
        if state.get("online") and state.get("power") is power:
            return state

        last_error: Exception | None = None
        for attempt in range(attempts):
            try:
                await self.call("system", "setPowerStatus", [{"status": power}])
            except Exception as exc:
                last_error = exc
            await asyncio.sleep(1.5 + attempt)
            self._reads.pop("status", None)
            state = await self.status()
            if state.get("online") and state.get("power") is power:
                return state

        if last_error is not None:
            raise SonyError(f"电视电源操作失败：{last_error}")
        target = "开机" if power else "关机"
        raise SonyError(f"电视未确认完成{target}")

    async def status(self) -> dict[str, Any]:
        return await self._shared("status", self._read_status)

    async def _read_status(self) -> dict[str, Any]:
        started = time.time()
        result = {
            "id": "sony-living-tv",
            "type": "television",
            "name": self.name,
            "room": "客厅",
            "ip": self.ip,
            "brand": "Sony",
            "model": self.model,
            "configured": self.configured,
            "online": False,
            "power": False,
            "volume": None,
            "mute": None,
            "input_uri": None,
            "input_title": None,
            "inputs": [],
        }
        try:
            result["ip"] = self._target_ip()
            power = await self.call("system", "getPowerStatus")
            if not power or power[0].get("status") not in {"active", "standby"}:
                raise SonyError("电视未确认电源状态")
            result["online"] = True
            result["power"] = power[0]["status"] == "active"
            if self._reads.get("status") is asyncio.current_task():
                if result["power"] and self._last_power is not True:
                    self._adb_retry_at = 0
                    self._adb_failures = 0
                self._last_power = result["power"]
                self._last_status_at = time.monotonic()
            if not result["power"]:
                realtime.observe("tv", result, started=started)
                return result
            inputs, volume, playing = await asyncio.gather(
                self.call("avContent", "getCurrentExternalInputsStatus"),
                self.call("audio", "getVolumeInformation"),
                self.call("avContent", "getPlayingContentInfo"),
                return_exceptions=True,
            )
            if not isinstance(inputs, Exception) and inputs:
                result["inputs"] = [
                    {
                        "uri": item.get("uri"),
                        "title": item.get("title") or item.get("label") or item.get("uri"),
                        "connected": bool(item.get("connection")),
                    }
                    for item in inputs[0]
                    if item.get("uri")
                ]
            if not isinstance(volume, Exception) and volume:
                entries = volume[0] if isinstance(volume[0], list) else volume
                speaker = next(
                    (item for item in entries if item.get("target") == "speaker"),
                    entries[0] if entries else {},
                )
                try:
                    result["volume"] = int(speaker.get("volume"))
                except (TypeError, ValueError) as fallback_error:
                    logger.debug("speaker volume conversion: %s", type(fallback_error).__name__)
                result["mute"] = speaker.get("mute")
            if not isinstance(playing, Exception) and playing:
                current = playing[0]
                result["input_uri"] = current.get("uri")
                result["input_title"] = current.get("title")
            realtime.observe("tv", result, started=started)
        except Exception as exc:
            result["error"] = str(exc)
        return result

    async def command(self, command: TVCommand) -> dict[str, Any]:
        if not self.configured:
            raise SonyError("电视预共享密钥尚未配置")
        if command.power is not None:
            await self.call("system", "setPowerStatus", [{"status": command.power}])
        if command.volume is not None:
            await self.call(
                "audio",
                "setAudioVolume",
                [{"target": "speaker", "volume": str(command.volume)}],
            )
        if command.mute is not None:
            await self.call("audio", "setAudioMute", [{"status": command.mute}])
        if command.input_uri is not None:
            if not command.input_uri.startswith("extInput:"):
                raise SonyError("不支持的电视输入源")
            await self.call(
                "avContent",
                "setPlayContent",
                [{"uri": command.input_uri}],
            )
        if command.remote is not None:
            await self.send_remote(command.remote)
        self._reads.pop("status", None)
        return await self.status()


sony_tv = SonyTV()
