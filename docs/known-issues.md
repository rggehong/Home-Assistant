# SmartHome Platform 已知问题、技术债务与遗留限制 (`docs/known-issues.md`)

> 本清单如实记录当前生产版本（`2ab9d21`）中**尚未彻底解决的 Bug、暂未实机验证的修复及架构遗留债务**，严禁掩盖或将未实机验证项标为完全正常。

## 一、尚未彻底解决的问题（Active Issues）

| 编号 | 级别 | 模块与位置 | 现象与根因 | 当前状态与建议处理 |
| :--- | :---: | :--- | :--- | :--- |
| **KI-01** | **P1** | `app/automation/device_hub.py`、`app/adapters/platform.py`、`app/routers/*.py` | 统一架构（`DeviceExecutor` / `AdapterRegistry` / `EventBus`）目前仅完成注册与桥接，**生产业务控制路径 0% 接入**；9 个 Router 仍 `from app import main` | 纳入 `docs/task-board.md` **T-01 / T-02**，建议由 Codex 渐进接管 |
| **KI-02** | **P1** | `app/routers/web_auth.py`（`GET /health`） | `/health` 中的 `device_count` / `online_count` 仅统计格力空调注册表（3 台），未涵盖其余 12 台多品牌设备 | 保留字段向后兼容；详细全平台健康请使用鉴权接口 `GET /api/system/diagnostics` |
| **KI-03** | **P2** | `app/purifier_schedules.py` | 实机 `06:00` 净水机关机任务偶发 `12.82s` 后仍返回 `unconfirmed`（`confirmed_heating: null`），因 AI-LiNK 云端 OFF 状态上报延迟超过当前轮询窗口 | 纳入 **T-04**，评估延长分段回读窗口（5s+8s+8s） |
| **KI-04** | **P2** | `app/water_heater.py` | 服务重启后实机 `/api/water-heater` 显示 `mqtt_diagnostics.connection_state == "stopped"`，实时推送未自动建立（当前靠 HTTP 轮询正常控制） | 纳入 **T-03**，排查启动期 MQTT 自动连接策略 |
| **KI-05** | **P2** | 全项目 49 处（见 `docs/technical-debt.md`） | 仍存在 49 处裸 `except ...: pass` 静默异常与 10 个 `gree_home.*` 历史日志器 | 纳入 **T-06** 逐步补齐 `debug` 日志并切换 `smarthome.*` |
| **KI-06** | **P2** | 5 套定时调度器并存 | `main.ScheduleStore`（`schedules.json`）、`purifier_schedules.py`、`water_heater_schedules.py`、`oven_schedules.py`、`timers.py`（`timers.db`）并存 | 保持数据与 API 兼容，后续统一委托 `DeviceExecutor` |
| **KI-07** | **P3** | `app/static/` | H5 端叠加 6 份 CSS（共 10,771 行），`ui_utils.js` 尚未替代旧脚本中的重复工具函数 | 纳入 **T-07** 渐进收敛 |
| **KI-08** | **P3** | `app/ais_light.py` | 天猫精灵蓝牙灯硬件未绑定/不可达，暂不开放自动化与定时控制 | 等待硬件替换（如米家开关）或真机绑定后再评估 |

## 二、已修复但尚待实机验证的问题
1. **米家插座自动化控制（BUG-P9-02，Commit `764870f`）**：已修复 `PlugCommand(on=val)` 及 `on`/`electric_power` 回读并通过真实负载契约测试，但尚未在实机触发一次自动化写控制验证。
2. **净水机经 `device_hub` 自动化读写（BUG-P9-01，Commit `764870f`）**：已修复 `metrics` `list` 解析并通过真实负载契约测试，待后续启用夜间关灯关净水规则时实机复核。
3. **萤石摄像头音视频延迟与 90° 横屏全屏（Commits `934fcab`, `a5dcd6a`）**：Headless Chrome E2E 已通过，但 **真实 iPhone Safari / PWA 实机体验** 仍标记为 **[等待实机验证]**（见 `docs/p11-iphone-acceptance-checklist.md`）。
4. **索尼电视开机态电源按钮颜色同步（Commit `70a80e7`）**：实机探测时电视处于深度待机，需电视开机时实机复核。

## 三、需要特别注意的高危代码区域
- **`app/main.py` 兼容导出**：38+ 份旧单元测试直接 `patch.object(main, ...)`，在解除路由对 `app.main` 的依赖前，**严禁删除 `app/main.py` 中的向后兼容 re-export**。
- **`app/adapters/gree/ac.py` 的 `_hook()`**：用于无循环导入地兼容旧测试对 `main._serialize` / `main._update_device_state` / `main.identities` 的 monkeypatch，重构测试前切勿移除。
- **所有 SQLite Store（`ezviz_cloud.py` / `automation/store.py` / `timers.py`）**：严禁使用裸 `with sqlite3.connect(...) as conn:`（不关 FD，曾导致 1024 FD 耗尽瘫痪）。
- **`app/hotata.py`（好太太晾衣机）**：严禁在后台高频调用 `status(force=True)`，否则会顶掉官方手机 App 登录态。
- **`app/ailink_kitchen.py`（蒸烤箱）**：`door_open=true` 时禁止远程启动烹饪的安全锁不可绕过。
