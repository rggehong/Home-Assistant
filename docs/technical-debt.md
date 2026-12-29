# 技术债务与治理台账

## PC-10～13 后续治理（2026-12-30）

- 高：管理库和原调度库不是分布式事务。上线前对账 job_grants、job_editors、任务 ID、历史待执行操作，确认备份/恢复策略，管理库缺失时不应启动已迁移环境；双人复核权限策略、专属历史调度与恢复关断。新专属任务如开放给具名账户须先持久化作者。
- 中：审计保留策略与容量报警、SQLite 写入压力和丢样监测、跨日差分与费率历史、按实际电路排重；不要用采样点数量代表持续运行时间。
- 中：厂商回放独立静音能力和短效媒体授权、门禁与主机侧访问控制需实机验收。H5 未新增具名账号设置页。详见 [报告](pc/acceptance-report.md)。

| 编号 | 级别 | 模块 | 现状描述 | 目标状态 | 状态 |
| :--- | :---: | :--- | :--- | :--- | :--- |
| TD-01 | P0/必须 | `app/main.py`、`app/routers/*` | 协议与平台装配混杂、路由反向导入 | P3/P7 抽离格力协议与基础设施，T-02 迁出 9 个路由依赖并保留兼容导出 | T-02 完成 |
| TD-02 | P1/必须 | 平台环境变量 | 22 个非空调文件散落读取 `GREE_*` | 统一通过 `app/core/config.py` 读取 `SMARTHOME_*`（兼容 `GREE_*`） | **P1 已建基石，P3 渐进替换** |
| TD-03 | P1/必须 | 设备执行分发 | `device_hub.py` 使用长 `if/elif` 分发各厂商驱动 | 统一迁移至 `app/domain/executor.py` + `BaseDeviceAdapter` | **T-01 自动化、定时设备动作已迁移** |
| TD-04 | P1/必须 | 工程文档与约束 | 缺少 `AGENTS.md` / `CHANGELOG.md` / `docs/` | 完整工程规范体系 | **P1 已完成** |
| TD-05 | P2/建议 | 多调度器并存 | 5 套定时存储并存 | 保持 API/数据兼容，内部收敛复用统一执行器 | T-13 完成，保留原存储 |
| TD-06 | P2/建议 | 前端 CSS 叠加 | H5 端 6 份 CSS 叠加超 1 万行 | 抽取公共组件与 Design Tokens 清理冗余覆盖 | 规划中（P5） |
| TD-07 | P3/建议 | 静默异常 | 53 处仅 pass 的异常处理、9 个旧日志器 | 仅记录操作与异常类型；统一使用 `get_logger` | T-06 已完成，新增 AST 守卫 |
| TD-08 | P2/后续 | 线上路径/服务名 | `/opt/gree-ac-control` 与 `gree-ac-control.service` | 窗口期按 `docs/deployment.md` 平滑迁至 `/opt/smarthome` + `smarthome.service` | 方案已就绪，待窗口期执行 |

## P7 治理收口记录 (2026-12-29)
- **TD-01（基础拆分完成）**：格力协议、鉴权与依赖容器已从 `app/main.py` 抽离，`app/main.py` 由 1,179 行精简至 ~544 行。
- **TD-02（已完成）**：`app/core/config.py` 与 `app/core/auth.py` 全面支持 `SMARTHOME_*` 并向后兼容 `GREE_*`，`config.example.env` 已落盘。
- **TD-03（历史：适配器注册完成，不等于主路径已切换）**：全部 12 类设备均已接入 `BaseDeviceAdapter` 与 `AdapterRegistry`，支持经由 `DeviceExecutor` 统一执行与 `EventBus` 事件派发。
- **TD-04（已完成）**：`AGENTS.md`、`CHANGELOG.md`、`pyproject.toml` 与全套 8 份 `docs/*.md` 工程文档已补齐。
- **TD-08（部分完成）**：已清理 `app/main.py` 启动与后台发现静默异常；历史部署目录 `/opt/gree-ac-control` 与 systemd 服务名保留现网零停机运行，迁移方案已归档于 `docs/deployment.md` 待合适维护窗口执行。
