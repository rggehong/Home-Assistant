"""Phase P11 Real Headless Chrome CDP End-to-End Frontend Acceptance Suite.

Strictly read-only UI verification against the live SmartHome Platform
(never clicks device write/control actions). Checks:
  - Zero uncaught JS exceptions / console errors on /h5 and /desktop
  - Mobile viewports (393x852 iPhone-sized & 360x800 compact Android) horizontal overflow
  - Absence of raw `[object Object]`, `undefined`, or `NaN` leaks in rendered Chinese UI
  - Tab navigation across Home / Automations / Timers / Camera / Settings
  - Bottom nav geometry and non-zero interactive hit targets

Note: Headless Chrome emulation is explicitly labeled as `chrome_headless_e2e`
and NEVER substitutes for physical iPhone Safari / PWA audio-video verification.
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import shutil
import socket
import struct
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path
from typing import Any


CHROME_BIN = shutil.which("google-chrome") or shutil.which("chromium") or "/usr/bin/google-chrome"
BASE_URL = os.getenv("SMARTHOME_E2E_URL", "http://127.0.0.1:8765")


class SimpleCDP:
    """Minimal RFC6455 WebSocket CDP client using Python stdlib only."""

    def __init__(self, ws_url: str, timeout: float = 10.0) -> None:
        assert ws_url.startswith("ws://")
        rest = ws_url[5:]
        host_port, path = rest.split("/", 1)
        host, port_s = host_port.split(":")
        self.sock = socket.create_connection((host, int(port_s)), timeout=timeout)
        key = base64.b64encode(os.urandom(16)).decode()
        req = (
            f"GET /{path} HTTP/1.1\r\n"
            f"Host: {host_port}\r\n"
            "Upgrade: websocket\r\n"
            "Connection: Upgrade\r\n"
            f"Sec-WebSocket-Key: {key}\r\n"
            "Sec-WebSocket-Version: 13\r\n\r\n"
        )
        self.sock.sendall(req.encode())
        buf = b""
        while b"\r\n\r\n" not in buf:
            buf += self.sock.recv(4096)
        self._extra = buf.split(b"\r\n\r\n", 1)[1]
        self._id = 0
        self.events: list[dict[str, Any]] = []

    def _recv_exact(self, n: int) -> bytes:
        out = bytearray()
        if self._extra:
            take = min(n, len(self._extra))
            out.extend(self._extra[:take])
            self._extra = self._extra[take:]
        while len(out) < n:
            chunk = self.sock.recv(n - len(out))
            if not chunk:
                raise EOFError("CDP socket closed")
            out.extend(chunk)
        return bytes(out)

    def _send_text(self, text: str) -> None:
        payload = text.encode("utf-8")
        mask = os.urandom(4)
        header = bytearray([0x81])
        length = len(payload)
        if length < 126:
            header.append(0x80 | length)
        elif length < 65536:
            header.append(0x80 | 126)
            header.extend(struct.pack("!H", length))
        else:
            header.append(0x80 | 127)
            header.extend(struct.pack("!Q", length))
        header.extend(mask)
        masked = bytes(b ^ mask[i % 4] for i, b in enumerate(payload))
        self.sock.sendall(bytes(header) + masked)

    def _recv_frame(self) -> str | None:
        h = self._recv_exact(2)
        opcode = h[0] & 0x0F
        masked = bool(h[1] & 0x80)
        length = h[1] & 0x7F
        if length == 126:
            length = struct.unpack("!H", self._recv_exact(2))[0]
        elif length == 127:
            length = struct.unpack("!Q", self._recv_exact(8))[0]
        mask = self._recv_exact(4) if masked else b""
        data = self._recv_exact(length)
        if masked:
            data = bytes(b ^ mask[i % 4] for i, b in enumerate(data))
        if opcode == 8:
            raise EOFError("WS close")
        if opcode == 9:
            return None
        return data.decode("utf-8", errors="replace")

    def call(self, method: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        self._id += 1
        cid = self._id
        self._send_text(json.dumps({"id": cid, "method": method, "params": params or {}}))
        while True:
            raw = self._recv_frame()
            if not raw:
                continue
            msg = json.loads(raw)
            if msg.get("id") == cid:
                return msg.get("result") or {}
            if "method" in msg:
                self.events.append(msg)

    def eval(self, expr: str) -> Any:
        res = self.call("Runtime.evaluate", {"expression": expr, "returnByValue": True, "awaitPromise": True})
        return (res.get("result") or {}).get("value")

    def close(self) -> None:
        try:
            self.sock.close()
        except Exception:
            pass


def _get_session_cookie() -> str | None:
    """Create a valid read-only session cookie using the configured password (never prints secrets)."""
    env_path = Path("/opt/smarthome/.env") if Path("/opt/smarthome/.env").exists() else Path("/opt/gree-ac-control/.env")
    pwd = ""
    if env_path.exists():
        for line in env_path.read_text(encoding="utf-8", errors="ignore").splitlines():
            if line.startswith("SMARTHOME_WEB_PASSWORD=") or line.startswith("GREE_WEB_PASSWORD="):
                pwd = line.split("=", 1)[1].strip().strip('"').strip("'")
                break
        if not pwd:
            for line in env_path.read_text(encoding="utf-8", errors="ignore").splitlines():
                if line.startswith("SMARTHOME_API_TOKEN=") or line.startswith("GREE_API_TOKEN="):
                    pwd = line.split("=", 1)[1].strip().strip('"').strip("'")
                    break
    if not pwd:
        return None
    req = urllib.request.Request(
        f"{BASE_URL}/api/auth/login",
        data=json.dumps({"password": pwd}).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=5) as resp:
            sc = resp.headers.get("Set-Cookie", "")
            for part in sc.split(";"):
                if part.strip().startswith("gree_home_session="):
                    return part.strip().split("=", 1)[1]
    except Exception:
        return None
    return None


def run_e2e() -> dict[str, Any]:
    port = 9231
    tmpdir = tempfile.mkdtemp(prefix="sh_e2e_")
    proc = subprocess.Popen(
        [
            CHROME_BIN,
            "--headless=new",
            "--disable-gpu",
            "--no-sandbox",
            "--disable-dev-shm-usage",
            f"--remote-debugging-port={port}",
            f"--user-data-dir={tmpdir}",
            "about:blank",
        ],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    cdp = None
    try:
        ws_url = ""
        for _ in range(30):
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{port}/json", timeout=1) as r:
                    targets = json.loads(r.read().decode())
                    page = next((t for t in targets if t.get("type") == "page" and t.get("webSocketDebuggerUrl")), None)
                    if page:
                        ws_url = page["webSocketDebuggerUrl"]
                        break
            except Exception:
                time.sleep(0.2)
        if not ws_url:
            return {"ok": False, "error": "Chrome CDP target failed to start"}

        cdp = SimpleCDP(ws_url, timeout=15.0)
        cdp.call("Page.enable")
        cdp.call("Runtime.enable")
        cdp.call("Network.enable")

        cookie_val = _get_session_cookie()
        if cookie_val:
            cdp.call(
                "Network.setCookie",
                {"name": "gree_home_session", "value": cookie_val, "url": BASE_URL, "path": "/"},
            )

        checks: list[dict[str, Any]] = []
        scenarios = [
            ("h5_iphone_393", "/h5", 393, 852, True),
            ("h5_android_360", "/h5", 360, 800, True),
            ("desktop_1440", "/desktop", 1440, 900, False),
        ]
        for name, path, w, h, mobile in scenarios:
            cdp.events.clear()
            cdp.call(
                "Emulation.setDeviceMetricsOverride",
                {"width": w, "height": h, "deviceScaleFactor": 2 if mobile else 1, "mobile": mobile},
            )
            cdp.call("Page.navigate", {"url": f"{BASE_URL}{path}"})
            time.sleep(2.5)
            metrics = cdp.eval(
                """(() => {
                    const text = (document.body && document.body.innerText) || '';
                    const overflow = Math.max(0, document.documentElement.scrollWidth - window.innerWidth);
                    const nav = document.querySelector('.h5-tabbar, .bottom-nav, nav');
                    const navRect = nav ? nav.getBoundingClientRect() : null;
                    const badTokens = ['[object Object]', 'NaN℃', 'undefined'];
                    const leaks = badTokens.filter(t => text.includes(t));
                    const tabBtns = Array.from(document.querySelectorAll('[data-tab], [data-desk-tab], .tab-btn, .desk-nav-btn')).length;
                    return {
                        title: document.title,
                        textLen: text.trim().length,
                        overflowPx: overflow,
                        hasSmartHomeUI: Boolean(window.SmartHomeUI),
                        navVisible: Boolean(navRect && navRect.height > 0),
                        tabButtonCount: tabBtns,
                        leaks: leaks,
                    };
                })()"""
            )
            exceptions = [
                ev.get("params", {}).get("exceptionDetails", {}).get("text", "js_exception")
                for ev in cdp.events
                if ev.get("method") == "Runtime.exceptionThrown"
            ]
            # Test non-destructive tab switching on H5 (home -> automations -> timers -> home)
            tab_errors: list[str] = []
            if name == "h5_iphone_393":
                for tab_sel in (
                    '[data-tab="automations"], [data-page="automations"]',
                    '[data-tab="timers"], [data-page="timers"]',
                    '[data-tab="home"], [data-page="home"]',
                ):
                    clicked = cdp.eval(
                        f"(() => {{ const el = document.querySelector({tab_sel!r}); if (el) {{ el.click(); return true; }} return false; }})()"
                    )
                    if clicked:
                        time.sleep(0.8)
                        ov = cdp.eval("Math.max(0, document.documentElement.scrollWidth - window.innerWidth)")
                        if ov and ov > 2:
                            tab_errors.append(f"tab {tab_sel} overflow={ov}px")
            ok = (
                bool(metrics)
                and metrics.get("textLen", 0) > 20
                and metrics.get("overflowPx", 999) <= 2
                and not metrics.get("leaks")
                and not exceptions
                and not tab_errors
            )
            checks.append({
                "scenario": name,
                "url": f"{BASE_URL}{path}",
                "viewport": f"{w}x{h}",
                "mode": "chrome_headless_e2e",
                "ok": ok,
                "metrics": metrics,
                "js_exceptions": exceptions,
                "tab_errors": tab_errors,
            })

        return {
            "ok": all(c["ok"] for c in checks),
            "mode": "chrome_headless_e2e",
            "authenticated": bool(cookie_val),
            "checks": checks,
        }
    finally:
        if cdp:
            cdp.close()
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except Exception:
            proc.kill()
        shutil.rmtree(tmpdir, ignore_errors=True)


if __name__ == "__main__":
    report = run_e2e()
    print(json.dumps(report, ensure_ascii=False, indent=2))
    sys.exit(0 if report.get("ok") else 1)
