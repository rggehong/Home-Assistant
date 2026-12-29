# SmartHome Platform 已知问题、技术债务与遗留限制 (`docs/known-issues.md`)

## PC-10～13 待上线前确认（2026-12-30）

- 媒体未接实机。混音回放必须同时有回放与音频权限；已交付的厂商签名 URL 不能靠注销主动撤销。真实摄像头、加热、蒸烤箱防护、电视冷启动及厂商授权需另行确认。
- 当前平台没有新增厂商协议、实体解绑或任意 MQTT/HTTP 注册能力。专属旧计划仍限原家庭身份维护；具名用户入口为 /admin。不能借聚合浏览跨越设备范围。
- 审计和遥测为本地观测，设备自主、厂商侧动作及历史缺失不可据此推断；详见 [PC 验收边界](pc/acceptance-report.md)。

**PC-03～08（未发布）**：[验收范围](pc/03-08-migration.md)。无自定义场景和房间写接口、全量告警历史与统一手工指令流水。录像 HLS 跨域和有效期、云授权、设备回读及真实 PWA 待单独授权验收。诊断数据仅表明摘要能否读取，并非 SQLite 完整性检测。

> 本清单如实记录 T-11 / T-12 / T-06 及此前版本中**尚未彻底解决的 Bug、暂未实机验证的修复及架构遗留债务**，严禁掩盖或将未实机验证项标为完全正常。

## 一、尚未彻底解决的问题（Active Issues）

- PC 原型（独立分支，未上线）：旧控制台与 H5 分别提供部分入口；家庭会话不等于分级管理权限。平台状态是缓存，不代表即时探测；尚无统一历史在线率与告警流水。详见[桌面交接](pc/01-02-review.md)。

| 编号 | 级别 | 模块与位置 | 现象与根因 | 当前状态与建议处理 |
| :--- | :---: | :--- | :--- | :--- |
| **KI-01** | **P1** | `app/automation/device_hub.py`、`app/adapters/platform.py` | T-01 已让自动化与定时设备动作经 `DeviceExecutor` / `EventBus`，手动控制与场景不在本次范围 | 隔离回归通过，待授权实机验证 |
| **T-14** | **P0** | 净水机旧时段暂停/删除后加热未关 | T-14 已修复并纳入 main 发布。历史控制归属无法反推，外部 App 操作与实际加热电流不可直接观测；待自然触发验证。 |
| **KI-03** | **P2** | `app/purifier_schedules.py` | 实机 `06:00` 净水机关机任务偶发 `12.82s` 后仍返回 `unconfirmed` | **T-04 已修复**（OFF 分段回读扩至 +20s 并记录原始观测态），待实机定时复核 |
| **KI-04** | **P2** | `app/water_heater.py` | 服务重启后实机 `/api/water-heater` 显示 MQTT 未自动启动 | **T-03 已修复**（`lifespan` 启动期异步调用 `start_mqtt_if_authorized()`），2026-12-29 T-01 上线后已确认启动连接，不代表持续在线 |
| **KI-06** | **P2** | 5 套定时调度器并存 | `main.ScheduleStore`（`schedules.json`）、`purifier_schedules.py`、`water_heater_schedules.py`、`oven_schedules.py`、`timers.py`（`timers.db`）并存 | T-13：统一生命周期与执行器，保留原数据与 API；待实机观察（仍要求单进程） |
| **KI-07** | **P3** | `app/static/` | H5 端叠加 6 份 CSS（共 10,771 行），`ui_utils.js` 尚未替代旧脚本中的重复工具函数 | 纳入 **T-07** 渐进收敛 |
| **KI-08** | **P3** | `app/ais_light.py` | 天猫精灵蓝牙灯硬件未绑定/不可达，暂不开放自动化与定时控制 | 等待硬件替换（如米家开关）或真机绑定后再评估 |

### 本次销项（隔离回归，真实设备操作仍待授权）
- **KI-09 / T-11**：普通定时改用 `run_scene`；普通定时、工作流和自动化均检查场景的成功、失败、跳过计数。部分失败不再报成功，等待节点不计为动作成功。
- **KI-02、KI-10 / T-12**：顶层计数仍为 AC，新增 `platform` 汇总（未知不等于离线）。诊断只读查询规则总数和启用数，数据库不可用时为 null。
- **KI-05 / T-06**：按发布基线 AST 实测 53 处仅 pass 异常处理、9 处旧日志器，已处理并增加回归检查。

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
