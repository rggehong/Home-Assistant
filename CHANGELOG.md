# Changelog

All notable changes to the SmartHome Platform are documented in this file.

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
