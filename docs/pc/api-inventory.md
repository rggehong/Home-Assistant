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
