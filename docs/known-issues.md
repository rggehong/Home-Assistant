# SmartHome Platform 已知问题、技术债务与遗留限制 (`docs/known-issues.md`)

> 本清单如实记录当前生产版本（`2ab9d21`）中**尚未彻底解决的 Bug、暂未实机验证的修复及架构遗留债务**，严禁掩盖或将未实机验证项标为完全正常。

## 一、尚未彻底解决的问题（Active Issues）

| 编号 | 级别 | 模块与位置 | 现象与根因 | 当前状态与建议处理 |
| :--- | :---: | :--- | :--- | :--- |
| **KI-01** | **P1** | `app/automation/device_hub.py`、`app/adapters/platform.py` | 控制主路径仍未统一委托给 `DeviceExecutor` / `EventBus`。T-02 分支已移除 9 个 Router 对 `app.main` 的反向导入，未改变执行器路径 | T-01 独立跟进 |
| **KI-02** | **P1** | `app/routers/web_auth.py`（`GET /health`） | `/health` 中的 `device_count` / `online_count` 仅统计格力空调注册表（3 台），未涵盖其余 12 台多品牌设备 | 保留字段向后兼容；详细全平台健康请使用鉴权接口 `GET /api/system/diagnostics` |
| **KI-03** | **P2** | `app/purifier_schedules.py` | 实机 `06:00` 净水机关机任务偶发 `12.82s` 后仍返回 `unconfirmed` | **T-04 已修复**（OFF 分段回读扩至 +20s 并记录原始观测态），待实机定时复核 |
| **KI-04** | **P2** | `app/water_heater.py` | 服务重启后实机 `/api/water-heater` 显示 MQTT 未自动启动 | **T-03 已修复**（`lifespan` 启动期异步调用 `start_mqtt_if_authorized()`），待重启实机复核 |
| **KI-05** | **P2** | 全项目 49 处（见 `docs/technical-debt.md`） | 仍存在 49 处裸 `except ...: pass` 静默异常与 10 个 `gree_home.*` 历史日志器 | 纳入 **T-06** 逐步补齐 `debug` 日志并切换 `smarthome.*` |
| **KI-06** | **P2** | 5 套定时调度器并存 | `main.ScheduleStore`（`schedules.json`）、`purifier_schedules.py`、`water_heater_schedules.py`、`oven_schedules.py`、`timers.py`（`timers.db`）并存 | 保持数据与 API 兼容，后续统一委托 `DeviceExecutor` |
| **KI-07** | **P3** | `app/static/` | H5 端叠加 6 份 CSS（共 10,771 行），`ui_utils.js` 尚未替代旧脚本中的重复工具函数 | 纳入 **T-07** 渐进收敛 |
| **KI-08** | **P3** | `app/ais_light.py` | 天猫精灵蓝牙灯硬件未绑定/不可达，暂不开放自动化与定时控制 | 等待硬件替换（如米家开关）或真机绑定后再评估 |
| **KI-09** | **P1** | `app/timers.py`、`app/scenes.py` | 普通定时动作调用 `execute_scene`，当前场景管理器只有 `run_scene`；非工作流场景可能执行失败 | 单独核对结果契约与存量任务，获确认后再改执行语义，不补发过期任务 |
| **KI-10** | **P2** | `app/routers/web_auth.py` | 诊断接口调用不存在的 `list_automations()`，异常被捕获，规则数可能误报 0 | 单独用非空规则集回归，核对 `AutomationStore.list_rules()` |

## 二、已修复但尚待实机验证的问题
1. **米家插座自动化控制（BUG-P9-02，Commit `764870f`）**：已修复 `PlugCommand(on=val)` 及 `on`/`electric_power` 回读并通过真实负载契约测试，但尚未在实机触发一次自动化写控制验证。
2. **净水机经 `device_hub` 自动化读写（BUG-P9-01，Commit `764870f`）**：已修复 `metrics` `list` 解析并通过真实负载契约测试，待后续启用夜间关灯关净水规则时实机复核。
3. ~~**萤石摄像头音视频延迟与 90° 横屏全屏（Commits `934fcab`, `a5dcd6a`）**~~：**已于 2026-12-29 完成真实 iPhone 实机验收并销项（T-09）**。
4. ~~**索尼电视开机态电源按钮颜色同步（Commit `70a80e7`）**~~：**已于 2026-12-29 随 T-09 实机验收销项**。

## 三、需要特别注意的高危代码区域
- **测试导入期存储隔离（T-05）**：萤石 Store 在导入时建表，未配置 `EZVIZ_DATA_DIR` 时默认指向旧目录；小米秤也有独立路径。测试必须在导入应用前加载 `tests._env`，用 `python -m unittest tests.test_t05_media` 等包名运行单文件。T-05 已将这些测试路径隔离并增加回归；未改变生产路径或迁移数据。
- **`app/main.py` 兼容导出**：T-02 保留旧导出与格力 `_hook()`；路由测试替换服务请使用 `patch.object(container, ...)`，仅重新赋值 `main` 上的别名不会替换容器中的实例。
- **`app/adapters/gree/ac.py` 的 `_hook()`**：用于无循环导入地兼容旧测试对 `main._serialize` / `main._update_device_state` / `main.identities` 的 monkeypatch，重构测试前切勿移除。
- **所有 SQLite Store（`ezviz_cloud.py` / `automation/store.py` / `timers.py`）**：严禁使用裸 `with sqlite3.connect(...) as conn:`（不关 FD，曾导致 1024 FD 耗尽瘫痪）。
- **`app/hotata.py`（好太太晾衣机）**：严禁在后台高频调用 `status(force=True)`，否则会顶掉官方手机 App 登录态。
- **`app/ailink_kitchen.py`（蒸烤箱）**：`door_open=true` 时禁止远程启动烹饪的安全锁不可绕过。
