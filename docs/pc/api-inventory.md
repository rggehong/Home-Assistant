# 管理平台增量 API

所有 /api/admin/* 路由均复用 require_token；POST、PATCH、PUT、DELETE 另校验 require_same_origin。会话/令牌不得进入 URL。无效结构 422，拒绝 403，关联冲突 409，未迁移 503。DTO 与精确路径以各 router 和 tests/test_router_registration.py 为准，不接收厂商原始控制包。

## PC-11 /api/admin/resources

|方法与相对路径|请求 → 响应|
|---|---|
|GET 根|无 → devices / brands / rooms / categories，连接/授权字段区分未知|
|POST /devices；PATCH /devices/{device_id}|Register / DeviceEdit → ok,id|
|GET /devices/{device_id}/impact|无 → scenes / rules / timers / workflows|
|DELETE /devices/{device_id}|Remove 确认 → ok,id；仅平台标记|
|POST /rooms；PATCH /rooms/{room_id}；DELETE /rooms/{room_id}|Room / RoomEdit / RemoveRoom(target_id 允许空) → ok,id|
|POST /rooms/move|Move(device_ids,room_id) → ok,id|
|POST /categories；PATCH /categories/{category_id}|Category / CategoryEdit → ok,id|
|PATCH /brands/{brand_id}|Alias → ok,id|

既有 GET /api/scenes 增加 device_ids，用执行端原始 ID 关联，既有字段保留。PC-10 未另建厂商控制路径。

## PC-12 · /api/admin/analytics

GET /catalog → devices、rooms、capabilities；GET /latest → items；GET /history → items、grain、start、end、more；GET /history.csv 返回 UTF-8 CSV（另需导出权）。GET /energy → 分期、分房间、排行、趋势、当前功率及质量；GET /performance → devices、daily、operations。设备选择器 device_ids 逗号分隔、room_id；时间 start/end 为 UTC 秒左闭右开，实时/历史可选 capability；历史支持 grain=raw/hour/day/week/month，JSON 另有 offset、limit。GET /config 与 PUT /config 仅管理员，写入完整 {price:number|null, raw_days:int, hour_days:int, day_days:int, excluded:string[]}；有限值、有序校验，返回配置。校验错误 422；无授权 401/403；无库 503。

## PC-13 · 跨端认证、身份与审计

- POST /api/auth/login 增加可选 username，原 password 及 authenticated/expires_at 不变；GET /api/auth/status 与 POST /api/auth/logout 保持响应，增加服务端会话撤销。账号错误统一提示，登录限频；API token 和旧 v1 兼容，原家庭身份为 legacy。所有 require_token 路由统一叠加服务端权限与目标范围。见 [身份与角色](identity.md)。
- /api/admin 前缀：GET /me 返回本人身份、permissions、visible_devices；GET /users 返回可管理账号、角色上限、有效会话和授权选项；POST /users、PATCH /users/{user_id} 使用 username,name,role,enabled,expires_at,devices,rooms,scenes 创建或局部更新，创建另需 password。POST /users/{user_id}/password {password}、DELETE /sessions/{session_id} 以及 PUT /roles/{role_id} {permissions:string[]}。成功含 ok 或 id，详情以 app/routers/identity.py 为准。
- GET /api/admin/audit、GET /api/admin/audit/{event_id}、GET /api/admin/audit.csv。审计范围限定全域且 audit.read；导出额外要求 data.export。筛选 user、device_id、source、result、task、category、action、start/end，列表 limit/offset，响应 items、total、more。详情关联 request/command 和邻近样本，不推断外部操作。POST /api/admin/export {kind} 用于客户端 CSV 登记，未落盘拒绝。无日志编辑删除 API。
- 既有能力、场景、连接状态、AC 列表、视频/相册/事件列表按可见集裁剪，具体设备和图片按归属校验，限制聚合诊断/工作流和敏感配置；GET 历史不改变设备。自动化、定时及场景原业务 DTO 和协议不变，增加授权检查；软件拒绝可能返回 403，已撤权调度跳过或拒绝。媒体仍走原路由，直播静音单独授权，混音回放额外要求音频。业务写操作沿用同源校验。
