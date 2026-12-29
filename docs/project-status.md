# SmartHome Platform 当前版本与项目状态 (`docs/project-status.md`)

- **更新时间**：2026-12-29
- **集成分支**：`main`。T-05 已提交 `0928a75`；T-02 由 `codex/t02-router-di` 交付，应用版本不变。
- **生产版本记录**：以下为 P13（`2ab9d21`）实机基线；不能由 Git HEAD 推断服务已加载后续提交。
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
| **P11 前端 E2E 验收** | ✅ 已完成 | `2dcdc80` | `scripts/e2e_browser_check.py` 3 视口全过 + 2026-12-29 真实 iPhone Safari/PWA 实机验收已销项 |
| **P12 可观测性与持续监控** | ✅ 已完成并上线 | `84aee95` | `/api/system/diagnostics` + `scripts/monitor_stability.py` 上线（待按需挂接定时采样） |
| **P13 生产路径标准化迁移** | ✅ 已完成并上线 | `2ab9d21` | `/opt/smarthome` + `smarthome.service` 严格单实例运行，旧目录保留冷备 |

## 测试覆盖率与门禁现状
- **T-02 路由解耦**：以 `0928a75` 为基线，9 个路由模块独立导入不加载 `app.main`。服务由入口装配，请求、告警、自动化和定时共用同一个容器。保留兼容导出与浴霸模式锁；未切换设备执行器（T-01）。
- **T-02 验收**：隔离网络、临时数据目录，Python 3.14.4 全量 **312/312**（新增 8 项），Node 22 **69/69**。153 个 FastAPI 路由的顺序、方法、名称和依赖与基线一致，完整 OpenAPI（132 条路径）摘要一致。未验证真实设备或线上进程。
- **并行变更复核**：另在断网临时目录对服务器 `main` 快照 `2f0c825`（含摄像头 T-07.1/7.2）试套 T-02 补丁，无冲突；上述两套全量回归与接口摘要再次通过，未更改 `main`。
- **复验与交接**：`python -m unittest tests.test_router_registration tests.test_t02_router_contracts`，再跑全量。发布前先核对并行工作与下方门禁；不涉及数据迁移，回退时以合并前 `ff2f8cb` 为基线，通过反向提交撤销本次合并。既有定时场景与诊断问题见 KI-09、KI-10。
- **T-05 回归**：基于 `2371ed5`，含 T-03/T-04 的 4 项测试和 T-05 新增的 33 项。Python 3.14.4 全量 **304/304**，Node 22 全量 **69/69**。仅测试与文档改动，回归不向真实设备发送控制指令。
- **验证范围**：在断网工作树通过真实 ASGI 路由、临时 SQLite 和模拟外部传输，命中定时 15/15、场景告警 7/7、电视 6/6、媒体健康 32/32 个路由处理函数；追觅和小米秤覆盖到驱动契约。处理函数命中不等于行或分支全覆盖，本次未重新计算项目行覆盖率。
- **复验**：`python -m unittest discover -s tests -p 'test_t05*.py'`；全量见下，另跑 `node --test tests/*.cjs`。Node 测试补齐 VM 的浏览器全局对象和事件注册，未修改业务脚本与断言。
- **主要盲区**：设备云端、BLE、ADB 和实际音视频未实机验证；`app/ais_light.py` 仍待跟进。T-09 的 iPhone 验收已单独销项。
- **发布前强制检查清单**：
  1. `cd /opt/smarthome && sudo .venv/bin/python -m unittest discover -s tests`（100% 通过）
  2. `sudo -u gree-home /opt/smarthome/.venv/bin/python /opt/smarthome/scripts/health_check.py`（HTTP + SQLite 全 `ok`）
  3. 改动前端 JS/CSS 时额外执行 `sudo /opt/smarthome/.venv/bin/python /opt/smarthome/scripts/e2e_browser_check.py`
