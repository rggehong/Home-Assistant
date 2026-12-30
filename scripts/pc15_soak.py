"""PC-15 Linux isolated loopback soak. Never start application lifespan or read production data."""
import asyncio
import json
import os
from pathlib import Path
import secrets
import socket
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import tests._env
import uvicorn

os.environ["SMARTHOME_API_TOKEN"] = secrets.token_urlsafe(32)
os.environ["SMARTHOME_WEB_PASSWORD"] = secrets.token_urlsafe(32)
from app.admin_db import database, migrate
from app.main import app
from app import realtime


async def connect(port, path):
    reader, writer = await asyncio.open_connection("127.0.0.1", port)
    header = "Authorization: Bearer " + os.environ["SMARTHOME_API_TOKEN"]
    writer.write(f"GET /api/realtime/{path} HTTP/1.1\r\nHost: localhost\r\n{header}\r\nConnection: close\r\n\r\n".encode())
    await writer.drain()
    reply = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), 5)
    if not reply.startswith(b"HTTP/1.1 200 "):
        raise RuntimeError(reply.splitlines()[0])
    return reader, writer


async def run(duration):
    migrate(database())
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(app, lifespan="off", log_level="error", access_log=False))
    task = asyncio.create_task(server.serve(sockets=[sock]))
    while not server.started:
        await asyncio.sleep(.02)
        if task.done():
            await task
    started = time.monotonic()
    seen = [0, 0]
    hearts = [0, 0]
    delays = []
    count = 0

    async def listen(index):
        reader, writer = await connect(port, "events?after=" + realtime.STREAM + ":0")
        try:
            while True:
                line = await asyncio.wait_for(reader.readline(), 15)
                if not line:
                    raise RuntimeError("premature EOF")
                if line.startswith(b"data: "):
                    data = json.loads(line[6:])
                    if data["type"] == "heartbeat":
                        hearts[index] += 1
                    for item in data["events"]:
                        if item["resource_id"] == "plug":
                            assert item["revision"] > seen[index]
                            seen[index] = item["revision"]
                            delays.append(time.time() - item["timestamp"])
        finally:
            writer.close()
            await writer.wait_closed()

    async def snap():
        reader, writer = await connect(port, "snapshot")
        try:
            raw = await asyncio.wait_for(reader.read(), 5)
            assert b'"stream_id"' in raw and b'"devices"' in raw
        finally:
            writer.close()
            await writer.wait_closed()

    listeners = [asyncio.create_task(listen(i)) for i in range(2)]
    try:
        tick = 0
        while True:
            for listener in listeners:
                if listener.done():
                    await listener
            if tick % 2 == 0:
                await asyncio.gather(snap(), snap())
                count += 2
            if tick % 4 == 0:
                rss = Path("/proc/self/status").read_text().split("VmRSS:")[1].split()[0]
                print(json.dumps(dict(elapsed=round(time.monotonic()-started, 2), rss_kib=int(rss),
                                      fd=len(os.listdir("/proc/self/fd")), streams=len(server.server_state.connections),
                                      snapshots=count, received=len(delays), heartbeats=hearts, revisions=seen,
                                      max_ms=round(max(delays, default=0)*1000))), flush=True)
            if tick*15 >= duration:
                assert len(delays) == tick*2 and seen[0] == seen[1]
                break
            realtime.observe("plug", {"online": True, "on": bool(tick % 2)})
            tick += 1
            await asyncio.sleep(max(0, started + tick*15 - time.monotonic()))
    finally:
        for listener in listeners:
            listener.cancel()
        await asyncio.gather(*listeners, return_exceptions=True)
        server.should_exit = True
        await task
    print("PASS; open connections after shutdown:", len(server.server_state.connections), flush=True)


if __name__ == "__main__":
    asyncio.run(run(int(sys.argv[1]) if len(sys.argv) > 1 else 1800))
