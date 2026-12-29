# SmartHome Platform 项目整体介绍与架构说明 (`docs/project-overview.md`)

## 1. 项目起源与演变
- **起源**：最初由 **Codex** 作为单品牌局域网格力空调控制工具（`gree-ac-control`）开发。
- **演变**：随后由 **Antigravity** 持续扩展，先后接入奥普浴霸、华为云史密斯燃气热水器、AI-LiNK 净水机/油烟机/蒸烤箱、索尼 Bravia 电视、欧普灯具、米家智能插座、追觅扫地机器人、好太太晾衣机、萤石云摄像头（本地 RTSP + 开放平台）、小米体脂秤及天猫精灵技能对接；并先后完成了 **A0–A7 全量 API 审计加固**、**自动化引擎 V2.0（多时间段/冲突检测/生活化语义）**、**定时任务中心 V2.0（可视化跨设备工作流）**、**P0–P8 架构升级与技术债务治理**、**P9–P12 独立质量审计与可观测性建设**、**P13 生产路径与服务标准化迁移（`/opt/smarthome` + `smarthome.service`）**。
- **当前定位**：独立、模块化的**多品牌统一智能家居管理平台（Modular Monolith）**，面向家庭自托管（Linux 主机 + 移动端 H5/PWA + 桌面端 Web）。

## 2. 技术栈与关键依赖版本
- **运行时**：Python `3.14.4`（虚拟环境 `/opt/smarthome/.venv`）
- **后端框架**：`fastapi==0.116.1`、`starlette==0.47.3`、`uvicorn==0.35.0`、`uvloop==0.22.1`、`pydantic==2.13.4`
- **设备协议与网络**：`greeclimate==3.2.0`、`paho-mqtt==2.2.0`、`micloud==0.6`、`requests==2.34.2`、`websockets==16.1.1`、`cryptography==46.0.7`、`pycryptodome==3.23.0`、`netifaces==0.11.0`
- **前端技术**：原生 HTML5 + ES6 模块化脚本（无重型构建打包链，直接由 FastAPI `/static` 托管）+ Design Tokens V3.0 CSS 变量体系（`design_tokens.css`）
- **持久化**：3 个 SQLite 数据库（`automations.db`、`ezviz.db`、`timers.db`）+ 设备配置/历史定时 JSON/JSONL 文件（位于 `/opt/smarthome/data/`）

## 3. 目录结构与职责
```text
/opt/smarthome/
├── run.py                       # Uvicorn 启动入口（0.0.0.0:8765）
├── config.example.env           # 零密钥环境变量模板（SMARTHOME_* 兼容 GREE_*）
├── pyproject.toml               # Ruff 代码检查配置
├── AGENTS.md                    # 双智能体（Codex + Antigravity）强制工程规范
├── CHANGELOG.md                 # 版本演进记录
├── app/
│   ├── main.py                  # FastAPI 装配入口、生命周期管理与向后兼容 re-export
│   ├── legacy_schedules.py     # 旧定时请求模型、待机校验与浴霸定时协调
│   ├── core/                    # 基础设施层：config.py / auth.py / container.py / errors.py / logging.py
│   ├── domain/                  # 统一领域层：models.py / adapter.py / executor.py / events.py
│   ├── adapters/                # 厂商适配层：gree/ac.py（格力独立剥离）+ platform.py（11 类品牌统一包装）
│   ├── automation/              # 自动化引擎 V2.0（capabilities / semantics / evaluator / validator / engine / store / device_hub）
│   ├── routers/                 # 9 个 HTTP 路由模块（全部 API 路径 100% 向后兼容）
│   ├── huawei_cloud/            # 华为智慧生活云端与 MQTT 客户端子包
│   ├── static/                  # H5 移动端（h5.html）+ 桌面端（index.html）+ 16 个 JS + 14 个 CSS
│   └── *.py                     # 既有各厂商底层驱动（aupu / purifier / water_heater / sony / opple / plug / ezviz / ...）
├── scripts/
│   ├── health_check.py          # 只读 HTTP + SQLite 完整性巡检脚本
│   ├── monitor_stability.py     # FD/RSS/线程/HTTP/SQLite 持续采样与趋势汇总
│   └── e2e_browser_check.py     # Headless Chrome CDP 端到端前端验收脚本
├── tests/                       # 46 个测试文件，267 项自动化测试（unittest）
└── docs/                        # 完整工程文档与双智能体交接文档体系
```

## 4. 核心模块调用关系（诚实标注现状）
- **当前源码链路（T-01，发布基线见项目状态文档）**：
  - `H5 / Desktop UI` → `app/routers/*.py`（直接依赖 `app.core.auth` 和 `app.core.container`）→ 通过容器调用各厂商控制器（`registry` / `aupu` / `water_heater` / `purifier` 等）
  - `app.main` 负责装配及兼容导出；路由与后台任务共享容器、调度器和浴霸模式锁，不反向加载入口。
  - `automation_engine` & `timer_center` → `app/automation/device_hub.py` → `container.device_executor` → 注册适配器 → 各厂商控制器；执行器经 `container.event_bus` 发布结果。规则状态读取复用同一注册表。
  - `app/main.py` 在启动时将 12 类品牌适配器全部注册到 `container.adapter_registry` 并初始化 `container.device_executor` 与 `container.event_bus`
- **T-13 定时链路**：`lifespan` → `app/scheduling.py:ScheduleCoordinator` → 五个独立轮询通道。四类 JSON 任务持久化执行标记后，经 `ClaimedScheduleCommand` 进入容器的 `DeviceExecutor`；V2 保留原条件、工作流和重试策略。控制结果由执行器发出 `action_executed`，手动业务路由与场景不在此次改动范围内。

## 5. 运行环境与常用运维命令
- **生产目录**：`/opt/smarthome`（旧 `/opt/gree-ac-control` 仅保留作只读冷备）
- **Systemd 服务**：`smarthome.service`（`User=gree-home`，监听 `0.0.0.0:8765`）
- **常用命令**：
  ```bash
  sudo systemctl status smarthome.service
  sudo systemctl restart smarthome.service
  sudo journalctl -u smarthome.service -n 50 --no-pager
  cd /opt/smarthome && sudo .venv/bin/python -m unittest discover -s tests
  sudo -u gree-home /opt/smarthome/.venv/bin/python /opt/smarthome/scripts/health_check.py
  sudo /opt/smarthome/.venv/bin/python /opt/smarthome/scripts/monitor_stability.py
  ```
- 详细架构图、部署回滚与测试规范分别复用 `docs/architecture.md`、`docs/deployment.md`、`docs/testing.md`。
