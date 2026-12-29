# SmartHome Platform 当前版本与项目状态 (`docs/project-status.md`)

- **更新时间**：2026-12-29
- **当前分支**：`main`（无未合并特性分支，工作区干净）
- **当前生产版本**：`2ab9d21`（已与 `origin/main` 同步）
- **生产部署路径**：`/opt/smarthome`（Systemd 服务 `smarthome.service`，`active`）
- **最近实机运行基线**：
  - 进程 PID：`491955` ｜ FD：`18` ｜ RSS：`93.85 MB` ｜ Threads：`13`
  - `GET /health`：`200 OK`（`18 ms`），`version: 2.2.0`，`adapter_count: 12`，格力空调 `3/3` 在线
  - `GET /api/system/diagnostics`：未鉴权 `401`，鉴权后 `200 OK`（`7 ms`）
  - `GET /api/xiaomi-scale`：`200 OK`（`2 ms` 非阻塞缓存）
  - SQLite 完整性：`automations.db` / `ezviz.db` / `timers.db` 全部 `ok`

## 阶段里程碑总览
| 阶段 | 状态 | 最新提交 | 核心验收情况 |
| :--- | :---: | :---: | :--- |
| **P0–P8 架构升级与文档基建** | ✅ 已完成并上线 | `fd010d6`–`a855835` | 分层目录落地、12 类适配器注册、全量文档补齐 |
| **P9 独立架构审计 + P9-Fix** | ✅ 已完成并上线 | `764870f` | 发现并修复 2 个 P0 实机 Bug（净水机 `metrics`、插座 `on`）+ 3 个 P1 问题；补齐 ASGI 集成测试 |
| **P10 全设备只读实机验收** | ✅ 已完成 | — | 输出全设备验收矩阵，定位 `/health` 口径与净水机 OFF 延迟、热水器 MQTT 停止等问题 |
| **P11 前端 E2E 验收** | ✅ Chrome E2E 通过 / ⏳ 真机待核验 | `2dcdc80` | `scripts/e2e_browser_check.py` 3 视口全过；iPhone Safari/PWA 音视频待真机逐项核验 |
| **P12 可观测性与持续监控** | ✅ 已完成并上线 | `84aee95` | `/api/system/diagnostics` + `scripts/monitor_stability.py` 上线（待按需挂接定时采样） |
| **P13 生产路径标准化迁移** | ✅ 已完成并上线 | `2ab9d21` | `/opt/smarthome` + `smarthome.service` 严格单实例运行，旧目录保留冷备 |

## 测试覆盖率与门禁现状
- **自动化测试总数**：**267 / 267 通过**（46 个测试文件，运行耗时 ~9.0s）。
- **实测代码行覆盖率**：约 **42–44%**（P9 审计基线 41.5% + 新增 P9-Fix/P12 集成测试）。
- **主要盲区**：`app/dreame.py`、`app/ais_light.py`、`app/routers/scenes_alerts.py`、`app/routers/tv.py` 等仍缺自动化测试；真实 iPhone Safari 音视频/横屏全屏需人工真机验收。
- **发布前强制检查清单**：
  1. `cd /opt/smarthome && sudo .venv/bin/python -m unittest discover -s tests`（100% 通过）
  2. `sudo -u gree-home /opt/smarthome/.venv/bin/python /opt/smarthome/scripts/health_check.py`（HTTP + SQLite 全 `ok`）
  3. 改动前端 JS/CSS 时额外执行 `sudo /opt/smarthome/.venv/bin/python /opt/smarthome/scripts/e2e_browser_check.py`
