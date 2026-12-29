# Codex 与 Antigravity 双智能体协同开发规范 (`docs/collaboration.md`)

本项目由 **Codex** 与 **Antigravity** 共同维护。为防止代码覆盖、架构分叉、重复造轮子及生产事故，双方必须严格遵守以下协作约定。

---

## 1. 建议职责分工（按优势互补，不设死锁边界）

| 维度 | 建议 Codex 优先负责 | 建议 Antigravity 优先负责 |
| :--- | :--- | :--- |
| **核心领域与后端解耦** | `device_hub.py` → `DeviceExecutor` 收敛（T-01）、9 个 Router 解除 `import main`（T-02）、裸 `except: pass` 与日志器清理（T-06） | 生产环境排障、实机协议只读抓取（如格力/华为/萤石/AI-LiNK）、线上稳定性监控与部署运维（T-03, T-04, T-08） |
| **测试与契约保障** | 补齐 0% 覆盖率模块的 ASGI 集成测试与契约测试（T-05） | Headless Chrome E2E 回归（`scripts/e2e_browser_check.py`）、实机只读探测与 iPhone 验收配合 |
| **前端与交互体验** | 逻辑层重构与单元测试 | H5/Desktop 视觉打磨、移动端交互修复、共享 `ui_utils.js` 落地与 CSS 治理（T-07） |

## 2. 开工前必做 4 步检查
1. `cd /opt/smarthome && sudo git status -sb && sudo git log -n 10 --oneline` — 确认最新提交与工作区状态，**绝不覆盖、回退或删除另一智能体未提交的工作**。
2. 阅读 `AGENTS.md`、`docs/project-status.md`、`docs/task-board.md`、`docs/known-issues.md`。
3. 核查目标模块是否已有另一智能体近期提交，优先复用已有能力，不重复造轮子。
4. 明确本次修改范围（单次任务聚焦单一主题，保持小步独立提交）。

## 3. Git 提交与同步规范
- **提交粒度**：每个功能/修复/重构阶段独立一次清晰 Commit（遵循 Conventional Commits：`feat(...)` / `fix(...)` / `refactor(...)` / `test(...)` / `docs(...)` / `chore(...)`）。
- **禁止破坏性 Git 操作**：严禁未经用户明确确认执行 `git reset --hard`、`git push --force`、`git clean -fd`。
- **推送与重启门禁**：
  - 提交前必须全量通过 `cd /opt/smarthome && sudo .venv/bin/python -m unittest discover -s tests`；
  - 修改前端 JS/CSS 时必须通过 `test_p5_frontend_assets.py`（自动跑全量 `node --check`）；
  - 修改路由时必须同步更新 `tests/test_router_registration.py`；
  - **未经用户确认，禁止重启 `smarthome.service` 或 `sudo git push origin main`**。
- **GitHub 推送说明**：143 主机 GitHub SSH 密钥配置在 `root` 下，推送须使用 `sudo git push origin main`；修改后的文件属主须保持 `gree-home:gree-home`。

## 4. 避免冲突的高敏感文件清单
以下文件为跨模块交汇点，修改前须先拉取最新代码并在 `docs/task-board.md` 中确认无并行修改：
- `app/main.py`（全局装配与兼容 re-export）
- `app/automation/device_hub.py` & `app/adapters/platform.py`
- `app/automation/capabilities.py` & `app/automation/semantics.py`
- `app/routers/web_auth.py` & `tests/test_router_registration.py`

## 5. 文档同步义务
完成里程碑任务、修复已知 Bug 或做出关键架构变更后，必须同步更新：
- `docs/project-status.md`（版本与状态）
- `docs/task-board.md`（标记完成或新增任务）
- `docs/known-issues.md`（销项或补充新发现问题）
- `CHANGELOG.md`（重要版本变更）
