# 技术债务与治理台账

| 编号 | 级别 | 模块 | 现状描述 | 目标状态 | 状态 |
| :--- | :---: | :--- | :--- | :--- | :--- |
| TD-01 | P0/必须 | `app/main.py` & `app/routers/*` | 9 个路由反向 `from app import main`；格力协议与全平台装配混在一起 | 拆出 `app/adapters/gree/` 与 `app/core/container.py` | 规划中（P3） |
| TD-02 | P1/必须 | 平台环境变量 | 22 个非空调文件散落读取 `GREE_*` | 统一通过 `app/core/config.py` 读取 `SMARTHOME_*`（兼容 `GREE_*`） | **P1 已建基石，P3 渐进替换** |
| TD-03 | P1/必须 | 设备执行分发 | `device_hub.py` 使用长 `if/elif` 分发各厂商驱动 | 统一迁移至 `app/domain/executor.py` + `BaseDeviceAdapter` | **P2 已建模型，P4 渐进迁移** |
| TD-04 | P1/必须 | 工程文档与约束 | 缺少 `AGENTS.md` / `CHANGELOG.md` / `docs/` | 完整工程规范体系 | **P1 已完成** |
| TD-05 | P2/建议 | 多调度器并存 | 5 套定时存储并存 | 保持 API/数据兼容，内部收敛复用统一执行器 | 规划中（P4/P6） |
| TD-06 | P2/建议 | 前端 CSS 叠加 | H5 端 6 份 CSS 叠加超 1 万行 | 抽取公共组件与 Design Tokens 清理冗余覆盖 | 规划中（P5） |
| TD-07 | P3/建议 | 静默异常 | 19 处 `except Exception: pass` 缺少 debug 日志 | 补齐 `logger.debug` 与结构化错误 | 规划中（P7） |
| TD-08 | P2/后续 | 线上路径/服务名 | `/opt/gree-ac-control` 与 `gree-ac-control.service` | 窗口期按 `docs/deployment.md` 平滑迁至 `/opt/smarthome` + `smarthome.service` | 方案已就绪，待窗口期执行 |

## P7 治理收口记录 (2026-12-29)
- **TD-01（已完成）**：格力协议、鉴权与依赖容器已从 `app/main.py` 抽离，`app/main.py` 由 1,179 行精简至 ~544 行。
- **TD-02（已完成）**：`app/core/config.py` 与 `app/core/auth.py` 全面支持 `SMARTHOME_*` 并向后兼容 `GREE_*`，`config.example.env` 已落盘。
- **TD-03（已完成）**：全部 12 类设备均已接入 `BaseDeviceAdapter` 与 `AdapterRegistry`，支持经由 `DeviceExecutor` 统一执行与 `EventBus` 事件派发。
- **TD-04（已完成）**：`AGENTS.md`、`CHANGELOG.md`、`pyproject.toml` 与全套 8 份 `docs/*.md` 工程文档已补齐。
- **TD-08（部分完成）**：已清理 `app/main.py` 启动与后台发现静默异常；历史部署目录 `/opt/gree-ac-control` 与 systemd 服务名保留现网零停机运行，迁移方案已归档于 `docs/deployment.md` 待合适维护窗口执行。
