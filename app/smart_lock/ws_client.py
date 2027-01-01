"""Clean-room read-only KiwiOT WebSocket client (Ping heartbeat + bounded backoff, zero Ctrl frames)."""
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
from app.smart_lock.models import SmartLockAuthError, iso_utc, utc_now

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
    """Persistent read-only WebSocket listener for KiwiOT EventNotify pushes.

    SAFETY: Only ever sends `Iot.Application/Ping` heartbeats. Never sends `Iot.Device/Ctrl`.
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

    def health_snapshot(self) -> dict[str, Any]:
        return {
            "running": self.running,
            "connected": self.connected,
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

    def _set_connected(self, state: bool) -> None:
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

        if ns == "Iot.Device" and name == "CtrlResponse":
            # Observed empirically in P1 probe; record cleanly in diagnostics only.
            self.ctrl_response_count += 1
            self.last_ctrl_response_at = iso_utc()
            return "ctrl_response"

        self.other_frames += 1
        return "other"
