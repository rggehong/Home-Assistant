# AGENTS.md — SmartHome 智能家居平台 AI 协同开发规范

## PC 管理后台维护补充（PC-10～13，2026-12-30，发布基线见 Git 与交接记录）

- 新页面沿用 /admin 和已有壳层，不嵌入 H5；做权限变更时同时复核服务端 app/admin_policy.py 与 Admin 菜单。请求来源标签不是授权依据。历史管理接口新增时必须补路由守卫测试，禁止把设备 ID、房间名或页面可见性当作身份。
- admin.db 只许显式离线迁移；单进程、旧 ID 和厂商存储不变。调度与审批身份不得跨库单独还原；不要默认清理历史、补发任务或开启媒体。上线前见 docs/pc/acceptance-report.md 和 database-migrations.md。

本文件为所有在本仓库开展研发的 AI 编码智能体（**Codex / Antigravity / Claude** 等）的强制工程守则，旨在防止架构退化、双智能体冲突、品牌耦合复发及生产事故。

> **新接手智能体必读导航（请按顺序先读）**：
> 1. `docs/project-overview.md` — 项目整体定位、技术栈与目录职责
> 2. `docs/project-status.md` — 当前生产版本、线上指标与测试现状
> 3. `docs/handover.md` — 历史演进与完整开发交接记录
> 4. `docs/device-matrix.md` — 全量 14 类设备接入与实机验证矩阵
> 5. `docs/known-issues.md` — 已知 Bug、技术债务与高危代码区
> 6. `docs/task-board.md` — 待认领任务与双智能体分工看板
> 7. `docs/architecture-decisions.md` — 关键架构决策（ADR）
> 8. `docs/collaboration.md` — Codex 与 Antigravity 协同开发规范

---

## 1. 平台定位与分层边界
- 本项目是**多品牌通用智能家居管理平台（模块化单体架构）**，生产路径为 **`/opt/smarthome`**，systemd 服务为 **`smarthome.service`**（`User=gree-home`，端口 `8765`）；格力空调仅为其中一类设备适配器（`app/adapters/gree/`）。
- **严禁**在任何新增的公共模块（`app/core/`、`app/domain/`、`app/automation/`、`app/timers/`）中硬编码具体品牌名、设备 ID、局域网 IP 或厂商原始协议字段。
- **严禁**新增对 `from app import main` 的反向循环依赖；新模块应通过 `app/core/container.py`、`app/core/auth.py` 与 `app/domain/` 接口解耦协作。
- 在现有 9 个 Router 尚未全部迁出对 `app.main` 的依赖前，**严禁删除 `app/main.py` 中的向后兼容 re-export**。
- **严禁**为了形式化重构而推倒重写或盲目引入微服务/重型中间件。

## 2. 配置、密钥与安全红线
- 新增平台级配置必须统一通过 `app/core/config.py` 读取，优先使用 `SMARTHOME_*` 前缀，并保持对历史 `GREE_*` 变量的向后兼容。
- **严禁**在源码、测试、文档、日志、报错信息或前端响应中打印或硬编码 `AppSecret`、`AccessToken`、密码、设备验证码或含凭据的 RTSP URL；日志必须通过 `app/core/logging.py`（自动脱敏）。
- 所有非 Webhook 的写接口（`POST / PUT / PATCH / DELETE`）必须挂载 `require_token` 与 `require_same_origin`。
- 所有前端 `.innerHTML` 动态插值必须经过 `esc()` / `SmartHomeUI.escHtml()` 转义，严禁裸拼设备名、错误信息或固件号。

## 3. 设备接入与跨入口一致性规范
- 任何新设备接入必须遵循 `docs/device-integration.md`：
  1. 在适配层实现 `BaseDeviceAdapter` 并在 `container.adapter_registry` 注册；
  2. 在能力注册中心（`app/automation/capabilities.py`）与生活化语义字典（`app/automation/semantics.py`）同步注册真实已验证的能力；
  3. 未经真实协议或实机确认的能力必须标注为 `unknown` / `unavailable`，严禁虚构能力；
  4. 严禁编写与实机 JSON 结构漂移的假 Mock（如净水机 `metrics` 为 `list`、米家插座字段为 `on`/`electric_power`）；
  5. 严禁仅以“请求已发送”判定设备控制成功，必须诚实区分 `ok` 与 `confirmed`。
- 涉及摄像头隐私保护：镜头遮蔽开启时后端必须强制拒绝快照、直播流、抓拍与云台控制；严禁在首页后台常驻拉流。

## 4. 数据库与资源管理规范
- 所有 `sqlite3.connect()` 必须通过 `@contextmanager` 在 `finally:` 中显式 `conn.close()`，严禁裸用 `with sqlite3.connect(...) as conn:`（Python `sqlite3` 的 `with` 不关闭句柄，会触发 1024 FD 耗尽！）。
- 所有 HTTP 请求与子进程调用必须设置明确 `timeout`，流媒体 `ffmpeg` 子进程必须登记并在断开/停服时回收。
- 禁止测试代码写入生产 `/opt/smarthome/data/*`，必须使用 `tempfile.TemporaryDirectory()`；修改代码后保持文件属主为 `gree-home:gree-home`。

## 5. 双智能体协作、测试与生产安全门禁
- 开工前必须检查 `git status` 与近期 `git log`，**严禁删除、覆盖或回退另一智能体尚未提交的修改**。
- 每次修复已确认 Bug 前，原则上先补充可复现该 Bug 的单元测试，再修改代码。
- 提交前必须执行：
  - Python 全量回归：`cd /opt/smarthome && sudo .venv/bin/python -m unittest discover -s tests`
  - 前端语法检查：`node --check <modified_js>`（已纳入 `test_p5_frontend_assets.py`）
  - 路由变更同步更新 `tests/test_router_registration.py`
- **生产红线**：
  - 严禁同时启动 `gree-ac-control.service` 与 `smarthome.service`（防止双实例重复调度与设备控制冲突）；
  - 严禁未经确认修改现有生产自动化规则的执行语义或删除 `data/` 生产数据；
  - 严禁未经确认向真实设备发送改变物理状态的控制指令（尤其是蒸烤箱、热水器、摄像头隐私/布防/加密）；
  - 严禁修复后自动补发已过期的定时任务；
  - 严禁未经确认重启生产服务、推送至 GitHub 或执行破坏性 Git 操作（`reset --hard` / `push --force`）。

## 6. 前端二级页面与统一返回导航红线（强制验收项）
- **所有新增的二级及以上页面、详情页、相册页、设置页与全屏预览**，必须提供**明确、统一、可见的返回入口**（左上角线性左箭头矢量图标，有效触控区域 ≥ `44×44px`，优先复用 `SmartHomeUI.createSubpageBar`）。
- 所有弹窗、大图预览、全屏模式与二级页面必须注册到 `SmartHomeUI.backStack`，严格遵循**单次返回仅退出最上层一层**的优先级（确认弹窗 → 底部抽屉/设置 → 大图预览/全屏 → 二级功能页 → 设备主页 → 首页），兼容浏览器历史返回与 iPhone 侧滑返回，严禁跨级直跳首页或重复注册 `popstate`。

## 7. 前端设计规范与 CSS 工程约束（T-18 强制验收项）
- 所有 H5 与桌面端样式开发必须遵守 `docs/frontend-design-system.md`：
  - `design_tokens.css` 为唯一主题与 Z-index 变量真源，`h5_layout.css` 为 H5 公共壳层真源（顶栏统一 `52px`、底部导航 `--z-nav: 20`、全局提示 `--z-toast: 50`），禁止重复覆盖 `:root` 公共变量或新增全量补丁式 CSS 文件；
  - 禁止硬编码品牌色（`#005dc2` / `#0066cc` / `#007aff` 统一使用 `var(--ds-brand)` / `var(--ds-brand-fill)`），禁止新增无必要 `!important`；
  - 二级页面顶栏已展示设备名时，卡片内部不得重复展示大字设备名；普通用户界面不得直接暴露内网 IP、底层协议枚举值或 Emoji 表情图标；
  - 修改共享 CSS（`design_tokens.css`、`scenes_alerts.css`、`automations.css`、`purifier.css`、`water_heater.css`）必须同步验证桌面端 `/desktop` 零回归，并在 `h5.html` / `index.html` 递增 `?v=N` 缓存版本号；
  - Headless Chrome E2E（`chrome_headless_e2e`）仅用于布局与回归基线验证，**不可替代**真实 iPhone Safari / PWA 音视频、手势与横屏全屏实机验收。
