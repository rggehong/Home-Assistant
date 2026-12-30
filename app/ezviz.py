from __future__ import annotations

import asyncio
import sys
import base64
import contextlib
import hashlib
import os
import secrets
import time
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from ipaddress import IPv4Address
from urllib.parse import SplitResult, quote, urlsplit, urlunsplit
from xml.sax.saxutils import escape

from app.ezviz_cloud import EzvizCloudClient, EzvizCloudError
from app.ezviz_playback import PlaybackSessionManager
from app.lan_addresses import bound_ip, identities, neighbor_matches
from app.core.logging import get_logger

logger = get_logger("ezviz")


@dataclass(frozen=True)
class CameraConfig:
    camera_id: str
    name: str
    ip: str
    password: str
    control_port: int = 554
    protocol: str = "rtsp"
    stream_path: str = "/ch1/sub"
    verified_mac: str | None = None


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        raise RuntimeError("摄像头不允许 HTTP 重定向")


def _endpoint(camera: CameraConfig, url: str, schemes: set[str]) -> SplitResult:
    """Accept only numeric URLs on the selected camera, never another ONVIF host."""
    try:
        parsed = urlsplit(url)
        if (parsed.scheme not in schemes or parsed.hostname != camera.ip
                or parsed.username is not None or parsed.fragment or parsed.port == 0
                or "\\" in url or any(ord(c) <= 32 or ord(c) == 127 for c in url)):
            raise ValueError
        if parsed.netloc not in {camera.ip, f"{camera.ip}:{parsed.port}"}:
            raise ValueError
    except ValueError:
        raise RuntimeError("摄像头返回的服务地址无效") from None
    if camera.verified_mac and not neighbor_matches(camera.verified_mac, camera.ip):
        raise RuntimeError("摄像头地址已变化，请重新连接")
    return parsed


def _direct_env() -> dict[str, str]:
    return {k: v for k, v in os.environ.items() if not k.lower().endswith("_proxy")}


def _camera_config() -> tuple[CameraConfig, ...]:
    """Parse runtime configuration without exposing passwords in API output."""
    cameras: list[CameraConfig] = []
    for item in os.getenv("EZVIZ_CAMERAS", "").split(";"):
        parts = [value.strip() for value in item.split("|")]
        if len(parts) < 4 or not all(parts[:4]):
            continue
        try:
            control_port = int(parts[4]) if len(parts) >= 5 and parts[4] else 554
        except ValueError:
            control_port = 554
        protocol = parts[5].lower() if len(parts) >= 6 and parts[5] else "rtsp"
        stream_path = parts[6] if len(parts) >= 7 and parts[6] else "/ch1/sub"
        if not stream_path.startswith("/"):
            stream_path = f"/{stream_path}"
        cameras.append(
            CameraConfig(
                camera_id=parts[0],
                name=parts[1],
                ip=parts[2],
                password=parts[3],
                control_port=control_port,
                protocol=protocol,
                stream_path=stream_path,
            )
        )
    return tuple(cameras)


class EzvizService:
    def __init__(self) -> None:
        self.timeout = float(os.getenv("EZVIZ_LOCAL_TIMEOUT", "2.5"))
        self.snapshot_ttl = float(os.getenv("EZVIZ_SNAPSHOT_TTL", "10"))
        self._snapshot_cache: dict[tuple[str, str], tuple[float, str, bytes]] = {}
        self._snapshot_locks: dict[str, asyncio.Lock] = {}
        self._stream_cache: dict[tuple[str, str], tuple[float, str]] = {}
        self._active_streams: set[asyncio.subprocess.Process] = set()
        self._active_by_key: dict[tuple[str, str], asyncio.subprocess.Process] = {}
        self._stream_info_cache: dict[tuple[str, str], tuple[float, dict[str, object]]] = {}
        self._verified_cache: dict[str, tuple[float, CameraConfig]] = {}
        self._prev_online: dict[str, bool] = {}
        self._bg_task: asyncio.Task[object] | None = None
        self.cloud = EzvizCloudClient()
        self.playback = PlaybackSessionManager()

    @property
    def cameras(self) -> tuple[CameraConfig, ...]:
        return _camera_config()

    async def _port_open(self, ip: str, port: int) -> bool:
        try:
            _, writer = await asyncio.wait_for(
                asyncio.open_connection(ip, port), timeout=self.timeout
            )
        except (OSError, asyncio.TimeoutError):
            return False
        writer.close()
        await writer.wait_closed()
        return True

    async def _camera_status(self, camera: CameraConfig) -> dict[str, object]:
        try:
            camera = await self._verified(camera)
            online = True
        except RuntimeError:
            online = False
            self.cloud.invalidate_privacy(camera.camera_id)
        prev = self._prev_online.get(camera.camera_id)
        if prev is not None and prev != online:
            self.cloud.store.record_event(
                event_key=f"online:{camera.camera_id}:{int(time.time())}:{int(online)}",
                camera_id=camera.camera_id,
                camera_name=camera.name,
                event_type="camera_online" if online else "camera_offline",
                severity="info" if online else "warning",
                summary=f"{camera.name} {'已恢复在线' if online else '已离线'}",
                source="lan_probe",
                raw={"online": online},
            )
        self._prev_online[camera.camera_id] = online

        services: list[dict[str, object]] = []
        if online and camera.control_port == 554:
            services.append({"name": "RTSP", "port": 554})
        if online and camera.protocol == "onvif":
            services.append({"name": "ONVIF", "port": camera.control_port})

        cloud_info = self.cloud.camera_cloud_info(
            camera.camera_id,
            has_onvif_events=(camera.protocol == "onvif"),
        )
        return {
            "id": camera.camera_id,
            "name": camera.name,
            "ip": camera.ip,
            "port": camera.control_port,
            "protocol": camera.protocol.upper(),
            "online": online,
            "services": services,
            "stream_path": "ONVIF auto" if camera.protocol == "onvif" else camera.stream_path,
            "snapshot_url": f"/api/ezviz/{camera.camera_id}/snapshot",
            "live_url": f"/api/ezviz/{camera.camera_id}/live.mjpeg?quality=sub",
            "live_hd_url": f"/api/ezviz/{camera.camera_id}/live.mjpeg?quality=hd",
            "live_mp4_url": f"/api/ezviz/{camera.camera_id}/live.mp4",
            **cloud_info,
            "privacy_pending": (cloud_info.get("privacy_mask") is not True
                                and self.cloud.is_privacy_enabled(camera.camera_id)),
        }

    async def status(self, *, force_cloud: bool = False) -> dict[str, object]:
        cameras = self.cameras
        revisions = {}
        if self.cloud.configured and cameras:
            try:
                revisions = await self.cloud.sync(cameras, force=force_cloud)
            except Exception as fallback_error:
                logger.debug("cloud status refresh; using local probe: %s", type(fallback_error).__name__)
        cam_list = await asyncio.gather(*(self._camera_status(camera) for camera in cameras))
        if force_cloud:
            for item in cam_list:
                cid = item["id"]
                revision = revisions.get(cid) if isinstance(revisions, dict) else None
                if (revision is not None and revision == self.cloud.privacy_revision(cid)
                        and item["online"] is True and item["cloud_online"] is True):
                    item["privacy_revision"] = revision
                else:
                    item["privacy_mask"] = None
        stats = self.cloud.store.get_api_stats(days=1)
        return {
            "configured": bool(cameras),
            "cloud_configured": self.cloud.configured,
            "api_calls_today": stats["today_calls"],
            "cameras": list(cam_list),
        }

    PRIVACY_CONFIRM_DELAYS: tuple[float, ...] = (0.0, 1.2, 2.0)

    async def confirm_privacy(self, camera_id: str, enabled: bool, ack: dict) -> dict[str, object]:
        """Bounded independent readback after an ACK; never repeat a write on timeout or mismatch."""
        from app.automation.ownership import dispatch_allowed

        result = {"ok": ack.get("ok") is True, "confirmed": False, "camera_id": camera_id,
                  "privacy_mask": None, "privacy_revision": None, "online": None, "cloud_online": None}
        if not result["ok"] or type(enabled) is not bool or ack.get("camera_id") != camera_id:
            return result
        sn = self.cloud.serial_for(camera_id)
        delays = self.PRIVACY_CONFIRM_DELAYS or (0.0,)
        for idx, delay in enumerate(delays):
            if delay > 0:
                if not dispatch_allowed():
                    return result
                await asyncio.sleep(delay)
                if not dispatch_allowed():
                    return result
            try:
                status = await asyncio.wait_for(self.status(force_cloud=True), timeout=8)
                cam = next((c for c in status["cameras"] if c["id"] == camera_id), None)
            except Exception as exc:
                self.cloud.invalidate_privacy(camera_id)
                logger.debug("camera privacy readback: %s", type(exc).__name__)
                return result
            if not cam or not sn or self.cloud.serial_for(camera_id) != sn:
                return result
            result.update(online=cam["online"], cloud_online=cam["cloud_online"])
            revision = cam.get("privacy_revision")
            if (cam["online"] is not True or cam["cloud_online"] is not True or type(revision) is not int
                    or revision != self.cloud.privacy_revision(camera_id) or type(cam["privacy_mask"]) is not bool):
                return result
            result.update(confirmed=cam["privacy_mask"] is enabled, privacy_mask=cam["privacy_mask"],
                          privacy_revision=revision)
            if result["confirmed"]:
                name = cam["name"]
                self.cloud.store.record_event(
                    event_key=f"privacy:{camera_id}:{int(time.time())}:{int(enabled)}",
                    camera_id=camera_id, camera_name=name, event_type="privacy_changed", severity="info",
                    summary=f"{name} 已{'开启镜头遮蔽（隐私模式）' if enabled else '关闭镜头遮蔽'}",
                    source="control", raw={"privacy_mask": enabled},
                )
                if enabled:
                    self.stop_camera_streams(camera_id)
                    with contextlib.suppress(Exception):
                        await self.playback.stop_camera_sessions(camera_id, reason="privacy_enabled")
                return result
            # Only retry readback when cloud still reports the pre-transition boolean (eventual consistency lag).
            if idx + 1 >= len(delays):
                return result
        return result

    async def _background_sync_loop(self) -> None:
        while True:
            try:
                await asyncio.sleep(90)
                cams = self.cameras
                if not cams or not self.cloud.configured:
                    continue
                await self.cloud.sync(cams, force=False)
                await self.cloud.sync_alarms(cams)
            except asyncio.CancelledError:
                return
            except Exception as fallback_error:
                logger.debug("background camera sync: %s", type(fallback_error).__name__)

    async def start(self) -> None:
        if self._bg_task is None or self._bg_task.done():
            self._bg_task = asyncio.create_task(self._background_sync_loop())

    async def stop(self) -> None:
        if self._bg_task and not self._bg_task.done():
            self._bg_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._bg_task
        self._bg_task = None
        await self.cloud.stop_all_watchdogs()
        await self.playback.shutdown()
        procs = list(self._active_streams)
        for proc in procs:
            await self._reap_process(proc, timeout=2.0)
        self._active_streams.clear()
        self._active_by_key.clear()

    async def _verified(self, camera: CameraConfig, *, use_cache: bool = False) -> CameraConfig:
        if use_cache:
            cached = self._verified_cache.get(camera.camera_id)
            if cached and (time.monotonic() - cached[0]) < 30.0 and cached[1].ip == camera.ip:
                return cached[1]
        try:
            bindings = identities()
            mac = bindings.get(camera.ip)
            if bindings and not mac:
                raise RuntimeError("摄像头没有绑定的设备身份")
            ip = bound_ip(camera.ip)
            address = IPv4Address(ip)
            if (not address.is_private or address.is_loopback or address.is_link_local
                    or address.is_unspecified or not 0 < camera.control_port <= 65535):
                raise RuntimeError("摄像头地址无效")
            if not await self._port_open(ip, camera.control_port):
                raise RuntimeError("摄像头暂时离线")
            if mac and not neighbor_matches(mac, ip):
                raise RuntimeError("未能确认目标摄像头身份")
            vcam = replace(camera, ip=ip, verified_mac=mac)
            self._verified_cache[camera.camera_id] = (time.monotonic(), vcam)
            return vcam
        except (ValueError, OSError) as exc:
            raise RuntimeError("摄像头地址或身份未确认") from exc

    def _assert_not_private(self, camera_id: str) -> None:
        if self.cloud.is_privacy_enabled(camera_id):
            raise PermissionError("镜头遮蔽已开启或状态未确认，已暂停视频画面")

    STREAM_READ_TIMEOUT = 15.0

    @staticmethod
    def _force_kill_process(proc: asyncio.subprocess.Process) -> None:
        if proc.returncode is None:
            with contextlib.suppress(Exception):
                proc.kill()

    def _schedule_force_kill(self, proc: asyncio.subprocess.Process, delay: float = 2.0) -> None:
        if proc.returncode is not None:
            return
        try:
            loop = asyncio.get_running_loop()
            loop.call_later(delay, self._force_kill_process, proc)
        except RuntimeError:
            self._force_kill_process(proc)

    async def _reap_process(self, proc: asyncio.subprocess.Process, *, timeout: float = 2.0) -> None:
        if proc.returncode is None:
            with contextlib.suppress(Exception):
                proc.terminate()
        if proc.returncode is None:
            try:
                await asyncio.wait_for(proc.wait(), timeout=timeout)
            except BaseException:
                self._force_kill_process(proc)
                exc_val = sys.exc_info()[1]
                if isinstance(exc_val, (asyncio.TimeoutError, TimeoutError, Exception)):
                    with contextlib.suppress(BaseException):
                        await asyncio.wait_for(proc.wait(), timeout=1.0)
                else:
                    raise

    def stop_camera_streams(self, camera_id: str) -> int:
        stopped = 0
        for key, proc in list(self._active_by_key.items()):
            if key[0] == camera_id and proc.returncode is None:
                with contextlib.suppress(Exception):
                    proc.terminate()
                self._schedule_force_kill(proc, delay=2.0)
                stopped += 1
        return stopped

    def _register_stream(self, key: tuple[str, str], proc: asyncio.subprocess.Process) -> None:
        old = self._active_by_key.get(key)
        if old and old is not proc and old.returncode is None:
            with contextlib.suppress(Exception):
                old.terminate()
            self._schedule_force_kill(old, delay=2.0)
        self._active_by_key[key] = proc
        self._active_streams.add(proc)

    def _unregister_stream(self, key: tuple[str, str], proc: asyncio.subprocess.Process) -> None:
        if self._active_by_key.get(key) is proc:
            self._active_by_key.pop(key, None)
        self._active_streams.discard(proc)

    async def mjpeg_stream(self, camera_id: str, quality: str = "sub"):
        self._assert_not_private(camera_id)
        q = "hd" if str(quality).lower() == "hd" else "sub"
        camera = await self._verified(self._get_camera(camera_id))
        uri = await self._stream_uri(camera, quality=q)
        self._assert_not_private(camera_id)
        vf = "fps=8,scale='min(1280,iw)':-2" if q == "hd" else "fps=6,scale='min(800,iw)':-2"
        qv = "4" if q == "hd" else "5"
        process = await asyncio.create_subprocess_exec(
            "ffmpeg", "-hide_banner", "-loglevel", "error",
            "-rtsp_transport", "tcp", "-i", uri,
            "-an", "-vf", vf,
            "-q:v", qv, "-f", "mpjpeg", "-boundary_tag", "camera",
            "pipe:1",
            env=_direct_env(),
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL,
        )
        skey = (camera_id, "video")
        self._register_stream(skey, process)
        try:
            assert process.stdout is not None
            while True:
                try:
                    chunk = await asyncio.wait_for(
                        process.stdout.read(64 * 1024), timeout=self.STREAM_READ_TIMEOUT
                    )
                except asyncio.TimeoutError:
                    break
                if not chunk or self.cloud.is_privacy_enabled(camera_id):
                    break
                yield chunk
        finally:
            try:
                await self._reap_process(process, timeout=2.0)
            finally:
                self._unregister_stream(skey, process)

    async def audio_stream(self, camera_id: str):
        """Ultra-low-latency live MP3 audio stream from local RTSP /ch1/sub (TTFB ~350ms)."""
        self._assert_not_private(camera_id)
        camera = await self._verified(self._get_camera(camera_id), use_cache=True)
        self._assert_not_private(camera_id)
        # Both C6CN and bedroom camera expose AAC 16kHz audio on /ch1/sub
        raw_uri = f"rtsp://{camera.ip}:554/ch1/sub"
        parsed = _endpoint(camera, raw_uri, {"rtsp"})
        uri = urlunsplit(
            (
                "rtsp",
                f"admin:{quote(camera.password, safe='')}@{parsed.hostname}:{parsed.port or 554}",
                parsed.path,
                "",
                "",
            )
        )
        process = await asyncio.create_subprocess_exec(
            "ffmpeg", "-hide_banner", "-loglevel", "error",
            "-rtsp_transport", "tcp",
            "-allowed_media_types", "audio",
            "-probesize", "32768",
            "-analyzeduration", "150000",
            "-fflags", "nobuffer+flush_packets",
            "-flags", "low_delay",
            "-i", uri,
            "-vn", "-c:a", "libmp3lame", "-ar", "16000", "-ac", "1", "-b:a", "48k",
            "-reservoir", "0", "-flush_packets", "1", "-f", "mp3", "pipe:1",
            env=_direct_env(),
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL,
        )
        skey = (camera_id, "audio")
        self._register_stream(skey, process)
        try:
            assert process.stdout is not None
            while True:
                try:
                    chunk = await asyncio.wait_for(
                        process.stdout.read(2048), timeout=self.STREAM_READ_TIMEOUT
                    )
                except asyncio.TimeoutError:
                    break
                if not chunk or self.cloud.is_privacy_enabled(camera_id):
                    break
                yield chunk
        finally:
            try:
                await self._reap_process(process, timeout=2.0)
            finally:
                self._unregister_stream(skey, process)

    async def probe_stream_info(self, camera_id: str, quality: str = "sub") -> dict[str, object]:
        """Read-only ffprobe of real video/audio codec & resolution (cached 5 min, zero credentials leaked)."""
        self._assert_not_private(camera_id)
        q = "hd" if str(quality).lower() == "hd" else "sub"
        ckey = (camera_id, q)
        cached = self._stream_info_cache.get(ckey)
        if cached and time.monotonic() - cached[0] < 300.0:
            return cached[1]
        camera = await self._verified(self._get_camera(camera_id))
        self._assert_not_private(camera_id)
        path = "/ch1/main" if q == "hd" else "/ch1/sub"
        raw_uri = f"rtsp://{camera.ip}:554{path}"
        parsed = _endpoint(camera, raw_uri, {"rtsp"})
        uri = urlunsplit(
            (
                "rtsp",
                f"admin:{quote(camera.password, safe='')}@{parsed.hostname}:{parsed.port or 554}",
                parsed.path,
                "",
                "",
            )
        )
        proc = await asyncio.create_subprocess_exec(
            "ffprobe", "-v", "error", "-rtsp_transport", "tcp",
            "-show_entries", "stream=codec_type,codec_name,width,height,sample_rate,channels",
            "-of", "json", uri,
            env=_direct_env(),
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        try:
            stdout, _ = await asyncio.wait_for(proc.communicate(), timeout=8)
        except asyncio.TimeoutError:
            proc.kill()
            await proc.communicate()
            raise RuntimeError("流媒体探测超时") from None
        import json as _json
        data = _json.loads((stdout or b"{}").decode("utf-8", errors="ignore")) if proc.returncode == 0 else {}
        streams = data.get("streams") if isinstance(data.get("streams"), list) else []
        vid = next((s for s in streams if s.get("codec_type") == "video"), None)
        aud = next((s for s in streams if s.get("codec_type") == "audio"), None)
        info: dict[str, object] = {
            "camera_id": camera_id,
            "quality": q,
            "protocol": "RTSP/LAN -> MJPEG + MP3",
            "video_codec": (vid or {}).get("codec_name") or "unknown",
            "resolution": f"{vid.get('width')}x{vid.get('height')}" if (vid and vid.get("width") and vid.get("height")) else "unknown",
            "has_audio": bool(aud),
            "audio_codec": (aud or {}).get("codec_name") if aud else None,
            "audio_sample_rate": int(aud["sample_rate"]) if (aud and aud.get("sample_rate")) else None,
            "audio_channels": int(aud["channels"]) if (aud and aud.get("channels")) else None,
            "audio_output_format": "audio/mpeg (MP3 16kHz 48kbps)" if aud else None,
        }
        self._assert_not_private(camera_id)
        self._stream_info_cache[ckey] = (time.monotonic(), info)
        return info

    async def fmp4_stream(self, camera_id: str, quality: str = "sub", audio: bool = True):
        """Real-time local fragmented MP4 stream (H.264 + optional AAC audio, zero cloud cost)."""
        self._assert_not_private(camera_id)
        q = "hd" if str(quality).lower() == "hd" else "sub"
        camera = await self._verified(self._get_camera(camera_id))
        uri = await self._stream_uri(camera, quality=q)
        self._assert_not_private(camera_id)
        vf = "scale='min(1280,iw)':-2" if q == "hd" else "scale='min(768,iw)':-2"
        cmd = [
            "ffmpeg", "-hide_banner", "-loglevel", "error",
            "-rtsp_transport", "tcp",
            "-fflags", "nobuffer", "-flags", "low_delay",
            "-i", uri,
            "-vf", vf,
            "-c:v", "libx264", "-preset", "ultrafast", "-tune", "zerolatency",
            "-profile:v", "baseline", "-pix_fmt", "yuv420p", "-g", "25",
            "-b:v", "1400k" if q == "hd" else "600k",
        ]
        if audio:
            cmd += ["-c:a", "aac", "-ar", "16000", "-ac", "1", "-b:a", "48k"]
        else:
            cmd += ["-an"]
        cmd += [
            "-f", "mp4",
            "-movflags", "frag_keyframe+empty_moov+default_base_moof",
            "pipe:1",
        ]
        process = await asyncio.create_subprocess_exec(
            *cmd,
            env=_direct_env(),
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL,
        )
        skey = (camera_id, "fmp4")
        self._register_stream(skey, process)
        try:
            assert process.stdout is not None
            while True:
                try:
                    chunk = await asyncio.wait_for(
                        process.stdout.read(64 * 1024), timeout=self.STREAM_READ_TIMEOUT
                    )
                except asyncio.TimeoutError:
                    break
                if not chunk or self.cloud.is_privacy_enabled(camera_id):
                    break
                yield chunk
        finally:
            try:
                await self._reap_process(process, timeout=2.0)
            finally:
                self._unregister_stream(skey, process)

    def _get_camera(self, camera_id: str) -> CameraConfig:
        for camera in self.cameras:
            if camera.camera_id == camera_id:
                return camera
        raise KeyError(camera_id)

    @staticmethod
    def _wsse_header(camera: CameraConfig) -> str:
        nonce = secrets.token_bytes(16)
        created = (
            datetime.now(timezone.utc)
            .replace(microsecond=0)
            .isoformat()
            .replace("+00:00", "Z")
        )
        digest = base64.b64encode(
            hashlib.sha1(nonce + created.encode() + camera.password.encode()).digest()
        ).decode()
        nonce_text = base64.b64encode(nonce).decode()
        return (
            '<wsse:Security soap:mustUnderstand="1"><wsse:UsernameToken>'
            '<wsse:Username>admin</wsse:Username>'
            f'<wsse:Password Type="http://docs.oasis-open.org/wss/2004/01/oasis-200401-wss-username-token-profile-1.0#PasswordDigest">{digest}</wsse:Password>'
            f'<wsse:Nonce EncodingType="http://docs.oasis-open.org/wss/2004/01/oasis-200401-wss-soap-message-security-1.0#Base64Binary">{nonce_text}</wsse:Nonce>'
            f'<wsu:Created>{created}</wsu:Created>'
            "</wsse:UsernameToken></wsse:Security>"
        )

    def _soap_envelope(self, camera: CameraConfig, body: str) -> bytes:
        return (
            '<soap:Envelope xmlns:soap="http://www.w3.org/2003/05/soap-envelope" '
            'xmlns:tds="http://www.onvif.org/ver10/device/wsdl" '
            'xmlns:trt="http://www.onvif.org/ver10/media/wsdl" '
            'xmlns:tt="http://www.onvif.org/ver10/schema" '
            'xmlns:wsse="http://docs.oasis-open.org/wss/2004/01/oasis-200401-wss-wssecurity-secext-1.0.xsd" '
            'xmlns:wsu="http://docs.oasis-open.org/wss/2004/01/oasis-200401-wss-wssecurity-utility-1.0.xsd">'
            f"<soap:Header>{self._wsse_header(camera)}</soap:Header>"
            f"<soap:Body>{body}</soap:Body></soap:Envelope>"
        ).encode()

    def _soap_post(
        self, camera: CameraConfig, url: str, action: str, body: str
    ) -> bytes:
        _endpoint(camera, url, {"http", "https"})
        password_manager = urllib.request.HTTPPasswordMgrWithDefaultRealm()
        password_manager.add_password(None, url, "admin", camera.password)
        opener = urllib.request.build_opener(
            urllib.request.ProxyHandler({}),
            _NoRedirect(),
            urllib.request.HTTPDigestAuthHandler(password_manager),
            urllib.request.HTTPBasicAuthHandler(password_manager),
        )
        request = urllib.request.Request(
            url,
            data=self._soap_envelope(camera, body),
            headers={
                "Content-Type": f'application/soap+xml; charset=utf-8; action="{action}"'
            },
            method="POST",
        )
        try:
            with opener.open(request, timeout=self.timeout + 2) as response:
                return response.read()
        except (urllib.error.URLError, OSError):
            raise RuntimeError("摄像头 ONVIF 请求失败") from None

    async def _onvif_stream_uri(self, camera: CameraConfig, quality: str = "sub") -> str:
        q = "hd" if str(quality).lower() == "hd" else "sub"
        cache_key = (camera.camera_id, q)
        cached = self._stream_cache.get(cache_key)
        if cached and time.monotonic() - cached[0] < 3600 and urlsplit(cached[1]).hostname == camera.ip:
            return cached[1]
        device_url = f"http://{camera.ip}:{camera.control_port}/onvif/device_service"
        capabilities_xml = await asyncio.to_thread(
            self._soap_post,
            camera,
            device_url,
            "http://www.onvif.org/ver10/device/wsdl/GetCapabilities",
            "<tds:GetCapabilities><tds:Category>All</tds:Category></tds:GetCapabilities>",
        )
        root = ET.fromstring(capabilities_xml)
        media_url = next(
            (node.text.strip() for node in root.findall(".//{*}Media/{*}XAddr") if node.text),
            "",
        )
        _endpoint(camera, media_url, {"http", "https"})
        profiles_xml = await asyncio.to_thread(
            self._soap_post,
            camera,
            media_url,
            "http://www.onvif.org/ver10/media/wsdl/GetProfiles",
            "<trt:GetProfiles/>",
        )
        profiles = ET.fromstring(profiles_xml).findall(".//{*}Profiles")
        if not profiles:
            raise RuntimeError("ONVIF media profile was not returned")

        def profile_pixels(profile: ET.Element) -> int:
            width = profile.findtext(".//{*}Resolution/{*}Width")
            height = profile.findtext(".//{*}Resolution/{*}Height")
            try:
                return int(width or 0) * int(height or 0)
            except ValueError:
                return 0

        profiles_with_size = [profile for profile in profiles if profile_pixels(profile) > 0]
        if profiles_with_size:
            profile = max(profiles_with_size, key=profile_pixels) if q == "hd" else min(profiles_with_size, key=profile_pixels)
        else:
            profile = profiles[0] if q == "hd" else profiles[-1]
        token = profile.attrib.get("token")
        if not token:
            raise RuntimeError("ONVIF media profile has no token")
        stream_body = (
            "<trt:GetStreamUri><trt:StreamSetup><tt:Stream>RTP-Unicast</tt:Stream>"
            "<tt:Transport><tt:Protocol>RTSP</tt:Protocol></tt:Transport>"
            f"</trt:StreamSetup><trt:ProfileToken>{escape(token)}</trt:ProfileToken></trt:GetStreamUri>"
        )
        stream_xml = await asyncio.to_thread(
            self._soap_post,
            camera,
            media_url,
            "http://www.onvif.org/ver10/media/wsdl/GetStreamUri",
            stream_body,
        )
        uri = next(
            (
                node.text.strip()
                for node in ET.fromstring(stream_xml).findall(".//{*}Uri")
                if node.text
            ),
            "",
        )
        if not uri:
            raise RuntimeError("ONVIF stream URI was not returned")
        try:
            parsed = urlsplit(uri)
            uri = parsed._replace(netloc=parsed.netloc.rsplit("@", 1)[-1]).geturl()
        except ValueError:
            raise RuntimeError("摄像头返回的服务地址无效") from None
        _endpoint(camera, uri, {"rtsp"})
        self._stream_cache[cache_key] = (time.monotonic(), uri)
        return uri

    async def local_playback_uri(self, camera_id: str, start_time: str, stop_time: str) -> str:
        """Build local LAN RTSP SD-card playback URI (/Streaming/tracks/101), bypassing Ezviz Cloud 9048 limits."""
        self._assert_not_private(camera_id)
        camera = await self._verified(self._get_camera(camera_id), use_cache=True)
        self._assert_not_private(camera_id)
        dt_start = datetime.datetime.strptime(start_time.strip(), "%Y-%m-%d %H:%M:%S")
        dt_stop = datetime.datetime.strptime(stop_time.strip(), "%Y-%m-%d %H:%M:%S")
        if dt_stop <= dt_start:
            raise ValueError("stop_time 必须晚于 start_time")
        st_str = dt_start.strftime("%Y%m%dT%H%M%SZ")
        et_str = dt_stop.strftime("%Y%m%dT%H%M%SZ")
        raw_uri = f"rtsp://{camera.ip}:554/Streaming/tracks/101?starttime={st_str}&endtime={et_str}"
        parsed = _endpoint(camera, raw_uri, {"rtsp"})
        return urlunsplit(
            (
                "rtsp",
                f"admin:{quote(camera.password, safe='')}@{parsed.hostname}:{parsed.port or 554}",
                parsed.path,
                parsed.query,
                "",
            )
        )

    async def _stream_uri(self, camera: CameraConfig, quality: str = "sub") -> str:
        q = "hd" if str(quality).lower() == "hd" else "sub"
        if camera.protocol == "onvif":
            uri = await self._onvif_stream_uri(camera, quality=q)
        else:
            path = camera.stream_path
            if q == "hd" and path.endswith("/sub"):
                path = path[:-4] + "/main"
            elif q == "sub" and path.endswith("/main"):
                path = path[:-5] + "/sub"
            uri = f"rtsp://{camera.ip}:554{path}"
        parsed = _endpoint(camera, uri, {"rtsp"})
        return urlunsplit(
            (
                parsed.scheme or "rtsp",
                f"admin:{quote(camera.password, safe='')}@{parsed.hostname}:{parsed.port or 554}",
                parsed.path,
                parsed.query,
                parsed.fragment,
            )
        )

    async def snapshot(self, camera_id: str, quality: str = "sub", *, bypass_cache: bool = False) -> bytes:
        self._assert_not_private(camera_id)
        q = "hd" if str(quality).lower() == "hd" else "sub"
        camera = await self._verified(self._get_camera(camera_id))
        lock = self._snapshot_locks.setdefault(camera_id, asyncio.Lock())
        cache_key = (camera_id, q)
        async with lock:
            self._assert_not_private(camera_id)
            cached = self._snapshot_cache.get(cache_key)
            if (
                not bypass_cache
                and cached
                and cached[1] == camera.ip
                and time.monotonic() - cached[0] < self.snapshot_ttl
            ):
                return cached[2]
            url = await self._stream_uri(camera, quality=q)
            self._assert_not_private(camera_id)
            process = await asyncio.create_subprocess_exec(
                "ffmpeg",
                "-hide_banner",
                "-loglevel",
                "error",
                "-rtsp_transport",
                "tcp",
                "-i",
                url,
                "-frames:v",
                "1",
                "-update",
                "1",
                "-f",
                "image2",
                "-vcodec",
                "mjpeg",
                "pipe:1",
                env=_direct_env(),
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            try:
                stdout, stderr = await asyncio.wait_for(process.communicate(), timeout=15)
            except asyncio.TimeoutError:
                process.kill()
                await process.communicate()
                raise RuntimeError("camera snapshot timed out") from None
            if process.returncode != 0 or not stdout:
                raise RuntimeError("摄像头未返回有效画面")
            self._assert_not_private(camera_id)
            self._snapshot_cache[cache_key] = (time.monotonic(), camera.ip, stdout)
            return stdout

    async def capture_and_save(
        self,
        camera_id: str,
        *,
        quality: str = "hd",
        note: str = "",
        source: str = "local_rtsp",
    ) -> dict[str, object]:
        camera = self._get_camera(camera_id)
        if source == "cloud":
            pic_url = await self.cloud.cloud_capture_url(camera_id)
            self._assert_not_private(camera_id)
            def _fetch(url: str) -> bytes:
                with urllib.request.urlopen(url, timeout=10) as r:
                    return r.read()
            jpeg = await asyncio.to_thread(_fetch, pic_url)
            if not jpeg:
                raise EzvizCloudError("云端抓拍图片下载失败", code="CAPTURE_DL_ERR", status_code=502)
            self._assert_not_private(camera_id)
            return self.cloud.store.save_capture(camera_id, camera.name, jpeg, source="cloud", quality="hd", note=note)
        jpeg = await self.snapshot(camera_id, quality=quality, bypass_cache=True)
        return self.cloud.store.save_capture(camera_id, camera.name, jpeg, source="local_rtsp", quality=quality, note=note)


ezviz = EzvizService()
