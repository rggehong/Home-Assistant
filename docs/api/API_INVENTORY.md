# API 接口资产清单（API_INVENTORY）

- **审计基线**：Commit `7007630`（分支 `main`，与 `origin/main` 同步）
- **审计日期**：2026-12-27
- **统计口径**：FastAPI `app.routes` 中全部 `APIRoute`（不含 `/static` 静态挂载与自动 `HEAD`/`OPTIONS`）
- **接口总数**：**106** 条（需鉴权 `require_token`：**92** 条，公开/OAuth/Webhook/页面入口：**14** 条）

> 状态图例：`VERIFIED`（已通过实机只读/单测/页面验证）、`IMPLEMENTED`（已实现待实机写验证）、`UNUSED`（后端已实现但前端零调用）、`SECURITY_RISK`（返回凭据/需关注权限边界）。

| Method | Path | 鉴权 | Origin校验 | 前端调用方 | 状态 | 源码位置 |
| :--- | :--- | :---: | :---: | :--- | :---: | :--- |
| `GET` | `/` | 公开/专用 | — | — | `VERIFIED` | `app/routers/web_auth.py:26` |
| `POST` | `/aligenie/gateway` | 公开/专用 | 仅SameSite | — | `IMPLEMENTED` | `app/routers/aligenie.py:338` |
| `GET` | `/aligenie/oauth/authorize` | 公开/专用 | — | — | `IMPLEMENTED` | `app/routers/aligenie.py:70` |
| `POST` | `/aligenie/oauth/authorize` | 公开/专用 | 仅SameSite | — | `IMPLEMENTED` | `app/routers/aligenie.py:86` |
| `POST` | `/aligenie/oauth/token` | 公开/专用 | 仅SameSite | — | `IMPLEMENTED` | `app/routers/aligenie.py:118` |
| `POST` | `/aligenie/personal/webhook` | 公开/专用 | 仅SameSite | — | `IMPLEMENTED` | `app/routers/aligenie.py:576` |
| `GET` | `/aligenie/{verification_file}` | 公开/专用 | — | — | `IMPLEMENTED` | `app/routers/aligenie.py:606` |
| `GET` | `/api/ais-light` | ✅ | — | — | `UNUSED` | `app/routers/appliances.py:168` |
| `POST` | `/api/ais-light/bind` | ✅ | 仅SameSite | — | `UNUSED` | `app/routers/appliances.py:181` |
| `POST` | `/api/ais-light/command` | ✅ | 仅SameSite | — | `UNUSED` | `app/routers/appliances.py:173` |
| `GET` | `/api/alerts` | ✅ | — | — | `IMPLEMENTED` | `app/routers/scenes_alerts.py:48` |
| `GET` | `/api/alerts/config` | ✅ | — | scenes_alerts.js | `IMPLEMENTED` | `app/routers/scenes_alerts.py:58` |
| `PUT` | `/api/alerts/config` | ✅ | 仅SameSite | scenes_alerts.js | `IMPLEMENTED` | `app/routers/scenes_alerts.py:63` |
| `POST` | `/api/alerts/test` | ✅ | 仅SameSite | scenes_alerts.js | `IMPLEMENTED` | `app/routers/scenes_alerts.py:73` |
| `GET` | `/api/aligenie/personal/setup` | ✅ | — | — | `SECURITY_RISK` | `app/routers/aligenie.py:560` |
| `GET` | `/api/aligenie/setup` | ✅ | — | — | `SECURITY_RISK` | `app/routers/aligenie.py:25` |
| `GET` | `/api/aupu` | ✅ | — | app.js, h5.js, home_dashboard.js | `VERIFIED` | `app/routers/appliances.py:28` |
| `POST` | `/api/aupu/command` | ✅ | 仅SameSite | app.js, h5.js | `IMPLEMENTED` | `app/routers/appliances.py:82` |
| `POST` | `/api/aupu/qr/start` | ✅ | 仅SameSite | app.js, h5.js | `IMPLEMENTED` | `app/routers/appliances.py:33` |
| `GET` | `/api/aupu/qr/{session_id}` | ✅ | — | app.js, h5.js | `IMPLEMENTED` | `app/routers/appliances.py:41` |
| `POST` | `/api/aupu/timed-mode` | ✅ | 仅SameSite | h5.js | `IMPLEMENTED` | `app/routers/appliances.py:95` |
| `POST` | `/api/auth/login` | 公开/专用 | 仅SameSite | app.js, h5.js | `IMPLEMENTED` | `app/routers/web_auth.py:57` |
| `POST` | `/api/auth/logout` | 公开/专用 | 仅SameSite | app.js, h5.js | `IMPLEMENTED` | `app/routers/web_auth.py:104` |
| `GET` | `/api/auth/status` | 公开/专用 | — | — | `IMPLEMENTED` | `app/routers/web_auth.py:97` |
| `GET` | `/api/automations` | ✅ | — | automations.js | `VERIFIED` | `app/routers/automations.py:124` |
| `POST` | `/api/automations` | ✅ | ✅ | automations.js | `IMPLEMENTED` | `app/routers/automations.py:136` |
| `GET` | `/api/automations/capabilities` | ✅ | — | automations.js | `VERIFIED` | `app/routers/automations.py:35` |
| `GET` | `/api/automations/logs/list` | ✅ | — | automations.js | `VERIFIED` | `app/routers/automations.py:105` |
| `POST` | `/api/automations/reorder` | ✅ | ✅ | automations.js | `IMPLEMENTED` | `app/routers/automations.py:147` |
| `GET` | `/api/automations/status/summary` | ✅ | — | automations.js | `VERIFIED` | `app/routers/automations.py:56` |
| `GET` | `/api/automations/tasks/list` | ✅ | — | — | `UNUSED` | `app/routers/automations.py:69` |
| `POST` | `/api/automations/tasks/{task_id}/cancel` | ✅ | ✅ | automations.js | `IMPLEMENTED` | `app/routers/automations.py:80` |
| `POST` | `/api/automations/tasks/{task_id}/extend` | ✅ | ✅ | automations.js | `IMPLEMENTED` | `app/routers/automations.py:90` |
| `DELETE` | `/api/automations/{automation_id}` | ✅ | ✅ | automations.js | `IMPLEMENTED` | `app/routers/automations.py:186` |
| `GET` | `/api/automations/{automation_id}` | ✅ | — | automations.js | `VERIFIED` | `app/routers/automations.py:158` |
| `PUT` | `/api/automations/{automation_id}` | ✅ | ✅ | automations.js | `IMPLEMENTED` | `app/routers/automations.py:169` |
| `POST` | `/api/automations/{automation_id}/run` | ✅ | ✅ | automations.js | `IMPLEMENTED` | `app/routers/automations.py:197` |
| `GET` | `/api/devices` | ✅ | — | app.js, h5.js | `VERIFIED` | `app/routers/ac_schedules.py:13` |
| `GET` | `/api/devices/{device_id}` | ✅ | — | app.js, desktop_dashboard.js, h5.js, home_dashboard.js | `VERIFIED` | `app/routers/ac_schedules.py:27` |
| `POST` | `/api/devices/{device_id}/command` | ✅ | 仅SameSite | app.js, desktop_dashboard.js, h5.js, home_dashboard.js | `IMPLEMENTED` | `app/routers/ac_schedules.py:35` |
| `POST` | `/api/discover` | ✅ | 仅SameSite | — | `UNUSED` | `app/routers/ac_schedules.py:22` |
| `GET` | `/api/dreame` | ✅ | — | app.js, h5.js, home_dashboard.js | `VERIFIED` | `app/routers/appliances.py:459` |
| `POST` | `/api/dreame/command` | ✅ | 仅SameSite | app.js, h5.js | `IMPLEMENTED` | `app/routers/appliances.py:472` |
| `POST` | `/api/dreame/login` | ✅ | 仅SameSite | app.js, h5.js | `IMPLEMENTED` | `app/routers/appliances.py:464` |
| `POST` | `/api/dreame/setting` | ✅ | 仅SameSite | app.js, h5.js | `IMPLEMENTED` | `app/routers/appliances.py:480` |
| `GET` | `/api/ezviz` | ✅ | — | app.js, h5.js, home_dashboard.js | `VERIFIED` | `app/routers/media_health.py:66` |
| `GET` | `/api/ezviz/{camera_id}/live.mjpeg` | ✅ | — | app.js, h5.js, home_dashboard.js | `IMPLEMENTED` | `app/routers/media_health.py:86` |
| `GET` | `/api/ezviz/{camera_id}/snapshot` | ✅ | — | app.js, h5.js, home_dashboard.js | `IMPLEMENTED` | `app/routers/media_health.py:71` |
| `GET` | `/api/hood` | ✅ | — | desktop_dashboard.js, home_dashboard.js, kitchen_panels.js | `VERIFIED` | `app/routers/appliances.py:270` |
| `POST` | `/api/hood/command` | ✅ | ✅ | desktop_dashboard.js, home_dashboard.js, kitchen_panels.js | `IMPLEMENTED` | `app/routers/appliances.py:289` |
| `GET` | `/api/hotata` | ✅ | — | app.js, h5.js | `VERIFIED` | `app/routers/appliances.py:103` |
| `POST` | `/api/hotata/command` | ✅ | 仅SameSite | app.js, h5.js | `IMPLEMENTED` | `app/routers/appliances.py:116` |
| `POST` | `/api/hotata/login` | ✅ | 仅SameSite | app.js, h5.js | `IMPLEMENTED` | `app/routers/appliances.py:108` |
| `PUT` | `/api/hotata/settings` | ✅ | 仅SameSite | app.js, h5.js | `IMPLEMENTED` | `app/routers/appliances.py:124` |
| `GET` | `/api/opple` | ✅ | — | app.js, h5.js, home_dashboard.js | `VERIFIED` | `app/routers/appliances.py:150` |
| `POST` | `/api/opple/command` | ✅ | 仅SameSite | app.js, desktop_dashboard.js, h5.js, home_dashboard.js | `IMPLEMENTED` | `app/routers/appliances.py:155` |
| `GET` | `/api/oven` | ✅ | — | desktop_dashboard.js, home_dashboard.js, kitchen_panels.js | `VERIFIED` | `app/routers/appliances.py:299` |
| `POST` | `/api/oven/command` | ✅ | ✅ | kitchen_panels.js | `IMPLEMENTED` | `app/routers/appliances.py:304` |
| `GET` | `/api/oven/schedules` | ✅ | — | kitchen_panels.js | `IMPLEMENTED` | `app/routers/appliances.py:314` |
| `POST` | `/api/oven/schedules` | ✅ | 仅SameSite | kitchen_panels.js | `IMPLEMENTED` | `app/routers/appliances.py:319` |
| `DELETE` | `/api/oven/schedules/{rule_id}` | ✅ | 仅SameSite | kitchen_panels.js | `IMPLEMENTED` | `app/routers/appliances.py:341` |
| `PUT` | `/api/oven/schedules/{rule_id}` | ✅ | 仅SameSite | kitchen_panels.js | `IMPLEMENTED` | `app/routers/appliances.py:328` |
| `GET` | `/api/overview` | ✅ | — | desktop_dashboard.js, home_dashboard.js, scenes_alerts.js | `VERIFIED` | `app/routers/scenes_alerts.py:43` |
| `GET` | `/api/plug` | ✅ | — | app.js, h5.js, home_dashboard.js | `VERIFIED` | `app/routers/appliances.py:132` |
| `POST` | `/api/plug/command` | ✅ | 仅SameSite | app.js, desktop_dashboard.js, h5.js, home_dashboard.js | `IMPLEMENTED` | `app/routers/appliances.py:137` |
| `GET` | `/api/purifier` | ✅ | — | home_dashboard.js, purifier.js | `VERIFIED` | `app/routers/appliances.py:189` |
| `POST` | `/api/purifier/captcha` | ✅ | 仅SameSite | purifier.js | `IMPLEMENTED` | `app/routers/appliances.py:229` |
| `POST` | `/api/purifier/command` | ✅ | ✅ | desktop_dashboard.js, home_dashboard.js, purifier.js | `IMPLEMENTED` | `app/routers/appliances.py:245` |
| `POST` | `/api/purifier/login` | ✅ | 仅SameSite | purifier.js | `IMPLEMENTED` | `app/routers/appliances.py:237` |
| `GET` | `/api/purifier/schedules` | ✅ | — | purifier_schedules.js | `IMPLEMENTED` | `app/routers/appliances.py:194` |
| `POST` | `/api/purifier/schedules` | ✅ | 仅SameSite | purifier_schedules.js | `IMPLEMENTED` | `app/routers/appliances.py:199` |
| `DELETE` | `/api/purifier/schedules/{rule_id}` | ✅ | 仅SameSite | purifier_schedules.js | `IMPLEMENTED` | `app/routers/appliances.py:219` |
| `PUT` | `/api/purifier/schedules/{rule_id}` | ✅ | 仅SameSite | purifier_schedules.js | `IMPLEMENTED` | `app/routers/appliances.py:208` |
| `GET` | `/api/scenes` | ✅ | — | desktop_dashboard.js, home_dashboard.js, scenes_alerts.js | `VERIFIED` | `app/routers/scenes_alerts.py:28` |
| `POST` | `/api/scenes/{scene_id}/run` | ✅ | 仅SameSite | desktop_dashboard.js, home_dashboard.js, scenes_alerts.js | `IMPLEMENTED` | `app/routers/scenes_alerts.py:33` |
| `GET` | `/api/schedules` | ✅ | — | app.js, h5.js | `IMPLEMENTED` | `app/routers/ac_schedules.py:43` |
| `POST` | `/api/schedules` | ✅ | 仅SameSite | app.js, h5.js | `IMPLEMENTED` | `app/routers/ac_schedules.py:52` |
| `DELETE` | `/api/schedules/{schedule_id}` | ✅ | 仅SameSite | app.js, h5.js | `IMPLEMENTED` | `app/routers/ac_schedules.py:75` |
| `GET` | `/api/tmall` | ✅ | — | app.js, h5.js | `VERIFIED` | `app/routers/appliances.py:452` |
| `GET` | `/api/tv` | ✅ | — | app.js, desktop_dashboard.js, h5.js, home_dashboard.js | `VERIFIED` | `app/routers/tv.py:13` |
| `POST` | `/api/tv/apps/{app_id}` | ✅ | 仅SameSite | app.js, h5.js | `IMPLEMENTED` | `app/routers/tv.py:39` |
| `POST` | `/api/tv/cleanup` | ✅ | 仅SameSite | app.js, h5.js | `IMPLEMENTED` | `app/routers/tv.py:47` |
| `POST` | `/api/tv/command` | ✅ | 仅SameSite | app.js, desktop_dashboard.js, h5.js, home_dashboard.js | `IMPLEMENTED` | `app/routers/tv.py:55` |
| `GET` | `/api/tv/foreground` | ✅ | — | app.js, h5.js | `IMPLEMENTED` | `app/routers/tv.py:31` |
| `GET` | `/api/tv/screenshot` | ✅ | — | app.js, h5.js | `IMPLEMENTED` | `app/routers/tv.py:18` |
| `GET` | `/api/water-heater` | ✅ | — | app.js, desktop_dashboard.js, h5.js, home_dashboard.js, water_heater.js | `VERIFIED` | `app/routers/appliances.py:351` |
| `POST` | `/api/water-heater/auth/begin` | ✅ | 仅SameSite | water_heater.js | `IMPLEMENTED` | `app/routers/appliances.py:356` |
| `POST` | `/api/water-heater/auth/logout` | ✅ | 仅SameSite | water_heater.js | `IMPLEMENTED` | `app/routers/appliances.py:383` |
| `POST` | `/api/water-heater/auth/send-code` | ✅ | 仅SameSite | water_heater.js | `IMPLEMENTED` | `app/routers/appliances.py:365` |
| `POST` | `/api/water-heater/auth/verify` | ✅ | 仅SameSite | water_heater.js | `IMPLEMENTED` | `app/routers/appliances.py:374` |
| `POST` | `/api/water-heater/command` | ✅ | ✅ | desktop_dashboard.js, home_dashboard.js, water_heater.js | `IMPLEMENTED` | `app/routers/appliances.py:395` |
| `GET` | `/api/water-heater/schedules` | ✅ | — | water_heater.js | `IMPLEMENTED` | `app/routers/appliances.py:415` |
| `POST` | `/api/water-heater/schedules` | ✅ | 仅SameSite | water_heater.js | `IMPLEMENTED` | `app/routers/appliances.py:420` |
| `DELETE` | `/api/water-heater/schedules/{rule_id}` | ✅ | 仅SameSite | water_heater.js | `IMPLEMENTED` | `app/routers/appliances.py:440` |
| `PUT` | `/api/water-heater/schedules/{rule_id}` | ✅ | 仅SameSite | water_heater.js | `IMPLEMENTED` | `app/routers/appliances.py:429` |
| `POST` | `/api/water-heater/select` | ✅ | 仅SameSite | water_heater.js | `IMPLEMENTED` | `app/routers/appliances.py:389` |
| `GET` | `/api/xiaomi-scale` | ✅ | — | h5.js | `IMPLEMENTED` | `app/routers/media_health.py:16` |
| `GET` | `/api/xiaomi-scale/export` | ✅ | — | h5.js | `IMPLEMENTED` | `app/routers/media_health.py:44` |
| `GET` | `/api/xiaomi-scale/history` | ✅ | — | h5.js | `IMPLEMENTED` | `app/routers/media_health.py:21` |
| `GET` | `/api/xiaomi-scale/preferences` | ✅ | — | h5.js | `IMPLEMENTED` | `app/routers/media_health.py:31` |
| `PUT` | `/api/xiaomi-scale/preferences` | ✅ | 仅SameSite | h5.js | `IMPLEMENTED` | `app/routers/media_health.py:36` |
| `GET` | `/api/xiaomi-scale/summary` | ✅ | — | h5.js | `IMPLEMENTED` | `app/routers/media_health.py:26` |
| `GET` | `/desktop` | 公开/专用 | — | — | `VERIFIED` | `app/routers/web_auth.py:42` |
| `GET` | `/favicon.ico` | 公开/专用 | — | — | `VERIFIED` | `app/routers/web_auth.py:17` |
| `GET` | `/h5` | 公开/专用 | — | app_nav.js, index.html | `VERIFIED` | `app/routers/web_auth.py:34` |
| `GET` | `/health` | 公开/专用 | — | — | `VERIFIED` | `app/routers/web_auth.py:50` |

## 非 HTTP / 协议通道资产

| 通道类型 | 模块 | 目标/Topic | 说明 |
| :--- | :--- | :--- | :--- |
| **MQTT over TLS (8883)** | `app/huawei_cloud/mqtt_client.py` + `app/water_heater.py` | 订阅 `/smartHome/signaltrans/v2/categories/command`（QoS 2）；发布 QoS 1 | 华为智慧生活 A.O. Smith 燃气热水器控制与状态推送 |
| **UDP LAN (7000)** | `app/gree_feedback.py` + `app/main.py` | 局域网广播/单播 + `dat` 回包校验 | 3 台格力空调（`KFR-72LW` / `KFR-35GW ×2`）加密通信 |
| **miIO LAN UDP** | `app/aupu.py`、`app/plug.py` | 局域网直连 | 奥普浴霸 Q360A-Pro、米家智能插座 3 |
| **Opple LAN** | `app/opple.py` | 局域网直连 | 欧普智能照明 |
| **BRAVIA HTTP + ADB** | `app/sony.py` | HTTP 控制 + ADB 前台识别/截图/清理 | 索尼电视 K-75XR51Z |
| **MJPEG Streaming** | `app/ezviz.py` | `GET /api/ezviz/{camera_id}/live.mjpeg` | 萤石摄像头本地 RTSP → MJPEG 转发 |
| **Cloud HTTPS REST** | `app/purifier.py`、`app/ailink_kitchen.py`、`app/hotata.py`、`app/dreame.py` | AI-LiNK / 好太太 / 追觅云端 | 净水机、油烟机、蒸烤箱、晾衣机、扫地机 |
| **OAuth2 / Webhook** | `app/routers/aligenie.py` | `/aligenie/*` | 天猫精灵智能家居技能网关与个人技能 Webhook |
| **BLE (subprocess)** | `app/xiaomi_scale.py`、`app/ais_light.py` | 本地蓝牙扫描/指令 | 小米体脂秤采集、天猫精灵蓝牙灯具（`ais-light` 前端未接） |
