# API 接口全量审计报告（API_AUDIT_REPORT）

- **审计基线**：Commit `7007630`（分支 `main`，与 `origin/main` 完全同步）
- **审计范围**：阶段 A0–A5（纯只读源码审计、静态安全扫描、调用链对齐、协议与设备能力覆盖分析；未修改任何业务代码，未调用有副作用的真实写接口）

---

## 一、核心统计指标

| 指标 | 数值 | 说明 |
| :--- | :---: | :--- |
| **已发现 FastAPI `APIRoute` 总数** | **106** | 不含 `/static` 静态挂载与自动 `HEAD`/`OPTIONS` |
| **需鉴权接口（`require_token`）** | **92** | 支持 `Authorization: Bearer`、`X-API-Token` 与 `HttpOnly + SameSite=Strict` 会话 Cookie |
| **公开 / 专用鉴权入口** | **14** | 含 HTML 页面（3）、`/health`、`/favicon.ico`、登录/登出/状态（3）、AliGenie OAuth/Webhook/验证文件（6） |
| **后端有实现但前端零调用（`UNUSED`）** | **9** | 其中 5 条为真实未接入业务/管理接口，4 条为内部/运维/设置接口 |
| **前端动态调用无法匹配后端路由** | **0** | 全部动态路径模板（`${id}`）均与后端路由 100% 对齐 |
| **已接入但功能子集/部分实现** | **5 类设备** | 见 `DEVICE_CAPABILITY_MATRIX.md` |

---

## 二、问题清单与风险分级

### P1 — 功能覆盖缺失 / 状态同步可靠性

1. **自动化引擎 `device_hub.py` 设备与属性覆盖不全**（`MISSING` / `PARTIAL`）
   - **位置**：`app/automation/device_hub.py:28-185`
   - **现象**：蒸烤箱（`oven`）、好太太晾衣机（`hotata`）、萤石摄像头（`ezviz`）、蓝牙灯具（`ais-light`）未接入自动化引擎；格力空调（`ac:*`）未暴露风速、上下/左右风向、睡眠、静音、下出风、防直吹、强劲、健康等属性；追觅扫地机（`dreame`）仅只读不可执行启停/回充动作。
   - **建议修复**：在 A6 阶段按优先级补齐 `oven`（保留炉门关闭安全校验）、`ac:*` 扩展属性、`dreame` 启停/回充及 `purifier` 保温温度/补水模式。

2. **格力空调电辅热协议未确认**（`PARTIAL` / `UNVERIFIED`）
   - **位置**：`app/main.py:386-388`
   - **现象**：`auxiliary_heat` 固定返回 `HTTP 422`（`StHt` 属性实为 8℃ 防冻保护，并非电辅热）。前端已通过 `[hidden]` 隐藏该按钮避免误点。
   - **建议修复**：保留现状并维持 `422` 保护，如需支持须先对实机协议抓包确认。

3. **华为 MQTT 推送缺少显式消息 ID 去重与重连退避观测**（`PARTIAL`）
   - **位置**：`app/water_heater.py:443`、`app/huawei_cloud/mqtt_client.py:283-375`
   - **现象**：已正确使用 TLS（`client.tls_set()`）、QoS 2 订阅 / QoS 1 发布及状态回读确认，但 `_handle_mqtt_message` 未基于 Broker `msgId`/时间戳显式丢弃乱序旧包，且重连健康度未通过 `/health` 或诊断接口暴露。
   - **建议修复**：在 `water_heater.py` 增加轻量时间戳/属性版本号比较与 MQTT 连接状态字段。

---

### P2 — 安全一致性、CSRF 加固与未使用接口

4. **写接口 `Origin` / `Sec-Fetch-Site` 校验不一致且存在 4 份重复实现**（`INCONSISTENT` / `SECURITY_RISK`）
   - **位置**：`app/routers/appliances.py:249-285,397-404`、`app/routers/automations.py:23-31`
   - **现象**：Session Cookie 已启用 `HttpOnly + SameSite=Strict`（基础 CSRF 防护有效），但仅 11 个写接口（净水机/热水器/油烟机/蒸烤箱命令 + 7 个自动化写接口）显式校验了 `Origin`、`Sec-Fetch-Site` 与 `Content-Type: application/json`，其余 **40 个**写接口未显式调用同源校验；且校验函数在 2 个文件中重复写了 4 份。
   - **建议修复**：抽取统一 FastAPI 依赖 `require_same_origin(request)`，挂载至全部 Cookie 可调用的写路由。

5. **AliGenie 设置接口直接返回明文凭据**（`SECURITY_RISK`）
   - **位置**：`app/routers/aligenie.py:25-27`（`include_secret=True`）、`app/routers/aligenie.py:560-572`（返回 `header_value: token`）
   - **现象**：虽受 `require_token` 保护且无前端页面直接调用，但一旦 Session 泄露即可直接读出天猫精灵 OAuth `client_secret` 与 Webhook Token。
   - **建议修复**：增加 `Origin` 校验并默认脱敏，仅在显式参数 + 二次校验时返回完整密钥（或仅允许本机 `X-API-Token` 调用）。

6. **已实现但未接入前端的 API（`UNUSED`）**
   - `/api/ais-light`、`POST /api/ais-light/bind`、`POST /api/ais-light/command`（3 条，蓝牙灯具后端完整，H5/桌面端均无入口）
   - `POST /api/discover`（手动触发格力空调重新发现，无前端按钮）
   - `GET /api/automations/tasks/list`（前端实际从 `/api/automations/status/summary` 获取延时任务，可评估是否保留供运维/外部调用）
   - `GET /api/aligenie/setup`、`GET /api/aligenie/personal/setup`（仅运维脚本使用）

---

### P3 — 性能、可维护性与文档规范

7. **H5 轮询间隔字典缺少 `hood`、`oven` 显式配置**（`INCONSISTENT`）
   - **位置**：`app/static/h5.js:90-104`
   - **现象**：`realtimeRefreshIntervals` 未显式列出 `hood`、`oven`，目前回退至默认 `10_000ms`；建议显式声明便于后续按云端配额调优。

8. **好太太晾衣机主动轮询保持关闭（设计决策，非缺陷）**
   - `hotata: 0` 为避免与好太太官方 App 抢占云端会话而特意关闭，保留现状。

9. **安全扫描正向确认项（无风险）**
   - 全局扫描 `subprocess` 调用（`app/tmall.py`、`app/ezviz.py`、`app/xiaomi_scale.py`、`app/ais_light.py`、`app/sony.py`）全部使用参数列表（**无 `shell=True`**）。
   - 全局未发现明文凭据/Token/密码打印日志（`NO_CREDENTIAL_LOGS`）。
   - 登录接口 `/api/auth/login` 已配备基于客户端地址的失败计数限流（`429 + Retry-After`）与恒定时间比对 `_same_secret` + `0.35s` 延时防爆破。
   - 全部 SQLite 查询使用参数化占位符，无拼接 SQL 注入风险。

---

## 三、修复优先级与 A6 实施计划（待人工确认）

| 阶段 | 优先级 | 内容 | 预计改动范围 |
| :--- | :---: | :--- | :--- |
| **A6-1** | P2 | 抽取统一 `require_same_origin` 依赖并覆盖全部写接口 + AliGenie setup 接口默认脱敏 | `app/main.py`、`app/routers/*.py` |
| **A6-2** | P1 | 补齐自动化引擎 `device_hub.py` 设备与属性（`oven`、`ac:*` 全量控制、`dreame` 动作、`purifier` 设定） | `app/automation/device_hub.py` + 单测 |
| **A6-3** | P1 | 华为 MQTT 消息乱序防护（时间戳/属性版本比对）与连接状态诊断透出 | `app/water_heater.py`、`app/huawei_cloud/mqtt_client.py` |
| **A6-4** | P2/P3 | `h5.js` 显式声明 `hood`/`oven` 轮询周期；按需决定是否接入 `ais-light` 前端卡片与手动「重新发现空调」按钮 | `app/static/h5.js`、视决策决定 |

---

## 四、下一阶段建议

- **当前已按要求停止在 A5，未修改任何核心业务代码，未执行任何真实设备写操作。**
- 请确认您希望推进 **A6-1 ~ A6-4** 中的哪些项；确认后建议使用 **标准级 Medium 模型** 按批次实施并执行完整回归测试（`A7`）。

---

## 五、执行记录（A6/A7 已完成）

- **Phase R1–R3** 已于 2026-12-27 全部实施完成并通过 `sudo ./deploy/verify-and-restart.sh`（**166/166 Python 单测 + 全量 Node 测试 + `SERVICE_HEALTHY`**）。
- 复核额外发现并同步修复 `app/automation/device_hub.py` 中 `opple` → `opple_light`（BUG-1）与 `temperature` → `target_temperature`（BUG-2）两处真实运行时缺陷。
- 暂缓项保持不动：`ais-light` 前端接入（CAP-4）、格力空调独立电辅热（`auxiliary_heat`）。

---

## 六、A6-AC 客厅格力空调专项只读审计（AC-0 / AC-1 / AC-2）

- **审计对象**：客厅 `KFR-72LW`（`model_id=110007e000019`，`firmware=362001065701+U-WB04MAV1.70.bin`），与主卧/次卧 `KFR-35GW`（`U-WB04EMAV1.16.bin`）严格隔离。
- **核心发现（当前实现缺陷）**：
  1. **模式约束全面缺失**：后端 `_desired_properties()`、前端 `h5.js` 与自动化 `device_hub.py` 均未执行说明书规定的模式限制（自动模式禁调温/睡眠/静音/强劲；除湿模式强制低风且禁睡眠/静音/强劲；送风模式禁睡眠/静音/强劲）。
  2. **静音/强劲互斥未收口**：协议中 `Quiet`(0/2)、`Tur`(0/1)、`WdSpd`(0-5) 为独立字段，但说明书将静音/强劲纳入风速循环且限定制冷/制热模式；前后端目前允许同时勾选静音与强劲，切换模式时未按回执即时清理受限草稿状态。
  3. **`xfan`（`Blo`）能力标志未序列化**：`_serialize()` 已输出 `xfan` 当前值，但未在 `capabilities` 对象内输出 `xfan` 布尔能力位，导致 H5 与能力注册表无法自动感知。
  4. **已查询但未暴露字段**：`StHt`（8℃保温）与 `SvSt`（节能）随 `greeclimate.Props` 每次都会回包，但尚未序列化或只读核验。
- **未知/未确认协议结论（严格保守，零猜测写入）**：
  - **电辅热（三态：自动/开/关）**：`StHt` 已确认语义为 8℃保温而非电辅热；`AssHeat`/`ELHeat` 均未在 `KFR-72LW` 固件上获可靠证实。继续保留 HTTP `422` 拦截与前端隐藏。
  - **8℃保温（`StHt`）**：待用户在制热模式下用物理遥控开启后，通过只读 `raw_properties["StHt"]` 验证回显，再评估只读/写入接入。
  - **自动清洁（`CL`）、化霜状态（`Defrost`）、设备故障代码**：均不在 `greeclimate.Props` 内，社区字段未在 `U-WB04MAV1.70.bin` 验证，暂不发猜测性 UDP 写指令。
- **下一步实施建议（待人工确认后进入 AC-3）**：
  - **AC-3（推荐 Medium）**：在 `app/automation/capabilities.py` 与 `app/main.py` 建立**设备级运行模式约束校验**（仅依据已确认的客厅说明书规则，校验后端 API 与自动化引擎），补齐 `capabilities.xfan` 输出与 `StHt` 只读诊断字段。
  - **AC-4（推荐 Medium）**：H5 客厅空调页按模式动态禁用受限控件并显示原因文案；静音/强劲与风速状态保持语义同步；保留单屏无滚动布局。
  - **AC-5（推荐 Medium）**：自动化引擎复用统一模式约束，拦截如“除湿+高风”、“送风+睡眠”等非法规则。
  - **AC-6（推荐 Medium）**：单测回归 + 实机只读/受控验证 + 文档收口。

### 实机只读协议定型补记（2026-12-27，`KFR-72LW` / `U-WB04MAV1.70.bin`）
- **电辅热三态 `AssHt` 已 100% 实机对照锁定（纯只读 `t: "status"` 抓包）**：
  - `AssHt = 0` → **辅热关（`off`）**
  - `AssHt = 1` → **辅热开（`on`）**
  - `AssHt = 2` → **自动辅热 / 无显示（`auto`）**
- **同批固件回包确认的其他隐藏字段**：`Defrost`（化霜，实测 `0`）、`AutoClean`（自动清洁，实测 `0`）、`TmrOn` / `TmrOff`（设备原生定时，实测 `0`）。
- **明确被 `U-WB04MAV1.70.bin` 丢弃的候选字段**：`AssHeat`、`ELHeat`、`Clean`、`ClnPro`、`ErrType`、`Error`、`ErrCode`、`Fault`、`FaultCode`、`Lock`、`KeyLock`、`ChLock`、`LC`、`Tmr`、`Time`、`OutTem`、`RoomTem`、`IndoorTem`。
- **关于 `StHt`**：本轮用户遥控长按 3 秒 `模式 + -` 触发遥控器锁键（`+` 与 `-` 3 秒可解锁），`StHt` 仍保持基线 `0`，暂保持只读暴露，待后续需要时验证。

### AC-6 最终线上核验与收口（2026-12-27）
- **状态**：`AC-0` ~ `AC-6` 全部完成（**199/199 Python 单测 + 全量 Node 安全/导航回归**全通）。
- **线上只读核验通过**：
  - `GET /h5` 确认加载 `h5_theme_v21.css?v=9` 与 `h5.js?v=79`，含 `#auxHeatRow`、`#acModeHint`、`#acDiagBadges`、`#acDiscoverButton`。
  - `GET /api/devices?refresh=true` 客厅 `KFR-72LW` 实时返回 `mode=Heat`、`auxiliary_heat_mode=auto`、`steady_heat=false`、`defrost=false`、`auto_clean=false`、`timer_on=0`、`timer_off=0`；主卧/次卧 `KFR-35GW` 严格隔离（扩展能力位均为 `false` / 字段为 `null`）。
  - `GET /api/capabilities` 返回 `version=1.0`、`16` 台设备实例、`92` 项能力（`70` 可写、`15` 支持定时）。
- **手机端实操日志**：`192.168.0.110` 连续 7 次 `POST /api/devices/9424b8449f78/command` 全部返回 `200 OK`（均经 `t: "dat"` 回读确认，无 `422`/`502`/`504` 报错）。
