# Changelog

## SCENE-01（2026-12-30）

- 统一按通道/属性核验场景归属、手动接管和退出；遮蔽需独立回读，未知不当关闭。PC/H5 增加结束策略、跨端保真、冲突校验及执行详情。[审计与发布条件](docs/scene-ownership.md)。

## 未发布 · PC-10～13（2026-12-30）

- 补齐 PC 设备控制、表格、执行反馈、视频及编排交互；新建设备台账、房间、品牌分类与受限接入。
- 新增被动遥测、历史/能耗/运行分析、离线保留工具；用户、角色、范围、会话和统一审计，兼容原家庭身份。管理库 v11→v12→v13，不在启动时迁移。
- 仅隔离验收；详见 [验收记录](docs/pc/acceptance-report.md)。

## 未发布 — PC-03～08

独立桌面业务工作区、设备分类与控制、规则与调度、视频、告警、诊断及分析；管理站业务导航不再跳转 /desktop。新增鉴权只读连接快照，诊断补进程 CPU 平均值。无协议或数据库迁移。[功能边界、截图及回退](docs/pc/03-08-migration.md)。

## 2026-12-29 — PC-00～02（c170c7d）

独立 /admin、桌面优先入口及手动切换、设备搜索和自动化概览；新增只读 GET /api/automations/activity。原入口及控制协议保留。[验收与回退](docs/pc/01-02-review.md)。

All notable changes to the SmartHome Platform are documented in this file.

## 2026-12-29 — T-14（与 T-18.1 一并发布）
- 净水机加热时段暂停/删除可明确选择是否立即关闭；保留独立到期保护，防重复下发和过期补开。
- 区分整机电源和允许加热；补充命令来源、厂商受理、前后回读、异常开关变化与未确认告警。

## 2026-12-29 — T-13
- Coordinate five independent scheduling lanes; route legacy jobs through the shared executor and event bus without migrating data or changing API contracts.
- Recheck queued starts, preserve concurrent edits, and isolate result persistence failures. Keep driver safeguards and staged heating readback. Add 13 offline regressions.

## 2026-12-29 — T-11, T-12, T-06
- Dispatch scheduled scenes via run_scene. Check actual outcomes in timers, resumed workflows and automations. Do not count a delay or an acknowledgement as a confirmed device operation.
- Keep legacy AC totals, expose cached platform reachability (including unknown), and calculate total/enabled rules via read-only SQLite. No new polling.
- Replace 53 silent exception handlers and nine legacy loggers; redact credentials after formatting. Add 16 regression tests. No schema migration.

## 2026-12-29 — T-01
### Unified automation and timer dispatch (T-01)
- Route rule, timer and workflow device actions through the container's DeviceExecutor and publish one final result via EventBus. Reuse registered adapter snapshots for rule evaluation.
- Keep timer restrictions and privacy guards, respect zero retries, and distinguish command acceptance from matching feedback. No schema migration or manual API change.
- Add 23 isolated execution and regression tests. No live device writes were performed during validation.

## 2026-12-29 — T-02 (main `f66b486`)
### Router dependencies (T-02)
- Decoupled all nine router modules from the application entrypoint. Requests and background workers share the existing container; legacy entrypoint exports and API contracts are preserved.
- Added eight offline checks covering import isolation, route guards, compatibility exports, sessions, skill secrets, origin checks, manual automation runs and worker wiring.

### Tests (T-05)
- Added 33 offline tests for timers, scenes and alerts, Sony TV, camera and scale APIs, Dreame and Xiaomi driver contracts, and import-time data isolation.
- Isolated vendor stores before application import and restored browser globals in three Node VM fixtures. No production code changes.

## [2.2.0] - 2026-12-29
### Architecture & Governance (P0–P2)
- Added `app/core/` infrastructure layer (`config.py` with `SMARTHOME_*` / `GREE_*` dual-env compatibility, `errors.py`, `logging.py` with automatic secret scrubbing).
- Added `app/domain/` unified device domain model (`UnifiedDevice`, `DeviceStateSnapshot`, `ActionResult`, `BaseDeviceAdapter`, `DeviceExecutor`, and internal `EventBus`).
- Added `AGENTS.md`, `pyproject.toml`, `docs/architecture.md`, `docs/device-integration.md`, `docs/deployment.md`, and `docs/technical-debt.md`.

### Audit & Stability Fixes
- **AUD-01**: Aligned `device_hub.py` purifier readback with `purifier_schedules.py` (`force=True` nested `control.heating` check).
- **AUD-02**: Added `finalize_stale_running_executions()` on automation engine startup recovery.
- **AUD-03**: Fixed 5 unescaped `.innerHTML` DOM XSS vectors in `ezviz_center.js`.
- Fixed `EzvizStore._connect()` SQLite file descriptor leak (preventing 1024 FD exhaustion).
- Fixed purifier schedule nested `control.heating` readback and `18:30` contiguous window collision.

### Features
- **Life-Oriented Automation Semantics**: Unified semantic dictionary (`app/automation/semantics.py`), 12 life categories, 5-step everyday editor, deterministic natural-language preview, humanized diagnostics, and 7 opt-in life templates.
- **Ezviz Smart Camera Hybrid Center**: Local LAN 2.5K/Sub MJPEG + ultra-low-latency MP3 audio (~350ms TTFB, <5ms warm mute reuse), landscape immersive fullscreen (90deg iOS rotation + floating PTZ), Open Platform cloud controls (PTZ watchdog, presets, privacy mask, defence, indicator light, alarms), and automation integration.

## [2.1.0] - 2026-12-27
- Multi-time-window automations, 5-tier conflict detection & reversible smart merge.
- Timer Center V2.0 with cross-device visual workflow orchestration and persistent checkpoints.
- Global minimalist Design System & mobile navigation/AC/TV UX upgrades.

## [2.2.0] - 2026-12-29 (Architecture Upgrade P1–P7)
### Added
- **P1**: `app/core/` (`config.py`, `errors.py`, `logging.py`), `AGENTS.md`, `pyproject.toml`, and core `docs/`.
- **P2**: `app/domain/` (`UnifiedDevice`, `DeviceStateSnapshot`, `BaseDeviceAdapter`, `AdapterRegistry`, `DeviceExecutor`, `EventBus`).
- **P3**: Extracted Gree AC protocol/registry into `app/adapters/gree/ac.py`, unified auth/CSRF into `app/core/auth.py`, and introduced `app/core/container.py` (`AppContainer`).
- **P4**: Registered all 12 brand adapters in `app/adapters/platform.py` + `GreeACAdapter`, wired `DeviceExecutor`, and enriched `GET /health` with adapter diagnostics.
- **P5**: Added shared `app/static/ui_utils.js` (`window.SmartHomeUI`), removed legacy Gree meta description in `index.html`, and added automated frontend syntax & asset gate tests.
- **P6**: Added `config.example.env`, read-only `scripts/health_check.py` (HTTP + SQLite integrity check), `docs/api-standard.md`, and `docs/testing.md`.
- **P7**: Replaced silent exceptions in `app/main.py` with debug logs, completed `docs/coding-standard.md`, `docs/device-capabilities.md`, `docs/automation-engine.md`, and updated `docs/technical-debt.md`.

## [2.3.0] - 2026-12-29 (P9–P13 Audit, Production Migration & Camera UI/UX Redesign)
### Added
- **T-07.1 (`b94b585`)**: Commercial-grade mobile UI/UX redesign for Ezviz camera center (`app/static/ezviz_center.js`, `ezviz_center.css`, `h5.html`) — 100% Lucide-style SVG icons (zero Emoji), unified top switcher, translucent auto-hiding player controls, circular PTZ dial, collapsible landscape PTZ overlay, and iOS-style More Settings bottom sheet.
- **P11–P13 (`2dcdc80`, `84aee95`, `2ab9d21`)**: Headless Chrome CDP E2E suite (`scripts/e2e_browser_check.py`), authenticated `GET /api/system/diagnostics`, 5-minute stability monitor (`smarthome-monitor.timer`), and zero-conflict production migration to `/opt/smarthome` + `smarthome.service`.
- **Dual-Agent Handover (`8f0d2a7`)**: Added 8 shared handover/collaboration docs in `docs/` and updated `AGENTS.md` for Codex + Antigravity collaboration.

### Fixed
- **P9-Fix (`764870f`)**: Fixed P0 purifier list `metrics` parsing and P0 Mijia plug `on`/`electric_power` fields in `device_hub.py` & `platform.py`; unified `SMARTHOME_*` env fallback across 17 modules; made `GET /api/xiaomi-scale` non-blocking (`2ms` cached).
- **T-03 / T-04 (`9a0096a`)**: Auto-start Huawei water heater MQTT push subscription on service startup and extended purifier scheduled OFF staged `force=True` readback window.
- **T-07 / T-09 (`a62247f`, `2371ed5`)**: Consolidated frontend `esc()` helpers onto `window.SmartHomeUI.escHtml` and closed real iPhone Safari/PWA acceptance checklist.
