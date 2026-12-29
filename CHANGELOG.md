# Changelog

All notable changes to the SmartHome Platform are documented in this file.

## [Unreleased]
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
