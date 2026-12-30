# SmartHome Platform 双智能体任务看板 (`docs/task-board.md`)

**SCENE-01 · 智能场景归属与恢复可靠性**（Codex，2026-12-30）：1–5 已完成候选研发与隔离验证；6 已授权发布及单条规则修复，实机由用户验收。基线 `362f3a5`，分支 `codex/scene-ownership`。[范围、风险和门禁](scene-ownership.md)。

PC-15 全平台实时同步（2026-12-30） · 基线 `a542cfc`，工作区分支 `codex/pc-15-realtime`。开发及隔离回归完成，已获准合并、推送与上线；发布结果以生产 `main`、GitHub 及发布验收记录为准。[刷新矩阵、协议、验证与回滚](pc/15-realtime.md)。Linux Python 466、Node 104 通过，隔离 Chrome 已覆盖双页面、100 次切页和重启恢复；上述测试不含生产反代、真实设备操作及媒体播放。

## 2026-12-30 · PC-10～13 发布复核

发布分支 codex/pc13-release-safety 在 e37ee5d 上补充关断保护、遮蔽和延期授权防护，断网 Linux Python 446、Node 87 通过。以下为开发阶段基线；发布状态以生产 HEAD 与服务核验为准。

|任务|状态|验收入口|
|---|---|---|
|PC-10 功能与反馈|隔离通过|[设备矩阵](pc/10-feature-completion.md)|
|PC-11 资源管理|隔离通过|[台账](pc/11-device-management.md)|
|PC-12 数据中心|隔离通过|[计算口径](pc/12-data-analytics.md)|
|PC-13 权限与审计|隔离通过，独立复审及针对性修正已完成|[权限与追踪](pc/13-rbac-audit.md)|

PC-09、PC-14、ThingsPanel 不在本轮。请按 [交接与发布门禁](pc/acceptance-report.md) 核对基线，未获得明确授权不得推送、迁移或发布。

> 本看板供 **Codex** 与 **Antigravity** 协同认领任务，避免重复开发或并行修改同一核心文件。

## 一、待开发 / 待治理任务队列

| 优先级 | 任务编号 | 任务描述 | 涉及模块 | 建议负责人 | 状态 |
| :---: | :---: | :--- | :--- | :---: | :---: |
| **P1** | **T-01** | **统一执行器真实接管 `device_hub.py`**：消除 `device_hub.py` 与 `app/adapters/platform.py` 的 400 行重复分发逻辑，让 `automation_engine` 与 `timer_center` 真正经由 `container.device_executor` 执行并触发 `EventBus` | `app/automation/device_hub.py`、`app/adapters/platform.py`、`app/domain/executor.py` | **Codex** | ✅ T-01 交付（Python 335/335，Node 69/69） |
| **P1** | **T-02** | **9 个 Router 解除对 `app.main` 的反向依赖**：直接使用 `core.auth` 与 `core.container`，保留入口兼容导出 | `app/routers/`、`app/main.py`、`app/core/container.py`、`app/legacy_schedules.py`、编排调用与测试 | **Codex** | ✅ 已上线 `f66b486`（Python 312/312，Node 69/69） |
| **P1** | **T-03** | **排查华为燃气热水器重启后 MQTT `connection_state=stopped` 问题**：已新增 `start_mqtt_if_authorized()` 并在 `lifespan` 异步启动 + 停服关闭 | `app/water_heater.py`、`app/main.py` | **Antigravity** | ✅ 已完成（T-01 重启日志确认 MQTT 已连接） |
| **P1** | **T-04** | **优化净水机定时关机（OFF）云端延迟确认**：已扩展 OFF 分段回读窗口 `(3,4,6,7)s` 并记录原始回读状态，单测通过 | `app/purifier_schedules.py` | **Antigravity** | ✅ 已完成（待次日 06:00 实机观察） |
| **P2** | **T-05** | **ASGI 集成与驱动契约测试**：定时中心、场景告警、电视、媒体健康、追觅、小米秤；新增 33 项，含导入期存储隔离回归 | `tests/` | **Codex** | ✅ 已完成（Python 304/304，Node 69/69） |
| **P2** | **T-06** | **治理 53 处仅 pass 的异常处理与 9 个历史日志器**：按模块补齐 `logger.debug(...)` 并统一使用 `app.core.logging.get_logger()` | `app/*.py`、`app/routers/*.py` | **Codex** | ✅ 已完成（静态检查与脱敏回归通过） |
| **P2** | **T-07** | **前端复用 `window.SmartHomeUI`**：5 个核心前端模块（`automations`/`timers_v2`/`ezviz_center`/`scenes_alerts`/`home_dashboard`）已统一委托 `window.SmartHomeUI.escHtml` | `app/static/` | **Antigravity** | ✅ JS 收敛完成（CSS 保持零视觉回归） |
| **P2** | **T-08** | **配置 `scripts/monitor_stability.py --once` 定时采样**：已部署 `smarthome-monitor.timer`（每 5 分钟采样写入 `data/stability_metrics.jsonl`） | `/etc/systemd/system/smarthome-monitor.*` | **Antigravity** | ✅ 已完成并生效 |
| **P3** | **T-09** | **真实 iPhone Safari / PWA 人工实机验收**：按 `docs/p11-iphone-acceptance-checklist.md` 核验摄像头音视频、90° 全屏与电视开机同步 | 人工实机 | **用户 + Antigravity** | ✅ 已完成（2026-12-29 实机销项） |
| **P3** | **T-10** | **观察 7 天稳定后清理冷备旧目录 `/opt/gree-ac-control` 与旧 `gree-ac-control.service`** | 生产运维 | **用户确认后执行** | 等待观察 |
| **P1** | **T-11** | 定时、工作流、自动化场景调用与结果判定 | 场景与调度 | **Codex** | ✅ 已完成（隔离回归通过） |
| **P1** | **T-12** | 自动化诊断计数、平台缓存健康指标 | 诊断与告警 | **Codex** | ✅ 已完成（隔离回归通过） |
| **P2** | **T-13** | KI-06 / TD-05：定时任务统一调度、执行与事件，保留存储及 API | 调度与设备适配 | **Codex** | ✅ 已完成，纳入 main 发布 |
| **P2** | **T-18** | **前端 H5 CSS 专项治理、全站 UI 一致性与设计规范体系**（Tokens/Z-index 统一、`h5_layout.css` 提取、`!important` 降债、9 页视觉回归基线与 `docs/frontend-design-system.md`） | `app/static/`、`docs/frontend-design-system.md`、`AGENTS.md` | **Antigravity** | ✅ T-18.1~T-18.4 已完成（T-07.2/T-07.3 待真机复核，稳定性持续追踪） |
| **P0** | **T-14** | 净水机加热时段退出保护、指令审计、状态语义及告警 | 净水机、调度、前端 | **Codex** | ✅ 已完成，纳入 main 发布 |

## 二、当前任务与交接
- PC-03～08：Codex，codex/pc-03-08-workspace，基线 c170c7d。[21 个菜单及详情与编辑页](pc/03-08-migration.md)已完成离线回归，未发布。待确认云端授权、真实媒体、设备操作及实机 PWA。场景和房间按已有后端能力交付。
- PC-00～02：Codex，[审查](pc/00-audit.md)、独立桌面壳与[概览](pc/01-02-review.md)已随 c170c7d 发布。H5/PWA 由 Antigravity 维护，保留 /desktop。
- T-14：Codex，`codex/t14-purifier-safety`，基线 `f1e6f75`。2026-12-29 断网专项 90、Python 386、Node 73 通过。与 T-18.1 合并回归通过，发布前未发现运行中的旧加热时段；后续待自然触发验证，见 [交接](handover.md#t-14-净水机控制安全及审计)。
- T-13：Codex，`codex/t13-unified-scheduler`，基于 `093406f`。2026-12-29 获准发布；定向 101、Python 全量 364、Node 69 通过，未操作真实设备。见 [项目状态](project-status.md#测试覆盖率与门禁现状)。
- T-11 / T-12 / T-06：Codex，`codex/t11-t12-t06`，基于 T-01 正式提交 `3ed94a9`。Python 351/351、Node 69/69。仅断网模拟场景，不补发旧任务；验收和回退见 [项目状态](project-status.md#测试覆盖率与门禁现状)。
- T-01：Codex，`codex/t01-device-executor`，基于 `f66b486`；自动化、单步定时和工作流设备动作已完成隔离回归。2026-12-29 已上线 `3ed94a9`；设备写操作未实机验收。复验、交接及回退说明见 [项目状态](project-status.md#测试覆盖率与门禁现状)。
