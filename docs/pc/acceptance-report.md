# PC-10～13 研发验收与交接 · 2026-12-30 北京时间

**发布复核（2026-12-30）：** 用户已授权生产发布与 GitHub 推送。独立复审后修正具名成员/场景替换旧浴霸关断、遮蔽判断与流探测不一致、撤权后通知和取消/新增延时任务缺少复查的问题。隔离 Linux 断网环境复测 Python 446/446，Node 87/87，静态语法通过；未进行真实设备写入或取流。恢复前确认无过期待执行项，不能靠重启补发。当前权限保护仍依赖管理库完整存在，严禁拆分还原。

**原开发阶段结论：隔离研发与回归已完成；当时未授权生产上线。** 本轮排除 PC-09、PC-14、ThingsPanel。未推送远端、未合并正式分支、未变更运行中的生产代码/服务/业务库，无真实设备控制、取流或厂商授权。分支逐阶段继承，末支包含前序。不要把本地检出的 bundle origin 当作 GitHub 推送目标。

|阶段与分支|本地提交|交付|Linux Python / Node|
|---|---|---|---|
|codex/pc-10-completion|e1980a0|[设备迁移矩阵](10-feature-completion.md)；设备列表组合筛选、排序、分页、列/视图/密度偏好、导出；控制反馈与回读、场景/规则/计划、工作流、视频与隐私|392 / 87|
|codex/pc-11-resources|c7f6eb0|[设备、房间、分类、品牌、接入和移除影响](11-device-management.md)，v11|401 / 87|
|codex/pc-12-analytics|9bd9a1e|[被动采集、历史、能耗、运行统计](12-data-analytics.md)，v12，离线保留工具|422 / 87|
|codex/pc-13-rbac-audit|本文件所在提交，见下方定位命令|[角色、会话、范围、任务再授权和审计](13-rbac-audit.md)，v13|443 / 87|

基线：开工时 143 的 /opt/smarthome、GitHub main 和本地开发基线均核至 1f42fd1；原有移动端变更保留。PC-13 的提交用 git log -1 --format=%h --diff-filter=A -- docs/pc/acceptance-report.md 定位，避免自引用。发布前必须再次核实实际分支、未提交工作和其他智能体提交，不能覆盖或盲目快进。

## 可核验的交付与复测

- [API 清单](api-inventory.md)：路由注册基线增加 31 个方法/路径（资源 12、分析 8、身份与审计 11）；不另建并行控制器。身份权限见 [矩阵](identity.md)，状态与控制分开，T-14 由原生 command_id 关联，[追踪说明](audit.md)。没有建立第二套厂商写入协议。
- [SQLite 备份、预演、迁移和回退](database-migrations.md)：临时无敏感信息的合成库及副本验证初始化、同版幂等、旧数据、备份冲突、v11 升级、v12 样本升级 v13 再恢复、清理预览/授权和异常回滚。未复制或迁移真实生产库。
- Linux：独立临时源码目录、非特权账号、断网命名空间、隔离数据目录、既有 Python 3.14 解释器。python -B -m unittest discover -s tests 最终 443/443（40.823 秒），node --test tests/*.cjs 87/87，无跳过。既有 Python 全套在 Windows 本机遇到 POSIX 文件权限/路径与沙箱 socketpair 差异，不能据此声称 Windows 全绿；Windows 用于针对性复现和浏览器，Linux 为全量结论。前端静态文件沿用原服务，无新增 npm/后端依赖或额外构建服务。
- Chrome：脚本参数 PLAYWRIGHT_PATH 指向已安装 Playwright，PC_EVIDENCE_DIR 指定输出目录，按需设 PC_PYTHON。scripts/pc_workspace_check.cjs 用替身拦截网络，四档 1366×768、1440×900、1920×1080、2560×1440 覆盖 31 菜单及详情、表单、模拟、启动、导航、页面溢出与额外写请求；scripts/pc_admin_e2e.cjs 用本机 FastAPI、默认禁止硬件路由、临时库和随机身份，测新建房间读回、数据采样、历史 CSV、能耗、建只读成员、审计详情及受限登录。仅授权一台插座、无导出入口、直接访问用户 API 拒绝 403。已修复并回归旧场景 404 契约、CSV 直跳、隐藏按钮 CSS 及历史任务被他人编辑后撤权问题。
- tests/pc_video.cjs 单独执行 checkVideo，验证四档布局、播放所有权、隐私、云台、相册、事件与回放；scripts/pc_browser_check.cjs 覆盖窄屏、旧桌面、H5 和模拟 standalone 入口，非安装实机 PWA。静态修改限 app/static/admin；未改变 H5 页面布局。

## 截图（本地附件，非生产数据）

相对本地项目根目录的 **上级** 查找 pc-evidence/，未将截图、测试数据库或凭据提交 Git。每档目录名为宽度；脚本可重新生成。共 250 张最终阶段 Chrome 截图，非逐张人工视觉认证。

|文件|内容|
|---|---|
|pc13/{宽度}/overview、devices、ledger、rooms、brands、categories、onboarding、capabilities.png|概览、设备、资源；另有 device-*、cards、columns 等|
|pc13/{宽度}/scenes、rules、schedules、workflows、plans、executions.png|场景与编排；另含编辑、队列及模拟|
|pc13/{宽度}/video、playback、gallery、events.png|监控工作台，不含真实媒体|
|pc13/{宽度}/alerts、notifications、system、diagnostics、operations、analysis.png|消息与运维|
|pc13-roles/{宽度}/realtime、history、energy、performance、users、roles、audit.png|临时 ASGI 管理库；同目录有六个资源页面|
|pc13-roles/scoped-viewer.png、audit-detail.png|受限登录、审计时间线|

## 生产门禁与残余风险

1. 独立复审身份、房间变化、各媒体权限、旧计划和工作流恢复。仅家庭全域管理员能编排；专属旧计划限原账号写入。设备关闭不等于离线；未确认不报成功。日志并非厂商全链路记录，不能通过相邻状态推定触发者。原厂回放可能带音轨，回放另需音频授权；已签发 URL 的失效受厂商约束。
2. 声明的 16 个登记对象和 2 个附项是能力对照，不是在线实测。AIS、天猫精灵灯直控、仅配置式接入、各机型专有能力见矩阵。未验证实际流媒体、加热/开门联锁、开关机、厂商回执、新账号真实跨端体验、生产写入延迟和长期磁盘增长。查询统计从启用后观测开始；未覆盖的时段不补造历史。应按真实拓扑排重并另行设置电价。
3. 授权后再做脱敏生产形态副本、核对任务与权限关联、低并发压力及恢复演练。确认备份、停写窗口、在途安全关断、所有数据库/配置一致性和单进程；按迁移文档执行，不自动重放任务。先验证只读健康与登录，再单独授权实机。失败时停止放量，完整配套恢复代码、配置和库，同时复核撤权及新任务，禁止单独移除管理库。未获授权维持现状。
