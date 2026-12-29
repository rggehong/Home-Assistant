# AGENTS.md — SmartHome 智能家居平台 AI 开发规范

本文件为所有在本仓库开展研发的 AI 编码智能体（Codex / Antigravity / Claude 等）的强制工程守则，旨在防止架构退化、品牌耦合复发及生产事故。

---

## 1. 平台定位与分层边界
- 本项目是**多品牌通用智能家居管理平台（模块化单体架构）**，格力空调仅为其中一类设备适配器。
- **严禁**在任何新增的公共模块（`app/core/`、`app/domain/`、`app/automation/`、`app/timers/`）中硬编码具体品牌名、设备 ID、局域网 IP 或厂商原始协议字段。
- **严禁**新增对 `from app import main` 的反向循环依赖；新模块应通过 `app/core/` 与 `app/domain/` 接口解耦协作。
- **严禁**为了形式化重构而推倒重写或盲目引入微服务/重型中间件。

## 2. 配置、密钥与安全红线
- 新增平台级配置必须统一通过 `app/core/config.py` 读取，优先使用 `SMARTHOME_*` 前缀，并保持对历史 `GREE_*` 变量的向后兼容。
- **严禁**在源码、测试、日志、报错信息或前端响应中打印或硬编码 `AppSecret`、`AccessToken`、密码、设备验证码或含凭据的 RTSP URL；日志必须通过 `app/core/logging.py`（自动脱敏）。
- 所有非 Webhook 的写接口（`POST / PUT / PATCH / DELETE`）必须挂载 `require_token` 与 `require_same_origin`。
- 所有前端 `.innerHTML` 动态插值必须经过 `esc()` HTML 转义，严禁裸拼设备名、错误信息或固件号。

## 3. 设备接入与跨入口一致性规范
- 任何新设备接入必须遵循 `docs/device-integration.md`：
  1. 在适配层独立封装厂商鉴权、协议转换、状态读取与控制；
  2. 在能力注册中心（`app/automation/capabilities.py`）与生活化语义字典（`app/automation/semantics.py`）同步注册真实已验证的能力；
  3. 未经真实协议或实机确认的能力必须标注为 `unknown` / `unavailable`，严禁虚构能力；
  4. 首页快捷控制、设备详情页、定时任务与智能场景必须复用统一指令执行与状态回读机制，严禁仅以“请求已发送”判定成功。
- 涉及摄像头隐私保护：镜头遮蔽开启时后端必须强制拒绝快照、直播流、抓拍与云台控制；严禁在首页后台常驻拉流。

## 4. 数据库与资源管理规范
- 所有 `sqlite3.connect()` 必须通过 `@contextmanager` 在 `finally:` 中显式 `conn.close()`，严禁裸用 `with sqlite3.connect(...) as conn:`（Python `sqlite3` 的 `with` 不关闭句柄，会触发 1024 FD 耗尽！）。
- 所有 HTTP 请求与子进程调用必须设置明确 `timeout`，流媒体 `ffmpeg` 子进程必须登记并在断开/停服时回收。

## 5. 测试、提交与生产安全门禁
- 每次修复已确认 Bug 前，原则上先补充可复现该 Bug 的单元测试，再修改代码。
- 提交前必须执行：
  - Python 全量回归：`sudo .venv/bin/python -m unittest discover -s tests`
  - 前端语法检查：`node --check <modified_js>`
- **生产红线**：
  - 严禁未经确认修改现有生产自动化规则的执行语义或删除 `data/` 生产数据；
  - 严禁未经确认向真实设备发送改变物理状态的控制指令（尤其是蒸烤箱、热水器、摄像头隐私/布防/加密）；
  - 严禁修复后自动补发已过期的定时任务；
  - 严禁未经确认推送至 GitHub 或执行破坏性 Git 操作（`reset --hard` / `push --force`）。
