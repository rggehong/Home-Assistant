# PC-03～08 ｜桌面管理站迁移与验收

基线 `main c170c7d`（PC-00～02 及 T18.2～4），独立分支 `codex/pc-03-08-workspace`。2026-12-29 复核生产 /opt/smarthome 与 GitHub main 均在基线。本轮仅本地提交，**未推送、未合并上线、未重启**。旧入口留作兼容，业务导航不再依赖它们。

## 逐页迁移清单

基线来源见 [原版审查](00-audit.md)。D = `/desktop`（`app/static/index.html` + `app.js` + `desktop_dashboard.js`），H = `/h5`（`h5.html` + `h5.js`），V = D#video 与 H?view=ezviz（`ezviz_center.js`）。源文件省略 .js、dashboard 指 desktop_dashboard。所有新路由由 `app/routers/web_auth.py` 返回 `app/static/admin/index.html`，文件列相对该目录，接口相对 `/api/`。每行“否/否”指**不引用旧 Desktop/H5 页面、DOM 或路由**，复用纯工具、鉴权和能力数据。用户主动选择手机版是唯一外跳入口。

数字按可独立操作或查看的功能组计，**不是设备数、接口数或实机通过数**；跨页复用不累加。旧版没有编辑、消息留存等能力的不计作迁移完成。点击菜单名查看 1366×768 Chrome 实际渲染（合成数据）。基线与现状的详细映射：[设备分型](controls.md) · [规则、定时与工作流](automation.md) · [监控](video.md)。

|菜单或子页面·截图|原路由·实现|旧D/H依赖|新路由|新实现|复用接口|原→迁移组|浏览器与进度|边界、剩余项|
|---|---|---|---|---|---|---|---|---|
|[系统概览](evidence/modules/1366/overview.png)|/admin · overview|否/否|/admin|overview|diagnostics、activity、capabilities|6→6|界面通过|保留指标、趋势、分布、最近执行、系统状态、检索；业务跳转改站内|
|[全部设备](evidence/modules/1366/devices.png)|D · dashboard|否/否|/admin/devices|devices|capabilities、devices、system/connectivity|2→2|界面通过|原分类浏览及房间筛选；增搜索、状态、列、卡片、分页与显式发现空调；无改名接口|
|[设备详情](evidence/modules/1366/device-ac-a.png)|D#climate、kitchen、living · app|否/否|/admin/devices/{id}|controls、devices|设备状态、command、绑定与偏好|102→102|界面通过·受限|见分表；新增14组；另含摄像机站内控制入口；设备回执待联调|
|[设备分类](evidence/modules/1366/categories.png)|D · dashboard|否/否|/admin/categories|devices|capabilities|1→1|界面通过|按登记类型聚合，不更改分类|
|[房间管理](evidence/modules/1366/rooms.png)|D · dashboard|否/否|/admin/rooms|devices|capabilities|1→1|界面通过·受限|只读归组和筛选，不支持编辑房间|
|[设备能力](evidence/modules/1366/capabilities.png)|D#automations · automations|否/否|/admin/capabilities|devices|capabilities|1→1|界面通过|属性及能力标志；非任意下发面板|
|[智能场景](evidence/modules/1366/scenes.png)|D#scenes · scenes_alerts|否/否|/admin/scenes|history|scenes、{id}/run|3→3|界面通过·受限|内置列表、确认执行、最近一次明细；无自定义场景 CRUD、完整历史或静态动作图|
|[自动化规则](evidence/modules/1366/rules.png)|D#automations · automations|否/否|/admin/rules|rules|automations 系列|13→13|界面通过|含启停、冲突、模拟、合并及撤销；不执行实物动作验收|
|[规则编排](evidence/modules/1366/rules-r1.png)|同上|否/否|/admin/rules/{id或new}|rules|automations、validate|10→10|界面通过|三栏、多时段、跨日、条件、延时及恢复；保存需后端校验|
|[定时任务](evidence/modules/1366/schedules.png)|H?view=schedule · timers_v2|否/否|/admin/schedules|tasks|timers、runs、followups|13→13|界面通过|含任务编辑、重试与明细；记录按设备和任务关联|
|[单步编辑](evidence/modules/1366/schedules-t1.png)|同上|否/否|/admin/schedules/{id或new}|tasks、rules|timers、catalog|含上行|界面通过|参数、周期、动作和执行保护|
|[一次性计划](evidence/modules/1366/legacy-timers.png)|D#timers · app|否/否|/admin/schedules|tasks|schedules|3→3|界面通过|列表、新增、取消；定时任务页签，非 V2|
|[工作流管理](evidence/modules/1366/workflows.png)|H?view=schedule · timers_v2|否/否|/admin/workflows|tasks|timers、checkpoints|11→11|界面通过|沿用 V2，含等待节点、分支、并行及模板|
|[工作流编辑](evidence/modules/1366/workflows-w1.png)|同上|否/否|/admin/workflows/{id或new}|tasks、rules|timers、catalog|含上行|界面通过|工作流编排与单步任务分开|
|[专属计划](evidence/modules/1366/plans.png)|D#kitchen、H · purifier、water_heater、kitchen_panels|否/否|/admin/plans|plans|品牌设备 schedules|3×5→3×5|界面通过|净水机、热水器、蒸烤箱；各列表、增改、启停、删除，保留加热保护确认|
|[执行记录](evidence/modules/1366/executions.png)|D#scenes、H · automations、timers_v2|否/否|/admin/executions|history|activity、timers/runs、scenes|3→3|界面通过|自动化最近12、定时最多200、场景各最后一次|
|[实时监控](evidence/modules/1366/video.png)|V|否/否|/admin/video|video|ezviz、live、ptz、presets 等|20→20|界面通过|单、双、四画面；设置、云台、全屏；实际音视频和控制未验|
|[录像回放](evidence/modules/1366/playback.png)|V|否/否|/admin/playback|video|ezviz/{id}/playback|2→2|界面通过·受限|SD/云端时间查询、内嵌播放；真实 HLS 未验|
|[抓拍相册](evidence/modules/1366/gallery.png)|V|否/否|/admin/gallery|video|ezviz/captures|6→6|界面通过|列表、预览、切图、缩放、下载、删除；未删真实图片|
|[监控事件](evidence/modules/1366/events.png)|V|否/否|/admin/events|video|ezviz/events、ack|3→3|界面通过|含同步和已读；增单条确认|
|[当前告警](evidence/modules/1366/alerts.png)|D#scenes · scenes_alerts|否/否|/admin/alerts|ops|alerts|1→1|界面通过|当前检测、筛选及分页；无全量历史消息源|
|[通知设置](evidence/modules/1366/notifications.png)|D#scenes · scenes_alerts|否/否|/admin/notifications|ops|alerts/config、test|3→3|界面通过|查看、修改、测试；不回显密钥，未发送真实通知|
|[系统状态](evidence/modules/1366/system.png)|/admin · overview|否/否|/admin/system|ops|system/diagnostics|1→1|界面通过|扩展 CPU、内存、FD、响应、适配器及数据库业务可读性；非完整性校验|
|[设备诊断](evidence/modules/1366/diagnostics.png)|无独立入口|否/否|/admin/diagnostics|ops|capabilities、system/connectivity、devices|0→新增1|界面通过|缓存及能力对照，不探测局域网|
|[操作记录](evidence/modules/1366/operations.png)|D#automations、H · automations、timers_v2|否/否|/admin/operations|ops|automations/logs/list、timers/runs|2→2|界面通过·受限|自动化最近300、任务最近200；不是完整人工指令审计|
|[运行分析](evidence/modules/1366/analysis.png)|无独立入口|否/否|/admin/analysis|analysis|automations/activity、timers/runs|0→新增1|界面通过|近7日北京时间聚合，不推算缺失的历史|

## 浏览器实拍索引

截图来自真实 Chrome 加载本分支的 HTML / CSS / JS，所有 API 都由路由拦截本地合成，非真实家庭数据。生产资源不含测试数据。未配置设备展示保护状态；监控未点击播放前不取流。旧对比参见 [PC-00](00-audit.md)、[PC-02 历史记录](01-02-review.md)。

|业务页|1366×768|1440×900|1920×1080|2560×1440|
|---|---|---|---|---|
|系统概览|[1366](evidence/modules/1366/overview.png)|[1440](evidence/modules/1440/overview.png)|[1920](evidence/modules/1920/overview.png)|[2560](evidence/modules/2560/overview.png)|
|全部设备|[1366](evidence/modules/1366/devices.png)|[1440](evidence/modules/1440/devices.png)|[1920](evidence/modules/1920/devices.png)|[2560](evidence/modules/2560/devices.png)|
|设备分类|[1366](evidence/modules/1366/categories.png)|[1440](evidence/modules/1440/categories.png)|[1920](evidence/modules/1920/categories.png)|[2560](evidence/modules/2560/categories.png)|
|房间管理|[1366](evidence/modules/1366/rooms.png)|[1440](evidence/modules/1440/rooms.png)|[1920](evidence/modules/1920/rooms.png)|[2560](evidence/modules/2560/rooms.png)|
|设备能力|[1366](evidence/modules/1366/capabilities.png)|[1440](evidence/modules/1440/capabilities.png)|[1920](evidence/modules/1920/capabilities.png)|[2560](evidence/modules/2560/capabilities.png)|
|智能场景|[1366](evidence/modules/1366/scenes.png)|[1440](evidence/modules/1440/scenes.png)|[1920](evidence/modules/1920/scenes.png)|[2560](evidence/modules/2560/scenes.png)|
|自动化规则|[1366](evidence/modules/1366/rules.png)|[1440](evidence/modules/1440/rules.png)|[1920](evidence/modules/1920/rules.png)|[2560](evidence/modules/2560/rules.png)|
|定时任务|[1366](evidence/modules/1366/schedules.png)|[1440](evidence/modules/1440/schedules.png)|[1920](evidence/modules/1920/schedules.png)|[2560](evidence/modules/2560/schedules.png)|
|工作流管理|[1366](evidence/modules/1366/workflows.png)|[1440](evidence/modules/1440/workflows.png)|[1920](evidence/modules/1920/workflows.png)|[2560](evidence/modules/2560/workflows.png)|
|专属计划|[1366](evidence/modules/1366/plans.png)|[1440](evidence/modules/1440/plans.png)|[1920](evidence/modules/1920/plans.png)|[2560](evidence/modules/2560/plans.png)|
|执行记录|[1366](evidence/modules/1366/executions.png)|[1440](evidence/modules/1440/executions.png)|[1920](evidence/modules/1920/executions.png)|[2560](evidence/modules/2560/executions.png)|
|实时监控|[1366](evidence/modules/1366/video.png)|[1440](evidence/modules/1440/video.png)|[1920](evidence/modules/1920/video.png)|[2560](evidence/modules/2560/video.png)|
|录像回放|[1366](evidence/modules/1366/playback.png)|[1440](evidence/modules/1440/playback.png)|[1920](evidence/modules/1920/playback.png)|[2560](evidence/modules/2560/playback.png)|
|抓拍相册|[1366](evidence/modules/1366/gallery.png)|[1440](evidence/modules/1440/gallery.png)|[1920](evidence/modules/1920/gallery.png)|[2560](evidence/modules/2560/gallery.png)|
|监控事件|[1366](evidence/modules/1366/events.png)|[1440](evidence/modules/1440/events.png)|[1920](evidence/modules/1920/events.png)|[2560](evidence/modules/2560/events.png)|
|当前告警|[1366](evidence/modules/1366/alerts.png)|[1440](evidence/modules/1440/alerts.png)|[1920](evidence/modules/1920/alerts.png)|[2560](evidence/modules/2560/alerts.png)|
|通知设置|[1366](evidence/modules/1366/notifications.png)|[1440](evidence/modules/1440/notifications.png)|[1920](evidence/modules/1920/notifications.png)|[2560](evidence/modules/2560/notifications.png)|
|系统状态|[1366](evidence/modules/1366/system.png)|[1440](evidence/modules/1440/system.png)|[1920](evidence/modules/1920/system.png)|[2560](evidence/modules/2560/system.png)|
|设备诊断|[1366](evidence/modules/1366/diagnostics.png)|[1440](evidence/modules/1440/diagnostics.png)|[1920](evidence/modules/1920/diagnostics.png)|[2560](evidence/modules/2560/diagnostics.png)|
|操作记录|[1366](evidence/modules/1366/operations.png)|[1440](evidence/modules/1440/operations.png)|[1920](evidence/modules/1920/operations.png)|[2560](evidence/modules/2560/operations.png)|
|运行分析|[1366](evidence/modules/1366/analysis.png)|[1440](evidence/modules/1440/analysis.png)|[1920](evidence/modules/1920/analysis.png)|[2560](evidence/modules/2560/analysis.png)|

### 设备详情和弹窗

- 设备：[ac-a](evidence/modules/1366/device-ac-a.png) · [ac-b](evidence/modules/1366/device-ac-b.png) · [ac-c](evidence/modules/1366/device-ac-c.png) · [tv](evidence/modules/1366/device-tv.png) · [aupu](evidence/modules/1366/device-aupu.png) · [water-heater](evidence/modules/1366/device-water-heater.png) · [purifier](evidence/modules/1366/device-purifier.png) · [hood](evidence/modules/1366/device-hood.png) · [oven](evidence/modules/1366/device-oven.png) · [hotata](evidence/modules/1366/device-hotata.png) · [plug](evidence/modules/1366/device-plug.png) · [opple](evidence/modules/1366/device-opple.png) · [dreame](evidence/modules/1366/device-dreame.png) · [xiaomi-scale](evidence/modules/1366/device-xiaomi-scale.png) · [tmall](evidence/modules/1366/device-tmall.png) · [ais-light](evidence/modules/1366/device-ais-light.png) · [ezviz-cam0](evidence/modules/1366/device-ezviz-cam0.png) · [ezviz-cam1](evidence/modules/1366/device-ezviz-cam1.png)
- 设备设置与场景：[columns](evidence/modules/1366/columns.png) · [cards](evidence/modules/1366/cards.png) · [links](evidence/modules/1366/device-links.png) · [scene-info](evidence/modules/1366/scene-info.png)
- 联动与计划：[rules-new](evidence/modules/1366/rules-new.png) · [rules-r1](evidence/modules/1366/rules-r1.png) · [rule-simulation](evidence/modules/1366/rule-simulation.png) · [rule-link](evidence/modules/1366/rule-link.png) · [schedules-new](evidence/modules/1366/schedules-new.png) · [schedules-t1](evidence/modules/1366/schedules-t1.png) · [workflows-new](evidence/modules/1366/workflows-new.png) · [workflows-w1](evidence/modules/1366/workflows-w1.png) · [schedule-result](evidence/modules/1366/schedule-result.png) · [schedule-queue](evidence/modules/1366/schedule-queue.png) · [legacy-timers](evidence/modules/1366/legacy-timers.png) · [plans-device-oven](evidence/modules/1366/plans-device-oven.png) · [plans-device-water-heater](evidence/modules/1366/plans-device-water-heater.png) · [plan-form](evidence/modules/1366/plan-form.png) · [plan-edit](evidence/modules/1366/plan-edit.png)
- 摄像头：[camera-settings](evidence/modules/1366/camera-settings.png) · [preset](evidence/modules/1366/preset.png)

## 实施范围及文件

- PC-03 `82094e6`：`app/routers/web_auth.py`、`tests/test_router_registration.py`、`app/static/admin/` 下 index.html、shell.js、overview.js/css、workspace.css、devices.js、controls.js/css。直接访问子路由只返回静态外壳；业务数据仍经登录校验。统一管理请求取消、事件解绑、浏览器历史、返回栈和同路径写操作互斥。缓存读接口 GET /api/system/connectivity 不探测设备；仅展示未过期的连接样本和空调注册表缓存。空调为空时通过按钮确认发现；默认不轮询全部厂商。
- PC-04 `73aaade`：history.js、rules.js/css、tasks.js/css、plans.js，`docs/pc/automation.md`。旧一次性任务、V2 及品牌计划分开，不复制调度器。不把规则模拟当真实执行。
- PC-05 `72f5564`：video.js/css、vendor/{hls.light.min.js,LICENSE,README.md}、`tests/pc_video.cjs`、`docs/pc/video.md`。直播沿用现有 MJPEG 与音频服务；录像仅按需加载本地 HLS 库。资源释放、离开急停及隐私门禁见视频分表。
- PC-06 `876524a`、PC-07 `f8727fa`：ops.js、analysis.js 复用 history.js 数据表。诊断进程 CPU 按启动至今进程时间除以经过时间，单核 100%，不是整机瞬时值；运行不满 1 秒不显示。规则计数与定时摘要仅反映业务可读性，不代替数据库完整性检查。
- PC-08：完善上列页面与脚本；新增 `tests/pc_controls.cjs`、`scripts/pc_workspace_check.cjs`；扩展 `tests/test_pc_overview.py`、`scripts/pc_browser_check.cjs`。交接涉及 `docs/pc/{03-08-migration,controls,automation}.md`、`docs/pc/evidence/modules/`、项目状态、任务看板、已知问题、交接与 CHANGELOG。未改 H5、旧版桌面、PWA、公共样式和设备协议。

## 验收与缺口

1. 各阶段在 143 独立临时目录、隔离数据、非特权用户和无网络命名空间，复用生产 Python 3.14 环境对分支归档运行 `python -B -m unittest discover -s tests` 和 `node --test tests/*.cjs`。PC-03/04：389、73 通过；PC-05～07：389、74 通过；最终 391、79 通过。PC-08 中途健康检查变量错误已纠正并全量复测。曾有临时目录 ResourceWarning，未导致失败。不是在生产检出运行，也未启动第二个调度实例。
2. 单独运行 `node scripts/pc_browser_check.cjs`（不设 PC_TEST_PORT），Chrome 五档概览、搜索、侧栏、账户、全屏、401/503、入口和历史链接；390px 默认入口和模拟 standalone 保留 H5。仅验证分流及启动，不证明 SW 离线安装或真实 iPhone、Android 回归。
3. `node scripts/pc_workspace_check.cjs`：Chrome 四档各走 21 个导航、18 个样例详情、规则与任务新建/编辑及专属计划；1366 档逐页刷新，四档验证设备列表与详情后退、前进。156 张截图；未出现跳离、iframe、移动导航、页面横向溢出、未处理 JS 异常或控制台报错。覆盖关联、列设置、场景详情、规则模拟、执行明细、专属计划、预置点及相机设置等，非所有第三方授权分支。导航无设备写请求；明确模拟规则仅发一次模拟请求，空目录取消发现无请求，插座取消不发、双击一次（拦截核对目标和 JSON）。
4. `node tests/pc_video.cjs` 必须单跑，Node 测试发现不代表已运行浏览器。Chrome 接口替身验证分屏、单流复用、退出、全屏返回、PTZ 停止、隐私、无录像、相册和事件。以上浏览器脚本可用 PLAYWRIGHT_PATH 指向已有模块。**未**接入任何真实设备、生产登录、厂家授权、HLS 清单分片、实体回执、真实通知、实际规则和任务写入。**不能据此宣称端到端全量验收**。

## 上线及回退（待批准）

1. 上线前重新核验 GitHub、生产 main、未提交项与并行 H5 工作；若有漂移先评审。独立集成分支合入后重跑全量和 Chrome，检查代理支持 /admin/*、本地 vendor 资源、缓存与播放器策略，保存实际发布前 SHA 和静态资源。无数据库迁移，无新增后台服务。
2. 获准后走既有发布流程，在 /opt/smarthome 执行项目约定的 `sudo .venv/bin/python -m unittest discover -s tests`，通过后仅重启 smarthome.service。核验 /health、深链、会话、数据接口未登录 401、H5/PWA 与旧书签。设备写入、媒体与云端控制另行获准验证；不启动旧服务。
3. 失败则停止放量。基线仍为 c170c7d 时可恢复该版本的完整代码和静态资源；若已有并行变更，按实际发布前 SHA 生成仅撤销本次合入的反向提交，保留其余修改。获准后重启同一服务并复验。不要覆盖 data/、配置、密钥或数据库，不重放命令与过期任务。
