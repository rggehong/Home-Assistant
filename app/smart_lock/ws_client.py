"""Clean-room KiwiOT WebSocket client (Ping heartbeat, bounded backoff, read-only RPC, and guarded Ctrl)."""
from __future__ import annotations

import asyncio
import contextlib
import json
import random
import time
import uuid
from collections.abc import Awaitable, Callable
from datetime import datetime
from typing import Any

import aiohttp

from app.core.logging import get_logger
from app.smart_lock.models import SmartLockAuthError, SmartLockError, iso_utc, utc_now

logger = get_logger("smart_lock.ws")

WS_URL = "wss://wsapi.kiwiot.com"

TokenProvider = Callable[[bool], Awaitable[str | None]]
EventCallback = Callable[[str, dict[str, Any], datetime, datetime], Awaitable[None]]
HealthCallback = Callable[[str, str, float, str], None]
ConnectionCallback = Callable[[bool], None]


def compute_backoff_seconds(
    attempt: int,
    *,
    base_sec: float = 2.0,
    max_sec: float = 60.0,
    jitter_max_sec: float = 1.0,
    rng: random.Random | None = None,
) -> float:
    """Bounded exponential backoff with jitter: min(max_sec, base * 2^attempt) + U(0, jitter)."""
    exp = min(max(0, attempt), 8)
    delay = min(max_sec, base_sec * (2 ** exp))
    r = rng or random
    return round(delay + r.uniform(0.0, max(0.0, jitter_max_sec)), 3)


def parse_ws_json_object(raw_text: Any) -> dict[str, Any] | None:
    """Parse WS TEXT frame and accept only JSON object (dict) payloads."""
    if not isinstance(raw_text, str):
        return None
    try:
        parsed = json.loads(raw_text)
    except (json.JSONDecodeError, TypeError, ValueError):
        return None
    if not isinstance(parsed, dict):
        return None
    return parsed


class KiwiotWebSocketClient:
    """Persistent WebSocket client for KiwiOT EventNotify pushes, read-only RPC, and guarded Ctrl.

    SAFETY: Read-only queries use ``send_rpc_once``; remote unlock ``send_ctrl_once`` requires
    an exact active ``ws_epoch_id`` and executes with zero queuing and zero automatic retries.
    """

    HEARTBEAT_INTERVAL_SEC = 30.0
    HANDSHAKE_TIMEOUT_SEC = 15.0
    SESSION_TIMEOUT = aiohttp.ClientTimeout(total=20, connect=10, sock_connect=10)

    def __init__(
        self,
        *,
        token_provider: TokenProvider,
        on_event: EventCallback,
        on_health: HealthCallback | None = None,
        on_connection_change: ConnectionCallback | None = None,
        ws_url: str = WS_URL,
    ) -> None:
        self._token_provider = token_provider
        self._on_event = on_event
        self._on_health = on_health
        self._on_connection_change = on_connection_change
        self._ws_url = ws_url.rstrip("/")

        self._task: asyncio.Task[None] | None = None
        self._stop_event = asyncio.Event()
        self._ws_epoch_id: str = ""
        self._active_ws: aiohttp.ClientWebSocketResponse | None = None
        self._pending_ctrl: dict[str, asyncio.Future[dict[str, Any]]] = {}
        self._pending_rpc: dict[str, asyncio.Future[dict[str, Any]]] = {}

        # Runtime diagnostics
        self.connected: bool = False
        self.running: bool = False
        self.connect_attempts: int = 0
        self.connect_successes: int = 0
        self.reconnect_count: int = 0
        self.ping_sent: int = 0
        self.pong_received: int = 0
        self.event_notify_count: int = 0
        self.ctrl_response_count: int = 0
        self.other_frames: int = 0
        self.last_connected_at: str | None = None
        self.last_disconnected_at: str | None = None
        self.last_pong_at: str | None = None
        self.last_event_at: str | None = None
        self.last_ctrl_response_at: str | None = None
        self.last_close_code: str = ""
        self.last_error: str = ""

    @property
    def ws_epoch_id(self) -> str:
        """Current live WebSocket connection epoch ID (empty when disconnected)."""
        return self._ws_epoch_id

    def health_snapshot(self) -> dict[str, Any]:
        return {
            "running": self.running,
            "connected": self.connected,
            "ws_epoch_id": self._ws_epoch_id,
            "connect_attempts": self.connect_attempts,
            "connect_successes": self.connect_successes,
            "reconnect_count": self.reconnect_count,
            "ping_sent": self.ping_sent,
            "pong_received": self.pong_received,
            "event_notify_count": self.event_notify_count,
            "ctrl_response_count": self.ctrl_response_count,
            "other_frames": self.other_frames,
            "last_connected_at": self.last_connected_at,
            "last_disconnected_at": self.last_disconnected_at,
            "last_pong_at": self.last_pong_at,
            "last_event_at": self.last_event_at,
            "last_ctrl_response_at": self.last_ctrl_response_at,
            "last_close_code": self.last_close_code,
            "last_error": self.last_error,
        }

    def _emit_health(self, event: str, close_code: str = "", backoff_sec: float = 0.0, detail: str = "") -> None:
        if self._on_health is not None:
            try:
                self._on_health(event, close_code, backoff_sec, detail)
            except Exception as exc:
                logger.debug("ws health callback failed: %s", type(exc).__name__)

    def _fail_pending_ctrl(self, message: str, *, code: str = "WS_DISCONNECTED") -> None:
        if not self._pending_ctrl:
            return
        pending = list(self._pending_ctrl.items())
        self._pending_ctrl.clear()
        for _msg_id, fut in pending:
            if not fut.done():
                fut.set_exception(SmartLockError(message, code=code, status_code=502))

    def _fail_pending_rpc(self) -> None:
        if not self._pending_rpc:
            return
        pending = list(self._pending_rpc.items())
        self._pending_rpc.clear()
        for _msg_id, fut in pending:
            if not fut.done():
                fut.set_result({"ok": False, "type": "WSDisconnected", "payload": {}})

    def _set_connected(self, state: bool) -> None:
        if not state:
            self._ws_epoch_id = ""
            self._active_ws = None
            self._fail_pending_ctrl("门锁实时通道已断开，禁止重放开锁指令", code="WS_DISCONNECTED")
            self._fail_pending_rpc()
        if self.connected != state:
            self.connected = state
            if self._on_connection_change is not None:
                try:
                    self._on_connection_change(state)
                except Exception as exc:
                    logger.debug("ws connection callback failed: %s", type(exc).__name__)

    def start(self) -> None:
        if self._task is not None and not self._task.done():
            return
        self._stop_event.clear()
        self.running = True
        self._task = asyncio.create_task(self._run_loop(), name="smart-lock-ws")

    async def stop(self) -> None:
        self._stop_event.set()
        self.running = False
        task = self._task
        self._task = None
        if task is not None and not task.done():
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task
        self._set_connected(False)

    async def _run_loop(self) -> None:
        attempt = 0
        force_refresh_next = False
        connector = aiohttp.TCPConnector(ssl=True)
        try:
            async with aiohttp.ClientSession(connector=connector, timeout=self.SESSION_TIMEOUT) as session:
                while not self._stop_event.is_set():
                    self.connect_attempts += 1
                    try:
                        access_token = await self._token_provider(force_refresh_next)
                        force_refresh_next = False
                        if not access_token:
                            self.last_error = "NO_TOKEN"
                            self._emit_health("disconnected", detail="no_access_token")
                            break

                        ws_url = f"{self._ws_url}/?access_token={access_token}"
                        ws_timeout = (
                            aiohttp.ClientWSTimeout(ws_close=10.0)
                            if hasattr(aiohttp, "ClientWSTimeout")
                            else 15.0
                        )
                        ws_ctx = session.ws_connect(ws_url, heartbeat=None, timeout=ws_timeout)
                        ws = await asyncio.wait_for(ws_ctx.__aenter__(), timeout=self.HANDSHAKE_TIMEOUT_SEC)
                        try:
                            connected_at = utc_now()
                            self.connect_successes += 1
                            if self.connect_successes > 1:
                                self.reconnect_count += 1
                            attempt = 0
                            self.last_connected_at = iso_utc(connected_at)
                            self.last_error = ""
                            self._ws_epoch_id = uuid.uuid4().hex
                            self._active_ws = ws
                            self._set_connected(True)
                            self._emit_health("connected", detail=f"attempt={self.connect_attempts}")
                            logger.info("smart_lock ws connected (total=%d)", self.connect_successes)

                            close_code = await self._pump_connection(ws, connected_at)
                            self.last_close_code = str(close_code or "")
                            self.last_disconnected_at = iso_utc()
                            self._set_connected(False)
                            self._emit_health("disconnected", close_code=self.last_close_code)
                            if close_code in (401, 403, 1008, 4001, 4003):
                                force_refresh_next = True
                        finally:
                            self._ws_epoch_id = ""
                            self._active_ws = None
                            self._fail_pending_ctrl("门锁实时通道已关闭，禁止重放开锁指令", code="WS_DISCONNECTED")
                            self._fail_pending_rpc()
                            with contextlib.suppress(Exception):
                                await ws_ctx.__aexit__(None, None, None)

                    except asyncio.CancelledError:
                        raise
                    except SmartLockAuthError as exc:
                        self._set_connected(False)
                        self.last_error = exc.code
                        force_refresh_next = True
                        self._emit_health("error", detail=exc.code)
                        logger.warning("smart_lock ws auth error: %s", exc.code)
                    except aiohttp.WSServerHandshakeError as exc:
                        self._set_connected(False)
                        self.last_error = f"HTTP_{exc.status}"
                        if exc.status in (401, 403):
                            force_refresh_next = True
                        self._emit_health("error", close_code=str(exc.status), detail="handshake_failed")
                        logger.warning("smart_lock ws handshake failed status=%s", exc.status)
                    except (aiohttp.ClientError, asyncio.TimeoutError, OSError) as exc:
                        self._set_connected(False)
                        self.last_error = type(exc).__name__
                        self._emit_health("error", detail=type(exc).__name__)
                        logger.warning("smart_lock ws transport error: %s", type(exc).__name__)
                    except Exception as exc:
                        self._set_connected(False)
                        self.last_error = type(exc).__name__
                        self._emit_health("error", detail=type(exc).__name__)
                        logger.warning("smart_lock ws unexpected error: %s", type(exc).__name__)

                    if self._stop_event.is_set():
                        break

                    delay = compute_backoff_seconds(attempt)
                    attempt += 1
                    self._emit_health("reconnecting", backoff_sec=delay, detail=f"attempt={attempt}")
                    with contextlib.suppress(asyncio.TimeoutError):
                        await asyncio.wait_for(self._stop_event.wait(), timeout=delay)
        except asyncio.CancelledError:
            self._set_connected(False)
            raise
        finally:
            self.running = False
            self._set_connected(False)

    async def _pump_connection(self, ws: aiohttp.ClientWebSocketResponse, connected_at: datetime) -> Any:
        hb_task = asyncio.create_task(self._heartbeat_loop(ws), name="smart-lock-ws-hb")
        rx_task = asyncio.create_task(self._receive_loop(ws, connected_at), name="smart-lock-ws-rx")
        try:
            done, pending = await asyncio.wait({hb_task, rx_task}, return_when=asyncio.FIRST_COMPLETED)
            for t in pending:
                t.cancel()
            await asyncio.gather(*pending, return_exceptions=True)
            for t in done:
                if not t.cancelled():
                    exc = t.exception()
                    if exc is not None:
                        raise exc
            return ws.close_code
        finally:
            for t in (hb_task, rx_task):
                if not t.done():
                    t.cancel()
            await asyncio.gather(hb_task, rx_task, return_exceptions=True)

    async def _heartbeat_loop(self, ws: aiohttp.ClientWebSocketResponse) -> None:
        while not ws.closed and not self._stop_event.is_set():
            ping_frame = {
                "header": {
                    "namespace": "Iot.Application",
                    "name": "Ping",
                    "messageId": str(uuid.uuid4()),
                    "payloadVersion": 1,
                }
            }
            await ws.send_json(ping_frame)
            self.ping_sent += 1
            with contextlib.suppress(asyncio.TimeoutError):
                await asyncio.wait_for(self._stop_event.wait(), timeout=self.HEARTBEAT_INTERVAL_SEC)

    async def _receive_loop(self, ws: aiohttp.ClientWebSocketResponse, connected_at: datetime) -> None:
        while not self._stop_event.is_set():
            try:
                msg = await asyncio.wait_for(ws.receive(), timeout=5.0)
            except asyncio.TimeoutError:
                continue

            if msg.type == aiohttp.WSMsgType.TEXT:
                await self.handle_text_frame(msg.data, connected_at=connected_at)
            elif msg.type in (aiohttp.WSMsgType.CLOSE, aiohttp.WSMsgType.CLOSED, aiohttp.WSMsgType.CLOSING):
                return
            elif msg.type == aiohttp.WSMsgType.ERROR:
                exc = ws.exception()
                if exc is not None:
                    raise exc
                return

    async def send_rpc_once(
        self,
        *,
        namespace: str,
        name: str,
        payload: dict[str, Any],
        timeout_s: float = 6.0,
    ) -> dict[str, Any]:
        """Send one read-only WS RPC frame correlated by ``header.messageId`` (zero retries).

        Returns the response ``payload`` dict, or ``{}`` cleanly on disconnect/timeout/error.
        """
        ws = self._active_ws
        if not self.connected or ws is None or getattr(ws, "closed", False):
            return {}

        message_id = str(uuid.uuid4())
        frame = {
            "header": {
                "namespace": namespace,
                "name": name,
                "messageId": message_id,
                "payloadVersion": 1,
            },
            "payload": payload,
        }

        loop = asyncio.get_running_loop()
        fut: asyncio.Future[dict[str, Any]] = loop.create_future()
        self._pending_rpc[message_id] = fut
        try:
            if self._active_ws is not ws or getattr(ws, "closed", False):
                return {}
            try:
                await ws.send_json(frame)
            except Exception as exc:
                logger.debug("smart_lock ws send_rpc_once write failed name=%s err=%s", name, type(exc).__name__)
                return {}
            try:
                res = await asyncio.wait_for(fut, timeout=max(1.0, float(timeout_s)))
            except asyncio.TimeoutError:
                logger.debug("smart_lock ws rpc timeout name=%s", name)
                return {}
            if isinstance(res, dict) and res.get("ok") is True and isinstance(res.get("payload"), dict):
                return res["payload"]
            return {}
        finally:
            self._pending_rpc.pop(message_id, None)

    async def get_device_info(self, did: str, *, timeout_s: float = 6.0) -> dict[str, Any]:
        """Read-only WS RPC ``Iot.Device/GetDeviceInfo`` for firmware/model metadata."""
        clean_did = str(did or "").strip()
        if not clean_did:
            return {}
        return await self.send_rpc_once(
            namespace="Iot.Device",
            name="GetDeviceInfo",
            payload={"did": clean_did},
            timeout_s=timeout_s,
        )

    async def get_devices_ability(self, dids: list[str], *, timeout_s: float = 6.0) -> dict[str, Any]:
        """Read-only WS RPC ``Iot.Device/GetDevicesAbility`` for battery, RSSI, and LKSET/ULKWAY masks."""
        clean_dids = [str(d or "").strip() for d in dids if str(d or "").strip()]
        if not clean_dids:
            return {}
        return await self.send_rpc_once(
            namespace="Iot.Device",
            name="GetDevicesAbility",
            payload={"dids": clean_dids},
            timeout_s=timeout_s,
        )

    async def send_ctrl_once(
        self,
        *,
        device_id: str,
        payload_data_b64: str,
        expected_ws_epoch_id: str,
        secure_token: str = "",
        verify: bool = True,
        timeout_s: float = 8.0,
    ) -> dict[str, Any]:
        """Send ONE ``Iot.Device/Ctrl`` frame directly on the active WS bound to ``expected_ws_epoch_id``.

        SECURITY INVARIANTS:
        - ZERO queueing, ZERO retries, ZERO post-reconnect replay.
        - Fails immediately with ``WS_EPOCH_CHANGED`` if WS reconnected since doorbell call began.
        - Correlates ``CtrlResponse`` / ``ErrorResponse`` strictly by ``header.messageId``.
        """
        ws = self._active_ws
        if not self.connected or ws is None or getattr(ws, "closed", False):
            raise SmartLockError("门锁实时通道未连接，无法下发开锁指令", code="WS_NOT_CONNECTED", status_code=503)
        if not expected_ws_epoch_id or self._ws_epoch_id != expected_ws_epoch_id:
            raise SmartLockError(
                "门锁实时通道已重连，原门铃会话已失效，禁止重放开锁",
                code="WS_EPOCH_CHANGED",
                status_code=409,
            )

        message_id = str(uuid.uuid4())
        header: dict[str, Any] = {
            "namespace": "Iot.Device",
            "name": "Ctrl",
            "messageId": message_id,
            "payloadVersion": 1,
        }
        if secure_token:
            header["secureToken"] = secure_token

        frame = {
            "header": header,
            "payload": {
                "did": device_id,
                "verify": bool(verify),
                "data": payload_data_b64,
            },
        }

        loop = asyncio.get_running_loop()
        fut: asyncio.Future[dict[str, Any]] = loop.create_future()
        self._pending_ctrl[message_id] = fut
        try:
            # Final epoch check right before socket write
            if self._active_ws is not ws or self._ws_epoch_id != expected_ws_epoch_id or getattr(ws, "closed", False):
                raise SmartLockError("门锁实时通道已变更，取消发送", code="WS_EPOCH_CHANGED", status_code=409)
            try:
                await ws.send_json(frame)
            except Exception as exc:
                logger.warning("smart_lock ws send_ctrl_once write failed: %s", type(exc).__name__)
                raise SmartLockError("门锁指令发送失败，已中止（不自动重试）", code="WS_SEND_FAILED", status_code=502) from exc

            try:
                return await asyncio.wait_for(fut, timeout=max(1.0, float(timeout_s)))
            except asyncio.TimeoutError as exc:
                raise SmartLockError("等待门锁云端开锁响应超时", code="VENDOR_CTRL_TIMEOUT", status_code=504) from exc
        finally:
            self._pending_ctrl.pop(message_id, None)

    async def handle_text_frame(self, raw_text: str, *, connected_at: datetime | None = None) -> str:
        """Process a single WS TEXT frame (also unit-testable directly without network)."""
        frame = parse_ws_json_object(raw_text)
        if frame is None:
            self.other_frames += 1
            return "ignored_non_object"

        header = frame.get("header") if isinstance(frame.get("header"), dict) else {}
        ns = str(header.get("namespace") or "").strip()
        name = str(header.get("name") or "").strip()

        if ns == "Iot.Application":
            self.pong_received += 1
            self.last_pong_at = iso_utc()
            return "pong"

        if ns == "Iot.Device" and name == "EventNotify":
            payload = frame.get("payload") if isinstance(frame.get("payload"), dict) else {}
            vendor_did = str(payload.get("did") or "").strip()
            self.event_notify_count += 1
            recv_dt = utc_now()
            self.last_event_at = iso_utc(recv_dt)
            if vendor_did:
                try:
                    await self._on_event(vendor_did, payload, recv_dt, connected_at or recv_dt)
                except Exception as exc:
                    logger.warning("smart_lock ws event callback error: %s", type(exc).__name__)
            return "event_notify"

        if name == "CtrlResponse" and ns in ("Iot.Device", ""):
            self.ctrl_response_count += 1
            self.last_ctrl_response_at = iso_utc()
            msg_id = str(header.get("messageId") or "").strip()
            payload = frame.get("payload") if isinstance(frame.get("payload"), dict) else {}
            fut = self._pending_ctrl.pop(msg_id, None) if msg_id else None
            if fut is None and len(self._pending_ctrl) == 1:
                only_id = next(iter(self._pending_ctrl))
                fut = self._pending_ctrl.pop(only_id, None)
            logger.info(
                "smart_lock ws CtrlResponse: matched=%s has_data=%s payload_keys=%s",
                fut is not None,
                bool(payload.get("data")),
                sorted(payload.keys()),
            )
            if fut is not None and not fut.done():
                fut.set_result(
                    {
                        "ok": True,
                        "type": "CtrlResponse",
                        "message_id": msg_id,
                        "payload": payload,
                    }
                )
            return "ctrl_response"

        if name == "ErrorResponse":
            msg_id = str(header.get("messageId") or "").strip()
            payload = frame.get("payload") if isinstance(frame.get("payload"), dict) else {}
            err_code = str(payload.get("errorCode") or "VENDOR_ERROR").strip()
            fut = self._pending_ctrl.pop(msg_id, None) if msg_id else None
            if fut is None and msg_id:
                fut = self._pending_rpc.pop(msg_id, None)
            if fut is None and not msg_id and len(self._pending_ctrl) == 1:
                only_id = next(iter(self._pending_ctrl))
                fut = self._pending_ctrl.pop(only_id, None)
            if fut is not None and not fut.done():
                fut.set_result(
                    {
                        "ok": False,
                        "type": "ErrorResponse",
                        "message_id": msg_id,
                        "error_code": err_code,
                        "payload": payload,
                    }
                )
            return "error_response"

        if name.endswith("Response"):
            msg_id = str(header.get("messageId") or "").strip()
            fut = self._pending_rpc.pop(msg_id, None) if msg_id else None
            if fut is not None and not fut.done():
                payload = frame.get("payload") if isinstance(frame.get("payload"), dict) else {}
                fut.set_result(
                    {
                        "ok": True,
                        "type": name,
                        "message_id": msg_id,
                        "payload": payload,
                    }
                )
                return "rpc_response"

        self.other_frames += 1
        return "other"
