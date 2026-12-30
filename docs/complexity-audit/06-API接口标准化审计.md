# 06. API 接口标准化审计（CA-06）

## 一、196 个 API 路由分布

| 路由文件 | 路由数 | 主要前缀 | 审计结论 |
|---|---|---|---|
| `app/routers/appliances.py` | 48 | `/api/water-heater`, `/api/purifier`, `/api/oven`, `/api/aupu`, `/api/hotata`, `/api/dreame`, `/api/xiaomi-scale`, `/api/opple`, `/api/plug` | 文件偏大，含多套旧设备独立 schedules 接口 |
| `app/routers/media_health.py` | 37 | `/api/ezviz/*`, `/health`, `/api/system/diagnostics` | 萤石接口 31 个，整体清晰，回放有 `/playback` 与 `/playback/session` 两个入口 |
| `app/routers/automations.py` | 23 | `/api/automations/*`, `/api/capabilities` | 规范，已新增 `/api/automations/runs` |
| `app/routers/timers.py` | 15 | `/api/timers/*` | 规范，但与 4 套旧 schedule 接口并存 |
| `app/routers/web_auth.py` | 12 | `/`, `/h5`, `/admin`, `/api/auth/*`, `/config` | 含旧桌面版 `/` 与新 `/admin` 并存 |
| `app/routers/resources.py` | 12 | `/api/admin/resources/*` | PC 后台专属，规范 |
| `app/routers/aligenie.py` | 8 | `/aligenie/*`, `/api/aligenie/*`, `/api/ais-light/*` | 外部语音协议，含 14 处历史 `gree` 命名 |
| `app/routers/analytics.py` | 8 | `/api/admin/analytics/*` | PC 后台专属，规范 |
| `app/routers/ac_schedules.py` | 7 | `/api/devices`, `/devices/{id}`, `/api/schedules` | 含早期无 `/api` 前缀的历史兼容路径 `/devices/{device_id}` |
| `app/routers/scenes_alerts.py` | 7 | `/api/scenes/*`, `/api/alerts/*`, `/api/overview` | 规范 |
| `app/routers/identity.py` | 7 | `/api/admin/users/*`, `/api/admin/roles/*` | PC 后台专属，规范 |
| `app/routers/tv.py` | 6 | `/api/tv/*` | 规范 |
| `app/routers/audit.py` | 4 | `/api/admin/audit/*` | 规范 |
| `app/routers/realtime.py` | 2 | `/api/realtime/snapshot`, `/api/realtime/events` | 优秀，应扩大复用率 |

## 二、重复与待收敛接口清单

| 类别 | 重复接口组 | 建议 |
|---|---|---|
| 定时接口 5 套并存 | `/api/schedules` + `/api/purifier/schedules` + `/api/water-heater/schedules` + `/api/oven/schedules` + `/api/timers` | G7 统一由 `/api/timers` 承载，旧路径降级为兼容转发 |
| 空调旧路径 | `/devices/{device_id}/*` vs `/api/devices/*` | F 类暂保留兼容（外部/旧客户端可能引用），加弃用日志观察 |
| 回放双入口 | `POST /api/ezviz/{id}/playback`（原云端地址） vs `POST /api/ezviz/{id}/playback/session`（本地优先兼容 HLS） | 前端已全切 `playback/session`，旧 `/playback` 标记为兼容只读 |
| 首页初始化碎片 | 11 个单设备 `GET /api/*` vs `GET /api/realtime/snapshot` | G5 首页优先消费 `/api/realtime/snapshot` |
