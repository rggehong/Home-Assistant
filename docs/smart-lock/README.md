# SmartHome 智能门锁、可视猫眼及访客管理系统（Project LOCK）

> **接入品牌与生态**：星月神 Wi-Fi 可视猫眼智能门锁（优智云家 / KiwiOT 云平台）
> **适配器标识**：`kiwiot_smart_lock`（第 13 类统一设备适配器，已注册至 `AdapterRegistry`）
> **实现原则**：100% 洁净室 Python 实现（零 GPL/非商用代码拷贝），零新增第三方 Python 依赖，完整复用 SmartHome 现有 FastAPI、SQLite、EventBus、SSE、消息中心与 H5/PC 设计体系。

---

## 1. 阶段交付里程碑（LOCK-P0 ~ P7）

| 阶段 | 核心能力 | 状态 |
| :--- | :--- | :--- |
| **LOCK-P0 / P1** | 协议可行性调研、独立只读真机探测（验证登录、设备发现、12 成员槽位、15 事件明细、180s WS 心跳保活） | 已完成并真机验证 |
| **LOCK-P2** | `app/smart_lock/` 核心服务、加密凭据库、WS 长连接与重连、SQLite 持久化、统一适配器、`EventBus` 发布、RBAC `lock.*` 权限 | 已合入 `main`（`0d40bc4`） |
| **LOCK-P3** | H5 首页门锁卡片（严禁快捷开锁）、5 分区门锁详情页、PC 管理后台原生 `/admin/locks` 控制台 | 已合入 `main`（`5fa3f4e`） |
| **LOCK-P4** | 洁净室 `.mjif` AES-128-ECB 关键帧解密、FFmpeg 规范化/旋转、同源鉴权媒体代理与 TTL 保留、跨端全局访客门铃呼叫浮窗（`#smarthomeCallPortal`）与大图 Lightbox | 已完成并通过 QA（`aed91e5`） |
| **LOCK-P5** | 厂商授权范围内远程开锁、三重安全门控（默认全关）、纯 Python WebAuthn（iPhone Face ID）+ 密码二次认证、SQLite `BEGIN IMMEDIATE` 并发 CAS、WS 断线/重启零重放、SHA-256 哈希链审计 | 已完成并通过 20 项安全矩阵（`1ad2226`） |
| **LOCK-P6** | `EventBus` 离散事件触发（回填/120s 过期/去重三道闸）、5 层零自动开锁红线、7 套默认停用生活场景模板、脱敏飞书与统一消息中心通知 | 已完成并通过回归（`89e6e7c`） |
| **LOCK-P7** | `docs/smart-lock/` 技术与运维文档、20 项安全测试集、隔离 Chrome E2E、真实 iPhone 与物理门锁受控实机验收清单 | 文档与自动化验收完成；物理门锁受控实机核验待用户按清单执行 |

---

## 2. 模块架构与文件地图

```text
app/smart_lock/
├── __init__.py          # 公开导出与全局服务实例 smart_lock_service
├── models.py            # 标准化门锁状态、事件、成员、抓拍与中文业务语义模型
├── client.py            # KiwiOT REST 客户端（只读边界 + 单次零重试 MFA 鉴权 + 封包构建）
├── ws_client.py         # KiwiOT WebSocket 长连接、心跳、ws_epoch_id 与直发单次 Ctrl
├── mjif.py              # 洁净室 .mjif 容器解析、AES-128-ECB 关键帧解密与 FFmpeg 规范化/旋转
├── media.py             # 同源鉴权抓拍落盘（0700/0600）、HTTPS 白名单、15MB 限制、TTL/LRU 保留
├── store.py             # data/smart_lock.db SQLite 存储（含 BEGIN IMMEDIATE CAS 与哈希链审计表）
├── webauthn.py          # 纯 Python RFC 8949 CBOR + COSE ES256/RS256 验签（cryptography 46.0.7）
├── unlock_security.py   # 三重门控、逐人显式授权、二次认证与防爆破锁定、防篡改审计记录
├── service.py           # 业务编排、增量同步、呼叫生命周期、EventBus/SSE 广播
└── adapter.py           # BaseDeviceAdapter 统一适配器（严格只读，拦截通用写控制）

app/routers/lock.py      # /api/lock/* 全部只读、媒体代理、呼叫、策略、授权、WebAuthn 与审计路由
app/static/
├── lock_call_overlay.js/.css  # H5 & PC 共享顶层全局访客呼叫浮窗 + 2s 长按 + 二次确认弹窗
├── lock_center.js/.css        # H5 门锁详情、抓拍画廊、Lightbox 与通行密钥管理
└── admin/locks.js/.css        # PC 原生 /admin/locks 七标签页管理控制台
```

---

## 3. 硬件能力边界与诚实展示原则

1. **休眠 ≠ 离线**：Wi-Fi 智能门锁为低功耗休眠设计，日常待机时显示「休眠 · 实时监听中」，仅当云端明确离线或 WS 长连接断开时标注异常。
2. **静态抓拍 ≠ 实时视频**：KiwiOT H5/WS 协议不提供第三方 RTSP/HLS/WebRTC 实时视频流或双向语音对讲。平台诚实展示事件抓拍与 `.mjif` 解密关键帧（明确标注抓拍时间与来源徽章），并引导用户在需要实时画面或语音对讲时打开原厂「优智云家 App」。
3. **电量与门磁不造假**：上游未上报电量或型号不支持门磁时，如实展示「未上报 / 不支持」，并由后端自动拦截依赖硬件门磁的自动化规则（`door_open_too_long`）。
4. **绝不修改厂商云端人员/密码**：平台仅在本地 SQLite 维护成员友好备注名（`local_nickname`），绝不向厂商云端写入指纹、密码或卡片变更。

---

## 4. 延伸文档索引

- 安全架构、18 条红线与远程开锁机制：[security-and-unlock.md](security-and-unlock.md)
- 自动化联动、7 套模板与脱敏通知规范：[automation-and-notifications.md](automation-and-notifications.md)
- 运维排障、备份恢复与 LOCK-P7 实机验收清单：[operations-and-acceptance.md](operations-and-acceptance.md)

---

## 5. LOCK-V2 双向控制与全功能升级（`feat/lock-v2`）

- **V2-P0 / P1（已验证）**：完成全量 30 项原厂功能对照与 `owner` 权限核验；补齐 `kwicdn.com`（`ims.kwicdn.com` / `mms.kwicdn.com`）媒体白名单、WS-REST 事件去重、360px 缩略图、日期/事件类型筛选与 `0/7/15/30` 天保留策略。
- **V2-P2 / P3（已验证）**：接入只读 WS RPC `GetDevicesAbility` / `GetDeviceInfo`（实机回读 `德川` `sVer=16 / hVer=49`、`RSSI=58`、`CMRFUNC=1` 与 15 项真实能力码）；修复单密码交互 Cookie（`legacy`）会话 403 问题，动态化 H5/PC 状态徽章。
- **V2-P4（门锁参数配置）**：`app/smart_lock/settings_codec.py` 按设备实报能力码门控 13 项参数读写，降低安全等级项强制二次确认 + 密码核验 + 哈希链审计。
- **V2-P5（临时密码）**：`app/smart_lock/passcodes.py` 支持一次性 / 限时 / 周期密码创建与撤销，数据库与日志严格零明文（仅存掩码与有效期，创建响应一次性展示）。
- **V2-P6（主动猫眼抓拍）**：`POST /api/lock/devices/{id}/snapshot` 支持 30 秒省电冷却的单次 `CMD_SELFVIEW` 抓拍；连续实时流与双向语音因厂商闭源 WASM 协议诚实保留在原厂「优智云家 App」。
- **V2-P7（联邦家庭成员）**：同步 `/api/locks/{did}/federal_users` 与 `/restapi/groups/{gid}/memberships`，支持按人员归并多类凭证及管理员可选云端别名同步。
- **V2-P8（飞书模式二图文通知）**：`app/feishu_media.py` 通过 `0600` Fernet 加密存储飞书自建应用凭据，默认关闭，开启后上传本地校准 JPEG 并附带卡片图片（5s 超时自动降级纯文本，严禁包含任何免验证开锁链接），并开放全部 10 类门锁通知开关与消息中心缩略图。
