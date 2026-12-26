# 家庭智能设备控制服务

在 `192.168.0.143` 上运行的智能家居 Web/H5 与 HTTP API。格力空调、
索尼电视、奥普浴霸和米家插座优先使用局域网控制；A.O.史密斯净水机通过
AI‑LiNK 官方云服务授权接入；燃气热水器当前通过华为智慧生活管理。

## 功能

- 自动发现并绑定格力空调
- 查询开关、模式、温度、风速和扫风状态
- 控制开关、模式、0.5℃ 目标温度、风速、扫风、灯光、静音、睡眠和定时任务
- KFR-35GW（型号 ID `10014`）：防直吹、强劲风、健康
- KFR-72LW（型号 ID `110007e000019`）：强劲风、健康、独立下出风
- 索尼 BRAVIA 电视：实体遥控器式 Web/H5 界面，支持开关机、方向/确认、
  返回、主页、输入、设置、菜单、音量、静音和 HDMI 直达切换
- 家庭服务器持久化执行空调、电视、插座的定时开关及浴霸的定时待机
- 奥普 Q360A-Pro 浴霸和米家智能插座 3：扫码绑定米家后本地控制
- 欧普照明：局域网开关、亮度和色温调节
- 天猫精灵：独立页面显示 `192.168.0.113`、`192.168.0.120` 的在线状态
- AliGenie 云云技能网关：通过标准 OAuth2 将格力空调、米家插座和欧普照明
  发布给天猫精灵，实现语音开关、温度、模式和亮度控制
- 追觅 X30：独立 Web/H5 控制页面，支持清扫、暂停、停止、回充、寻找设备、
  一键集尘、清洗/烘干拖布、吸力、清洁模式、拖布湿度和清洗强度
- 追觅 X30 基站与智能设置：断点续扫、地毯增压、智能避障、童锁、勿扰、
  自动补水、自动加清洁液、自动集尘、智能洗拖布和静音烘干；页面仅显示
  实机协议确认支持的字段，并显示耗材、水箱和基站状态
- A.O.史密斯 DR1600HF2 净水机：AI‑LiNK 云端加热开关、保温温度和补水模式，展示净水/原水 TDS、
  热水温度、上报日用水量、复合滤芯和 RO 膜寿命，区分在线状态与设备上报时间
- A.O.史密斯 JSQ31-VJSAi 燃气热水器：识别 `192.168.0.108` 的局域网
  在线状态，并单独显示华为智慧生活云授权状态；设备未开放局域网控制端口，
  未取得华为云授权前不显示无效的开关和温度控件
- Web/H5 家庭访问密码登录，使用安全 Cookie 保持登录 30 天
- Bearer Token / `X-API-Token` 鉴权继续供自动化 API 调用
- Swagger API 文档（服务器本机）：`http://127.0.0.1:8765/docs`
- Web 控制台：`https://home.gezhixin.cn:4430`

## 安装

```bash
cd /opt/gree-ac-control
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
cp config.example.env .env
```

编辑 `.env`，设置随机 API Token。空调必须已通过格力+或对应厂商 App
接入与服务器相同的 Wi-Fi 网络。

索尼电视通过局域网 REST API 接入。请在电视的 IP 控制设置中启用预共享密钥和
简易 IP 控制，并仅在服务器 `.env` 中设置 `SONY_TV_PSK`。

建议同时设置 `GREE_WEB_PASSWORD` 作为网页端更易输入的家庭访问密码，并设置独立随机
`GREE_SESSION_SECRET`。如果没有设置 `GREE_WEB_PASSWORD`，网页首次登录会兼容使用
`GREE_API_TOKEN`，成功后由 HttpOnly Cookie 保持登录 30 天，浏览器不再保存 Token。

AliGenie 开放平台创建“智能家居”标准技能后，填写以下地址：

- 账户授权连接：`https://home.gezhixin.cn:4430/aligenie/oauth/authorize`
- Access Token URL：`https://home.gezhixin.cn:4430/aligenie/oauth/token`
- 开发者网关：`https://home.gezhixin.cn:4430/aligenie/gateway`
- Client ID / Client Secret：来自服务器 `.env` 中的 `ALIGENIE_CLIENT_ID` 和
  `ALIGENIE_CLIENT_SECRET`

用户在天猫精灵 App 中绑定技能时，授权页使用家庭访问密码确认，不需要向阿里提供
家庭密码或设备密钥。

```bash
sudo cp systemd/gree-ac-control.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now gree-ac-control
```

## 设备识别与故障恢复

使用 Python 3.11 或以上。服务器内网 SSH 地址为 `192.168.0.143:22`。公网 Web/H5 仍通过 HTTPS 原域名访问。

- 在 `GREE_DATA_DIR`（默认项目的 `data/`）下创建 `lan_identities.json`，权限 `0600`。格式示例：`{"192.168.0.112":"02:00:00:00:00:01"}`。示例仅表示格式，必须使用实际核实的身份。不要提交此文件。
- 地址键使用原始配置地址，格力应覆盖所有目标房间，另配电视、两台摄像头及音箱；不能把当前租约地址当成房间。启用清单时，缺少绑定的摄像头将拒绝连接。浴霸、插座使用各自的米家绑定信息，欧普使用灯具的固定标识。
- 换址后优先参考同一局域网的邻居记录；格力和欧普还使用自身的发现协议。设备断电、网络隔离或缺少邻居记录时可能暂时无法恢复。可在路由器为设备保留地址。身份冲突时先核实设备，不要直接替换凭据。
- 电视前台应用和截图需要已配对的无线调试，待机时暂停前台查询。授权失效仍需在电视确认，普通遥控使用独立的 PSK 通道。
- 定时开机逾期超过两分钟时跳过，不重放中断且结果不明的开机。关机可补执行；同一设备按最新有效到期任务执行，同一时刻优先关机。可查看 `/api/schedules` 的 `status`、`error` 确认结果。

## 史密斯净水机 API

- 首次在 H5 或 Web 上使用绑定设备的手机号完成腾讯验证和短信授权。原有有效授权继续使用。授权凭据原子写入服务数据目录的 `purifier.json`（权限 `0600`），不保存验证码。切换账号或家庭后不复用旧读数。
- `GET /api/purifier` 使用家庭登录会话或服务 API 令牌。返回 `state`、`configured`、`online`、`metrics` 等；指标为 `{key,label,value,unit}` 数组，未上报或无效的字段不填零。设备识别依据是云端型号和设备 ID，IP 仅在局域网邻居身份唯一匹配时返回。
- `reported_at` 是设备上报时间（北京时间），`updated_at` 是后台查询时间（Unix 秒）。上报超过 1 小时或时间不明时标记 `report_delayed`。旧日期的水量不算作今日。合并 60 秒内的重复读取；云端暂时失败时至多保留 5 分钟的同账号历史结果，标记 `stale`，在线状态置空。授权过期或目标身份冲突时不显示历史指标。
- `POST /api/purifier/command` 使用上述鉴权及同源 JSON 请求，每次只接收一个字段：`heating`（布尔值）、`keep_warm`（80、90 或 98，单位 ℃）、`refill`（`empty_tank` 空胆补水、`smart` 智能补水）。后端先核对唯一机型、控制权限和近期上报，尊重童锁和告警。保温和补水策略只能在加热开关开启时更改。补水模式不是立即补水或出水指令；不支持远程出水、整机电源、童锁变更、定时或滤芯复位。
- 只有读取到设备的新状态才返回 `confirmed`；`unchanged` 表示设备本就处于目标状态；`unconfirmed` 表示未获取到确认；`rejected` 表示云端拒绝。未确认时等待下一次设备上报，系统不重发。设备上报超过 30 分钟或状态未知时禁用远程操作。
- 云端协议可能更新。列表与详情适配参照 [AI-LiNK 社区集成](https://github.com/RainySat/ha-ailink-electric-water-heater/blob/main/custom_components/ailink_ewh/api.py)，指标和能力以 DR1600HF2 实际上报为准。
- 安卓「智能家居」客户端加载同一 H5；关闭后重新打开 App 即可获取新版。

## 调用示例

```bash
TOKEN='请从服务器上的 /opt/gree-ac-control/.env 读取'

curl -H "Authorization: Bearer $TOKEN" \
  https://home.gezhixin.cn:4430/api/devices

curl -X POST -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"power":true,"mode":"cool","target_temperature":26,"fan_speed":"auto"}' \
  https://home.gezhixin.cn:4430/api/devices/设备ID/command
```

控制字段：

- `mode`: `auto`、`cool`、`dry`、`fan`、`heat`
- `fan_speed`: `auto`、`low`、`medium_low`、`medium`、`medium_high`、`high`
- `vertical_swing`: `default`、`full`、`upper`、`upper_middle`、`middle`、`lower_middle`、`lower`
- `horizontal_swing`: `default`、`full`、`left`、`left_center`、`center`、`right_center`、`right`
- `anti_direct`：卧室机型上报的防直吹；直接选择上下风向会解除防直吹
- `turbo`：强劲风
- `health`：健康模式
- `auxiliary_heat`：暂不可用，驱动中的 `StHt` 是 8℃ 保温，不作为独立电辅热
- `lower_outlet`：独立下出风（仅客厅机型，不影响上下扫风）

首次联调建议只调用设备列表接口。确认状态读取正确后，再发送控制命令。

## 回归测试

在非生产副本中运行，使用临时数据目录。测试用模拟设备验证控制行为，实际设备验证只查询状态。

```bash
export GREE_DATA_DIR="$(mktemp -d)"
.venv/bin/python -B -m unittest discover -s tests
node --test tests/*.cjs
```

完整变更记录见 [ITERATIONS.md](ITERATIONS.md)。

## 迭代记录

### 2026-12-26：自定义智能自动化引擎 V1.0（事件驱动 + SQLite 持久化 + 可视化编辑器）

- **通用自动化规则引擎与数据模型（`app/automation/`）**：新增独立的事件驱动引擎，支持 6 类触发器（`time`、`device_state`、`device_online`、`device_offline`、`sensor_value`、`schedule`）、13 种条件运算符（`AND`/`OR`/`NOT`、`EQ`/`NE`/`GT`/`GTE`/`LT`/`LTE`/`IN`/`NOT_IN`/`BETWEEN`/`STATE_DURATION` 与跨午夜时段 `TIME_RANGE`）及 10 类动作（设备开关/模式/设值、`delay`、`wait_until`、`condition`、`action_group`、`cancel_task`、`execute_scene`）。
- **SQLite WAL 持久化与重启恢复（`data/automations.db`）**：持久化规则、执行实例、延时任务（支持创建/延长/重置/取消/服务重启自动恢复）、设备归属权与完整执行日志；内置重复状态上报去重、同规则防重入、用户手动覆盖优先与设备离线诚实报错机制。
- **预置示范规则「夜间浴霸智能热水联动」**：每日 `21:00–06:00` 监测奥普浴霸进入强暖/弱暖，检查热水器零冷水仅在关闭时由自动化开启并创建 `300s` 持久化自动关闭任务（不接管用户已手动开启的零冷水）；强暖↔弱暖切换不误退出；浴霸关闭加热后校验真实状态并立即关闭自动化开启的零冷水、取消未到期延时任务。
- **H5 与桌面端可视化编辑器（`automations.js`、`automations.css`、`app/routers/automations.py`）**：在「场景」模块新增 `快捷场景 | 自动化规则` 切换，提供无代码 WHEN / IF / THEN / EXIT 可视化编辑器、运行中延时任务实时管理（延长/取消）与可筛选执行日志，复用现有设备通信、认证与安全策略；补充 `tests/test_automation_engine.py` 端到端单测覆盖。

### 2026-12-26：UI/UX V2.1 沉浸式多主题、统一色彩与全局导航重构

- **沉浸式视觉与多主题系统（V2.1）**：建立独立全屏背景渲染层（`#appBgLayer`）与 4 套内置主题（`自然轻奢`、`冰川科技`、`温暖家居`、`静谧夜色`），支持跟随系统深浅色模式、自定义相册背景（前端自动压缩并按画面亮度自适应遮罩）与本地持久化，并按空调模式/灯光/浴霸叠加克制的局部氛围光（`h5_theme_v21.css`、`theme_manager.js`）。
- **全局语义化色彩体系统一**：建立 18 项标准 Design Tokens（`--color-primary: #327864` 等），彻底消除 H5 与桌面端跨设备的橙绿混用与硬编码色值，统一首页/详情页设备卡片、图标底色、阴影层级及圆形/胶囊快捷按钮样式，并修复顶部隐形分隔线与背景衔接问题。
- **统一 AppBar 与上下文感知返回栈**：新增 `app/static/app_nav.js` 托管全站 17 个页面，实现极简 `22px` 左箭头（`44×44px` 触控区）、真实历史返回栈、滚动位置与筛选状态保留、弹层/底部抽屉优先关闭、URL 直达回退及 iOS/Android/浏览器返回手势兼容。
- **首页高频快捷控制与交互优化**：
  - 底部导航第二项由「空调」改为「电视」，常用场景将「沐浴准备」调整至「开始烹饪」之前，并修复首页常用场景与房间筛选栏横向滑动在后台刷新时回弹归零的问题。
  - 索尼电视置顶为首页首张卡片并支持一键电源开关；空调卡片与顶部均温修复并实时显示室温（`current_temperature`）；净水机卡片新增「加热」开关，燃气热水器卡片新增「零冷水」开关且开启后由服务端自动 **5 分钟倒计时关闭**（锁屏/关闭页面仍可靠执行，支持提前手动取消）。
  - 移除燃气热水器与净水机日常控制操作的浏览器二次确认弹窗，仅保留删除定时/退出授权等破坏性操作确认。
- **燃气热水器实时状态同步修复**：接入华为云 MQTT 实时属性推送，指令后改用渐进确认回读轮询（未确认不写入缓存），常规缓存缩短至 `5s` 并支持 `/api/water-heater?refresh=1` 轻量动态状态强刷，同时实现首页与详情页双向状态同步及防旧轮询覆盖。
- **自动化回归**：扩展至 **153 项 Python 单测 + 64 项 Node UI/安全/导航测试**，全部通过。

### 2026-12-25：V2.0 移动端无滚动控制重构、桌面端重构与厨卫联动

- **H5 V2.0 深度重构与 14 设备专属面板**：完成空调单屏无滚动控制矩阵（适配 `375×667` 至 `430×932`）、操作优先双列智能场景页 + Bottom Sheet 详情抽屉，以及全部 14 类设备的专属控制面板重构与两轮 UI/UX 审查打磨。
- **桌面端 `/desktop` 商业级重构**：引入常驻左侧导航栏与实时家庭总览仪表盘（环境 KPI、快捷场景、按房间筛选的 4 列实时控制卡片）。
- **史密斯厨电与华为热水器能力完善**：接入史密斯油烟机（`CXW-350-Q2CAi/Wi`）与蒸烤箱（含烹饪定时任务与炉门安全校验），新增厨房与全屋联动场景；完善华为智慧生活燃气热水器零冷水时段定时（工作日/周末/每天）与净水机加热定时任务。


### 2026-08-08：好太太智能晾衣机

- 接入 `192.168.0.107`（`40:2A:8F:56:45:28`）对应的好太太云端设备，支持升、降、停、照明与除菌。
- Web/H5 增加独立控制页、最佳收衣点和行程校准；未校准时禁止自动定位。
- 授权密码只在登录请求期间使用，服务器仅将令牌保存到 Git 忽略的 `data/hotata.json`。
- 协议适配参考 [C3H3-AI/ha-hotata-airer](https://github.com/C3H3-AI/ha-hotata-airer)（CC BY-NC 4.0），本项目为非商业家庭使用并已作修改。

### 2026-07-31：追觅 X30 完整控制与设备拆页

- 修复 Dreamehome 命令请求 ID 导致的偶发离线问题，增加刷新令牌续期和请求重试。
- 根据 X30 实机协议探测结果接入 51 个可读取能力，补充清洁、基站、智能设置、
  水箱状态和耗材余量。
- 增加 `/api/dreame/setting`，并扩展基站动作接口；所有设置都进行型号能力检查
  和值域校验。
- 天猫精灵与追觅扫地机器人拆分为两个独立界面，Web/H5 功能保持一致。
- 追觅摄像头仍使用 Dreamehome 的加密视频通道，网页不伪造不可用的实时画面。

### 2026-07-30：照明、米家和云端设备接入

- 接入欧普照明局域网控制，并增加亮度、色温和开关状态同步。
- 增加天猫精灵局域网在线监测，保留后续阿里云开发者授权控制入口。
- 接入奥普 Q360A-Pro 浴霸和米家智能插座 3，采用米家扫码授权，避免保存账号密码。
- 增加史密斯 DR1600HF2 净水机 AI‑LiNK 授权流程，以及 JSQ31-VJSAi
  燃气热水器的局域网识别和华为智慧生活授权状态页。

### 2026-07-29：电视、空调和统一界面

- 完成三台格力空调的型号差异化控制：0.5℃ 温度步进、扫风/定格、睡眠、
  防直吹、强劲、健康、辅热和客厅独立下出风。
- Web 与 H5 改为即时生效控制，并按设备能力隐藏无关字段。
- 接入索尼 BRAVIA 电视，制作实体遥控器式面板、快捷应用、前台应用识别、
  截图、一键清理和电视定时开关机。
- 将空调与电视定时任务统一到一个任务页面，并完善家庭访问密码与安全 Cookie 登录。
