# SmartHome Platform 全量设备接入与功能支持矩阵 (`docs/device-matrix.md`)

> **口径声明**：本表严格区分 **适配器已注册**、**设备已接入**、**功能已实现**、**实机已验证** 与 **待实机验证**；基于 `2026-12-29` 实机只读探测与源码审查，绝不以“测试通过”冒充“实机验证通过”。

| 设备品牌与类型 | 接入方式与鉴权 | 底层驱动 / 统一适配器位置 | 已实现功能 | 尚未实现 / 限制 | 状态获取 / 控制方式 | 自动化 / 定时支持 | 实机验证状态 |
| :--- | :--- | :--- | :--- | :--- | :--- | :---: | :--- |
| **格力空调**（客厅 KFR-72LW + 主卧/次卧 KFR-35GW） | 局域网 UDP 7000 + MAC 绑定密钥 | `app/adapters/gree/ac.py`（`GreeACAdapter`）+ `app/gree_feedback.py` | 开关、模式、16–30℃（0.5℃ 步进）、风速、扫风、下出风/防直吹、静音/强劲/睡眠/健康/屏显、KFR-72LW 三态电辅热 `AssHt` 与模式约束、化霜/自动清洁只读 | 自动清洁/8℃保温不开放无人值守写控制 | 主动轮询 + 控制后强制回读 `set_verified` | ✅ / ✅ | **已实机验证**（3/3 在线） |
| **奥普浴霸**（Q360A-Pro） | 局域网 MiIO（Token 加密） | `app/aupu.py` / `AupuBathHeaterAdapter` | 7 模式切换（待机/弱暖/强暖/吹风/换气/干燥/杀菌）、主灯/外接灯、定时关机 | 定时中心仅允许定时关机（安全策略） | 局域网轮询 + 控制回读 | ✅ / ✅ | **已实机验证**（在线） |
| **华为云/史密斯燃气热水器**（JSQ-SJS） | 华为智慧生活 OAuth2 + HTTP + MQTT | `app/water_heater.py` + `app/huawei_cloud/` / `HuaweiWaterHeaterAdapter` | 开关、设定温度（35–60℃）、一键零冷水（含自动关闭倒计时）、增容、模式、零冷水定时 | 实机重启后 MQTT 推送处于 `stopped`（当前靠 HTTP 轮询） | HTTP 轮询 + `command_confirmed` 校验 | ✅ / ✅ | **已实机验证**（云在线，MQTT 待查） |
| **史密斯净水机**（DR1600HF2） | AI-LiNK 云端短信登录 + Token | `app/purifier.py` + `app/purifier_schedules.py` / `AOSmithPurifierAdapter` | 加热开关、保温温度、补水模式、净水/原水 TDS、实时热水温度、滤芯寿命、定时加热 | 云端 OFF 确认偶发 >12.8s 返回 `unconfirmed`；P9-Fix 已修复 `device_hub` 读列表崩溃 | 云端 HTTP（支持 `force=True` 绕过缓存） | ✅ / ✅ | **已实机验证**（在线；OFF 延迟待观察） |
| **欧普智能灯** | 局域网 UDP 绑定 | `app/opple.py` / `OppleLightAdapter` | 开关、亮度、色温 | 物理墙壁开关断电后必然离线 | 局域网 UDP 轮询 + 回读 | ✅ / ✅ | **部分已验证**（12-28 联动已测，当前墙壁断电） |
| **米家智能插座 3**（cuco.plug.v3） | 局域网 MiIO（Token） | `app/plug.py` / `MijiaPlugAdapter` | 开关（`on`）、实时功率（`electric_power`）、累计电量、断电记忆、童锁、过载保护 | P9-Fix 已修复 `device_hub`/`platform.py` 字段名 `power`→`on` 缺陷 | 局域网 MiIO 轮询 + 回读 | ✅ / ✅ | **手动已验证**；P9-Fix 自动化链路 **待实机复测** |
| **索尼电视**（K-75XR51Z） | 局域网 Bravia IP PSK + WOL + ADB | `app/sony.py` / `SonyTVAdapter` | 开关机（含 WOL）、音量、静音、遥控按键、信号源切换、应用启动、一键清理、截图 | 深度待机时局域网不可达 | HTTP/JSON-RPC + ADB | ✅ / ✅ | **开机态已验证**；当前深度待机 |
| **史密斯油烟机**（CXW-350-Q2CAi） | AI-LiNK 云端共享会话 | `app/ailink_kitchen.py` / `AilinkKitchenAdapter` | 开关、风速（0–4 档）、照明、延时关机、烟灶联动、清洗锁 | 依赖 AI-LiNK 云端上报周期 | 云端 HTTP 轮询 | ✅ / ✅ | **只读已验证**（在线） |
| **史密斯蒸烤箱**（KZQ45-M1Wi） | AI-LiNK 云端共享会话 | `app/ailink_kitchen.py` + `app/oven_schedules.py` / `AilinkKitchenAdapter` | 开关、多烹饪模式预约定时、炉门状态安全监测 | **安全红线**：`door_open=true` 时后端强制拒绝远程启动烹饪 | 云端 HTTP 轮询 | ✅ / ✅ | **只读已验证**（在线） |
| **追觅扫地机**（X30） | 追觅云端登录会话 | `app/dreame.py` / `DreameVacuumAdapter` | 清扫/暂停/回充、电量/面积/耗材状态、吸力/湿度/免打扰设置 | 控制回读仅验证非 error 响应 | 云端 HTTP | ✅ / ✅ | **只读已验证**（在线） |
| **好太太晾衣机** | 好太太云端登录会话 | `app/hotata.py` / `HotataDryerAdapter` | 上升/下降/停止、照明、消毒、模拟高度 | 严禁高频 `force=True` 轮询以免顶掉官方 App 登录态 | 云端低频缓存轮询 | ✅ / ✅ | **只读已验证**（在线） |
| **萤石摄像头**（客厅 + 卧室共 2 台） | 本地 RTSP/ONVIF + 萤石开放平台 `appKey/appSecret` | `app/ezviz.py` + `app/ezviz_cloud.py` / `EzvizCameraAdapter` | 本地 2.5K/子码流 MJPEG + 低延迟 MP3 音频、横屏 90° 全屏、云台（3s watchdog）、预置点、抓拍、隐私遮蔽、布撤防、指示灯、告警事件同步 | 隐私遮蔽开启时后端强制拒流；iPhone Safari 音视频与横屏全屏需真机复核 | 本地 RTSP + 云端状态同步 | ✅ / ✅ | **隐私联动已实机验证**；iPhone 音视频/全屏 **待真机验证** |
| **小米体脂秤** | 主机本地 BLE 被动扫描（`bluetoothctl`） | `app/xiaomi_scale.py` / `XiaomiScaleAdapter` | 后台定时采集体重、历史导出（CSV/JSON）、统计趋势、单位偏好 | **只读传感器**（拦截一切写指令）；P9-Fix 已优化 `/api/xiaomi-scale` 默认毫秒级返回缓存 | 后台定时 BLE 扫描 + JSONL 持久化 | 仅触发/只读 | **接口已验证**（2ms 返回） |
| **星月神智能门锁**（优智云家 / KiwiOT 可视猫眼门锁） | KiwiOT 云端 REST + WebSocket 长连接（加密本地凭据库） | `app/smart_lock/`（`SmartLockAdapter` / `kiwiot_smart_lock` 第 13 类适配器） | 门锁状态与事件监听、成员本地备注、抓拍与 `.mjif` 关键帧代理、跨端门铃浮窗、三重门控授权远程开锁（WebAuthn Face ID + 密码）、哈希链审计、7 套自动化模板、脱敏飞书通知 | 不支持第三方实时视频流与双向语音对讲（引导原厂 App）；电量/门磁按实机能力诚实留空；**5 层硬禁止自动化/定时开锁** | WS 实时推送 + 增量同步；远程开锁仅限门铃窗口内显式授权单次触发 | 仅触发/条件（严禁动作与定时） | **P1 只读与 WS 已实机验证**；远程开锁物理执行与 iPhone Face ID **待 P7 受控实机核验** |
| **天猫精灵蓝牙灯**（ais-light） | 主机 BLE GATT | `app/ais_light.py`（未注册适配器） | 基础代码框架存在 | 设备未配对/不可达，**未开放自动化与定时控制** | BLE | ❌ / ❌ | **无法验证**（设备未绑定） |

## 新增设备或扩展功能时需要修改的位置
1. **底层驱动与统一适配器**：`app/adapters/<brand>/` 或 `app/adapters/platform.py`（实现 `BaseDeviceAdapter` 并在 `register_platform_adapters` 中注册）。
2. **能力与生活化语义**：`app/automation/capabilities.py` + `app/automation/semantics.py`（同步补齐中文名称、枚举、模式限制）。
3. **调度与自动化分发**：`app/automation/device_hub.py`（后续统一迁移至 `DeviceExecutor` 后可消除重复修改）。
4. **API 路由与路由表测试**：`app/routers/*.py` + `tests/test_router_registration.py`。
5. **契约与集成测试**：`tests/`（严禁用失真 Mock，必须使用实机真实 JSON 结构）。
