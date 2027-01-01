# 智能门锁安全架构、18 条红线与远程开锁规范

远程开锁直接关乎物理入户安全，SmartHome 在设计上采用**默认拒绝、多重门控、单次零重试、不可篡改审计**原则，严禁突破厂商原有「门外按门铃触发访客呼叫窗口」的安全边界。

---

## 1. 远程开锁三重门控（默认全关）

所有远程开锁请求必须同时满足以下全部门控条件，缺一不可：

1. **门控 1 · 全局远程开锁总开关**（`lock_unlock_policy.remote_unlock_enabled`）：默认 `False`（关闭），仅具备 `system.manage` + `lock.manage` 的管理员可在 PC 后台二次确认后开启。
2. **门控 2 · 硬件协议实机核验标志**（`lock_unlock_policy.hardware_verified`）：默认 `False`（未核验），仅在完成真实物理门铃与门锁联调核验后方由管理员显式开启。
3. **门控 3 · 逐人显式授权表**（`lock_unlock_grants`）：必须为具体家庭成员逐一显式授予开锁权限。**安全红线：即使超级管理员（`super`）也不会自动继承远程开锁权限**，必须显式写入授权记录。
4. **门控 4 · 真实活跃门铃呼叫窗口**：仅允许在当前存在未过期（默认 60s，可配 30–90s）、未被忽略且未被他人处理的门铃呼叫时发起开锁，平时无法主动远程开锁。
5. **门控 5 · 跨次开锁冷却保护**：默认 10s 冷却间隔，阻止连续快速重复开锁。

---

## 2. 认证与反 CSRF 强约束

- **严禁静态 API Token**：`app/routers/lock.py` 中的 `require_interactive_lock_session()` 在所有高危门锁接口（`policy`、`grants`、`webauthn`、`stepup`、`unlock`）入口显式拒绝 `X-Api-Token` 与 `Authorization: Bearer`，强制使用真实浏览器 Cookie 登录会话，且严格校验 `Origin` 与 `Sec-Fetch-Site: same-origin`。
- **二次强身份验证（Step-Up）**：
  - **HTTPS 优先 WebAuthn Passkey（iPhone Face ID / Touch ID）**：`app/smart_lock/webauthn.py` 纯 Python 实现 RFC 8949 有界 CBOR 解析与 `ES256`/`RS256` 验签，强制要求 `UP=1` 与 `UV=1`（用户生物/设备核验）、精确 `Origin` 与 `rpIdHash` 匹配，以及严格单调递增 `sign_count` 防克隆重放。
  - **局域网 HTTP 兜底**：支持 SmartHome 账号 PBKDF2-SHA256 登录密码二次验证。
  - **防爆破锁定**：连续 3 次二次认证失败立即锁定该账号 10 分钟（HTTP `429 stepup_locked`）。
  - **单次凭证**：二次认证签发 30 秒有效的随机 `stepup_token`（数据库仅存 SHA-256 哈希，绑定 `principal_id` 与 `call_id`），开锁时原子单次核销；同样单次核销 256-bit `unlock_nonce`。
- **零明文泄露**：密码、原厂 6 位安全密码（`vendor_pin`）、`secureToken`、`stepup_token`、`unlock_nonce` 均严禁写入数据库、日志、`localStorage`/`sessionStorage` 或 422 校验错误体（`app/main.py:safe_validation` 已脱敏 `/api/lock/calls/`）。

---

## 3. 并发抢占、零重试与零重放

| 风险场景 | 防护实现 |
| :--- | :--- |
| 多位家庭成员同时点击开锁 | SQLite `BEGIN IMMEDIATE` 原子 CAS 抢占呼叫，仅首位成员推进至 `unlocking` 并发出 1 条 WS 指令，其余成员立即收到 `handled_by_other` |
| 云端返回错误（如 `DEVICE_ERROR_PARAMS`）或网络超时 | `request_mfa_token` 与 `ws_client.send_ctrl_once` 严格 `max_retries=0`，前端同样零自动重试，直接失败并引导使用原厂 App |
| WebSocket 断线重连后延迟重放（幽灵开锁） | 每次 WS 建连生成独立 `ws_epoch_id`，呼叫绑定建连纪元；断线重连后 `send_ctrl_once` 立即抛 `WS_EPOCH_CHANGED` 拒绝发送，绝不入队列缓存 |
| 服务重启导致重启前呼叫被重放 | `SmartLockService.start()` 立即调用 `store.boot_invalidate_calls()`，将重启前所有残留未终结呼叫置为 `expired (server_restarted)` 并清空 `unlock_nonce` |
| 虚假开锁成功反馈 | `CtrlResponse` 仅代表云端接单（`accepted`）；仅在收到后续真实 `EventNotify UNLOCKED`（严格排除 `CRITICAL REMOTE_UNLOCK` 门铃提示）时才升级为 `unlocked_confirmed`，超时诚实降级为 `unconfirmed` |

---

## 4. 5 层自动化零开锁红线

智能门锁在自动化与定时系统中**永久严格只读**，由 5 道独立防线确保任何场景、规则或定时任务绝不可能触发开锁：
1. `app/automation/capabilities.py`：门锁仅暴露触发器与只读条件（`actions=()`, `schedule_supported=False`）；定时目录与校验函数硬排除 `lock` / `lock:*`。
2. `app/automation/validator.py`：硬拒绝所有目标为 `lock` / `lock:*` 或含 `unlock` 的动作（HTTP `422`），同时硬拒绝由门锁事件自动解除萤石摄像头隐私遮蔽。
3. `app/automation/device_hub.py`：执行入口遇到 `lock` / `lock:*` 直接抛出 `PermissionError`。
4. `app/admin_policy.py`：`permit_action()` 对 `lock` / `lock:*` 恒返回 `False`。
5. `app/smart_lock/adapter.py`：统一适配器 `execute()` 返回 `READ_ONLY` 拒绝。

---

## 5. 防篡改哈希链审计（`lock_audit_log`）

- 区别于 30 天定期清理的常规 `admin_audit`，`data/smart_lock.db` 中的 `lock_audit_log` **永久保留不裁剪**。
- 每条记录通过 `SHA256(prev_hash + "|" + canonical_fields)` 形成顺序哈希链；PC 管理后台「门锁审计日志」标签页实时校验并展示链完整性状态，支持筛选与 CSV 导出，同时将脱敏摘要镜像写入系统 `admin_audit`。
