# SmartHome Platform API 设计与安全规范

## 1. 认证与 CSRF 防护
- **统一依赖**：所有受保护路由必须使用 `app/core/auth.py` 提供的 `require_token`（读/写）与 `require_same_origin`（所有状态变更写操作 `POST`/`PUT`/`PATCH`/`DELETE`）。
- **认证方式**：
  1. 浏览器会话 Cookie（`gree_home_session`，HMAC-SHA256 签名，`HttpOnly` + `SameSite=Lax` + HTTPS 下 `Secure`）
  2. 非浏览器客户端请求头：`Authorization: Bearer <token>` 或 `X-Api-Token: <token>`
- **敏感凭据脱敏**：`GET /api/aligenie/setup`、`GET /api/aligenie/personal/setup` 等接口默认返回脱敏占位符，禁止在日志或初始化响应中回显完整密钥。

## 2. 路由与向后兼容原则
- 所有已有 `/api/*`、`/aligenie/*`、`/health`、`/h5`、`/desktop` 路由路径严格保持向后兼容，禁止无迁移方案的破坏性重命名。
- 路由表变更必须同步更新 `tests/test_router_registration.py` 并通过全量单测。

## 3. 响应与错误码规范
- 正常响应返回结构化 JSON；控制类接口需诚实返回设备确认状态（`ok` / `confirmed` / `offline` / `error`），严禁将“请求已发出”伪装为“设备已执行成功”。
- 标准 HTTP 状态码：
  - `401`：未登录或 Token 无效
  - `403`：跨站请求被 `require_same_origin` 拦截
  - `422`：参数校验失败或设备运行模式约束不允许（如 KFR-72LW 除湿模式禁调风速）
  - `502` / `504`：设备回读不一致或设备离线/超时

## 4. 健康检查接口
- `GET /health` 返回 `{ok, device_count, online_count, adapter_count, adapters}`，供 Systemd、Nginx 与 `scripts/health_check.py` 只读巡检使用。
