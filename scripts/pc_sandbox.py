"""Local UI fixture: no lifespan, no vendor routes, no persistence."""
import os
import secrets
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import tests._env  # temporary local data before importing app

os.environ.update(SMARTHOME_API_TOKEN=secrets.token_urlsafe(32),
                  SMARTHOME_WEB_PASSWORD=secrets.token_urlsafe(32))
import uvicorn
from starlette.responses import JSONResponse
from app.admin_db import database, migrate
from app.main import app

migrate(database())


def samples():
    from app.telemetry import extract, persist
    import time
    now = int(time.time())
    batch = []
    for i in range(31):
        batch.extend(extract("plug", dict(online=True, on=True, temperature=26+i%3, electric_power=25+i%7,
                                          energy_kwh=4+i*.0025), "lan", now-9010+i*300))
    persist(batch)


@app.middleware("http")
async def isolate(request, call_next):
    url = request.url.path
    public = url.startswith(("/static/", "/admin", "/api/auth/", "/api/admin/")) or url in (
        "/favicon.ico", "/api/capabilities", "/api/system/connectivity", "/api/system/diagnostics",
        "/api/automations/activity", "/h5", "/desktop", "/")
    if not public:
        return JSONResponse({"detail": "隔离测试禁止访问设备"}, status_code=403)
    return await call_next(request)


if __name__ == "__main__":
    if not sys.stdin.isatty():
        secret = sys.stdin.readline().strip()
        if secret:
            os.environ["SMARTHOME_WEB_PASSWORD"] = secret
    samples()
    import socket
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", int(sys.argv[1])))
        sock.listen()
        print("READY", sock.getsockname()[1], flush=True)
        uvicorn.Server(uvicorn.Config(app, lifespan="off", log_level="error",
                                      access_log=False)).run(sockets=[sock])
