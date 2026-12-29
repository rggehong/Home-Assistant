# SmartHome Platform 关键架构决策记录 (`docs/architecture-decisions.md`)

本文件记录核心架构演进背后的设计理由、约束与取舍，帮助 **Codex** 与 **Antigravity** 避免反复推翻既有正确决策。

## ADR-01：采用模块化单体架构，拒绝微服务化
- **决策**：保持单一 FastAPI 进程（模块化单体：`core` / `domain` / `adapters` / `automation` / `routers`），不引入 Redis、RabbitMQ、Docker Swarm 或多服务拆分。
- **原因**：运行在家庭单台 Linux 主机（143），内存基线 < 100 MB，局域网设备 UDP/MiIO/BLE 与 SQLite 本地访问在单进程内延迟最低、运维最简单且最稳定。

## ADR-02：渐进式零破坏迁移 + `app/main.py` 兼容垫片
- **决策**：P3 将格力协议与鉴权从 `app/main.py` 剥离后，在 `app/main.py` 保留全部旧符号 re-export，并在 `app/adapters/gree/ac.py` 引入轻量 `_hook()` 兼容旧测试的 `patch.object(main, ...)`。
- **原因**：项目已有 133 条线上 API 与 40+ 份单元测试，一次性推倒重写风险极高；渐进兼容确保每个阶段都能独立通过全量回归并可随时 `git revert`。

## ADR-03：平台级环境变量双名兼容（`SMARTHOME_*` 回退 `GREE_*`）
- **决策**：新平台配置统一采用 `SMARTHOME_*` 前缀，同时所有读取点保留 `GREE_*` 自动回退。
- **原因**：消除早期格力项目命名渗透的同时，确保线上 `.env` 无需停机修改即可平滑过渡。

## ADR-04：萤石摄像头采用“本地 RTSP/ONVIF 音视频 + 开放平台云控”混合架构
- **决策**：视频/音频流走局域网本地 RTSP 转 MJPEG + 独立 `live.mp3` 音频流（零云端带宽费、首帧 ~350ms、热静音复用 <5ms）；云台/预置点/隐私遮蔽/布撤防/告警走萤石开放平台 API。
- **约束**：开启隐私遮蔽（`privacy_mask=true`）时后端强制拒绝取流与抓拍；首页严禁后台常驻拉流。

## ADR-05：严格“诚实回读”与状态来源分离
- **决策**：`DeviceStateSnapshot` 明确区分 `reported` / `cached` / `desired` / `unknown`；`ActionResult` 区分 `ok` 与 `confirmed`。
- **原因**：历史净水机定时失败、热水器联动误判与插座字段 Bug 均源于“仅凭请求发出或失真缓存即判成功”。任何控制入口严禁伪造成功状态。

## ADR-06：所有 SQLite 连接强制 `@contextmanager` + `finally: conn.close()`
- **决策**：禁止裸用 `with sqlite3.connect(...) as conn:`。
- **原因**：Python `sqlite3` 上下文管理器仅负责事务提交/回滚，**不关闭文件描述符**，历史上曾在 `EzvizStore` 引发 1024/1024 FD 耗尽导致整站不可用（Commit `04b317d`）。

## ADR-07：P13 生产目录与服务标准化切换（单实例冷备原则）
- **决策**：生产路径迁移至 `/opt/smarthome` + `smarthome.service`，独立重建 `.venv`，并保留 `/opt/gree-ac-control` 为冷备快照；同时保持 `HOME=/var/lib/gree-home` 延续既有 ADB/BLE 密钥。
- **约束**：任何时候严禁新旧两个 systemd 服务同时运行，防止定时任务、自动化规则与局域网/云端设备连接发生双发冲突。
