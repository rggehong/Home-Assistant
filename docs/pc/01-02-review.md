# PC-01 / PC-02 · 桌面首轮验收与交接

2026-12-29，Codex，独立工作区 smarthome-pc-admin，分支 codex/pc-00-02-admin。未合并、未推送、未部署。生产基线 5067da8，不覆盖 T18.2–4。仅到首页原型；先确认视觉，PC-03～08 尚未实施。

|阶段|变化|验收与局限|
|---|---|---|
|PC-00 · 6be2713|[审查、API 矩阵与 105 张截图](00-audit.md)|旧版桌面、对话框、H5 工作流；离线替身，不是实际家电读数|
|PC-01 · 72be5d6|web_auth.py、static/admin/、h5.html 的早期入口与切换链接、index.html 与 desktop_dashboard.js 的旧版锚点、路由和资产测试|独立壳层，折叠、搜索、切换，Linux 386 + 73；下表为中间态，不作为最终视觉|
|PC-02|admin/overview.js、overview.css、shell.js、index.html、automation/store.py、routers/automations.py、路由与 PC 测试、交接文档|只读概览、鉴权聚合、兼容导航；Linux 389 + 73，五档 Chrome，待用户确认|

|实拍|原首页|独立框架|最终概览|
|---|---|---|---|
|1366 × 768|[前](evidence/before/1366/home.png)|[框架](evidence/shell/1366.png)|[后](evidence/overview/1366.png)|
|1920 × 1080|[前](evidence/before/1920/home.png)|[框架](evidence/shell/1920.png)|[后](evidence/overview/1920.png)|
|1440 × 900|[前](evidence/before/1440/home.png)|—|[后](evidence/overview/1440.png)|
|1536 × 864|[前](evidence/before/1536/home.png)|—|[后](evidence/overview/1536.png)|
|2560 × 1440|[前](evidence/before/2560/home.png)|—|[后](evidence/overview/2560.png)|

## 入口与组件边界

- 原生 JS + FastAPI 单进程，无新增运行依赖。/admin 为无业务数据的 HTML，后端沿用原有家庭会话/令牌认证，不引入额外管理特权。根路径无参数、非独立应用和非手机时，桌面宽度 ≥1024 默认进后台；显式 /h5、/desktop 和深链保留。手动选择保存在 smarthome.layout，手机及独立应用从根地址仍优先走原页面。Antigravity 继续维护 H5、PWA，未改其公共样式和业务 JS。
- .pc 独立作用域，--pc-bg、card、ink、muted、line、brand、selected、gap、pad、radius、icon。浅色白面板、蓝色选中、226/68px 导航、64px 顶栏、23/16/14px 标题/模块/正文。复用 design_tokens、SmartHomeUI、homeRequest。侧栏、面包屑、全屏、搜索、弹层在 shell；统计卡、分布图、趋势图、表格、状态标签及空态在 overview。设备抽屉、危险动作确认等留给相应阶段。
- 设备按栏目导航，不是逐台详情；通知入口去原全屋告警与规则记录，定时区分别链接 V2（H5，含工作流）和桌面旧计划。视频入口去原版相机区域；概览不读取媒体、不主动探测设备。

## 数字口径

Chrome 概览采用 2026-12-29 19:01（北京时间）只读采集并脱敏的业务快照，不是实时生产连接。平台状态、进程信息、能力目录、自动化执行和调度摘要分项取样；规则匿名化，截图使用最近 6 条，非摄像机内容。代码运行时取以下接口，不内嵌快照。

- /api/system/diagnostics → platform 16 端点：11 在线、3 离线、2 未知（缓存判定，不是电源）；12 个适配器另列。启用规则 3/4，V2 今日待执行 0 不含旧计划。“服务在线”仅表示服务响应正常。
- /api/capabilities 的设备目录按分类、房间汇总，过滤聚合摄像机与未验证项；分类不是型号数，目录数不作为平台总数。房间是配置标签，不推断实际位置。
- 新 GET /api/automations/activity：require_token、no-store、线程中 mode=ro 一致读，缺库 503 不创建库；仅返回计数及最近最多 12 条名称、时间、耗时和状态。北京时间含当前小时的 24 个整点桶共 57 次，含今天 7 个自然日共 75 次，按执行而非日志计数。正常结束率 = (41 完成 + 22 退出) / (41 + 22 + 7 失败) = 90%，不含 5 等待，不是设备成功率。历史仅覆盖现存记录，缺桶表示没有记录；无数据不画线。旧库按时间聚合可能扫描历史，未做大库压测。
- 未补造设备在线历史、统一设备操作记录、每日告警数。旧告警接口会访问驱动，不在概览主动调用。定时运行曲线、逐条计划预告暂未展示。

## 复验与回退

- scripts/pc_browser_check.cjs：仓库根执行 `node scripts/pc_browser_check.cjs`，需已有 Chrome、Playwright（或设置 PLAYWRIGHT_PATH 指向模块）；默认拦截所有请求，本地合成的 12 行长表样例仅作测试，输出 .venv/pc-render。另用 PC_TEST_PORT 指向专用本机只读快照回放，禁止指向真实服务；PC_EVIDENCE_DIR 指定截图目录。两种模式均通过五档尺寸、无整页溢出与半行裁切、图表、搜索、折叠记忆、全屏、导航、401/503，未发设备写请求。视觉采用几何断言和人工读图，非跨系统逐像素比对。
- 断网 Linux 临时源码树、独立数据目录，Python 3.14 unittest discover -s tests、node --test tests/*.cjs；Windows 全量基线存在 POSIX 差异。未验证生产认证、真实设备与视频、iPhone/PWA 真机、生产反代 /admin 放行、压力负载或独立角色体系。
- 本轮未改变生产。合并前核对最新 main，特别是 H5 入口与资源版本；按 PC-02 → PC-01 顺序撤销可恢复旧入口，PC-00 为文档，无数据库迁移。下一步须经视觉确认再开展设备及房间工作台。
