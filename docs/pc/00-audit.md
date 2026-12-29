# PC-00 ｜桌面审查 · 2026-12-29

Codex 在独立分支 codex/pc-00-02-admin 复核。/opt/smarthome 的 main 5067da8 比 GitHub main 8191657 多 aef63b6、5067da8；仅导出提交树到本机，不动其他智能体工作区。T18 的 H5、PWA、交互和公共样式仍由 Antigravity 维护。

## 环境与结果
本机回环静态服务器 + 独立 Google Chrome，/desktop 五个一级入口、场景下的自动化、编辑和账户对话框。用原版资源，禁止外连及写操作。控制页离线替身、空调缓存、脱敏规则与内置场景，快照数据不能用于判断设备实际通断；未验证控制、媒体、登录生产或 iOS。无直接工作流入口，用 /h5?view=schedule 补查，不能算 PC 已有。下表是加载结束后的页面高度（CSS px），含最小视口高度。五档所有桌面视图均未见页面水平滚动。

|分辨率|主栏宽|首页|空调|厨卫|全屋|场景|规则编辑|
|---|---:|---:|---:|---:|---:|---:|---:|
|1366×768|1138|1096|1244|1343|1667|1408|1601|
|1440×900|1212|1096|1244|1343|1682|1391|1601|
|1536×864|1240|1096|1244|1343|1690|1373|1601|
|1920×1080|1240|1096|1244|1343|1690|1373|1601|
|2560×1440|1240|1440|1440|1440|1690|1440|1601|

## 问题与保留项

静态审查：5 个中等、1 个低优先级，无实测阻断性缺陷。复现：打开下表对应栏目，选择视口，进入对应分组或新建（不提交）；均为静态布局，视频不适用。

1. 中 · 根路径固定 H5 有底栏；真正 /desktop 已有 228px 左栏，不能误称全站只有手机壳。desktop_polish.css:200 限宽 1240，2560 扣除侧栏仍约 1092px 未利用。保留旧入口，新增独立自适应后台。
2. 中 · 首页 15 张控制卡不是物理设备总量。合并相机、含语音入口，缺统一设备清单和搜索、排序、批量管理。房间筛选已有，保留。旧场景八张卡易把读概览变为执行入口。首页应只读，危险控制进入专属页面。
3. 中 · 空调、电视和定时挤在同一列组；电视按键紧凑，小屏时定时表单部分在折下。厨卫合并 5 类设备；全屋卡片纵向堆叠，相机在底部，1366 需滚约 899px。全屋页非专业监控台，体脂秤缺独立桌面入口。
4. 中 · 场景页同时承载告警、配置、规则。编辑器长 1601px；宽屏应拆条件/动作和预览。PC 只有旧计划，V2 任务及工作流依赖 H5；保留旧语义，暂不移植。
5. 中 · 账户、飞书设置存在，但无统一运维、审计、消息和系统设置页；历史在线曲线无数据源。手机样式与桌面共享 automations、scenes_alerts、purifier、water_heater 等 CSS 和全局脚本，有耦合风险，未证明链路实际串写。
6. 低 · 账户小对话框可用，未发现裁切；工作流仍为移动端对话框。优先保留可用交互。后续独立桌面组件不得覆盖公共选择器，普通视图不显示地址。

## 页面与 API 矩阵

|域|已存在可复用|需扩展、新增或暂无来源|
|---|---|---|
|入口|/desktop、/h5、/api/auth/status、login、logout，request.js、ui_utils.js|新增 /admin，家庭会话非管理员 RBAC，不新增权限；PWA 深链优先|
|概览|/api/system/diagnostics 的 platform、schedulers、runtime，/api/capabilities，/api/automations|新增鉴权的执行历史只读投影；平台在线趋势、跨设备全局操作历史无源|
|设备与房间|/api/devices 只含空调；各设备既有状态/命令及能力|房间是能力标签非独立管理库，批量控制未实现，不拼写命令|
|场景/规则|/api/scenes、/api/automations、/api/automations/logs/list|保留旧管理与规则语义；日志为阶段而非执行次数|
|定时|/api/timers、/api/timers/runs、/api/timers/checkpoints、/api/schedules 及品牌计划|V2 与旧计划分开；不合算旧记录为当日任务|
|视频|/api/ezviz、events、captures、单机 live.mjpeg、live.mp3|无已核实历史录像检索；不把相册当录像，首页不取流|
|告警与运维|/api/alerts 为现态且会读取驱动，/api/system/diagnostics 需认证|不默认调用告警查询；不伪造今日告警、CPU 或 MQTT，需单独数据来源|

采用原生模块、原 FastAPI 单进程、同源会话、共享设计变量，避免打包链和重写已有驱动。PC-01 壳层与直达兼容入口，PC-02 只读概览；PC-03 至 08 等视觉确认。回滚按阶段逆序撤销，保留 /desktop 和 /h5，无数据库迁移。Linux 断网基线 Python 386、Node 73；Windows 基线有 POSIX fchmod 和路径差异。

## 改造前 Chrome 实拍 105 张（离线控制数据）

|页面|1366|1440|1536|1920|2560|
|---|---|---|---|---|---|
|首页|[1366](evidence/before/1366/home.png)|[1440](evidence/before/1440/home.png)|[1536](evidence/before/1536/home.png)|[1920](evidence/before/1920/home.png)|[2560](evidence/before/2560/home.png)|
|账户|[1366](evidence/before/1366/account.png)|[1440](evidence/before/1440/account.png)|[1536](evidence/before/1536/account.png)|[1920](evidence/before/1920/account.png)|[2560](evidence/before/2560/account.png)|
|空调与定时|[1366](evidence/before/1366/climate.png)|[1440](evidence/before/1440/climate.png)|[1536](evidence/before/1536/climate.png)|[1920](evidence/before/1920/climate.png)|[2560](evidence/before/2560/climate.png)|
|空调|[1366](evidence/before/1366/ac.png)|[1440](evidence/before/1440/ac.png)|[1536](evidence/before/1536/ac.png)|[1920](evidence/before/1920/ac.png)|[2560](evidence/before/2560/ac.png)|
|电视|[1366](evidence/before/1366/tv.png)|[1440](evidence/before/1440/tv.png)|[1536](evidence/before/1536/tv.png)|[1920](evidence/before/1920/tv.png)|[2560](evidence/before/2560/tv.png)|
|旧定时|[1366](evidence/before/1366/timers.png)|[1440](evidence/before/1440/timers.png)|[1536](evidence/before/1536/timers.png)|[1920](evidence/before/1920/timers.png)|[2560](evidence/before/2560/timers.png)|
|厨卫|[1366](evidence/before/1366/kitchen.png)|[1440](evidence/before/1440/kitchen.png)|[1536](evidence/before/1536/kitchen.png)|[1920](evidence/before/1920/kitchen.png)|[2560](evidence/before/2560/kitchen.png)|
|浴霸|[1366](evidence/before/1366/bath.png)|[1440](evidence/before/1440/bath.png)|[1536](evidence/before/1536/bath.png)|[1920](evidence/before/1920/bath.png)|[2560](evidence/before/2560/bath.png)|
|净水机及热水器|[1366](evidence/before/1366/water.png)|[1440](evidence/before/1440/water.png)|[1536](evidence/before/1536/water.png)|[1920](evidence/before/1920/water.png)|[2560](evidence/before/2560/water.png)|
|烟机及蒸烤箱|[1366](evidence/before/1366/kitchenDevices.png)|[1440](evidence/before/1440/kitchenDevices.png)|[1536](evidence/before/1536/kitchenDevices.png)|[1920](evidence/before/1920/kitchenDevices.png)|[2560](evidence/before/2560/kitchenDevices.png)|
|全屋与影音|[1366](evidence/before/1366/living.png)|[1440](evidence/before/1440/living.png)|[1536](evidence/before/1536/living.png)|[1920](evidence/before/1920/living.png)|[2560](evidence/before/2560/living.png)|
|欧普照明|[1366](evidence/before/1366/light.png)|[1440](evidence/before/1440/light.png)|[1536](evidence/before/1536/light.png)|[1920](evidence/before/1920/light.png)|[2560](evidence/before/2560/light.png)|
|插座|[1366](evidence/before/1366/plug.png)|[1440](evidence/before/1440/plug.png)|[1536](evidence/before/1536/plug.png)|[1920](evidence/before/1920/plug.png)|[2560](evidence/before/2560/plug.png)|
|晾衣机|[1366](evidence/before/1366/rack.png)|[1440](evidence/before/1440/rack.png)|[1536](evidence/before/1536/rack.png)|[1920](evidence/before/1920/rack.png)|[2560](evidence/before/2560/rack.png)|
|天猫精灵及追觅|[1366](evidence/before/1366/vacuum.png)|[1440](evidence/before/1440/vacuum.png)|[1536](evidence/before/1536/vacuum.png)|[1920](evidence/before/1920/vacuum.png)|[2560](evidence/before/2560/vacuum.png)|
|摄像机|[1366](evidence/before/1366/camera.png)|[1440](evidence/before/1440/camera.png)|[1536](evidence/before/1536/camera.png)|[1920](evidence/before/1920/camera.png)|[2560](evidence/before/2560/camera.png)|
|场景与告警|[1366](evidence/before/1366/scenes.png)|[1440](evidence/before/1440/scenes.png)|[1536](evidence/before/1536/scenes.png)|[1920](evidence/before/1920/scenes.png)|[2560](evidence/before/2560/scenes.png)|
|自动化|[1366](evidence/before/1366/rules.png)|[1440](evidence/before/1440/rules.png)|[1536](evidence/before/1536/rules.png)|[1920](evidence/before/1920/rules.png)|[2560](evidence/before/2560/rules.png)|
|规则编辑器|[1366](evidence/before/1366/editor.png)|[1440](evidence/before/1440/editor.png)|[1536](evidence/before/1536/editor.png)|[1920](evidence/before/1920/editor.png)|[2560](evidence/before/2560/editor.png)|
|H5定时中心|[1366](evidence/before/1366/h5-schedule.png)|[1440](evidence/before/1440/h5-schedule.png)|[1536](evidence/before/1536/h5-schedule.png)|[1920](evidence/before/1920/h5-schedule.png)|[2560](evidence/before/2560/h5-schedule.png)|
|H5工作流|[1366](evidence/before/1366/workflow.png)|[1440](evidence/before/1440/workflow.png)|[1536](evidence/before/1536/workflow.png)|[1920](evidence/before/1920/workflow.png)|[2560](evidence/before/2560/workflow.png)|
