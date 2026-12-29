# SmartHome Platform 代码、命名、异常与日志规范

## 1. 命名与品牌边界
- 公共基础设施、领域模型、配置前缀与日志器统一使用平台中性命名：`SMARTHOME_*`、`smarthome.*`、`app/core/`、`app/domain/`。
- 品牌专有命名（如 `gree`、`ezviz`、`huawei`、`aosmith`、`sony`、`aupu` 等）仅限存在于 `app/adapters/` 或对应的厂商驱动模块内。

## 2. 分层依赖规则
- `app/routers/*` 仅处理 HTTP 入参校验、鉴权（`app.core.auth`）与响应封装，不得引入新的业务编排逻辑。
- `app/domain/*` 严禁依赖任何具体厂商驱动或 FastAPI 路由对象。
- 新增设备必须实现 `BaseDeviceAdapter` 并在 `app/adapters/platform.py` 中注册至 `container.adapter_registry`。

## 3. 异常与日志规范
- 禁止无注释、无日志的裸 `except Exception: pass`；可预期降级必须至少输出 `logger.debug(..., exc_info=False)` 便于线上排障。
- 所有日志必须经过 `app/core/logging.py` 的 `SecretScrubFilter` 脱敏，严禁打印 Token、密码、Cookie、OAuth Secret 或 RTSP 凭据。
- 所有 SQLite 连接必须通过 `@contextlib.contextmanager` 管理并在 `finally` 中显式关闭，严禁依赖 `with sqlite3.connect(...)` 自动释放 FD。

## 4. 代码检查
- 使用项目根目录 `pyproject.toml` 中定义的 Ruff 规则保持风格一致。

## 5. 前端导航与二级页面返回规范（强制验收项）
- 今后所有新增的二级及以上页面、详情页与全屏预览，**必须具备明确、统一、可见的返回入口**（复用 `SmartHomeUI.createSubpageBar` 与 `SmartHomeUI.backStack`，返回按钮 ≥ `44×44px` 线性左箭头），作为前端开发强制验收项。
- 退出大图预览或二级页面必须恢复原滚动位置与设备上下文，且不得导致活跃音视频播放器重建或重连。
