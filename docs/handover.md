# SmartHome Platform 全量开发交接记录 (`docs/handover.md`)

2026-12-30 · [SCENE-01 交接与回滚](scene-ownership.md)：`codex/scene-ownership` 基于 `362f3a5`，已获授权合并、推送、重启及单规则修复。发布结果以线上版本、加密备份和回读记录为准，见第 6 节。不恢复历史遮蔽、不裸放开退出、不自动实测。

PC-15 全平台实时同步（2026-12-30） · 基线 `a542cfc`，工作区分支 `codex/pc-15-realtime`。开发及隔离回归完成，已获准合并、推送与上线；发布结果以生产 `main`、GitHub 及发布验收记录为准。[刷新矩阵、协议、验证与回滚](pc/15-realtime.md)。Linux Python 466、Node 104 通过，隔离 Chrome 已覆盖双页面、100 次切页和重启恢复；上述测试不含生产反代、真实设备操作及媒体播放。

2026-12-29 · PC-03～08 的接手入口：[分支、逐页来源、验证、发布和回退](pc/03-08-migration.md)。生产仍在 PC-02（c170c7d），未提交上线申请。保持 H5/PWA 与 /desktop 兼容，不跨分支覆盖 Antigravity 的工作。

> **交接基线**：分支 `main`、生产 Commit `2ab9d21`（已与 `origin/main` 同步）、生产目录 `/opt/smarthome`、运行服务 `smarthome.service`、267/267 自动化测试通过。

---

## 一、Antigravity 接手以来完成的核心工作里程碑（关联 Git Commit）

### 1. 格力客厅空调专项与首页/电视 UI 优化
- `2ba1723` → `15f3931` → `79eda87` → `16f3931`/`16f3931`（`16f36aa`）：基于 KFR-72LW 官方说明书完成只读报文比对，硬件验证电辅热三态字段 `AssHt`（`0=关 / 1=开 / 2=自动`），落地 KFR-72LW 模式约束（自动禁调温度、除湿强制低风、静音强劲互斥、电辅热仅限制热）及前端三态选择器与诊断徽标。
- `e678501`：首页全设备卡片关键运行参数摘要优化（净水机增加真实水温、空调室温、插座区分 0W 与不可获取等）。
- `70a80e7`：修复索尼电视遥控器电源按钮状态颜色同步缺陷并优化移动端布局间距。

### 2. 定时任务中心 V2.0 与可视化跨设备工作流
- `e7663ed` → `602c27a` → `6b61300`：新建 `app/timers.py` + `app/timer_workflow.py`（SQLite `timers.db`）及 `app/routers/timers.py`、`app/static/timers_v2.js`，支持多设备、多动作、顺序/并行、延时、状态等待与条件分支的可视化编排，并修复编辑节点时页面回弹顶部问题。

### 3. 自动化规则系统 V2.0（多时段、冲突检测、生活化语义）
- `4bba156` → `0994ac3` → `c5aa492`：升级 `app/automation/`，新增多生效时间段（含跨午夜与左闭右开 `[start, end)` 计算）、5 级规则关系与冲突检测、安全合并预览/可逆回滚，修复写请求缺失 `Content-Type: application/json` 导致的 `[object Object]` 报错。
- `41ad352`：建立统一生活化语义字典（`app/automation/semantics.py`）、5 步日常场景编辑器、确定性自然语言预览与人性化诊断提示。

### 4. 萤石云摄像头混合架构与稳定性攻坚
- `9992cd7` → `4a50ffa` → `7a81dfd` → `1948976` → `934fcab` → `a5dcd6a`：集成萤石开放平台（`app/ezviz_cloud.py`，SQLite `ezviz.db`）+ 本地 LAN 2.5K/子码流 MJPEG + 独立低延迟 `live.mp3` 音频流（首帧优化 ~80%、热静音复用 `<5ms`）、云台 3s watchdog、预置点、隐私遮蔽强制后端拦截、横屏 90° 沉浸全屏与自动旋转恢复。
- `04b317d`：**严重生产事故修复**——修复 `EzvizStore._connect()` SQLite 连接未关闭导致的 1024 FD 耗尽，改为 `@contextmanager` + `finally: conn.close()`，线上 FD 稳定在 18–20。

### 5. 自动化与净水机可靠性专项修复
- `94ae62c`：修复延时任务完成后 `automation_executions` 状态未收口及 `success_rate` 统计偏低，为浴霸热水联动开启 `claim_ownership: true`。
- `c0e49fa`：修复 `engine.py` `_run_exit_condition()`，支持无条件退出动作（`require_ownership: false`，解决关灯后关闭摄像头隐私遮蔽未触发问题）。
- `17830e4` & `fd11456`：修复净水机嵌套 `status["control"]["heating"]` 回读与 `force=True` 绕过缓存校验，解决 18:30 衔接关/开碰撞（AUD-01），启动自动收口异常 `running` 执行记录（AUD-02），补齐 `ezviz_center.js` 5 处 XSS 转义（AUD-03）。

### 6. P0–P8 架构升级与技术债务治理
- `fd010d6`（P1）：新增 `app/core/`（`config.py` 双名配置、`errors.py`、`logging.py` 密钥脱敏）、`AGENTS.md`、`pyproject.toml`、`CHANGELOG.md` 与基础文档。
- `e213c5d`（P2）：新增 `app/domain/`（`UnifiedDevice`、`DeviceStateSnapshot`、`BaseDeviceAdapter`、`AdapterRegistry`、`DeviceExecutor`、`EventBus`）。
- `05ea735`（P3）：格力空调协议/注册表从 `app/main.py` 抽离至 `app/adapters/gree/ac.py`；鉴权/CSRF 抽离至 `app/core/auth.py`；新增 `app/core/container.py`；`app/main.py` 从 1,179 行精简至 544 行（100% 保留兼容 re-export）。
- `25aa577`（P4）：新增 `app/adapters/platform.py`，全平台 12 类品牌全部封装为 `BaseDeviceAdapter` 并注册进 `container.adapter_registry`。
- `4834f93`（P5）：新增共享前端工具 `app/static/ui_utils.js`（`window.SmartHomeUI`），去除 `index.html` 旧品牌描述，新增前端语法/资产门禁测试。
- `bc61649`（P6）：新增 `config.example.env`、只读健康脚本 `scripts/health_check.py`、`docs/api-standard.md` 与 `docs/testing.md`。
- `a855835`（P7）：清理 `app/main.py` 静默异常并补齐 `docs/coding-standard.md`、`device-capabilities.md`、`automation-engine.md`。

### 7. P9–P13 独立质量审计、关键修复与生产标准化迁移
- `764870f`（P9-Fix）：独立审计发现并修复 **2 个 P0 实机必崩 Bug**（`device_hub.py` 净水机 `metrics` `list` 当 `dict` 报错；`device_hub.py` 与 `platform.py` 米家插座误用 `PlugCommand(power=)` 替代真实 `on` 字段）、**17 个模块补齐 `SMARTHOME_*` 回退**、`/api/xiaomi-scale` 改为默认 `scan_seconds=0` 毫秒级缓存返回（由 >8s 超时降至 2ms），并新增零依赖 FastAPI ASGI 集成测试。
- `2dcdc80`（P11）：新增 `scripts/e2e_browser_check.py`（Headless Chrome CDP 端到端验收，3 视口全过）与 `docs/p11-iphone-acceptance-checklist.md`。
- `84aee95`（P12）：新增鉴权诊断接口 `GET /api/system/diagnostics`、增强 `/health`（`version`/`uptime_seconds`）、新增持续监控脚本 `scripts/monitor_stability.py`。
- `2ab9d21`（P13）：完成生产目录 `/opt/gree-ac-control` → `/opt/smarthome`、独立重建 `.venv`、停用 `gree-ac-control.service` 并切换至单实例 `smarthome.service`。

---

## 二、核心业务逻辑交接（统一架构迁移进度）

| 核心模块 | 当前实现位置 | 是否已迁入统一架构 | 关键注意事项 |
| :--- | :--- | :---: | :--- |
| **统一设备模型 & 适配器** | `app/domain/`、`app/adapters/gree/ac.py`、`app/adapters/platform.py` | ✅ 已建成并注册 12 类 | 目前处于“已注册但业务路由未切换调用”状态 |
| **设备能力注册 & 生活语义** | `app/automation/capabilities.py`、`app/automation/semantics.py` | ✅ 单一真相源 | 新增设备能力必须在此同步注册，勿写死在前端 |
| **DeviceExecutor / EventBus** | `app/domain/executor.py`、`app/domain/events.py` | ⚠️ 待业务接入 | `device_hub.py` 提供了 `execute_via_domain_executor` 桥接，但尚未替代旧 `if/elif` |
| **智能场景 & 自动化引擎** | `app/scenes.py`、`app/automation/engine.py` | ⚠️ 仍调用 `device_hub` / `main` | 生产运行稳定（`night_bath_zero_cold` 97.3% 成功率），切勿破坏现有规则语义 |
| **定时任务调度器** | `app/timers.py`（V2）+ 4 套旧定时（`main.ScheduleStore` / `purifier` / `water_heater` / `oven`） | T-13 分支统一调度与设备执行，五套存储保留 | 均持久化在 `/opt/smarthome/data/`，禁止私自删除旧定时数据 |
| **萤石音视频服务** | `app/ezviz.py`、`app/ezviz_cloud.py`、`app/routers/media_health.py` | ✅ 独立子系统 | 隐私遮蔽开启时后端强制拒流；`ffmpeg` 子进程由 `EzvizController` 托管回收 |
| **消息与告警通知** | `app/alerts.py`、`app/routers/scenes_alerts.py` | ⚠️ 历史实现 | 支持 Webhook 告警推送，后续可接入 `EventBus` |

---

## 三、生产环境与运维交接要点（零密钥）
- **生产目录**：`/opt/smarthome`（冷备目录 `/opt/gree-ac-control` 暂留待观察后清理）
- **Systemd 配置**：`/etc/systemd/system/smarthome.service`（`User=gree-home`，`EnvironmentFile=/opt/smarthome/.env`，`HOME=/var/lib/gree-home`，监听 `0.0.0.0:8765`）
- **SQLite 数据库（均位于 `/opt/smarthome/data/`）**：
  - `automations.db`（300 KB）：自动化规则、执行记录、延时任务、资源归属锁、合并历史
  - `ezviz.db`（68 KB）：萤石预置点、抓拍记录、告警事件、API 调用统计
  - `timers.db`（52 KB）：定时中心 V2 任务、工作流检查点、执行记录
- **环境变量加载**：优先读取 `SMARTHOME_*`，未设置时自动回退 `GREE_*`（见 `config.example.env`）；所有真实密钥仅保存在 `/opt/smarthome/.env`（权限 `0600`）与 `data/` 受保护状态文件中。
- **备份与恢复**：停服或使用 `sqlite3 <db> ".backup <dest>"` 在线热备 `data/*.db` + `data/*.json` + `.env`；恢复后务必 `chown -R gree-home:gree-home /opt/smarthome/data` 并运行 `scripts/health_check.py`。
- **服务重启注意事项**：重启后约需 3–5 秒完成格力空调局域网 UDP 发现与自动化启动恢复；严禁同时启动 `gree-ac-control.service` 与 `smarthome.service`。

## T-14 净水机控制安全及审计

2026-12-29，基于 main `f1e6f75`，分支 `codex/t14-purifier-safety`，提交 `8129641` 与 T-18.1 `4acac37` 纳入 main。排查背景：09:00 旧时段开加热、09:47 暂停不是关闭、12:53 用户手动关；未证明发热元件实际通电。

- 前端 H5/桌面共用净水控制面板。整机 `powerStatus` 独立于加热许可 `heating`，`heater_running` 未验证保持 null，不根据温度推断。定时旧开关动作仍为加热别名。新写入必须是明确目标，拒绝布尔字符串，旧回报不确认。手动入口标注家庭会话/API 及客户端自报页面，不代表具体个人。
- 旧时段首次真实开启前记录原截止点、设备指纹；跨午夜、暂停/删除后独立保留。可选 PUT/DELETE `?stop_heating=true` 仅用于暂停/删除；先看规则结果，再看 `heating_stop.status`，重叠或无归属时跳过。默认不立即写设备。按原结束时间，5 分钟内最多尝试一次，错过只告警；手动接管、其他来源确认控制或检测到关闭后释放。旧版无归属数据不追认，不修改已有规则、原有独立 OFF 或 V2 定时。服务仍须单进程。
- `data/purifier_safety.json` 0600 原子替换；最近 256 条 commands、512 条 history 与 windows 独立。按 command_id 核查 source、关联 ID、method/code、vendor、before/after、result；initial_result 表示延迟确认。中断/不确定不重发；状态查询只追加本地观测，无法覆盖两次采样间的厂商端操作。告警复用现有概览与已配置飞书通道、冷却及检查周期，非实时保证。异常记录不可读时保留文件，禁止新开，手动关仍需通过原设备校验。
- 复验：临时数据断网跑 `python -m unittest tests.test_t14_safety`、全量 unittest 和 `node --test tests/*.cjs`。上线前核对旧时段及当前开关；上线后只读观察自然触发、06:00、回读和真实告警，勿自动复现。回退前先人工确认所有 pending/owned/closing，回退到旧代码会失去独立保护；保留数据，禁止补发。
