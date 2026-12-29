# SmartHome Platform 测试与回归规范

## 1. 测试运行方式
在服务器仓库根目录执行全量单元测试（不依赖 `pytest`）：
```bash
cd /opt/gree-ac-control
sudo .venv/bin/python -m unittest discover -s tests
```

## 2. 测试分层与强制约束
- **单元测试 & 领域契约测试**：覆盖 `app/core/`、`app/domain/`、`app/adapters/`、`app/automation/`、`app/timers/` 及各厂商驱动。
- **路由与安全回归测试**：`tests/test_router_registration.py`、`tests/test_security_a6_1.py` 确保路由表完整与所有写接口同源校验无遗漏。
- **前端资产门禁测试**：`tests/test_p5_frontend_assets.py` 自动执行全量 `node --check` 语法校验、HTML 静态资源存在性校验与 `SmartHomeUI` 运行时校验。
- **隔离原则（铁律）**：
  1. 测试中禁止写入生产 `/opt/gree-ac-control/data/*.db`，必须使用 `tempfile.TemporaryDirectory()`。
  2. 测试中禁止向真实局域网/云端设备发送写控制指令，必须使用 `AsyncMock` 或隔离假控制器。
  3. 任何 SQLite 连接必须使用 `@contextlib.contextmanager` 并在 `finally` 中 `conn.close()`，严防 FD 泄漏。

## 3. 线上只读巡检
重启生产服务后，可执行只读巡检脚本核验 HTTP `/health` 与全部 SQLite 完整性：
```bash
sudo -u gree-home .venv/bin/python scripts/health_check.py
```
