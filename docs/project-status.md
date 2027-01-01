# SmartHome Platform 当前版本与项目状态 (`docs/project-status.md`)

2027-01-01 · **Project LOCK（智能门锁、可视猫眼及访客管理 P0–P7）**：洁净室接入星月神 / 优智云家门锁（第 13 类适配器 `kiwiot_smart_lock`），完成 `.mjif` 关键帧解密与媒体代理（P4）、三重门控授权远程开锁与 Face ID WebAuthn + 哈希链审计（P5）、EventBus 离散事件联动与 5 层零开锁红线（P6）及 [完整技术与运维文档](smart-lock/README.md)。全仓库 Python 回归 623/623 通过、20/20 安全故障矩阵通过、隔离 Chrome H5/PC E2E 通过；远程开锁三重门控默认全部关闭，物理门锁远程开锁与真机 iPhone Face ID 按 [P7 验收清单](smart-lock/operations-and-acceptance.md) 受控核验。

2026-12-30 · [SCENE-01 发布交接](scene-ownership.md)：发布基线 main `362f3a5`，已授权备份 v11 并仅修改两项入口保护，目标 v12，以上线回读为准。断网 Linux Python 530、Node 110、9 个隔离浏览器入口通过；无真实设备操作。

PC-15 全平台实时同步（2026-12-30） · 基线 `a542cfc`，工作区分支 `codex/pc-15-realtime`。开发及隔离回归完成，已获准合并、推送与上线；发布结果以生产 `main`、GitHub 及发布验收记录为准。[刷新矩阵、协议、验证与回滚](pc/15-realtime.md)。Linux Python 466、Node 104 通过，隔离 Chrome 已覆盖双页面、100 次切页和重启恢复；上述测试不含生产反代、真实设备操作及媒体播放。

## 2026-12-30 · PC 管理后台研发快照（非生产变更）

发布准备：已授权 PC-10～13，独立复核后的断网回归 Python 446、Node 87 通过。切换以实际 Git、服务、v13 管理库和生产只读验收为准，不能依据本段认定上线。详见 [验收记录](pc/acceptance-report.md)。

原开发阶段实查生产基线 main 1f42fd1；本轮在独立本地检出叠加四个阶段，末支 codex/pc-13-rbac-audit。Python 3.14 隔离回归 443 项通过，Node 87 项通过，Chrome 覆盖 31 个菜单与 4 档桌面视口。生产库未迁移；不表示实机、长期容量、外网登录或厂商授权已验证。完整基线、风险和后续验收见 [报告](pc/acceptance-report.md)。

- **更新时间**：2026-12-29
- **集成分支**：`main`，T-13 发布分支 `codex/t13-unified-scheduler`，基于 T-11/T-12/T-06 `093406f`，应用版本不变。
- **T-02 发布记录（T-01 回退基线）**：2026-12-29 11:10（北京时间），T-02 `c1df1da` 在 `ff2f8cb` 上合并为 `f66b486`，已推送并重启服务（PID 559974）。内外网健康检查均通过，版本 2.2.0、12 个适配器、空调 3/3 在线；H5、桌面页和认证状态 200，未登录访问设备和诊断 401，三个 SQLite 库完整性均正常。未发送设备控制指令。
- **生产部署路径**：`/opt/smarthome`（Systemd 服务 `smarthome.service`，`active`）
- **P13 历史实机基线（`2ab9d21`，非当前进程）**：
  - 进程 PID：`491955` ｜ FD：`18` ｜ RSS：`93.85 MB` ｜ Threads：`13`
  - `GET /health`：`200 OK`（`18 ms`），`version: 2.2.0`，`adapter_count: 12`，格力空调 `3/3` 在线
  - `GET /api/system/diagnostics`：未鉴权 `401`，鉴权后 `200 OK`（`7 ms`）
  - `GET /api/xiaomi-scale`：`200 OK`（`2 ms` 非阻塞缓存）
  - SQLite 完整性：`automations.db` / `ezviz.db` / `timers.db` 全部 `ok`

## 阶段里程碑总览

- **独立分支，尚未上线**：2026-12-29 PC-03～08，codex/pc-03-08-workspace，隔离回归 Python 391、Node 79 通过，Chrome 四档 21 个菜单。见[迁移矩阵及限制](pc/03-08-migration.md)。
- **生产基线**：PC-00～02 已随 main c170c7d 发布，与 GitHub 一致。[初版桌面交接及截图](pc/01-02-review.md)保留其开发时状态。

| 阶段 | 状态 | 最新提交 | 核心验收情况 |
| :--- | :---: | :---: | :--- |
| **P0–P8 架构升级与文档基建** | ✅ 已完成并上线 | `fd010d6`–`a855835` | 分层目录落地、12 类适配器注册、全量文档补齐 |
| **P9 独立架构审计 + P9-Fix** | ✅ 已完成并上线 | `764870f` | 发现并修复 2 个 P0 实机 Bug（净水机 `metrics`、插座 `on`）+ 3 个 P1 问题；补齐 ASGI 集成测试 |
| **P10 全设备只读实机验收** | ✅ 已完成 | — | 输出全设备验收矩阵，定位 `/health` 口径与净水机 OFF 延迟、热水器 MQTT 停止等问题 |
| **P11 前端 E2E 验收** | ✅ 已完成 | `2dcdc80` | `scripts/e2e_browser_check.py` 3 视口全过 + 2026-12-29 真实 iPhone Safari/PWA 实机验收已销项 |
| **P12 可观测性与持续监控** | ✅ 已完成并上线 | `84aee95` | `/api/system/diagnostics` + `scripts/monitor_stability.py` 上线（待按需挂接定时采样） |
| **P13 生产路径标准化迁移** | ✅ 已完成并上线 | `2ab9d21` | `/opt/smarthome` + `smarthome.service` 严格单实例运行，旧目录保留冷备 |

## 测试覆盖率与门禁现状
- **T-14（`8129641`，与 T-18.1 `4acac37` 合并发布）**：基于 T-13 main `f1e6f75`。2026-12-29 单进程隔离工作树、断网临时数据，专项 90/90（含新增 22），Python 386/386、Node 73/73，compileall、6 个 JS 语法和路由依赖检查通过。153 路由、132 个 OpenAPI 路径；净水时段更新/删除增加可选 stop_heating，默认不立即写。未实机写入、未推送告警或验证手机实机。详见 [T-14 交接](handover.md#t-14-净水机控制安全及审计)。
- **T-13 / KI-06 / TD-05**：共享调度入口与执行器，不合并四份 JSON 和 V2 SQLite，不改 API。五通道保留原间隔和错峰延时；设备控制由原适配器/驱动验证。旧任务以内部类型区分，执行器不二次预读或重试，保留驱动内部验证、浴霸锁、待机唤醒、净水机分段回读与炉门保护。V2 与自动化不变。
- **安全边界**：按原时间窗落盘后派发，排队启动再次校时；回读后只写回未变更的任务。已删除的任务不恢复，已发送的指令不可撤回。结果落盘失败记录错误，不阻断同批后续关闭；中断可能留下 running 标记，禁止据此重放。仍只允许单进程，未跨存储去重用户独立创建的规则。
- **T-13 验收**：断网、临时数据，定向 101/101、Python 全量 364/364（新增 13 项）、Node 69/69。编译、JS 语法及 153 条路由与依赖、132 条 OpenAPI 路径指纹均通过。复验 `python -m unittest tests.test_t13_scheduler tests.test_schedule_recovery tests.test_refresh_scheduler` 后跑全量。未实机写入。2026-12-29 获准发布，后续观察自然触发与确认记录，回退仅撤销该批代码并重新过门禁，不恢复历史数据或补发任务。
- **T-11**：三条场景入口统一判定结果。定时/工作流有成功又有失败记 partial_success，自动化有失败即 failed；无成功、全跳过、无效反馈均不算成功。仅跳过部分动作或仅发出指令不确认整场景。保留现有定时跟进策略，不重放已过期任务。
- **T-12**：`/health` 顶层计数仍是 AC（`device_count_scope=ac_registry`），新增 `platform` 注册端点汇总。AC 用发现缓存；其他设备取已有概览及按需状态查询，按摄像头逐台计数，未采样或超过 600 秒记 unknown。并非实时在线保证。鉴权诊断的 `schedulers.automation_rules` 和 `automation_enabled` 为只读计数，失败返回 null。
- **T-06**：53 处静默异常改为按操作与异常类型记录 debug；9 个旧日志器迁至平台日志，格式化后统一脱敏。
- **联合验收**：隔离网络与临时存储，Python **351/351**（新增 16 项）、Node **69/69**，153 条路由及依赖、完整 OpenAPI（132 条路径）与 `3ed94a9` 一致。复验 `python -m unittest tests.test_t11_scenes tests.test_t12_health tests.test_t06_logging` 后跑全量。未进行设备写入验收。无数据库迁移；若需回退，对本次合并提交执行 `git revert -m 1`，经门禁重新发布。

- **T-01 统一设备执行器（2026-12-29 获准发布）**：自动化与定时（含工作流）的设备动作统一走容器执行器及最终结果事件，读状态由同一适配器投影；不改手动路由、场景或旧调度器。详见 [执行约定](automation-engine.md#4-设备执行约定t-01)。
- **T-01 验收**：断网、临时存储、模拟控制器；Python 3.14.4 **335/335**（新增 23 项），Node **69/69**，153 条路由及依赖、完整 OpenAPI（132 条路径）摘要均与基线一致。复验 `python -m unittest tests.test_t01_device_executor` 后跑全量，重点检查离线拦截、单次结果事件、重试、回读与摄像头隐私。未验证云端/实机时序。发布后核对 `main` 与 GitHub 提交号、服务进程、HTTP 及数据库健康状态。无数据迁移；如需回退，对 T-01 合并提交执行 `git revert -m 1` 并按生产门禁重新发布，保留 T-02。
- **T-02 路由解耦**：以 `0928a75` 为基线，9 个路由模块独立导入不加载 `app.main`。服务由入口装配，请求、告警、自动化和定时共用同一个容器。保留兼容导出与浴霸模式锁；未切换设备执行器（T-01）。
- **T-02 验收**：隔离网络、临时数据目录，Python 3.14.4 全量 **312/312**（新增 8 项），Node 22 **69/69**。153 个 FastAPI 路由的顺序、方法、名称和依赖与基线一致，完整 OpenAPI（132 条路径）摘要一致。合并后已验证线上进程，未验证真实设备写操作。
- **并行变更复核**：合并时保留 `ff2f8cb` 上已有的 T-07.1–7.3 摄像头与导航改动，合并树通过上述全量回归与接口检查。
- **复验与交接**：`python -m unittest tests.test_router_registration tests.test_t02_router_contracts`，再跑全量。发布前先核对并行工作与下方门禁；不涉及数据迁移，回退时以合并前 `ff2f8cb` 为基线，通过反向提交撤销本次合并。既有定时场景与诊断问题见 KI-09、KI-10。
- **T-05 回归**：基于 `2371ed5`，含 T-03/T-04 的 4 项测试和 T-05 新增的 33 项。Python 3.14.4 全量 **304/304**，Node 22 全量 **69/69**。仅测试与文档改动，回归不向真实设备发送控制指令。
- **验证范围**：在断网工作树通过真实 ASGI 路由、临时 SQLite 和模拟外部传输，命中定时 15/15、场景告警 7/7、电视 6/6、媒体健康 32/32 个路由处理函数；追觅和小米秤覆盖到驱动契约。处理函数命中不等于行或分支全覆盖，本次未重新计算项目行覆盖率。
- **复验**：`python -m unittest discover -s tests -p 'test_t05*.py'`；全量见下，另跑 `node --test tests/*.cjs`。Node 测试补齐 VM 的浏览器全局对象和事件注册，未修改业务脚本与断言。
- **主要盲区**：设备云端、BLE、ADB 和实际音视频未实机验证；`app/ais_light.py` 仍待跟进。T-09 的 iPhone 验收已单独销项。
- **发布前强制检查清单**：
  1. `cd /opt/smarthome && sudo .venv/bin/python -m unittest discover -s tests`（100% 通过）
  2. `sudo -u gree-home /opt/smarthome/.venv/bin/python /opt/smarthome/scripts/health_check.py`（HTTP + SQLite 全 `ok`）
  3. 改动前端 JS/CSS 时额外执行 `sudo /opt/smarthome/.venv/bin/python /opt/smarthome/scripts/e2e_browser_check.py`

---

## 2026-12-31｜G0–G9 复杂度治理专项收官

- 完成 CA-01 至 CA-12 全量架构审计，18 份报告已归档至 `docs/complexity-audit/`。
- 完成 G0–G9 全部治理阶段并独立提交上线：`ddc41a7` (G0)、`8166d92` (G1)、`e0932d9` (G2)、`d3f514b` (G5)、`bd7c4c4` (G3)、`0431ee7` (G8)、`61711be` (G6)、`301fe4b` (G7)、`3990231` (G4) 及本 G9 收官提交。
- 全量 568 项 Python 单测 100% 通过，`smarthome.service` 生产运行稳定（RSS ~102 MB、FD 21、0 残留 FFmpeg）。
